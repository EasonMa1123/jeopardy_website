import json
import os
import random
import time

from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.utils import secure_filename

from ..common import allowed_file, host_login_required
from ..database import get_db_connection

bp = Blueprint("questions", __name__)


def _validate_question_fields(category, question_text, answer, value, question_type, options, alternate_answers=None):
    category_str = str(category).strip() if category is not None else ""
    if not (1 <= len(category_str) <= 100):
        return False, "Category must be between 1 and 100 characters"

    q_text = str(question_text).strip() if question_text is not None else ""
    if not (1 <= len(q_text) <= 2000):
        return False, "Question text must be between 1 and 2000 characters"

    try:
        val = int(value)
        if not (1 <= val <= 10000):
            return False, "Value must be an integer between 1 and 10000"
    except (ValueError, TypeError):
        return False, "Value must be an integer between 1 and 10000"

    if question_type not in ("type_answer", "multiple_choice"):
        return False, "Invalid question type"

    cleaned_options = None
    if question_type == "multiple_choice":
        opts_list = options
        if isinstance(opts_list, str):
            try:
                opts_list = json.loads(opts_list)
            except Exception:
                return False, "Invalid options format"
        if not isinstance(opts_list, list):
            return False, "Invalid options format"
        if not (2 <= len(opts_list) <= 6):
            return False, "Multiple choice questions must have between 2 and 6 options"

        cleaned_options = []
        for opt in opts_list:
            opt_str = str(opt).strip() if opt is not None else ""
            if not opt_str:
                return False, "Multiple choice options cannot be empty"
            cleaned_options.append(opt_str)

        if len(set(cleaned_options)) != len(cleaned_options):
            return False, "Multiple choice options must be distinct"

        ans_str = cleaned_options[0]
        if not (1 <= len(ans_str) <= 500):
            return False, "Answer must be between 1 and 500 characters"
    else:
        ans_str = str(answer).strip() if answer is not None else ""
        if not (1 <= len(ans_str) <= 500):
            return False, "Answer must be between 1 and 500 characters"

    alt_str = str(alternate_answers).strip() if alternate_answers is not None else ""
    alt_ans = alt_str if alt_str else None

    return True, {
        "category": category_str,
        "question_text": q_text,
        "value": val,
        "question_type": question_type,
        "answer": ans_str,
        "options": cleaned_options,
        "alternate_answers": alt_ans,
    }


@bp.route('/host/export_questions/<int:game_id>')
@host_login_required
def export_questions(game_id):
    """Export questions as JSON (excluding media files)"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            cursor.execute("""
                SELECT id, category, value, question_text, answer, question_type, options, correct_option_index, alternate_answers
                FROM questions WHERE game_id = %s ORDER BY category, value
            """, (game_id,))
            questions = cursor.fetchall()
            
            questions_list = []
            for q in questions:
                question_dict = {
                    'category': q['category'],
                    'value': q['value'],
                    'question_text': q['question_text'],
                    'answer': q['answer'],
                    'question_type': q['question_type'],
                    'alternate_answers': q.get('alternate_answers'),
                }
                if q['options']:
                    try:
                        question_dict['options'] = json.loads(q['options'])
                    except Exception:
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
    data = request.get_json(silent=True) or {}
    questions_data = data.get('questions', [])
    
    if not isinstance(questions_data, list):
        return jsonify({'success': False, 'error': 'Invalid format: questions must be an array'}), 400
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403
            
            imported_count = 0
            skipped_count = 0
            errors = []
            
            for idx, q_data in enumerate(questions_data):
                ok, res = _validate_question_fields(
                    category=q_data.get('category'),
                    question_text=q_data.get('question_text'),
                    answer=q_data.get('answer'),
                    value=q_data.get('value'),
                    question_type=q_data.get('question_type', 'type_answer'),
                    options=q_data.get('options', []),
                    alternate_answers=q_data.get('alternate_answers')
                )

                if not ok:
                    skipped_count += 1
                    if len(errors) < 5:
                        errors.append(f"Row {idx + 1}: {res}")
                    continue
                
                valid_data = res
                correct_option_index = 0
                options_json = None
                
                if valid_data['question_type'] == 'multiple_choice':
                    correct_answer = valid_data['answer']
                    shuffled_options = valid_data['options'].copy()
                    random.shuffle(shuffled_options)
                    correct_option_index = shuffled_options.index(correct_answer)
                    options_json = json.dumps(shuffled_options)
                
                cursor.execute("""
                    INSERT INTO questions (game_id, category, value, question_text, answer, question_type, options, correct_option_index, alternate_answers)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    game_id,
                    valid_data['category'],
                    valid_data['value'],
                    valid_data['question_text'],
                    valid_data['answer'],
                    valid_data['question_type'],
                    options_json,
                    correct_option_index,
                    valid_data['alternate_answers']
                ))
                imported_count += 1
            
            conn.commit()
            
            return jsonify({
                'success': True,
                'imported': imported_count,
                'skipped': skipped_count,
                'errors': errors
            })
    finally:
        conn.close()


@bp.route('/host/add_question', methods=['POST'])
@host_login_required
def add_question():
    data = request.get_json(silent=True)
    if data is not None and isinstance(data, dict):
        game_id = data.get('game_id')
        category = data.get('category')
        value = data.get('value')
        question_text = data.get('question_text')
        answer = data.get('answer')
        question_type = data.get('question_type', 'type_answer')
        options = data.get('options', [])
        alternate_answers = data.get('alternate_answers')
        image_file = None
        audio_file = None
    else:
        game_id = request.form.get('game_id')
        category = request.form.get('category')
        value = request.form.get('value')
        question_text = request.form.get('question_text')
        answer = request.form.get('answer')
        question_type = request.form.get('question_type', 'type_answer')
        options = request.form.get('options', '[]')
        alternate_answers = request.form.get('alternate_answers')
        image_file = request.files.get('image_file')
        audio_file = request.files.get('audio_file')

    ok, res = _validate_question_fields(
        category=category,
        question_text=question_text,
        answer=answer,
        value=value,
        question_type=question_type,
        options=options,
        alternate_answers=alternate_answers
    )

    if not ok:
        return jsonify({'success': False, 'error': res}), 400

    valid_data = res

    image_path = None
    audio_path = None

    if image_file and image_file.filename:
        if allowed_file(image_file.filename, 'image'):
            filename = secure_filename(image_file.filename)
            filename = f"{int(time.time())}_{filename}"
            filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'images', filename)
            image_file.save(filepath)
            image_path = f"images/{filename}"
        else:
            return jsonify({'success': False, 'error': 'Invalid image file type'}), 400

    if audio_file and audio_file.filename:
        if allowed_file(audio_file.filename, 'audio'):
            filename = secure_filename(audio_file.filename)
            filename = f"{int(time.time())}_{filename}"
            filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'audio', filename)
            audio_file.save(filepath)
            audio_path = f"audio/{filename}"
        else:
            return jsonify({'success': False, 'error': 'Invalid audio file type'}), 400

    correct_option_index = 0
    options_json = None
    if valid_data['question_type'] == 'multiple_choice':
        correct_answer = valid_data['answer']
        shuffled_options = valid_data['options'].copy()
        random.shuffle(shuffled_options)
        correct_option_index = shuffled_options.index(correct_answer)
        options_json = json.dumps(shuffled_options)

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM games WHERE id = %s AND host_id = %s", 
                         (game_id, session['host_id']))
            if not cursor.fetchone():
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403

            cursor.execute("""
                INSERT INTO questions (game_id, category, value, question_text, answer, question_type, options, correct_option_index, image_path, audio_path, alternate_answers)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                game_id,
                valid_data['category'],
                valid_data['value'],
                valid_data['question_text'],
                valid_data['answer'],
                valid_data['question_type'],
                options_json,
                correct_option_index,
                image_path,
                audio_path,
                valid_data['alternate_answers']
            ))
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
            cursor.execute("""
                SELECT q.* FROM questions q
                JOIN games g ON q.game_id = g.id
                WHERE q.id = %s AND g.host_id = %s
            """, (question_id, session['host_id']))
            question = cursor.fetchone()
            
            if not question:
                return jsonify({'success': False, 'error': 'Question not found'}), 404
            
            if question.get('options'):
                try:
                    question['options_list'] = json.loads(question['options'])
                except Exception:
                    question['options_list'] = []
            if request.args.get('view') == 'audience':
                question.pop('answer', None)
                question.pop('alternate_answers', None)
                question.pop('correct_option_index', None)
            
            return jsonify({'success': True, 'question': question})
    finally:
        conn.close()


@bp.route('/host/update_question/<int:question_id>', methods=['POST'])
@host_login_required
def update_question(question_id):
    """Update an existing question"""
    data = request.get_json(silent=True)
    if data is not None and isinstance(data, dict):
        category = data.get('category')
        value = data.get('value')
        question_text = data.get('question_text')
        answer = data.get('answer')
        question_type = data.get('question_type', 'type_answer')
        options = data.get('options', [])
        alternate_answers = data.get('alternate_answers')
        image_file = None
        audio_file = None
        remove_image = data.get('remove_image', False)
        remove_audio = data.get('remove_audio', False)
    else:
        category = request.form.get('category')
        value = request.form.get('value')
        question_text = request.form.get('question_text')
        answer = request.form.get('answer')
        question_type = request.form.get('question_type', 'type_answer')
        options = request.form.get('options', '[]')
        alternate_answers = request.form.get('alternate_answers')
        image_file = request.files.get('image_file')
        audio_file = request.files.get('audio_file')
        remove_image = request.form.get('remove_image') == 'true'
        remove_audio = request.form.get('remove_audio') == 'true'

    ok, res = _validate_question_fields(
        category=category,
        question_text=question_text,
        answer=answer,
        value=value,
        question_type=question_type,
        options=options,
        alternate_answers=alternate_answers
    )

    if not ok:
        return jsonify({'success': False, 'error': res}), 400

    valid_data = res

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT q.*, g.current_question_id FROM questions q
                JOIN games g ON q.game_id = g.id
                WHERE q.id = %s AND g.host_id = %s
            """, (question_id, session['host_id']))
            question = cursor.fetchone()
            if not question:
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403

            if question.get('current_question_id') == question_id:
                return jsonify({'success': False, 'error': 'Cannot update active question'}), 409

            current_image_path = question.get('image_path')
            current_audio_path = question.get('audio_path')

            image_path = current_image_path
            audio_path = current_audio_path

            if remove_image and current_image_path:
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_image_path)
                if os.path.exists(filepath):
                    os.remove(filepath)
                image_path = None

            if remove_audio and current_audio_path:
                filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_audio_path)
                if os.path.exists(filepath):
                    os.remove(filepath)
                audio_path = None

            if image_file and image_file.filename:
                if current_image_path:
                    old_filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_image_path)
                    if os.path.exists(old_filepath):
                        os.remove(old_filepath)

                if allowed_file(image_file.filename, 'image'):
                    filename = secure_filename(image_file.filename)
                    filename = f"{int(time.time())}_{filename}"
                    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'images', filename)
                    image_file.save(filepath)
                    image_path = f"images/{filename}"
                else:
                    return jsonify({'success': False, 'error': 'Invalid image file type'}), 400

            if audio_file and audio_file.filename:
                if current_audio_path:
                    old_filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], current_audio_path)
                    if os.path.exists(old_filepath):
                        os.remove(old_filepath)

                if allowed_file(audio_file.filename, 'audio'):
                    filename = secure_filename(audio_file.filename)
                    filename = f"{int(time.time())}_{filename}"
                    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], 'audio', filename)
                    audio_file.save(filepath)
                    audio_path = f"audio/{filename}"
                else:
                    return jsonify({'success': False, 'error': 'Invalid audio file type'}), 400

            correct_option_index = 0
            options_json = None
            if valid_data['question_type'] == 'multiple_choice':
                correct_answer = valid_data['answer']
                shuffled_options = valid_data['options'].copy()
                random.shuffle(shuffled_options)
                correct_option_index = shuffled_options.index(correct_answer)
                options_json = json.dumps(shuffled_options)

            cursor.execute("""
                UPDATE questions 
                SET category = %s, value = %s, question_text = %s, answer = %s, 
                    question_type = %s, options = %s, correct_option_index = %s,
                    image_path = %s, audio_path = %s, alternate_answers = %s
                WHERE id = %s
            """, (
                valid_data['category'],
                valid_data['value'],
                valid_data['question_text'],
                valid_data['answer'],
                valid_data['question_type'],
                options_json,
                correct_option_index,
                image_path,
                audio_path,
                valid_data['alternate_answers'],
                question_id
            ))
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
            cursor.execute("""
                SELECT q.*, g.host_id, g.current_question_id 
                FROM questions q 
                JOIN games g ON q.game_id = g.id 
                WHERE q.id = %s
            """, (question_id,))
            question = cursor.fetchone()

            if not question or question['host_id'] != session['host_id']:
                return jsonify({'success': False, 'error': 'Unauthorized'}), 403

            if question.get('current_question_id') == question_id:
                return jsonify({'success': False, 'error': 'Cannot delete active question'}), 409

            cursor.execute("SELECT 1 FROM answers WHERE question_id = %s LIMIT 1", (question_id,))
            if cursor.fetchone():
                return jsonify({'success': False, 'error': 'Question has answers and cannot be deleted'}), 409

            cursor.execute("DELETE FROM buzz_attempts WHERE question_id = %s", (question_id,))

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
