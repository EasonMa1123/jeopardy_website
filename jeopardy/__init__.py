import os
import secrets

from flask import Flask

from .config import UPLOAD_FOLDER
from .routes import register_blueprints


def create_app():
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.secret_key = secrets.token_hex(16)
    app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(os.path.join(UPLOAD_FOLDER, "images"), exist_ok=True)
    os.makedirs(os.path.join(UPLOAD_FOLDER, "audio"), exist_ok=True)

    register_blueprints(app)
    return app
