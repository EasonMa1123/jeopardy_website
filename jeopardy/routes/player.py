from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from ..buzzer import _finish_wrong_buzz, _refresh_buzzer_state, _server_time_ms
from ..database import get_db_connection

bp = Blueprint("player", __name__)

@bp.route('/player/join', methods=['GET', 'POST'])
def player_join():
    if request.method == 'POST':
        room_code = request.form.get('room_code', '').strip()
        player_name = request.form.get('player_name', '').strip()
        
        # Validate room code is 6 digits
        if not room_code or not room_code.isdigit() or len(room_code) != 6:
            return render_template('player_join.html', error='Room code must be 6 digits')
        
        if not player_name:
            return render_template('player_join.html', error='Player name is required')
        
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                # Check if game exists
                cursor.execute("SELECT * FROM games WHERE room_code = %s", (room_code,))
                game = cursor.fetchone()
                
                if not game:
                    return render_template('player_join.html', error='Invalid room code')
                
                if game.get('is_ended'):
                    return render_template('player_join.html', error='This game has ended')
                
                # Check if player name already exists in this game
                cursor.execute("""
                    SELECT id FROM players WHERE game_id = %s AND name = %s
                """, (game['id'], player_name))
                existing = cursor.fetchone()
                
                if existing:
                    player_id = existing['id']
                else:
                    # Get next buzzer order
                    cursor.execute("""
                        SELECT COALESCE(MAX(buzzer_order), 0) + 1 as next_order 
                        FROM players WHERE game_id = %s
                    """, (game['id'],))
                    result = cursor.fetchone()
                    buzzer_order = result['next_order']
                    
                    # Create new player
                    cursor.execute("""
                        INSERT INTO players (game_id, name, buzzer_order)
                        VALUES (%s, %s, %s)
                    """, (game['id'], player_name, buzzer_order))
                    conn.commit()
                    player_id = cursor.lastrowid
                
                # Store in session
                session['player_id'] = player_id
                session['player_name'] = player_name
                session['room_code'] = room_code
                
                return redirect(url_for('player.player_game', room_code=room_code))
        finally:
            conn.close()
    
    return render_template('player_join.html')

@bp.route('/player/game/<room_code>')
def player_game(room_code):
    if 'player_id' not in session or session.get('room_code') != room_code:
        return redirect(url_for('player.player_join'))
    
    return render_template('player_game.html', room_code=room_code, 
                         player_name=session.get('player_name'))

@bp.route('/player/buzz', methods=['POST'])
def player_buzz():
    if 'player_id' not in session:
        return jsonify({'success': False, 'error': 'Not logged in'}), 401

    data = request.get_json(silent=True) or {}
    try:
        pressed_at_ms = int(data.get('pressed_at_ms'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Missing or invalid press timestamp'}), 400

    player_id = session['player_id']
    room_code = session.get('room_code')

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games WHERE room_code = %s FOR UPDATE
            """, (room_code,))
            game = cursor.fetchone()
            if not game or game.get('is_ended'):
                return jsonify({'success': False, 'error': 'Player not found'}), 404

            _refresh_buzzer_state(cursor, game)
            cursor.execute("""
                SELECT * FROM players WHERE id = %s AND game_id = %s
            """, (player_id, game['id']))
            player = cursor.fetchone()
            if not player:
                conn.commit()
                return jsonify({'success': False, 'error': 'Player not found'}), 404

            if not game['buzzer_active'] or not game['current_question_id']:
                conn.commit()
                return jsonify({'success': False, 'error': 'Buzzer not active'}), 400

            server_now_ms = _server_time_ms()
            if pressed_at_ms > server_now_ms + 250 or server_now_ms - pressed_at_ms > 5000:
                conn.commit()
                return jsonify({'success': False, 'error': 'Press timestamp is not synchronized; try again'}), 400

            cursor.execute("""
                SELECT UNIX_TIMESTAMP(buzzer_opened_at) * 1000 AS opened_at_ms,
                       UNIX_TIMESTAMP(NOW(3)) * 1000 AS database_now_ms
                FROM games WHERE id = %s
            """, (game['id'],))
            timing = cursor.fetchone()
            if timing['opened_at_ms'] is None:
                conn.commit()
                return jsonify({'success': False, 'error': 'Buzzer window is not available'}), 400
            opened_at_ms = int(timing['opened_at_ms'] + server_now_ms - timing['database_now_ms'])
            if pressed_at_ms < opened_at_ms - 250 or pressed_at_ms > opened_at_ms + int(game['buzzer_timeout'] or 3) * 1000:
                conn.commit()
                return jsonify({'success': False, 'error': 'Buzz window has closed'}), 400

            cursor.execute("""
                SELECT id FROM buzz_attempts
                WHERE question_id = %s AND round_number = %s AND player_id = %s
            """, (game['current_question_id'], game['buzzer_round'], player_id))
            if cursor.fetchone():
                conn.commit()
                return jsonify({'success': True, 'already_recorded': True})

            if not player['can_buzz']:
                conn.commit()
                return jsonify({'success': False, 'error': 'You have already buzzed in'}), 400

            cursor.execute("""
                INSERT INTO buzz_attempts
                    (game_id, question_id, round_number, player_id, pressed_at_ms, received_at_ms, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                game['id'], game['current_question_id'], game['buzzer_round'],
                player_id, pressed_at_ms, server_now_ms,
                'queued' if game['current_buzzer_player_id'] else 'pending'
            ))
            cursor.execute("""
                UPDATE players SET can_buzz = FALSE WHERE id = %s
            """, (player_id,))
            conn.commit()
    finally:
        conn.close()

    return jsonify({'success': True, 'status': 'queued' if game['current_buzzer_player_id'] else 'pending'})

@bp.route('/player/submit_answer', methods=['POST'])
def player_submit_answer():
    if 'player_id' not in session:
        return jsonify({'success': False, 'error': 'Not logged in'}), 401
    
    data = request.json
    answer_text = data.get('answer_text', '').strip()
    player_id = session['player_id']
    room_code = session.get('room_code')
    
    if not answer_text:
        return jsonify({'success': False, 'error': 'Answer required'}), 400
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify player is the current buzzer
            cursor.execute("""
                SELECT p.*, g.current_buzzer_player_id, g.current_question_id,
                       g.buzzer_round, g.id as game_id
                FROM players p
                JOIN games g ON p.game_id = g.id
                WHERE p.id = %s AND g.room_code = %s
                FOR UPDATE
            """, (player_id, room_code))
            player = cursor.fetchone()
            
            if not player:
                return jsonify({'success': False, 'error': 'Player not found'}), 404
            
            if player['current_buzzer_player_id'] != player_id:
                return jsonify({'success': False, 'error': 'Not your turn'}), 400
            
            if not player['current_question_id']:
                return jsonify({'success': False, 'error': 'No active question'}), 400
            
            # Get question
            cursor.execute("SELECT * FROM questions WHERE id = %s", (player['current_question_id'],))
            question = cursor.fetchone()
            
            # Auto-check answer
            # For MC questions, compare the selected option text to the stored answer
            # For type-answer questions, compare the text directly
            if question['question_type'] == 'multiple_choice':
                # The answer_text is the option text the player selected
                # Compare it to the stored answer (which is the correct option text)
                is_correct = answer_text.strip() == question['answer'].strip()
            else:
                is_correct = answer_text.lower().strip() == question['answer'].lower().strip()
            
            # Record answer with auto-checked result
            cursor.execute("""
                INSERT INTO answers (question_id, player_id, answer_text, is_correct)
                VALUES (%s, %s, %s, %s)
            """, (question['id'], player_id, answer_text, is_correct))
            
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
                
                # Reset game state - store question_id and track last correct player
                try:
                    cursor.execute("""
                        UPDATE games 
                        SET current_question_id = NULL,
                            buzzer_active = FALSE,
                            buzzer_opened_at = NULL,
                            buzzer_reopen_time = NULL,
                            current_buzzer_player_id = NULL,
                            last_answered_question_id = %s,
                            last_correct_player_id = %s
                        WHERE id = %s
                    """, (question['id'], player_id, player['game_id'],))
                except Exception as e:
                    # If column doesn't exist, try without it and attempt to add column
                    error_str = str(e)
                    if "Unknown column 'last_answered_question_id'" in error_str or "Unknown column 'last_correct_player_id'" in error_str:
                        try:
                            cursor.execute("ALTER TABLE games ADD COLUMN last_answered_question_id INT DEFAULT NULL")
                        except:
                            pass
                        try:
                            cursor.execute("ALTER TABLE games ADD COLUMN last_correct_player_id INT DEFAULT NULL")
                        except:
                            pass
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
                    else:
                        raise
                
                # Reset all players' buzzer status
                cursor.execute("""
                    UPDATE players
                    SET can_buzz = TRUE, buzzer_reopen_time = NULL
                    WHERE game_id = %s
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
        'answer_text': answer_text,
        'question_value': question['value'] if is_correct else 0
    })

@bp.route('/player/game_state/<room_code>')
def player_game_state(room_code):
    """Polling endpoint for player to get game state updates"""
    if 'player_id' not in session or session.get('room_code') != room_code:
        return jsonify({'error': 'Unauthorized'}), 401
    
    player_id = session['player_id']
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT g.* FROM games g WHERE g.room_code = %s
                FOR UPDATE
            """, (room_code,))
            game = cursor.fetchone()
            
            if not game:
                return jsonify({'error': 'Game not found'}), 404
            
            if game.get('is_ended'):
                return jsonify({'error': 'Game ended', 'game_ended': True}), 200

            buzzer_state = _refresh_buzzer_state(cursor, game)
            conn.commit()
            
            # Get current player
            cursor.execute("SELECT * FROM players WHERE id = %s AND game_id = %s", (player_id, game['id']))
            player = cursor.fetchone()
            if not player:
                return jsonify({'error': 'Player not found'}), 404
            
            # Get current question
            current_question = None
            if game['current_question_id']:
                cursor.execute("SELECT * FROM questions WHERE id = %s", (game['current_question_id'],))
                current_question = cursor.fetchone()
                # Don't send answer to player
                if current_question:
                    current_question.pop('answer', None)
                    # Parse options if MC question
                    if current_question.get('options'):
                        import json
                        try:
                            current_question['options_list'] = json.loads(current_question['options'])
                        except:
                            current_question['options_list'] = []
            
            # Get all players (for leaderboard)
            cursor.execute("""
                SELECT id, name, score, buzzer_order FROM players 
                WHERE game_id = %s ORDER BY score DESC, buzzer_order
            """, (game['id'],))
            players = cursor.fetchall()
            
            countdown_remaining = (buzzer_state['countdown_remaining_ms'] + 999) // 1000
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
                    # Countdown finished, enable buzzer
                    cursor.execute("""
                        UPDATE games SET buzzer_active = TRUE WHERE id = %s
                    """, (game['id'],))
                    conn.commit()
                    game['buzzer_active'] = True
            
            # Only let a player repeat after the cooldown when every player has answered incorrectly.
            if game['current_question_id'] and player.get('buzzer_reopen_time'):
                cursor.execute("""
                    SELECT TIMESTAMPDIFF(MICROSECOND, NOW(3), %s) DIV 1000 AS remaining_ms
                """, (player['buzzer_reopen_time'],))
                time_remaining = cursor.fetchone()['remaining_ms']
                if time_remaining <= 0:
                    cursor.execute("SELECT COUNT(*) AS total FROM players WHERE game_id = %s", (game['id'],))
                    total_players = cursor.fetchone()['total']
                    cursor.execute("""
                        SELECT COUNT(DISTINCT player_id) AS incorrect_count
                        FROM answers WHERE question_id = %s AND is_correct = FALSE
                    """, (game['current_question_id'],))
                    incorrect_count = cursor.fetchone()['incorrect_count']
                    if total_players and incorrect_count >= total_players:
                        cursor.execute("""
                            UPDATE players
                            SET can_buzz = TRUE, buzzer_reopen_time = NULL
                            WHERE id = %s AND (buzzer_reopen_time IS NULL OR buzzer_reopen_time <= NOW(3))
                        """, (player_id,))
                        player['can_buzz'] = True
                        player['buzzer_reopen_time'] = None

            can_buzz = bool(player['can_buzz']) and bool(game['buzzer_active'])
            
            is_current_buzzer = game['current_buzzer_player_id'] == player_id

            buzz_status = None
            if game['current_question_id']:
                cursor.execute("""
                    SELECT status FROM buzz_attempts
                    WHERE question_id = %s AND round_number = %s AND player_id = %s
                    ORDER BY id DESC LIMIT 1
                """, (game['current_question_id'], game['buzzer_round'], player_id))
                buzz_attempt = cursor.fetchone()
                buzz_status = buzz_attempt['status'] if buzz_attempt else None
            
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
        'server_time_ms': _server_time_ms(),
        'last_correct_player': last_correct_player
    })
