import os

from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.utils import secure_filename

from ..common import allowed_file, host_login_required
from ..database import get_db_connection

bp = Blueprint("questions", __name__)

@bp.route('/host/export_questions/<int:game_id>')
@host_login_required
def export_questions(game_id):
    """Export questions as JSON (excluding media files)"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            # Get all questions
            cursor.execute("""
                SELECT id, category, value, question_text, answer, question_type, options, correct_option_index
                FROM questions WHERE game_id = %s ORDER BY category, value
            """, (game_id,))
            questions = cursor.fetchall()
            
            # Convert to JSON-serializable format
            import json
            questions_list = []
            for q in questions:
                question_dict = {
                    'category': q['category'],
                    'value': q['value'],
                    'question_text': q['question_text'],
                    'answer': q['answer'],
                    'question_type': q['question_type'],
                }
                if q['options']:
                    try:
                        question_dict['options'] = json.loads(q['options'])
                    except:
                        question_dict['options'] = []
                questions_list.append(question_dict)
            
            return jsonify({
                'success': True,
                'questions': questions_list
            })
    finally:
        conn.close()

@bp.route('/host/import_questions/<int:game_id>', methods=['POST'])
@host_login_required
def import_questions(game_id):
    """Import questions from JSON"""
    data = request.json
    questions_data = data.get('questions', [])
    
    if not isinstance(questions_data, list):
        return jsonify({'success': False, 'error': 'Invalid format: questions must be an array'}), 400
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            import json
            import random
            imported_count = 0
            
            for q_data in questions_data:
                category = q_data.get('category', '').strip()
                value = q_data.get('value', 0)
                question_text = q_data.get('question_text', '').strip()
                answer = q_data.get('answer', '').strip()
                question_type = q_data.get('question_type', 'type_answer')
                options = q_data.get('options', [])
                
                if not category or not question_text or not answer:
                    continue  # Skip invalid questions
                
                correct_option_index = 0
                options_json = None
                
                if question_type == 'multiple_choice' and isinstance(options, list) and len(options) >= 2:
                    # First option is the correct answer
                    correct_answer = options[0].strip() if options else ''
                    
                    # Shuffle the options and track which index is correct
                    shuffled_options = options.copy()
                    random.shuffle(shuffled_options)
                    correct_option_index = shuffled_options.index(correct_answer) if correct_answer in shuffled_options else 0
                    
                    # Store the shuffled options
                    options_json = json.dumps(shuffled_options)
                    answer = correct_answer  # Ensure answer is the correct option text
                
                cursor.execute("""
                    INSERT INTO questions (game_id, category, value, question_text, answer, question_type, options, correct_option_index)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, (game_id, category, value, question_text, answer, question_type, options_json, correct_option_index))
                imported_count += 1
            
            conn.commit()
            
            return jsonify({
                'success': True,
                'imported_count': imported_count
            })
    finally:
        conn.close()

@bp.route('/host/add_question', methods=['POST'])
@host_login_required
def add_question():
    # Handle both JSON (for backward compatibility) and form-data (for file uploads)
    if request.content_type and 'application/json' in request.content_type:
        data = request.json
        game_id = data.get('game_id')
        category = data.get('category')
        value = data.get('value')
        question_text = data.get('question_text')
        answer = data.get('answer')
        question_type = data.get('question_type', 'type_answer')
        options = data.get('options', '[]')
        image_file = None
        audio_file = None
    else:
        # Form data with file uploads
        game_id = request.form.get('game_id')
        category = request.form.get('category')
        value = request.form.get('value')
        question_text = request.form.get('question_text')
        answer = request.form.get('answer')
        question_type = request.form.get('question_type', 'type_answer')
        options = request.form.get('options', '[]')
        image_file = request.files.get('image_file')
        audio_file = request.files.get('audio_file')
    
    # Handle file uploads
    image_path = None
    audio_path = None
    
    if image_file and image_file.filename:
        if allowed_file(image_file.filename, 'image'):
            filename = secure_filename(image_file.filename)
            # Add timestamp to avoid conflicts
            import time
            filename = f"{int(time.time())}_{filename}"
            filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'images', filename)
            image_file.save(filepath)
            image_path = f"images/{filename}"
        else:
            return jsonify({'success': False, 'error': 'Invalid image file type'}), 400
    
    if audio_file and audio_file.filename:
        if allowed_file(audio_file.filename, 'audio'):
            filename = secure_filename(audio_file.filename)
            import time
            filename = f"{int(time.time())}_{filename}"
            filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'audio', filename)
            audio_file.save(filepath)
            audio_path = f"audio/{filename}"
        else:
            return jsonify({'success': False, 'error': 'Invalid audio file type'}), 400
    
    import json
    # Validate options is valid JSON
    try:
        import random
        correct_option_index = 0
        if question_type == 'multiple_choice':
            options_list = json.loads(options) if isinstance(options, str) else options
            if not isinstance(options_list, list) or len(options_list) < 2:
                return jsonify({'success': False, 'error': 'Multiple choice questions need at least 2 options'}), 400
            
            # First option is the correct answer
            correct_answer = options_list[0].strip()
            
            # Shuffle the options and track which index is correct
            shuffled_options = options_list.copy()
            random.shuffle(shuffled_options)
            correct_option_index = shuffled_options.index(correct_answer)
            
            # Store the shuffled options and use the correct answer text
            options = json.dumps(shuffled_options)
            answer = correct_answer  # Ensure answer is the correct option text
        else:
            options = None
    except:
        return jsonify({'success': False, 'error': 'Invalid options format'}), 400
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify game belongs to host
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            cursor.execute("""
                INSERT INTO questions (game_id, category, value, question_text, answer, question_type, options, correct_option_index, image_path, audio_path)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (game_id, category, value, question_text, answer, question_type, options, correct_option_index, image_path, audio_path))
            conn.commit()
            question_id = cursor.lastrowid
    finally:
        conn.close()
    
    return jsonify({'success': True, 'question_id': question_id})

@bp.route('/host/get_question/<int:question_id>')
@host_login_required
def get_question(question_id):
    """Get question details for editing"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify question belongs to host's game
            cursor.execute("""
                SELECT q.* FROM questions q
                JOIN games g ON q.game_id = g.id
                WHERE q.id = %s AND g.host_id = %s
            """, (question_id, session['host_id']))
            question = cursor.fetchone()
            
            if not question:
                return jsonify({'success': False, 'error': 'Question not found'}), 404
            
            # Parse options if MC question
            import json
            if question.get('options'):
                try:
                    question['options_list'] = json.loads(question['options'])
                except:
                    question['options_list'] = []
            
            return jsonify({'success': True, 'question': question})
    finally:
        conn.close()

@bp.route('/host/update_question/<int:question_id>', methods=['POST'])
@host_login_required
def update_question(question_id):
    """Update an existing question"""
    # Handle both JSON (for backward compatibility) and form-data (for file uploads)
    if request.content_type and 'application/json' in request.content_type:
        data = request.json
        category = data.get('category')
        value = data.get('value')
        question_text = data.get('question_text')
        answer = data.get('answer')
        question_type = data.get('question_type', 'type_answer')
        options = data.get('options', '[]')
        image_file = None
        audio_file = None
        remove_image = data.get('remove_image', False)
        remove_audio = data.get('remove_audio', False)
    else:
        # Form data with file uploads
        category = request.form.get('category')
        value = request.form.get('value')
        question_text = request.form.get('question_text')
        answer = request.form.get('answer')
        question_type = request.form.get('question_type', 'type_answer')
        options = request.form.get('options', '[]')
        image_file = request.files.get('image_file')
        audio_file = request.files.get('audio_file')
        remove_image = request.form.get('remove_image') == 'true'
        remove_audio = request.form.get('remove_audio') == 'true'
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify question belongs to host's game and get current paths
            cursor.execute("""
                SELECT q.* FROM questions q
                JOIN games g ON q.game_id = g.id
                WHERE q.id = %s AND g.host_id = %s
            """, (question_id, session['host_id']))
            question = cursor.fetchone()
            if not question:
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            # Get current file paths
            current_image_path = question.get('image_path')
            current_audio_path = question.get('audio_path')
            
            # Handle file uploads and removals
            image_path = current_image_path
            audio_path = current_audio_path
            
            # Remove image if requested
            if remove_image and current_image_path:
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_image_path)
                if os.path.exists(filepath):
                    os.remove(filepath)
                image_path = None
            
            # Remove audio if requested
            if remove_audio and current_audio_path:
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_audio_path)
                if os.path.exists(filepath):
                    os.remove(filepath)
                audio_path = None
            
            # Handle new image upload
            if image_file and image_file.filename:
                # Delete old image if exists
                if current_image_path:
                    old_filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_image_path)
                    if os.path.exists(old_filepath):
                        os.remove(old_filepath)
                
                if allowed_file(image_file.filename, 'image'):
                    filename = secure_filename(image_file.filename)
                    import time
                    filename = f"{int(time.time())}_{filename}"
                    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'images', filename)
                    image_file.save(filepath)
                    image_path = f"images/{filename}"
                else:
                    return jsonify({'success': False, 'error': 'Invalid image file type'}), 400
            
            # Handle new audio upload
            if audio_file and audio_file.filename:
                # Delete old audio if exists
                if current_audio_path:
                    old_filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_audio_path)
                    if os.path.exists(old_filepath):
                        os.remove(old_filepath)
                
                if allowed_file(audio_file.filename, 'audio'):
                    filename = secure_filename(audio_file.filename)
                    import time
                    filename = f"{int(time.time())}_{filename}"
                    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'audio', filename)
                    audio_file.save(filepath)
                    audio_path = f"audio/{filename}"
                else:
                    return jsonify({'success': False, 'error': 'Invalid audio file type'}), 400
            
            import json
            import random
            correct_option_index = 0
            try:
                if question_type == 'multiple_choice':
                    options_list = json.loads(options) if isinstance(options, str) else options
                    if not isinstance(options_list, list) or len(options_list) < 2:
                        return jsonify({'success': False, 'error': 'Multiple choice questions need at least 2 options'}), 400
                    
                    # First option is the correct answer
                    correct_answer = options_list[0].strip()
                    
                    # Shuffle the options and track which index is correct
                    shuffled_options = options_list.copy()
                    random.shuffle(shuffled_options)
                    correct_option_index = shuffled_options.index(correct_answer)
                    
                    # Store the shuffled options and use the correct answer text
                    options = json.dumps(shuffled_options)
                    answer = correct_answer  # Ensure answer is the correct option text
                else:
                    options = None
            except:
                return jsonify({'success': False, 'error': 'Invalid options format'}), 400
            
            cursor.execute("""
                UPDATE questions 
                SET category = %s, value = %s, question_text = %s, answer = %s, 
                    question_type = %s, options = %s, correct_option_index = %s,
                    image_path = %s, audio_path = %s
                WHERE id = %s
            """, (category, value, question_text, answer, question_type, options, correct_option_index, image_path, audio_path, question_id))
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})

@bp.route('/host/delete_question/<int:question_id>', methods=['POST'])
@host_login_required
def delete_question(question_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Verify question belongs to host's game
            cursor.execute("""
                SELECT q.*, g.host_id 
                FROM questions q 
                JOIN games g ON q.game_id = g.id 
                WHERE q.id = %s
            """, (question_id,))
            question = cursor.fetchone()
            
            if not question or question['host_id'] != session['host_id']:
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403

            cursor.execute("DELETE FROM buzz_attempts WHERE question_id = %s", (question_id,))
            
            # Delete associated files
            if question.get('image_path'):
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], question['image_path'])
                if os.path.exists(filepath):
                    os.remove(filepath)
            if question.get('audio_path'):
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], question['audio_path'])
                if os.path.exists(filepath):
                    os.remove(filepath)
            
            cursor.execute("DELETE FROM questions WHERE id = %s", (question_id,))
            conn.commit()
    finally:
        conn.close()
    
    return jsonify({'success': True})
