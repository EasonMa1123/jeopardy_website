from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from ..buzzer import _server_time_ms
from ..common import host_login_required
from ..database import get_db_connection

bp = Blueprint("host_game", __name__)



@bp.route('/host/game/<room_code>')
@host_login_required
def host_game(room_code):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT g.*, 
                       (SELECT COUNT(*) FROM players WHERE game_id = g.id) as player_count
                FROM games g WHERE g.room_code = %s AND g.host_id = %s
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            
            if not game:
                return redirect(url_for('auth.host_dashboard'))
            
            # Get questions with answered_by info
            cursor.execute("""
                SELECT q.*, p.name as answered_by_name
                FROM questions q
                LEFT JOIN players p ON q.answered_by_player_id = p.id
                WHERE q.game_id = %s ORDER BY q.category, q.value
            """, (game['id'],))
            questions = cursor.fetchall()
            
            # Group questions by category
            questions_by_category = {}
            for question in questions:
                category = question['category']
                if category not in questions_by_category:
                    questions_by_category[category] = []
                questions_by_category[category].append(question)
            
            # Get players
            cursor.execute("""
                SELECT * FROM players WHERE game_id = %s ORDER BY buzzer_order
            """, (game['id'],))
            players = cursor.fetchall()
            
            # Get current question if any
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
            
    finally:
        conn.close()
    
    return render_template('host_game.html', game=game, questions=questions, 
                         questions_by_category=questions_by_category,
                         players=players, current_question=current_question)

@bp.route('/host/create_game', methods=['POST'])
@host_login_required
def create_game():
    data = request.json
    game_name = data.get('game_name', '').strip() or None
    game_description = data.get('game_description', '').strip() or None
    
    # Generate 6-digit room code when game is created
    import random
    room_code = f"{random.randint(100000, 999999):06d}"
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Ensure uniqueness by checking if code exists
            max_attempts = 10
            for attempt in range(max_attempts):
                cursor.execute("SELECT id FROM games WHERE room_code = %s", (room_code,))
                if not cursor.fetchone():
                    break
                room_code = f"{random.randint(100000, 999999):06d}"
            
            cursor.execute("""
                INSERT INTO games (room_code, host_id, game_name, game_description) 
                VALUES (%s, %s, %s, %s)
            """, (room_code, session['host_id'], game_name, game_description))
            conn.commit()
            game_id = cursor.lastrowid
    finally:
        conn.close()
    
    return jsonify({'success': True, 'room_code': room_code, 'game_id': game_id})

@bp.route('/host/delete_game/<int:game_id>', methods=['POST'])
@host_login_required
def delete_game(game_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403

            cursor.execute("DELETE FROM buzz_attempts WHERE game_id = %s", (game_id,))
            
            # Delete all related data
            cursor.execute("DELETE FROM answers WHERE question_id IN (SELECT id FROM questions WHERE game_id = %s)", (game_id,))
            cursor.execute("DELETE FROM questions WHERE game_id = %s", (game_id,))
            cursor.execute("DELETE FROM players WHERE game_id = %s", (game_id,))
            cursor.execute("DELETE FROM games WHERE id = %s", (game_id,))
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})

@bp.route('/host/end_game/<int:game_id>', methods=['POST'])
@host_login_required
def end_game(game_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            # Mark game as ended and clear current question
            cursor.execute("""
                UPDATE games 
                SET is_ended = TRUE, 
                    current_question_id = NULL,
                question_start_time = NULL,
                question_start_time_ms = NULL,
                    buzzer_active = FALSE,
                    buzzer_opened_at = NULL,
                    buzzer_opened_at_ms = NULL,
                    buzzer_reopen_time = NULL,
                    buzzer_reopen_time_ms = NULL,
                    current_buzzer_player_id = NULL
                WHERE id = %s
            """, (game_id,))
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})

@bp.route('/host/restart_game/<int:game_id>', methods=['POST'])
@host_login_required
def restart_game(game_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            # Reset all player scores
            cursor.execute("""
                UPDATE players SET score = 0 WHERE game_id = %s
            """, (game_id,))
            
            # Reset all question answers
            cursor.execute("""
                UPDATE questions 
                SET is_answered = FALSE, answered_by_player_id = NULL 
                WHERE game_id = %s
            """, (game_id,))
            
            # Delete all answer records
            cursor.execute("""
                DELETE FROM answers 
                WHERE question_id IN (SELECT id FROM questions WHERE game_id = %s)
            """, (game_id,))

            cursor.execute("DELETE FROM buzz_attempts WHERE game_id = %s", (game_id,))
            
            # Delete all players (they need to rejoin after restart)
            cursor.execute("""
                DELETE FROM players WHERE game_id = %s
            """, (game_id,))
            
            # Generate new 6-digit room code on restart
            import random
            new_room_code = f"{random.randint(100000, 999999):06d}"
            # Ensure uniqueness by checking if code exists
            max_attempts = 10
            for attempt in range(max_attempts):
                cursor.execute("SELECT id FROM games WHERE room_code = %s AND id != %s", (new_room_code, game_id))
                if not cursor.fetchone():
                    break
                new_room_code = f"{random.randint(100000, 999999):06d}"
            
            # Reset game state and regenerate room code
            cursor.execute("""
                UPDATE games 
                SET is_ended = FALSE,
                    current_question_id = NULL,
                    buzzer_active = FALSE,
                    buzzer_opened_at = NULL,
                    buzzer_opened_at_ms = NULL,
                    buzzer_round = 1,
                    current_buzzer_player_id = NULL,
                    question_start_time = NULL,
                    question_start_time_ms = NULL,
                    buzzer_reopen_time = NULL,
                    buzzer_reopen_time_ms = NULL,
                    room_code = %s
                WHERE id = %s
            """, (new_room_code, game_id))
            
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})

@bp.route('/host/start_question', methods=['POST'])
@host_login_required
def start_question():
    data = request.json
    question_id = data.get('question_id')
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Get question and verify ownership
            cursor.execute("""
                SELECT q.*, g.id as game_id, g.room_code 
                FROM questions q 
                JOIN games g ON q.game_id = g.id 
                WHERE q.id = %s AND g.host_id = %s
            """, (question_id, session['host_id']))
            question = cursor.fetchone()
            
            if not question:
                return jsonify({'success': False, 'error': 'Question not found'}), 404

            cursor.execute("DELETE FROM buzz_attempts WHERE question_id = %s", (question_id,))
            
            # Reset all players' buzzer status (they can all buzz after countdown)
            # Set can_buzz to TRUE and clear buzzer_reopen_time so they can buzz after countdown
            cursor.execute("""
                UPDATE players
                SET can_buzz = TRUE, buzzer_reopen_time = NULL, buzzer_reopen_time_ms = NULL
                WHERE game_id = %s
            """, (question['game_id'],))
            
            # Update game state - start with buzzer inactive for countdown
            # Room code stays the same (generated when game was created, only changes on restart)
            # Try to include last_answered_question_id, but handle if column doesn't exist
            question_start_time_ms = _server_time_ms()
            try:
                cursor.execute("""
                    UPDATE games 
                    SET current_question_id = %s, 
                        question_start_time = NOW(),
                        question_start_time_ms = %s,
                        buzzer_active = FALSE,
                        buzzer_opened_at = NULL,
                        buzzer_opened_at_ms = NULL,
                        buzzer_round = 1,
                        buzzer_reopen_time = NULL,
                        buzzer_reopen_time_ms = NULL,
                        current_buzzer_player_id = NULL,
                        last_answered_question_id = NULL
                    WHERE id = %s
                """, (question_id, question_start_time_ms, question['game_id']))
            except Exception as e:
                # If column doesn't exist, try without it
                if "Unknown column 'last_answered_question_id'" in str(e):
                    cursor.execute("""
                        UPDATE games 
                        SET current_question_id = %s, 
                            question_start_time = NOW(),
                            question_start_time_ms = %s,
                            buzzer_active = FALSE,
                            buzzer_opened_at = NULL,
                            buzzer_opened_at_ms = NULL,
                            buzzer_round = 1,
                            buzzer_reopen_time = NULL,
                            buzzer_reopen_time_ms = NULL,
                            current_buzzer_player_id = NULL
                        WHERE id = %s
                    """, (question_id, question_start_time_ms, question['game_id']))
                    # Try to add the column for future use
                    try:
                        cursor.execute("ALTER TABLE games ADD COLUMN last_answered_question_id INT DEFAULT NULL")
                    except:
                        pass
                else:
                    raise
            
            # Enable buzzer after 3 seconds (handled by polling)
            
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})
