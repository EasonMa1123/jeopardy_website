from flask import Blueprint, jsonify, request, session

from ..buzzer import _finish_wrong_buzz, _refresh_buzzer_state, _server_time_ms
from ..common import host_login_required
from ..config import BUZZER_COLLECTION_MS
from ..database import get_db_connection

bp = Blueprint("host_play", __name__)

@bp.route('/host/submit_answer', methods=['POST'])
@host_login_required
def submit_answer():
    data = request.json
    player_id = data.get('player_id')
    is_correct = data.get('is_correct', False)  # Host manually marks as correct/wrong
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Get player and current question
            cursor.execute("""
                SELECT p.*, g.current_question_id, g.current_buzzer_player_id,
                       g.buzzer_round, g.id as game_id, g.host_id
                FROM players p
                JOIN games g ON p.game_id = g.id
                WHERE p.id = %s
                FOR UPDATE
            """, (player_id,))
            player = cursor.fetchone()
            
            if not player or player['host_id'] != session['host_id']:
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            if not player['current_question_id']:
                return jsonify({'success': False, 'error': 'No active question'}), 400
            if player['current_buzzer_player_id'] != player_id:
                return jsonify({'success': False, 'error': 'Player is not the current answerer'}), 400
            
            # Get question
            cursor.execute("SELECT * FROM questions WHERE id = %s", (player['current_question_id'],))
            question = cursor.fetchone()
            
            # Get the latest answer from this player for this question
            cursor.execute("""
                SELECT * FROM answers 
                WHERE question_id = %s AND player_id = %s 
                ORDER BY answered_at DESC LIMIT 1
            """, (question['id'], player_id))
            answer_record = cursor.fetchone()
            
            if not answer_record:
                return jsonify({'success': False, 'error': 'No answer found'}), 400
            
            # Update answer correctness
            cursor.execute("""
                UPDATE answers SET is_correct = %s WHERE id = %s
            """, (is_correct, answer_record['id']))
            
            # Get player name for response
            player_name = player.get('name', 'Unknown')
            
            if is_correct:
                cursor.execute("""
                    UPDATE buzz_attempts SET status = 'used'
                    WHERE question_id = %s AND round_number = %s
                      AND player_id = %s AND status = 'selected'
                """, (question['id'], player['buzzer_round'], player_id))

                # Update player score
                cursor.execute("""
                    UPDATE players SET score = score + %s WHERE id = %s
                """, (question['value'], player_id))
                
                # Mark question as answered and track who answered
                cursor.execute("""
                    UPDATE questions SET is_answered = TRUE, answered_by_player_id = %s WHERE id = %s
                """, (player_id, question['id'],))
                
                # Reset game state and track last correct player
                try:
                    cursor.execute("""
                        UPDATE games 
                        SET current_question_id = NULL,
                            buzzer_active = FALSE,
                            buzzer_opened_at = NULL,
                            buzzer_reopen_time = NULL,
                            current_buzzer_player_id = NULL,
                            last_correct_player_id = %s
                        WHERE id = %s
                    """, (player_id, player['game_id'],))
                except Exception as e:
                    # If column doesn't exist, try to add it
                    if "Unknown column 'last_correct_player_id'" in str(e):
                        try:
                            cursor.execute("ALTER TABLE games ADD COLUMN last_correct_player_id INT DEFAULT NULL")
                            cursor.execute("""
                                UPDATE games 
                                SET current_question_id = NULL,
                                    buzzer_active = FALSE,
                                    buzzer_opened_at = NULL,
                                    buzzer_reopen_time = NULL,
                                    current_buzzer_player_id = NULL,
                                    last_correct_player_id = %s
                                WHERE id = %s
                            """, (player_id, player['game_id'],))
                        except:
                            cursor.execute("""
                                UPDATE games 
                                SET current_question_id = NULL,
                                    buzzer_active = FALSE,
                                    buzzer_opened_at = NULL,
                                    buzzer_reopen_time = NULL,
                                    current_buzzer_player_id = NULL
                                WHERE id = %s
                            """, (player['game_id'],))
                    else:
                        raise
                
                # Reset all players' buzzer status
                cursor.execute("""
                    UPDATE players SET can_buzz = TRUE, buzzer_reopen_time = NULL WHERE game_id = %s
                """, (player['game_id'],))
            else:
                _finish_wrong_buzz(
                    cursor, player['game_id'], question['id'],
                    player['buzzer_round'], player_id
                )
            
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({
        'success': True, 
        'is_correct': is_correct,
        'player_name': player_name,
        'answer_text': answer_record['answer_text'],
        'question_value': question['value'] if is_correct else 0
    })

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
            conn.commit()
            
            # Get current question
            current_question = None
            if game['current_question_id']:
                cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
                current_question = cursor.fetchone()
                if current_question and current_question.get('options'):
                    import json
                    try:
                        current_question['options_list'] = json.loads(current_question['options'])
                    except:
                        current_question['options_list'] = []
            
            # Get players - show all players with their answer status for current question
            players = []
            if game['current_question_id']:
                # Get all players who answered the current question, with their answer status
                cursor.execute("""
                    SELECT DISTINCT p.*, 
                           (SELECT is_correct FROM answers 
                            WHERE player_id = p.id AND question_id = %s 
                            ORDER BY answered_at DESC LIMIT 1) as is_correct_answer
                    FROM players p
                    JOIN answers a ON p.id = a.player_id
                    WHERE a.question_id = %s AND p.game_id = %s
                    ORDER BY p.buzzer_order
                """, (game['current_question_id'], game['current_question_id'], game['id']))
                players = cursor.fetchall()
            else:
                # If no current question, show all players
                cursor.execute("""
                    SELECT * FROM players WHERE game_id = %s ORDER BY buzzer_order
                """, (game['id'],))
                players = cursor.fetchall()
            
            # Get current buzzer player
            buzzer_player = None
            if game['current_buzzer_player_id']:
                cursor.execute("SELECT * FROM players WHERE id = %s", (game['current_buzzer_player_id'],))
                buzzer_player = cursor.fetchone()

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
                    ORDER BY b.pressed_at_ms, b.received_at_ms, b.id
                """, (game['current_question_id'], game['buzzer_round']))
                buzz_candidates = cursor.fetchall()
                cursor.execute("""
                    SELECT b.id, b.player_id, p.name AS player_name,
                           b.pressed_at_ms, b.received_at_ms
                    FROM buzz_attempts b
                    JOIN players p ON p.id = b.player_id
                    WHERE b.question_id = %s AND b.round_number = %s
                      AND b.status = 'queued'
                    ORDER BY b.pressed_at_ms, b.received_at_ms, b.id
                """, (game['current_question_id'], game['buzzer_round']))
                buzz_queue = cursor.fetchall()
            
            # Get latest answer submission for current question
            latest_answer = None
            if game['current_question_id']:
                # Always get the latest answer for the current question (for immediate popup display)
                cursor.execute("""
                    SELECT a.*, p.name as player_name 
                    FROM answers a
                    JOIN players p ON a.player_id = p.id
                    WHERE a.question_id = %s
                    ORDER BY a.answered_at DESC LIMIT 1
                """, (game['current_question_id'],))
                latest_answer = cursor.fetchone()
            
            # Get all answer attempts for current question (to show history)
            answer_history = []
            if game['current_question_id']:
                cursor.execute("""
                    SELECT a.*, p.name as player_name 
                    FROM answers a
                    JOIN players p ON a.player_id = p.id
                    WHERE a.question_id = %s
                    ORDER BY a.answered_at DESC
                """, (game['current_question_id'],))
                answer_history = cursor.fetchall()
                
                # If latest_answer is not set but we have answer_history, use the most recent
                if not latest_answer and answer_history:
                    latest_answer = answer_history[0]
            
            # Get all questions with answered status for frontend updates
            cursor.execute("""
                SELECT q.id, q.is_answered, q.answered_by_player_id, p.name as answered_by_name
                FROM questions q
                LEFT JOIN players p ON q.answered_by_player_id = p.id
                WHERE q.game_id = %s
            """, (game['id'],))
            questions_status = cursor.fetchall()
            
            # Check if there was a recent answer (for showing popup when question is cleared on correct answer)
            # Get the most recent answer from the last question that was active
            recent_answer = None
            if not game['current_question_id'] and game.get('last_answered_question_id'):
                cursor.execute("""
                    SELECT a.*, p.name as player_name, q.value
                    FROM answers a
                    JOIN players p ON a.player_id = p.id
                    JOIN questions q ON a.question_id = q.id
                    WHERE a.question_id = %s
                    ORDER BY a.answered_at DESC LIMIT 1
                """, (game['last_answered_question_id'],))
                recent_answer = cursor.fetchone()
            
            countdown_remaining = (buzzer_state['countdown_remaining_ms'] + 999) // 1000
            buzzer_expired = buzzer_state['buzzer_expired']
            if buzzer_state['countdown_remaining_ms'] > 0 and game['current_question_id'] and game['question_start_time']:
                cursor.execute("""
                    SELECT TIMESTAMPDIFF(SECOND, %s, NOW()) as elapsed
                """, (game['question_start_time'],))
                elapsed = cursor.fetchone()['elapsed']
                
                if elapsed < 3:
                    # Still in countdown
                    countdown_remaining = 3 - elapsed
                    if game['buzzer_active']:
                        cursor.execute("""
                            UPDATE games SET buzzer_active = FALSE WHERE id = %s
                        """, (game['id'],))
                        conn.commit()
                elif not game['buzzer_active'] and not game['current_buzzer_player_id']:
                    # Check if we need to wait for buzzer_reopen_time (after wrong answer)
                    if game.get('buzzer_reopen_time'):
                        cursor.execute("""
                            SELECT TIMESTAMPDIFF(SECOND, NOW(), %s) as time_remaining
                        """, (game['buzzer_reopen_time'],))
                        time_remaining = cursor.fetchone()['time_remaining']
                        if time_remaining <= 0:
                            # Time to reopen buzzer - check if all other players have answered wrong
                            # Get total number of players
                            cursor.execute("SELECT COUNT(*) as total FROM players WHERE game_id = %s", (game['id'],))
                            total_players = cursor.fetchone()['total']
                            
                            # Count players who have answered incorrectly for this question
                            cursor.execute("""
                                SELECT COUNT(DISTINCT a.player_id) as incorrect_count
                                FROM answers a
                                WHERE a.question_id = %s AND a.is_correct = FALSE
                            """, (game['current_question_id'],))
                            incorrect_count_result = cursor.fetchone()
                            incorrect_count = incorrect_count_result['incorrect_count'] if incorrect_count_result else 0
                            
                            # If all players have answered incorrectly, re-enable all who answered wrong
                            # (but only if their individual buzzer_reopen_time has passed)
                            # Otherwise, only enable players who haven't answered yet
                            if incorrect_count >= total_players:
                                # All players have answered incorrectly, re-enable those whose buzzer_reopen_time has passed
                                cursor.execute("""
                                    UPDATE players SET can_buzz = TRUE 
                                    WHERE game_id = %s 
                                    AND id IN (
                                        SELECT DISTINCT player_id FROM answers 
                                        WHERE question_id = %s AND is_correct = FALSE
                                    )
                                    AND (buzzer_reopen_time IS NULL OR buzzer_reopen_time <= NOW(3))
                                """, (game['id'], game['current_question_id']))
                            else:
                                # Not all have answered wrong yet, only enable players who haven't answered
                                cursor.execute("""
                                    UPDATE players SET can_buzz = TRUE 
                                    WHERE game_id = %s 
                                    AND id NOT IN (
                                        SELECT DISTINCT player_id FROM answers 
                                        WHERE question_id = %s
                                    )
                                    AND (buzzer_reopen_time IS NULL OR buzzer_reopen_time <= NOW(3))
                                """, (game['id'], game['current_question_id']))
                            
                            # Time to reopen buzzer
                            cursor.execute("""
                                UPDATE games SET buzzer_active = TRUE, buzzer_reopen_time = NULL WHERE id = %s
                            """, (game['id'],))
                            conn.commit()
                            game['buzzer_active'] = True
                    else:
                        # Countdown finished, enable buzzer for all players
                        cursor.execute("""
                            UPDATE games SET buzzer_active = TRUE WHERE id = %s
                        """, (game['id'],))
                        # Enable buzzer for players who can still buzz (and whose buzzer_reopen_time has passed)
                        cursor.execute("""
                            UPDATE players SET can_buzz = TRUE 
                            WHERE game_id = %s 
                            AND (buzzer_reopen_time IS NULL OR buzzer_reopen_time <= NOW(3))
                        """, (game['id'],))
                        conn.commit()
                        game['buzzer_active'] = True
            
            # Get last correct player info
            last_correct_player = None
            if game.get('last_correct_player_id'):
                cursor.execute("SELECT id, name, score FROM players WHERE id = %s", (game['last_correct_player_id'],))
                last_correct_player = cursor.fetchone()

            conn.commit()
            
    finally:
        conn.close()
    
    return jsonify({
        'game': game,
        'current_question': current_question,
        'players': players,
        'buzzer_player': buzzer_player,
        'buzzer_expired': buzzer_expired,
        'latest_answer': latest_answer,
        'answer_history': answer_history,
        'countdown_remaining': countdown_remaining,
        'countdown_remaining_ms': buzzer_state['countdown_remaining_ms'],
        'reopen_remaining_ms': buzzer_state['reopen_remaining_ms'],
        'window_remaining_ms': buzzer_state['window_remaining_ms'],
        'buzz_candidates': buzz_candidates,
        'buzz_queue': buzz_queue,
        'server_time_ms': _server_time_ms(),
        'questions': questions_status,
        'recent_answer': recent_answer,
        'last_correct_player': last_correct_player
    })

@bp.route('/host/resolve_buzz/<room_code>', methods=['POST'])
@host_login_required
def resolve_buzz(room_code):
    data = request.get_json(silent=True) or {}
    try:
        attempt_id = int(data.get('attempt_id'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Invalid buzz attempt'}), 400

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
            if not game['current_question_id'] or game['current_buzzer_player_id']:
                return jsonify({'success': True, 'pending': True})

            cursor.execute("""
                SELECT id, player_id, pressed_at_ms, received_at_ms
                FROM buzz_attempts
                WHERE question_id = %s AND round_number = %s AND status = 'pending'
                ORDER BY pressed_at_ms, received_at_ms, id
                LIMIT 1
            """, (game['current_question_id'], game['buzzer_round']))
            fastest_attempt = cursor.fetchone()
            if not fastest_attempt:
                return jsonify({'success': True, 'pending': True})

            if _server_time_ms() - fastest_attempt['received_at_ms'] < BUZZER_COLLECTION_MS:
                return jsonify({'success': True, 'pending': True})
            if attempt_id != fastest_attempt['id']:
                return jsonify({'success': True, 'pending': True})

            cursor.execute("""
                UPDATE buzz_attempts
                SET status = 'queued'
                WHERE question_id = %s AND round_number = %s AND status = 'pending'
            """, (game['current_question_id'], game['buzzer_round']))
            cursor.execute("""
                UPDATE buzz_attempts SET status = 'selected' WHERE id = %s
            """, (fastest_attempt['id'],))
            cursor.execute("""
                UPDATE games SET current_buzzer_player_id = %s WHERE id = %s
            """, (fastest_attempt['player_id'], game['id']))
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'player_id': fastest_attempt['player_id']})
