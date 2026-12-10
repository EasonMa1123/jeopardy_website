from flask import Blueprint, redirect, render_template, request, session, url_for

from ..common import host_login_required
from ..database import get_db_connection

bp = Blueprint("auth", __name__)

@bp.route('/host/login', methods=['GET', 'POST'])
def host_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT * FROM users WHERE username = %s AND password = %s", 
                             (username, password))
                user = cursor.fetchone()
                
                if user:
                    session['host_id'] = user['id']
                    session['username'] = user['username']
                    return redirect(url_for('auth.host_dashboard'))
                else:
                    return render_template('host_login.html', error='Invalid credentials')
        finally:
            conn.close()
    
    return render_template('host_login.html')

@bp.route('/host/register', methods=['GET', 'POST'])
def host_register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                # Check if username exists
                cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
                if cursor.fetchone():
                    return render_template('host_register.html', error='Username already exists')
                
                # Create new user
                cursor.execute("INSERT INTO users (username, password) VALUES (%s, %s)", 
                             (username, password))
                conn.commit()
                
                # Log in the new user
                cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
                user = cursor.fetchone()
                session['host_id'] = user['id']
                session['username'] = user['username']
                return redirect(url_for('auth.host_dashboard'))
        except Exception as e:
            return render_template('host_register.html', error=str(e))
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
