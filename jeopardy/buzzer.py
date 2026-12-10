import time

from .config import (
    BUZZER_COUNTDOWN_MS,
    BUZZER_PLAYER_LOCKOUT_SECONDS,
    BUZZER_REOPEN_DELAY_SECONDS,
    BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS,
)


def _server_time_ms():
    return time.time_ns() // 1_000_000


def _refresh_buzzer_state(cursor, game):
    state = {
        'countdown_remaining_ms': 0,
        'reopen_remaining_ms': 0,
        'window_remaining_ms': 0,
        'buzzer_expired': False
    }
    question_start_time_ms = game.get('question_start_time_ms')
    if not game.get('current_question_id') or question_start_time_ms is None:
        return state

    now_ms = _server_time_ms()
    timeout_ms = int(game.get('buzzer_timeout') or 3) * 1000
    buzzer_opened_at_ms = game.get('buzzer_opened_at_ms')
    if game['buzzer_active'] and buzzer_opened_at_ms is not None:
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

            cursor.execute("""
                SELECT COUNT(*) AS candidate_count
                FROM buzz_attempts
                WHERE question_id = %s AND round_number = %s
                  AND status IN ('pending', 'queued')
            """, (game['current_question_id'], game['buzzer_round']))
            candidate_count = cursor.fetchone()['candidate_count']
            if not game.get('current_buzzer_player_id') and not candidate_count:
                reopen_at_ms = now_ms + BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS * 1000
                cursor.execute("""
                    UPDATE games
                    SET buzzer_reopen_time_ms = %s, buzzer_round = buzzer_round + 1
                    WHERE id = %s
                """, (reopen_at_ms, game['id']))
                game['buzzer_reopen_time_ms'] = reopen_at_ms
                game['buzzer_round'] += 1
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
    """, (game['current_question_id'], game['buzzer_round']))
    if cursor.fetchone()['candidate_count']:
        return state

    buzzer_reopen_time_ms = game.get('buzzer_reopen_time_ms')
    if buzzer_reopen_time_ms is not None:
        state['reopen_remaining_ms'] = max(0, int(buzzer_reopen_time_ms) - now_ms)
        if state['reopen_remaining_ms'] > 0:
            state['buzzer_expired'] = True
            return state

        cursor.execute("SELECT COUNT(*) AS total FROM players WHERE game_id = %s", (game['id'],))
        total_players = cursor.fetchone()['total']
        cursor.execute("""
            SELECT COUNT(DISTINCT player_id) AS incorrect_count
            FROM answers
            WHERE question_id = %s AND is_correct = FALSE
        """, (game['current_question_id'],))
        incorrect_count = cursor.fetchone()['incorrect_count']
        if total_players and incorrect_count >= total_players:
            cursor.execute("""
                UPDATE players
                SET can_buzz = TRUE, buzzer_reopen_time_ms = NULL
                WHERE game_id = %s
                  AND (buzzer_reopen_time_ms IS NULL OR buzzer_reopen_time_ms <= %s)
            """, (game['id'], now_ms))
        else:
            cursor.execute("""
                UPDATE players
                SET can_buzz = TRUE
                WHERE game_id = %s
                  AND id NOT IN (
                      SELECT player_id FROM answers WHERE question_id = %s
                  )
                  AND (buzzer_reopen_time_ms IS NULL OR buzzer_reopen_time_ms <= %s)
            """, (game['id'], game['current_question_id'], now_ms))

        buzzer_opened_at_ms = now_ms
        cursor.execute("""
            UPDATE games
            SET buzzer_active = TRUE, buzzer_opened_at_ms = %s, buzzer_reopen_time_ms = NULL
            WHERE id = %s
        """, (buzzer_opened_at_ms, game['id']))
        game['buzzer_active'] = True
        game['buzzer_opened_at_ms'] = buzzer_opened_at_ms
        game['buzzer_reopen_time_ms'] = None
        state['window_remaining_ms'] = timeout_ms
        return state

    elapsed_ms = now_ms - int(question_start_time_ms)
    state['countdown_remaining_ms'] = max(0, BUZZER_COUNTDOWN_MS - elapsed_ms)
    if state['countdown_remaining_ms'] > 0:
        return state

    buzzer_opened_at_ms = now_ms
    cursor.execute("""
        UPDATE games
        SET buzzer_active = TRUE, buzzer_opened_at_ms = %s
        WHERE id = %s
    """, (buzzer_opened_at_ms, game['id']))
    game['buzzer_active'] = True
    game['buzzer_opened_at_ms'] = buzzer_opened_at_ms
    state['window_remaining_ms'] = timeout_ms
    return state


def _promote_queued_buzzer(cursor, game_id, question_id, round_number):
    cursor.execute("""
        SELECT id, player_id
        FROM buzz_attempts
        WHERE question_id = %s AND round_number = %s AND status = 'queued'
        ORDER BY pressed_at_ms, received_at_ms, id
        LIMIT 1
        FOR UPDATE
    """, (question_id, round_number))
    next_attempt = cursor.fetchone()
    if not next_attempt:
        return None

    cursor.execute("UPDATE buzz_attempts SET status = 'selected' WHERE id = %s", (next_attempt['id'],))
    cursor.execute("""
        UPDATE games SET current_buzzer_player_id = %s WHERE id = %s
    """, (next_attempt['player_id'], game_id))
    return next_attempt['player_id']


def _finish_wrong_buzz(cursor, game_id, question_id, round_number, player_id):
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
    """, (_server_time_ms() + BUZZER_PLAYER_LOCKOUT_SECONDS * 1000, player_id))

    next_player_id = _promote_queued_buzzer(cursor, game_id, question_id, round_number)
    if next_player_id:
        return next_player_id

    cursor.execute("""
        UPDATE games
        SET current_buzzer_player_id = NULL,
            buzzer_active = FALSE,
            buzzer_opened_at_ms = NULL,
            buzzer_reopen_time_ms = %s,
            buzzer_round = buzzer_round + 1
        WHERE id = %s
    """, (_server_time_ms() + BUZZER_REOPEN_DELAY_SECONDS * 1000, game_id))
    return None
