from functools import wraps

from flask import redirect, session, url_for

from .config import ALLOWED_AUDIO_EXTENSIONS, ALLOWED_IMAGE_EXTENSIONS

def allowed_file(filename, file_type='image'):
    """Check if file extension is allowed"""
    if '.' not in filename:
        return False
    ext = filename.rsplit('.', 1)[1].lower()
    if file_type == 'image':
        return ext in ALLOWED_IMAGE_EXTENSIONS
    elif file_type == 'audio':
        return ext in ALLOWED_AUDIO_EXTENSIONS
    return False

def host_login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'host_id' not in session:
            return redirect(url_for('auth.host_login'))
        return f(*args, **kwargs)
    return decorated_function
