from functools import wraps
import re
from threading import Lock
import time

from flask import jsonify, redirect, request, session, url_for

from .config import ALLOWED_AUDIO_EXTENSIONS, ALLOWED_IMAGE_EXTENSIONS

_rate_limit_lock = Lock()
_rate_limit_data = {}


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


def normalize_answer(text):
    if not text:
        return ""
    text = str(text).lower().strip()
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    tokens = text.split()
    if tokens and tokens[0] in ('the', 'a', 'an'):
        tokens = tokens[1:]
    if tokens and tokens[-1] in ('ad', 'bc', 'ce', 'bce'):
        tokens = tokens[:-1]
    return " ".join(tokens).strip()


def answer_matches(submitted, stored, alternate_answers=None):
    norm_sub = normalize_answer(submitted)
    if not norm_sub:
        return False
    if stored and norm_sub == normalize_answer(stored):
        return True
    if alternate_answers:
        if isinstance(alternate_answers, str):
            alts = alternate_answers.split('|')
        elif isinstance(alternate_answers, (list, tuple)):
            alts = alternate_answers
        else:
            alts = []
        for alt in alts:
            if norm_sub == normalize_answer(alt):
                return True
    return False


def rate_limited(key, limit, window_seconds):
    now = time.time()
    cutoff = now - window_seconds
    with _rate_limit_lock:
        timestamps = _rate_limit_data.get(key, [])
        timestamps = [t for t in timestamps if t > cutoff]
        if len(timestamps) >= limit:
            _rate_limit_data[key] = timestamps
            return True
        timestamps.append(now)
        _rate_limit_data[key] = timestamps
        return False


def host_login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'host_id' not in session:
            if request.method == 'POST' or 'game_state' in request.path or request.accept_mimetypes.best == 'application/json':
                return jsonify({'success': False, 'error': 'Not logged in'}), 401
            return redirect(url_for('auth.host_login'))
        return f(*args, **kwargs)
    return decorated_function
