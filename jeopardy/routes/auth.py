import hmac
from flask import Blueprint, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..common import host_login_required, rate_limited
from ..database import get_db_connection

bp = Blueprint("auth", __name__)

@bp.route('/host/login', methods=['GET', 'POST'])
def host_login():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        
        if rate_limited(f"login:{request.remote_addr}:{username}", 10, 60):
            return render_template('host_login.html', error='Too many login attempts. Please try again later.', username=username)

        if not username or not password:
            return render_template('host_login.html', error='Invalid credentials', username=username)

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id, username, password FROM users WHERE username = %s", (username,))
                user = cursor.fetchone()
                
                if not user:
                    return render_template('host_login.html', error='Invalid credentials', username=username)

                stored_hash = user['password'] or ''
                is_valid = False
                needs_rehash = False

                if stored_hash.startswith(('scrypt:', 'pbkdf2:')):
                    is_valid = check_password_hash(stored_hash, password)
                else:
                    if hmac.compare_digest(stored_hash, password):
                        is_valid = True
                        needs_rehash = True

                if is_valid:
                    if needs_rehash:
                        new_hash = generate_password_hash(password)
                        cursor.execute("UPDATE users SET password = %s WHERE id = %s", (new_hash, user['id']))
                        conn.commit()

                    session['host_id'] = user['id']
                    session['username'] = user['username']
                    return redirect(url_for('auth.host_dashboard'))
                else:
                    return render_template('host_login.html', error='Invalid credentials', username=username)
        finally:
            conn.close()
    
    return render_template('host_login.html')

@bp.route('/host/register', methods=['GET', 'POST'])
def host_register():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        confirm_password = request.form.get('confirm_password') or ''
        
        if rate_limited(f"register:{request.remote_addr}", 5, 60):
            return render_template('host_register.html', error='Too many registration attempts. Please try again later.', username=username)

        if not username or len(username) < 3 or len(username) > 50:
            return render_template('host_register.html', error='Username must be between 3 and 50 characters', username=username)

        if not password or len(password) < 8:
            return render_template('host_register.html', error='Password must be at least 8 characters long', username=username)

        if password != confirm_password:
            return render_template('host_register.html', error='Passwords do not match', username=username)

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
                if cursor.fetchone():
                    return render_template('host_register.html', error='Username already exists', username=username)
                
                hashed_password = generate_password_hash(password)
                cursor.execute("INSERT INTO users (username, password) VALUES (%s, %s)", 
                             (username, hashed_password))
                conn.commit()
                
                cursor.execute("SELECT id, username FROM users WHERE username = %s", (username,))
                user = cursor.fetchone()
                session['host_id'] = user['id']
                session['username'] = user['username']
                return redirect(url_for('auth.host_dashboard'))
        except Exception:
            return render_template('host_register.html', error='An error occurred during registration', username=username)
        finally:
            conn.close()
    
    return render_template('host_register.html')

@bp.route('/host/logout')
def host_logout():
    session.clear()
    return redirect(url_for('auth.host_login'))

@bp.route('/host/dashboard')
@host_login_required
def host_dashboard():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT g.*, 
                       (SELECT COUNT(*) FROM questions WHERE game_id = g.id) as question_count
                FROM games g WHERE g.host_id = %s ORDER BY created_at DESC
            """, (session['host_id'],))
            games = cursor.fetchall()
    finally:
        conn.close()
    
    return render_template('host_dashboard.html', games=games)

@bp.route('/host/setup/<room_code>')
@host_login_required
def host_setup(room_code):
    """Page to set up questions before starting the game"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT * FROM games WHERE room_code = %s AND host_id = %s
            """, (room_code, session['host_id']))
            game = cursor.fetchone()
            
            if not game:
                return redirect(url_for('auth.host_dashboard'))
            
            # Get questions
            cursor.execute("""
                SELECT * FROM questions WHERE game_id = %s ORDER BY category, value
            """, (game['id'],))
            questions = cursor.fetchall()
            
    finally:
        conn.close()
    
    return render_template('host_setup.html', game=game, questions=questions)
