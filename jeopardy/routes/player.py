import hashlib
import json
import re
import secrets

from flask import Blueprint, jsonify, make_response, redirect, render_template, request, session, url_for

from ..buzzer import (
    _buzz_results,
    _expire_answer_if_needed,
    _finish_wrong_buzz,
    _game_finished,
    _latest_answer,
    _refresh_buzzer_state,
    _resolve_pending_buzz,
    _server_time_ms,
)
from ..common import answer_matches, rate_limited
from ..config import BUZZ_GRACE_MS, PLAYER_PRESENT_MS
from ..database import get_db_connection

bp = Blueprint("player", __name__)


@bp.route('/player/join', methods=['GET', 'POST'])
def player_join():
    if request.method == 'POST':
        if rate_limited(f"join:{request.remote_addr}", 30, 60):
            return render_template(
                'player_join.html',
                error='Too many attempts, wait a minute',
                room_code=request.form.get('room_code', ''),
                player_name=request.form.get('player_name', '')
            )

        room_code = request.form.get('room_code', '').strip()
        raw_name = request.form.get('player_name', '')

        clean_name = re.sub(r'[<>]', '', raw_name)
        clean_name = ' '.join(clean_name.split())[:50].strip()

        if not room_code or not room_code.isdigit() or len(room_code) != 6:
            return render_template(
                'player_join.html',
                error='Invalid room code or game unavailable',
                room_code=room_code,
                player_name=raw_name
            )

        if not clean_name:
            return render_template(
                'player_join.html',
                error='Player name is required',
                room_code=room_code,
                player_name=raw_name
            )

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT * FROM games WHERE room_code = %s", (room_code,))
                game = cursor.fetchone()

                if not game or game.get('is_ended'):
                    return render_template(
                        'player_join.html',
                        error='Invalid room code or game unavailable',
                        room_code=room_code,
                        player_name=raw_name
                    )

                cookie_name = f"jeopardy_rejoin_{room_code}"
                cookie_token = request.cookies.get(cookie_name)
                token_hash = hashlib.sha256(cookie_token.encode('utf-8')).hexdigest() if cookie_token else None

                cursor.execute("""
                    SELECT id, rejoin_token_hash FROM players
                    WHERE game_id = %s AND name = %s AND is_active = TRUE
                """, (game['id'], clean_name))
                existing = cursor.fetchone()

                if existing and token_hash and existing.get('rejoin_token_hash') == token_hash:
                    player_id = existing['id']
                    cursor.execute("UPDATE players SET last_seen_ms = %s WHERE id = %s", (_server_time_ms(), player_id))
                    conn.commit()

                    session['player_id'] = player_id
                    session['player_name'] = clean_name
                    session['room_code'] = room_code

                    resp = make_response(redirect(url_for('player.player_game', room_code=room_code)))
                    resp.set_cookie(cookie_name, cookie_token, httponly=True, samesite='Lax', max_age=7 * 86400, secure=request.is_secure)
                    return resp

                final_name = clean_name
                if existing:
                    idx = 2
                    while True:
                        suffix = f" {idx}"
                        base = clean_name[:50 - len(suffix)]
                        candidate = base + suffix
                        cursor.execute("""
                            SELECT id FROM players WHERE game_id = %s AND name = %s AND is_active = TRUE
                        """, (game['id'], candidate))
                        if not cursor.fetchone():
                            final_name = candidate
                            break
                        idx += 1

                if game.get('joining_locked'):
                    return render_template(
                        'player_join.html',
                        error='Joining is locked for this game',
                        room_code=room_code,
                        player_name=raw_name
                    )

                new_token = secrets.token_urlsafe(32)
                new_token_hash = hashlib.sha256(new_token.encode('utf-8')).hexdigest()

                cursor.execute("""
                    SELECT COALESCE(MAX(buzzer_order), 0) + 1 AS next_order
                    FROM players WHERE game_id = %s
                """, (game['id'],))
                buzzer_order = cursor.fetchone()['next_order']
                now_ms = _server_time_ms()

                cursor.execute("""
                    INSERT INTO players (game_id, name, buzzer_order, rejoin_token_hash, last_seen_ms, is_active)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                """, (game['id'], final_name, buzzer_order, new_token_hash, now_ms))
                conn.commit()
                player_id = cursor.lastrowid

                session['player_id'] = player_id
                session['player_name'] = final_name
                session['room_code'] = room_code

                resp = make_response(redirect(url_for('player.player_game', room_code=room_code)))
                resp.set_cookie(cookie_name, new_token, httponly=True, samesite='Lax', max_age=7 * 86400, secure=request.is_secure)
                return resp
        finally:
            conn.close()

    return render_template('player_join.html')


@bp.route('/player/game/<room_code>')
def player_game(room_code):
    if 'player_id' not in session or session.get('room_code') != room_code:
        return redirect(url_for('player.player_join'))

    return render_template(
        'player_game.html',
        room_code=room_code,
        player_name=session.get('player_name')
    )


@bp.route('/player/buzz', methods=['POST'])
def player_buzz():
    if 'player_id' not in session:
        return jsonify({'success': False, 'error': 'Not logged in'}), 401

    player_id = session['player_id']
    room_code = session.get('room_code')

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM games WHERE room_code = %s FOR UPDATE", (room_code,))
            game = cursor.fetchone()
            if not game or game.get('is_ended'):
                return jsonify({'success': False, 'result': 'not_active', 'message': 'Game ended or not found'}), 404

            cursor.execute("""
                SELECT id, name, score, buzzer_order, can_buzz, buzzer_reopen_time_ms, last_seen_ms, is_active
                FROM players WHERE id = %s AND game_id = %s AND is_active = TRUE
            """, (player_id, game['id']))
            player = cursor.fetchone()
            if not player:
                return jsonify({'success': False, 'error': 'Player not found'}), 404

            server_now = _server_time_ms()
            cursor.execute("UPDATE players SET last_seen_ms = %s WHERE id = %s", (server_now, player_id))

            if game.get('current_question_id'):
                cursor.execute("""
                    SELECT id FROM buzz_attempts
                    WHERE question_id = %s AND round_number = %s AND player_id = %s
                """, (game['current_question_id'], game['buzzer_round'], player_id))
                if cursor.fetchone():
                    conn.commit()
                    return jsonify({'success': True, 'result': 'already_buzzed', 'message': 'You have already buzzed in this round.'}), 200

            opened_at = game.get('buzzer_opened_at_ms')
            timeout_ms = int(game.get('buzzer_timeout') or 3) * 1000
            grace_end = (opened_at + timeout_ms + BUZZ_GRACE_MS) if (opened_at is not None) else None
            in_grace_window = False

            if game.get('buzzer_active') and opened_at is not None and opened_at <= server_now <= grace_end:
                in_grace_window = True

            if not in_grace_window:
                buzzer_state = _refresh_buzzer_state(cursor, game)
            else:
                cd_rem = max(0, int(game.get('question_start_time_ms') or 0) + 3000 - server_now) if (not game.get('buzzer_opened_at_ms') and game.get('question_start_time_ms')) else 0
                reopen_rem = max(0, int(game.get('buzzer_reopen_time_ms') or 0) - server_now) if game.get('buzzer_reopen_time_ms') else 0
                buzzer_state = {
                    'countdown_remaining_ms': cd_rem,
                    'reopen_remaining_ms': reopen_rem,
                    'window_remaining_ms': max(0, grace_end - server_now)
                }

            if game.get('buzzer_active') and opened_at is not None and opened_at <= server_now <= grace_end and player['can_buzz']:
                status = 'queued' if game.get('current_buzzer_player_id') else 'pending'
                cursor.execute("""
                    INSERT INTO buzz_attempts
                        (game_id, question_id, round_number, player_id, pressed_at_ms, received_at_ms, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (game['id'], game['current_question_id'], game['buzzer_round'], player_id, server_now, server_now, status))
                cursor.execute("UPDATE players SET can_buzz = FALSE WHERE id = %s", (player_id,))
                _resolve_pending_buzz(cursor, game)
                conn.commit()
                return jsonify({'success': True, 'result': 'accepted', 'message': 'Buzz accepted!'}), 200

            if game.get('buzzer_active') and not player['can_buzz']:
                conn.commit()
                return jsonify({'success': False, 'result': 'locked_out', 'message': 'You are locked out for this question.'}), 200

            if buzzer_state.get('countdown_remaining_ms', 0) > 0 or buzzer_state.get('reopen_remaining_ms', 0) > 0:
                conn.commit()
                return jsonify({'success': False, 'result': 'too_early', 'message': 'Buzzer is not open yet.'}), 200

            if opened_at is not None and server_now > grace_end and not game.get('current_buzzer_player_id'):
                conn.commit()
                return jsonify({'success': False, 'result': 'too_late', 'message': 'Buzzer window has closed.'}), 200

            if game.get('current_buzzer_player_id') and not game.get('buzzer_active'):
                ans_name = 'Another player'
                cursor.execute("SELECT name FROM players WHERE id = %s", (game['current_buzzer_player_id'],))
                ans_row = cursor.fetchone()
                if ans_row:
                    ans_name = ans_row['name']
                conn.commit()
                return jsonify({'success': False, 'result': 'not_active', 'message': f'{ans_name} is answering.'}), 200

            conn.commit()
            return jsonify({'success': False, 'result': 'not_active', 'message': 'Buzzer is not active.'}), 200
    finally:
        conn.close()


@bp.route('/player/submit_answer', methods=['POST'])
def player_submit_answer():
    if 'player_id' not in session:
        return jsonify({'success': False, 'error': 'Not logged in'}), 401

    data = request.get_json(silent=True) or {}
    answer_text = str(data.get('answer_text', '')).strip()
    player_id = session['player_id']
    room_code = session.get('room_code')

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM games WHERE room_code = %s FOR UPDATE", (room_code,))
            game = cursor.fetchone()
            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404

            cursor.execute("""
                SELECT id, name, score, buzzer_order, can_buzz, buzzer_reopen_time_ms, last_seen_ms, is_active
                FROM players WHERE id = %s AND game_id = %s AND is_active = TRUE
            """, (player_id, game['id']))
            player = cursor.fetchone()
            if not player:
                return jsonify({'success': False, 'error': 'Player not found'}), 404

            server_now = _server_time_ms()
            cursor.execute("UPDATE players SET last_seen_ms = %s WHERE id = %s", (server_now, player_id))

            _refresh_buzzer_state(cursor, game)

            if game.get('current_buzzer_player_id') != player_id:
                conn.commit()
                return jsonify({'success': False, 'result': 'timeout', 'message': 'Time expired'}), 200

            if not game.get('current_question_id'):
                conn.commit()
                return jsonify({'success': False, 'error': 'No active question'}), 400

            if game.get('answer_deadline_ms') and server_now > game['answer_deadline_ms']:
                _expire_answer_if_needed(cursor, game)
                conn.commit()
                return jsonify({'success': False, 'result': 'timeout', 'message': 'Time expired'}), 200

            cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
            question = cursor.fetchone()

            is_correct = answer_matches(answer_text, question['answer'], question.get('alternate_answers'))
            points_delta = question['value'] if is_correct else 0

            cursor.execute("""
                INSERT INTO answers (question_id, player_id, answer_text, is_correct, points_delta)
                VALUES (%s, %s, %s, %s, %s)
            """, (question['id'], player_id, answer_text, is_correct, points_delta))

            player_name = player.get('name', 'Unknown')

            if is_correct:
                cursor.execute("""
                    UPDATE buzz_attempts SET status = 'used'
                    WHERE question_id = %s AND round_number = %s
                      AND player_id = %s AND status = 'selected'
                """, (question['id'], game['buzzer_round'], player_id))

                cursor.execute("""
                    UPDATE players SET score = score + %s WHERE id = %s
                """, (question['value'], player_id))

                cursor.execute("""
                    UPDATE questions SET is_answered = TRUE, answered_by_player_id = %s WHERE id = %s
                """, (player_id, question['id']))

                cursor.execute("""
                    UPDATE games
                    SET current_question_id = NULL,
                        question_start_time = NULL,
                        question_start_time_ms = NULL,
                        buzzer_active = FALSE,
                        buzzer_opened_at = NULL,
                        buzzer_opened_at_ms = NULL,
                        buzzer_reopen_time = NULL,
                        buzzer_reopen_time_ms = NULL,
                        current_buzzer_player_id = NULL,
                        answer_deadline_ms = NULL,
                        last_answered_question_id = %s,
                        last_correct_player_id = %s
                    WHERE id = %s
                """, (question['id'], player_id, game['id']))

                cursor.execute("""
                    UPDATE players
                    SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                    WHERE game_id = %s AND is_active = TRUE
                """, (game['id'],))
                msg = f"Correct! +${question['value']}"
            else:
                _finish_wrong_buzz(cursor, game['id'], question['id'], game['buzzer_round'], player_id)
                msg = 'Incorrect — no points deducted'

            conn.commit()
            return jsonify({
                'success': True,
                'is_correct': is_correct,
                'points_delta': points_delta,
                'message': msg,
                'player_name': player_name,
                'answer_text': answer_text,
                'question_value': question['value'] if is_correct else 0
            })
    finally:
        conn.close()


@bp.route('/player/game_state/<room_code>')
def player_game_state(room_code):
    if 'player_id' not in session or session.get('room_code') != room_code:
        return jsonify({'error': 'Unauthorized'}), 401

    player_id = session['player_id']

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM games WHERE room_code = %s FOR UPDATE", (room_code,))
            game = cursor.fetchone()
            if not game:
                return jsonify({'error': 'Game not found'}), 404

            server_now = _server_time_ms()

            cursor.execute("""
                SELECT id, name, score, buzzer_order, can_buzz, buzzer_reopen_time_ms, last_seen_ms, is_active
                FROM players WHERE id = %s AND game_id = %s AND is_active = TRUE
            """, (player_id, game['id']))
            player = cursor.fetchone()
            if not player:
                return jsonify({'error': 'Player not found'}), 404

            cursor.execute("UPDATE players SET last_seen_ms = %s WHERE id = %s", (server_now, player_id))

            is_finished = bool(game.get('is_ended') or _game_finished(cursor, game))

            if not game.get('is_ended'):
                buzzer_state = _refresh_buzzer_state(cursor, game)
            else:
                buzzer_state = {
                    'buzzer_expired': False,
                    'countdown_remaining_ms': 0,
                    'reopen_remaining_ms': 0,
                    'window_remaining_ms': 0
                }

            if game.get('current_question_id') and player.get('buzzer_reopen_time_ms') is not None:
                if int(player['buzzer_reopen_time_ms']) <= server_now:
                    cursor.execute("""
                        SELECT COUNT(*) AS present_cnt FROM players
                        WHERE game_id = %s AND is_active = TRUE AND last_seen_ms IS NOT NULL
                          AND (%s - last_seen_ms) <= %s
                    """, (game['id'], server_now, PLAYER_PRESENT_MS))
                    present_cnt = cursor.fetchone()['present_cnt']

                    if present_cnt == 0:
                        cursor.execute("SELECT COUNT(*) AS total_cnt FROM players WHERE game_id = %s AND is_active = TRUE", (game['id'],))
                        target_total = cursor.fetchone()['total_cnt']
                    else:
                        target_total = present_cnt

                    cursor.execute("""
                        SELECT COUNT(DISTINCT player_id) AS incorrect_count
                        FROM answers WHERE question_id = %s AND is_correct = FALSE
                    """, (game['current_question_id'],))
                    incorrect_count = cursor.fetchone()['incorrect_count']

                    if target_total > 0 and incorrect_count >= target_total:
                        cursor.execute("""
                            UPDATE players
                            SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                            WHERE id = %s AND (buzzer_reopen_time_ms IS NULL OR buzzer_reopen_time_ms <= %s)
                        """, (player_id, server_now))
                        player['can_buzz'] = True
                        player['buzzer_reopen_time_ms'] = None

            current_question = None
            if game.get('current_question_id'):
                cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
                q = cursor.fetchone()
                if q:
                    options_list = []
                    if q.get('options'):
                        try:
                            options_list = json.loads(q['options'])
                        except Exception:
                            options_list = []
                    current_question = {
                        'id': q['id'],
                        'category': q.get('category'),
                        'value': q.get('value'),
                        'question_text': q.get('question_text'),
                        'question_type': q.get('question_type'),
                        'options_list': options_list,
                        'image_path': q.get('image_path'),
                        'audio_path': q.get('audio_path')
                    }

            cursor.execute("""
                SELECT id, name, score, buzzer_order, can_buzz, buzzer_reopen_time_ms, last_seen_ms, is_active
                FROM players WHERE game_id = %s AND is_active = TRUE
                ORDER BY score DESC, buzzer_order
            """, (game['id'],))
            players = cursor.fetchall()
            for p in players:
                p['is_connected'] = bool(p.get('last_seen_ms') and (server_now - p['last_seen_ms']) <= PLAYER_PRESENT_MS)

            is_current_buzzer = (game.get('current_buzzer_player_id') == player_id)
            can_buzz = bool(player['can_buzz']) and bool(game.get('buzzer_active')) and not is_current_buzzer

            buzz_status = None
            if game.get('current_question_id'):
                cursor.execute("""
                    SELECT status FROM buzz_attempts
                    WHERE question_id = %s AND round_number = %s AND player_id = %s
                    ORDER BY id DESC LIMIT 1
                """, (game['current_question_id'], game['buzzer_round'], player_id))
                buzz_attempt = cursor.fetchone()
                buzz_status = buzz_attempt['status'] if buzz_attempt else None

            last_correct_player = None
            if game.get('last_correct_player_id'):
                cursor.execute("SELECT id, name, score FROM players WHERE id = %s", (game['last_correct_player_id'],))
                last_correct_player = cursor.fetchone()

            current_buzzer_player = None
            if game.get('current_buzzer_player_id'):
                cursor.execute("SELECT id, name FROM players WHERE id = %s", (game['current_buzzer_player_id'],))
                cbp = cursor.fetchone()
                if cbp:
                    current_buzzer_player = {'id': cbp['id'], 'name': cbp['name']}

            target_qid = game.get('current_question_id') or game.get('last_answered_question_id')
            latest_answer = _latest_answer(cursor, target_qid) if target_qid else None

            answer_remaining_ms = max(0, int(game['answer_deadline_ms']) - server_now) if game.get('answer_deadline_ms') else None
            lockout_remaining_ms = max(0, int(player['buzzer_reopen_time_ms']) - server_now) if player.get('buzzer_reopen_time_ms') else None
            buzz_results = _buzz_results(cursor, game)

            countdown_remaining = (buzzer_state['countdown_remaining_ms'] + 999) // 1000

            conn.commit()
    finally:
        conn.close()

    return jsonify({
        'game': game,
        'current_question': current_question,
        'player': player,
        'players': players,
        'can_buzz': can_buzz,
        'buzzer_expired': buzzer_state['buzzer_expired'],
        'is_current_buzzer': is_current_buzzer,
        'countdown_remaining': countdown_remaining,
        'countdown_remaining_ms': buzzer_state['countdown_remaining_ms'],
        'reopen_remaining_ms': buzzer_state['reopen_remaining_ms'],
        'window_remaining_ms': buzzer_state['window_remaining_ms'],
        'buzz_status': buzz_status,
        'server_time_ms': server_now,
        'last_correct_player': last_correct_player,
        'current_buzzer_player': current_buzzer_player,
        'latest_answer': latest_answer,
        'answer_remaining_ms': answer_remaining_ms,
        'buzz_results': buzz_results,
        'game_finished': is_finished,
        'standings': players,
        'lockout_remaining_ms': lockout_remaining_ms
    })
