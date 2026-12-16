import json
from flask import Blueprint, jsonify, request, session

from ..buzzer import (
    _finish_wrong_buzz,
    _refresh_buzzer_state,
    _resolve_pending_buzz,
    _buzz_results,
    _latest_answer,
    _game_finished,
    _server_time_ms,
)
from ..common import host_login_required
from ..config import PLAYER_PRESENT_MS
from ..database import get_db_connection

bp = Blueprint("host_play", __name__)


@bp.route('/host/submit_answer', methods=['POST'])
@host_login_required
def submit_answer():
    data = request.get_json(silent=True) or {}
    room_code = data.get('room_code')
    is_correct = bool(data.get('is_correct', False))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT g.* FROM games g
                WHERE g.room_code = %s AND g.host_id = %s
                FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()

            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404

            if not game['current_question_id']:
                return jsonify({'success': False, 'error': 'No active question'}), 400

            cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
            question = cursor.fetchone()

            # Case A: A player is currently answering
            if game['current_buzzer_player_id']:
                curr_player_id = game['current_buzzer_player_id']
                if is_correct:
                    points_delta = question['value']
                    cursor.execute("""
                        INSERT INTO answers (question_id, player_id, answer_text, is_correct, points_delta)
                        VALUES (%s, %s, %s, TRUE, %s)
                    """, (question['id'], curr_player_id, '(marked correct by host)', points_delta))

                    cursor.execute("""
                        UPDATE buzz_attempts SET status = 'used'
                        WHERE question_id = %s AND round_number = %s
                          AND player_id = %s AND status = 'selected'
                    """, (question['id'], game['buzzer_round'], curr_player_id))

                    cursor.execute("""
                        UPDATE players SET score = score + %s WHERE id = %s
                    """, (points_delta, curr_player_id))

                    cursor.execute("""
                        UPDATE questions SET is_answered = TRUE, answered_by_player_id = %s WHERE id = %s
                    """, (curr_player_id, question['id']))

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
                    """, (question['id'], curr_player_id, game['id']))

                    cursor.execute("""
                        UPDATE players SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                        WHERE game_id = %s AND is_active = TRUE
                    """, (game['id'],))
                    conn.commit()
                    return jsonify({'success': True, 'is_correct': True, 'points_delta': points_delta})
                else:
                    cursor.execute("""
                        INSERT INTO answers (question_id, player_id, answer_text, is_correct, points_delta)
                        VALUES (%s, %s, %s, FALSE, 0)
                    """, (question['id'], curr_player_id, '(marked incorrect by host)'))

                    _finish_wrong_buzz(cursor, game['id'], question['id'], game['buzzer_round'], curr_player_id)
                    conn.commit()
                    return jsonify({'success': True, 'is_correct': False, 'points_delta': 0})

            # Case B: Nobody answering but latest answer for current question exists and is incorrect and is_correct True
            cursor.execute("""
                SELECT * FROM answers WHERE question_id = %s ORDER BY id DESC LIMIT 1
            """, (question['id'],))
            latest = cursor.fetchone()

            if latest and not latest['is_correct'] and is_correct:
                points_delta = question['value']
                target_player_id = latest['player_id']

                cursor.execute("""
                    UPDATE answers SET is_correct = TRUE, points_delta = %s WHERE id = %s
                """, (points_delta, latest['id']))

                cursor.execute("""
                    UPDATE players SET score = score + %s WHERE id = %s
                """, (points_delta, target_player_id))

                cursor.execute("""
                    UPDATE questions SET is_answered = TRUE, answered_by_player_id = %s WHERE id = %s
                """, (target_player_id, question['id']))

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
                """, (question['id'], target_player_id, game['id']))

                cursor.execute("""
                    UPDATE players SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                    WHERE game_id = %s AND is_active = TRUE
                """, (game['id'],))
                conn.commit()
                return jsonify({'success': True, 'is_correct': True, 'points_delta': points_delta})

            # Case C: Nobody answering, latest answer correct already, or no answer
            return jsonify({'success': False, 'error': 'Cannot submit or override answer for this question'}), 400

    finally:
        conn.close()


@bp.route('/host/skip_player', methods=['POST'])
@host_login_required
def skip_player():
    data = request.get_json(silent=True) or {}
    room_code = data.get('room_code')
    if not room_code:
        return jsonify({'success': False, 'error': 'Room code required'}), 400

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games WHERE room_code = %s AND host_id = %s FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404
            if not game['current_question_id'] or not game['current_buzzer_player_id']:
                return jsonify({'success': False, 'error': 'Nobody is currently answering'}), 400

            curr_player_id = game['current_buzzer_player_id']
            q_id = game['current_question_id']
            b_round = game['buzzer_round']

            cursor.execute("""
                INSERT INTO answers (question_id, player_id, answer_text, is_correct, points_delta)
                VALUES (%s, %s, %s, FALSE, 0)
            """, (q_id, curr_player_id, '(skipped by host)'))

            _finish_wrong_buzz(cursor, game['id'], q_id, b_round, curr_player_id)
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True})


@bp.route('/host/close_question', methods=['POST'])
@host_login_required
def close_question():
    data = request.get_json(silent=True) or {}
    room_code = data.get('room_code')
    if not room_code:
        return jsonify({'success': False, 'error': 'Room code required'}), 400

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games WHERE room_code = %s AND host_id = %s FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404
            if not game['current_question_id']:
                return jsonify({'success': False, 'error': 'No current question'}), 400

            q_id = game['current_question_id']
            cursor.execute("UPDATE questions SET is_answered = TRUE, answered_by_player_id = NULL WHERE id = %s", (q_id,))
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
                    last_answered_question_id = %s
                WHERE id = %s
            """, (q_id, game['id']))
            cursor.execute("""
                UPDATE players SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                WHERE game_id = %s AND is_active = TRUE
            """, (game['id'],))
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True})


@bp.route('/host/kick_player', methods=['POST'])
@host_login_required
def kick_player():
    data = request.get_json(silent=True) or {}
    player_id = data.get('player_id')
    if not player_id:
        return jsonify({'success': False, 'error': 'Player ID required'}), 400

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT p.*, g.host_id, g.current_question_id, g.current_buzzer_player_id, g.buzzer_round, g.id as game_id
                FROM players p
                JOIN games g ON p.game_id = g.id
                WHERE p.id = %s
                FOR UPDATE
            """, (player_id,))
            player = cursor.fetchone()
            if not player or player['host_id'] != session.get('host_id'):
                return jsonify({'success': False, 'error': 'Player not found'}), 404

            if player['id'] == player['current_buzzer_player_id'] and player['current_question_id']:
                _finish_wrong_buzz(cursor, player['game_id'], player['current_question_id'], player['buzzer_round'], player['id'])

            if player['current_question_id']:
                cursor.execute("""
                    DELETE FROM buzz_attempts
                    WHERE player_id = %s AND question_id = %s AND status IN ('pending', 'queued')
                """, (player['id'], player['current_question_id']))

            cursor.execute("""
                UPDATE players SET is_active = FALSE, can_buzz = FALSE WHERE id = %s
            """, (player['id'],))
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True})


@bp.route('/host/toggle_joining', methods=['POST'])
@host_login_required
def toggle_joining():
    data = request.get_json(silent=True) or {}
    room_code = data.get('room_code')
    if not room_code:
        return jsonify({'success': False, 'error': 'Room code required'}), 400

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games WHERE room_code = %s AND host_id = %s FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404

            new_status = not bool(game.get('joining_locked', False))
            cursor.execute("UPDATE games SET joining_locked = %s WHERE id = %s", (new_status, game['id']))
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'joining_locked': new_status})


@bp.route('/host/game_state/<room_code>')
@host_login_required
def host_game_state(room_code):
    """Polling endpoint for host to get game state updates"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT g.* FROM games g 
                WHERE g.room_code = %s AND g.host_id = %s
                FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()

            if not game:
                return jsonify({'error': 'Game not found'}), 404

            buzzer_state = _refresh_buzzer_state(cursor, game)
            now_ms = _server_time_ms()
            conn.commit()

            # Get current question
            current_question = None
            if game['current_question_id']:
                cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
                current_question = cursor.fetchone()
                if current_question and current_question.get('options'):
                    try:
                        current_question['options_list'] = json.loads(current_question['options'])
                    except Exception:
                        current_question['options_list'] = []
                if current_question and not current_question.get('is_answered'):
                    current_question.pop('answer', None)
                    current_question.pop('alternate_answers', None)
                    current_question.pop('correct_option_index', None)

            # Get active players explicit columns ranked score DESC, buzzer_order
            cursor.execute("""
                SELECT id, name, score, buzzer_order, can_buzz, buzzer_reopen_time_ms, last_seen_ms, is_active
                FROM players
                WHERE game_id = %s AND is_active = TRUE
                ORDER BY score DESC, buzzer_order
            """, (game['id'],))
            players = cursor.fetchall() or []
            for p in players:
                p['is_connected'] = bool(p['last_seen_ms'] and (now_ms - p['last_seen_ms'] <= PLAYER_PRESENT_MS))

            answered_players = []
            if game['current_question_id']:
                cursor.execute("""
                    SELECT DISTINCT p.id, p.name, p.score,
                           (SELECT is_correct FROM answers 
                            WHERE player_id = p.id AND question_id = %s 
                            ORDER BY id DESC LIMIT 1) as is_correct_answer
                    FROM players p
                    JOIN answers a ON p.id = a.player_id
                    WHERE a.question_id = %s AND p.game_id = %s AND p.is_active = TRUE
                    ORDER BY p.score DESC
                """, (game['current_question_id'], game['current_question_id'], game['id']))
                answered_players = cursor.fetchall() or []

            current_buzzer_player = None
            if game['current_buzzer_player_id']:
                cursor.execute("SELECT id, name FROM players WHERE id = %s", (game['current_buzzer_player_id'],))
                current_buzzer_player = cursor.fetchone()

            buzz_candidates = []
            buzz_queue = []
            if game['current_question_id']:
                cursor.execute("""
                    SELECT b.id, b.player_id, p.name AS player_name,
                           b.pressed_at_ms, b.received_at_ms
                    FROM buzz_attempts b
                    JOIN players p ON p.id = b.player_id
                    WHERE b.question_id = %s AND b.round_number = %s
                      AND b.status = 'pending'
                    ORDER BY b.received_at_ms, b.id
                """, (game['current_question_id'], game['buzzer_round']))
                buzz_candidates = cursor.fetchall() or []

                cursor.execute("""
                    SELECT b.id, b.player_id, p.name AS player_name,
                           b.pressed_at_ms, b.received_at_ms
                    FROM buzz_attempts b
                    JOIN players p ON p.id = b.player_id
                    WHERE b.question_id = %s AND b.round_number = %s
                      AND b.status = 'queued'
                    ORDER BY b.received_at_ms, b.id
                """, (game['current_question_id'], game['buzzer_round']))
                buzz_queue = cursor.fetchall() or []

            target_q_id = game['current_question_id'] or game.get('last_answered_question_id')
            latest_answer = _latest_answer(cursor, target_q_id) if target_q_id else None

            answer_history = []
            if game['current_question_id']:
                cursor.execute("""
                    SELECT a.id, a.question_id, a.player_id, a.answer_text, a.is_correct, a.points_delta, a.answered_at, p.name as player_name 
                    FROM answers a
                    JOIN players p ON a.player_id = p.id
                    WHERE a.question_id = %s
                    ORDER BY a.id DESC
                """, (game['current_question_id'],))
                answer_history = cursor.fetchall() or []

            cursor.execute("""
                SELECT q.id, q.is_answered, q.answered_by_player_id, p.name as answered_by_name
                FROM questions q
                LEFT JOIN players p ON q.answered_by_player_id = p.id
                WHERE q.game_id = %s
            """, (game['id'],))
            questions_status = cursor.fetchall() or []

            recent_answer = None
            if not game['current_question_id'] and game.get('last_answered_question_id'):
                cursor.execute("""
                    SELECT a.*, p.name as player_name, q.value
                    FROM answers a
                    JOIN players p ON a.player_id = p.id
                    JOIN questions q ON a.question_id = q.id
                    WHERE a.question_id = %s
                    ORDER BY a.id DESC LIMIT 1
                """, (game['last_answered_question_id'],))
                recent_answer = cursor.fetchone()

            countdown_remaining = (buzzer_state['countdown_remaining_ms'] + 999) // 1000
            buzzer_expired = buzzer_state['buzzer_expired']

            last_correct_player = None
            if game.get('last_correct_player_id'):
                cursor.execute("SELECT id, name, score FROM players WHERE id = %s", (game['last_correct_player_id'],))
                last_correct_player = cursor.fetchone()

            answer_remaining_ms = None
            if game.get('answer_deadline_ms'):
                answer_remaining_ms = max(0, game['answer_deadline_ms'] - now_ms)

            buzz_results = _buzz_results(cursor, game)
            game_finished = _game_finished(cursor, game)
            standings = players

            conn.commit()

    finally:
        conn.close()

    return jsonify({
        'game': game,
        'current_question': current_question,
        'players': players,
        'answered_players': answered_players,
        'buzzer_player': current_buzzer_player,
        'current_buzzer_player': current_buzzer_player,
        'buzzer_expired': buzzer_expired,
        'latest_answer': latest_answer,
        'answer_history': answer_history,
        'countdown_remaining': countdown_remaining,
        'countdown_remaining_ms': buzzer_state['countdown_remaining_ms'],
        'reopen_remaining_ms': buzzer_state['reopen_remaining_ms'],
        'window_remaining_ms': buzzer_state['window_remaining_ms'],
        'buzz_candidates': buzz_candidates,
        'buzz_queue': buzz_queue,
        'server_time_ms': now_ms,
        'questions': questions_status,
        'recent_answer': recent_answer,
        'last_correct_player': last_correct_player,
        'answer_remaining_ms': answer_remaining_ms,
        'buzz_results': buzz_results,
        'game_finished': game_finished,
        'standings': standings
    })


@bp.route('/host/resolve_buzz/<room_code>', methods=['POST'])
@host_login_required
def resolve_buzz(room_code):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games
                WHERE room_code = %s AND host_id = %s
                FOR UPDATE
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            if not game:
                return jsonify({'success': False, 'error': 'Game not found'}), 404

            winner_id = _resolve_pending_buzz(cursor, game)
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'player_id': winner_id})
