import time

from .config import (
    ANSWER_TIMEOUT_MS,
    BUZZER_COLLECTION_MS,
    BUZZER_COUNTDOWN_MS,
    BUZZER_PLAYER_LOCKOUT_SECONDS,
    BUZZER_REOPEN_DELAY_SECONDS,
    BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS,
    PLAYER_PRESENT_MS,
)


def _server_time_ms():
    return time.time_ns() // 1_000_000


def _resolve_pending_buzz(cursor, game):
    if not game.get('current_question_id') or game.get('current_buzzer_player_id'):
        return None

    now_ms = _server_time_ms()
    round_no = game.get('buzzer_round', 1)
    q_id = game['current_question_id']

    cursor.execute("""
        SELECT MIN(received_at_ms) AS earliest_ms, COUNT(*) as cnt
        FROM buzz_attempts
        WHERE question_id = %s AND round_number = %s AND status = 'pending'
    """, (q_id, round_no))
    row = cursor.fetchone()
    if not row or not row['cnt'] or row['earliest_ms'] is None:
        return None

    earliest_ms = int(row['earliest_ms'])
    collection_done = (now_ms - earliest_ms >= BUZZER_COLLECTION_MS)

    window_ended = False
    if not game.get('buzzer_active'):
        window_ended = True
    elif game.get('buzzer_opened_at_ms') is not None:
        timeout_ms = int(game.get('buzzer_timeout') or 3) * 1000
        if now_ms - int(game['buzzer_opened_at_ms']) >= timeout_ms:
            window_ended = True

    if collection_done or window_ended:
        cursor.execute("""
            SELECT id, player_id
            FROM buzz_attempts
            WHERE question_id = %s AND round_number = %s AND status = 'pending'
            ORDER BY received_at_ms, id
            LIMIT 1
            FOR UPDATE
        """, (q_id, round_no))
        winner_row = cursor.fetchone()
        if not winner_row:
            return None

        winner_id = winner_row['player_id']
        deadline_ms = now_ms + ANSWER_TIMEOUT_MS

        cursor.execute("""
            UPDATE buzz_attempts
            SET status = 'selected'
            WHERE id = %s
        """, (winner_row['id'],))

        cursor.execute("""
            UPDATE buzz_attempts
            SET status = 'queued'
            WHERE question_id = %s AND round_number = %s AND status = 'pending'
        """, (q_id, round_no))

        cursor.execute("""
            UPDATE games
            SET current_buzzer_player_id = %s, answer_deadline_ms = %s
            WHERE id = %s
        """, (winner_id, deadline_ms, game['id']))

        game['current_buzzer_player_id'] = winner_id
        game['answer_deadline_ms'] = deadline_ms
        return winner_id

    return None


def _expire_answer_if_needed(cursor, game):
    now_ms = _server_time_ms()
    player_id = game.get('current_buzzer_player_id')
    deadline = game.get('answer_deadline_ms')
    q_id = game.get('current_question_id')
    if player_id and deadline and now_ms > int(deadline) and q_id:
        cursor.execute("""
            INSERT INTO answers (question_id, player_id, answer_text, is_correct, points_delta)
            VALUES (%s, %s, %s, FALSE, 0)
        """, (q_id, player_id, '(no answer — timed out)'))
        round_no = game.get('buzzer_round', 1)
        _finish_wrong_buzz(cursor, game['id'], q_id, round_no, player_id)
        return True
    return False


def _promote_queued_buzzer(cursor, game_id, question_id, round_number):
    now_ms = _server_time_ms()
    cursor.execute("""
        SELECT id, player_id
        FROM buzz_attempts
        WHERE question_id = %s AND round_number = %s AND status = 'queued'
        ORDER BY received_at_ms, id
        LIMIT 1
        FOR UPDATE
    """, (question_id, round_number))
    next_attempt = cursor.fetchone()
    if not next_attempt:
        return None

    deadline_ms = now_ms + ANSWER_TIMEOUT_MS
    cursor.execute("UPDATE buzz_attempts SET status = 'selected' WHERE id = %s", (next_attempt['id'],))
    cursor.execute("""
        UPDATE games SET current_buzzer_player_id = %s, answer_deadline_ms = %s WHERE id = %s
    """, (next_attempt['player_id'], deadline_ms, game_id))
    return next_attempt['player_id']


def _finish_wrong_buzz(cursor, game_id, question_id, round_number, player_id):
    now_ms = _server_time_ms()
    cursor.execute("""
        UPDATE buzz_attempts
        SET status = 'used'
        WHERE question_id = %s AND round_number = %s
          AND player_id = %s AND status = 'selected'
    """, (question_id, round_number, player_id))
    cursor.execute("""
        UPDATE players
        SET can_buzz = FALSE, buzzer_reopen_time_ms = %s
        WHERE id = %s
    """, (now_ms + BUZZER_PLAYER_LOCKOUT_SECONDS * 1000, player_id))

    next_player_id = _promote_queued_buzzer(cursor, game_id, question_id, round_number)
    if next_player_id:
        return next_player_id

    cursor.execute("""
        UPDATE games
        SET current_buzzer_player_id = NULL,
            answer_deadline_ms = NULL,
            buzzer_active = FALSE,
            buzzer_opened_at_ms = NULL,
            buzzer_reopen_time_ms = %s,
            buzzer_round = buzzer_round + 1
        WHERE id = %s
    """, (now_ms + BUZZER_REOPEN_DELAY_SECONDS * 1000, game_id))
    return None


def _refresh_buzzer_state(cursor, game):
    state = {
        'countdown_remaining_ms': 0,
        'reopen_remaining_ms': 0,
        'window_remaining_ms': 0,
        'buzzer_expired': False
    }

    if game.get('current_buzzer_player_id'):
        _expire_answer_if_needed(cursor, game)
        cursor.execute("""
            SELECT current_buzzer_player_id, answer_deadline_ms, buzzer_active, buzzer_opened_at_ms, buzzer_reopen_time_ms, buzzer_round
            FROM games WHERE id = %s
        """, (game['id'],))
        g_ref = cursor.fetchone()
        if g_ref:
            game.update(g_ref)

    _resolve_pending_buzz(cursor, game)

    question_start_time_ms = game.get('question_start_time_ms')
    if not game.get('current_question_id') or question_start_time_ms is None:
        return state

    now_ms = _server_time_ms()
    timeout_ms = int(game.get('buzzer_timeout') or 3) * 1000
    buzzer_opened_at_ms = game.get('buzzer_opened_at_ms')

    if game.get('buzzer_active') and buzzer_opened_at_ms is not None:
        elapsed_ms = now_ms - int(buzzer_opened_at_ms)
        state['window_remaining_ms'] = max(0, timeout_ms - elapsed_ms)
        if state['window_remaining_ms'] == 0:
            cursor.execute("""
                UPDATE games
                SET buzzer_active = FALSE, buzzer_opened_at_ms = NULL
                WHERE id = %s
            """, (game['id'],))
            game['buzzer_active'] = False
            game['buzzer_opened_at_ms'] = None

            _resolve_pending_buzz(cursor, game)

            cursor.execute("""
                SELECT COUNT(*) AS candidate_count
                FROM buzz_attempts
                WHERE question_id = %s AND round_number = %s
                  AND status IN ('pending', 'queued')
            """, (game['current_question_id'], game.get('buzzer_round', 1)))
            candidate_count = cursor.fetchone()['candidate_count']
            if not game.get('current_buzzer_player_id') and not candidate_count:
                reopen_at_ms = now_ms + BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS * 1000
                cursor.execute("""
                    UPDATE games
                    SET buzzer_reopen_time_ms = %s, buzzer_round = buzzer_round + 1
                    WHERE id = %s
                """, (reopen_at_ms, game['id']))
                game['buzzer_reopen_time_ms'] = reopen_at_ms
                game['buzzer_round'] = game.get('buzzer_round', 1) + 1
                state['reopen_remaining_ms'] = BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS * 1000
                state['buzzer_expired'] = True
        return state

    if game.get('current_buzzer_player_id'):
        return state

    cursor.execute("""
        SELECT COUNT(*) AS candidate_count
        FROM buzz_attempts
        WHERE question_id = %s AND round_number = %s
          AND status IN ('pending', 'queued')
    """, (game['current_question_id'], game.get('buzzer_round', 1)))
    if cursor.fetchone()['candidate_count']:
        return state

    buzzer_reopen_time_ms = game.get('buzzer_reopen_time_ms')
    if buzzer_reopen_time_ms is not None:
        state['reopen_remaining_ms'] = max(0, int(buzzer_reopen_time_ms) - now_ms)
        if state['reopen_remaining_ms'] > 0:
            state['buzzer_expired'] = True
            return state

        buzzer_opened_at_ms = int(buzzer_reopen_time_ms)
        present_threshold = now_ms - PLAYER_PRESENT_MS
        cursor.execute("""
            SELECT id, last_seen_ms
            FROM players
            WHERE game_id = %s AND is_active = TRUE
        """, (game['id'],))
        active_players = cursor.fetchall()
        present_players = [p for p in active_players if p.get('last_seen_ms') and p['last_seen_ms'] >= present_threshold]

        relevant_players = present_players if present_players else active_players
        relevant_ids = [p['id'] for p in relevant_players]

        if relevant_ids:
            cursor.execute("""
                SELECT COUNT(DISTINCT player_id) AS incorrect_count
                FROM answers
                WHERE question_id = %s AND is_correct = FALSE AND player_id IN %s
            """, (game['current_question_id'], tuple(relevant_ids)))
            incorrect_count = cursor.fetchone()['incorrect_count']
            all_wrong = (incorrect_count >= len(relevant_players))
        else:
            all_wrong = False

        if all_wrong:
            cursor.execute("""
                UPDATE players
                SET can_buzz = TRUE, buzzer_reopen_time_ms = NULL
                WHERE game_id = %s AND is_active = TRUE
                  AND (buzzer_reopen_time_ms IS NULL OR buzzer_reopen_time_ms <= %s)
            """, (game['id'], now_ms))
        else:
            cursor.execute("""
                UPDATE players
                SET can_buzz = TRUE
                WHERE game_id = %s AND is_active = TRUE
                  AND id NOT IN (
                      SELECT player_id FROM answers WHERE question_id = %s
                  )
                  AND (buzzer_reopen_time_ms IS NULL OR buzzer_reopen_time_ms <= %s)
            """, (game['id'], game['current_question_id'], now_ms))

        cursor.execute("""
            UPDATE games
            SET buzzer_active = TRUE, buzzer_opened_at_ms = %s, buzzer_reopen_time_ms = NULL
            WHERE id = %s
        """, (buzzer_opened_at_ms, game['id']))
        game['buzzer_active'] = True
        game['buzzer_opened_at_ms'] = buzzer_opened_at_ms
        game['buzzer_reopen_time_ms'] = None
        state['window_remaining_ms'] = max(0, timeout_ms - (now_ms - buzzer_opened_at_ms))
        return state

    elapsed_ms = now_ms - int(question_start_time_ms)
    state['countdown_remaining_ms'] = max(0, BUZZER_COUNTDOWN_MS - elapsed_ms)
    if state['countdown_remaining_ms'] > 0:
        return state

    buzzer_opened_at_ms = int(question_start_time_ms) + BUZZER_COUNTDOWN_MS
    cursor.execute("""
        UPDATE games
        SET buzzer_active = TRUE, buzzer_opened_at_ms = %s
        WHERE id = %s
    """, (buzzer_opened_at_ms, game['id']))
    game['buzzer_active'] = True
    game['buzzer_opened_at_ms'] = buzzer_opened_at_ms
    state['window_remaining_ms'] = max(0, timeout_ms - (now_ms - buzzer_opened_at_ms))
    return state


def _buzz_results(cursor, game):
    q_id = game.get('current_question_id')
    if not q_id:
        return []
    round_no = game.get('buzzer_round', 1)
    buzzer_opened_at_ms = game.get('buzzer_opened_at_ms')
    cursor.execute("""
        SELECT ba.player_id, p.name AS player_name, ba.status, ba.received_at_ms
        FROM buzz_attempts ba
        JOIN players p ON ba.player_id = p.id
        WHERE ba.question_id = %s AND ba.round_number = %s
        ORDER BY ba.received_at_ms, ba.id
    """, (q_id, round_no))
    rows = cursor.fetchall()
    if not rows:
        return []
    earliest_ms = rows[0]['received_at_ms']
    results = []
    for r in rows:
        rec_ms = r['received_at_ms']
        offset_ms = (rec_ms - int(buzzer_opened_at_ms)) if buzzer_opened_at_ms is not None else None
        margin_ms = rec_ms - earliest_ms
        results.append({
            'player_id': r['player_id'],
            'player_name': r['player_name'],
            'status': r['status'],
            'offset_ms': offset_ms,
            'margin_ms': margin_ms
        })
    return results


def _latest_answer(cursor, question_id):
    if not question_id:
        return None
    cursor.execute("""
        SELECT a.id, a.question_id, a.player_id, p.name AS player_name,
               a.answer_text, a.is_correct, a.points_delta, q.value AS question_value
        FROM answers a
        JOIN players p ON a.player_id = p.id
        JOIN questions q ON a.question_id = q.id
        WHERE a.question_id = %s
        ORDER BY a.id DESC
        LIMIT 1
    """, (question_id,))
    row = cursor.fetchone()
    if not row:
        return None
    return {
        'player_id': row['player_id'],
        'player_name': row['player_name'],
        'answer_text': row['answer_text'],
        'is_correct': bool(row['is_correct']),
        'points_delta': row['points_delta'],
        'question_value': row['question_value']
    }


def _game_finished(cursor, game):
    if game.get('is_ended'):
        return True
    cursor.execute("""
        SELECT COUNT(*) AS total_q,
               SUM(CASE WHEN is_answered = TRUE THEN 1 ELSE 0 END) AS answered_q
        FROM questions
        WHERE game_id = %s
    """, (game['id'],))
    row = cursor.fetchone()
    total_q = row['total_q'] or 0
    answered_q = row['answered_q'] or 0
    if total_q > 0 and total_q == answered_q and not game.get('current_question_id'):
        return True
    return False
