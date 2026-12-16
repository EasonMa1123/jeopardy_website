import os

import pymysql


timeout = 10
DB_CONFIG = {
    "charset": "utf8mb4",
    "connect_timeout": timeout,
    "cursorclass": pymysql.cursors.DictCursor,
    "db": os.environ.get("DB_NAME", "defaultdb"),
    "host": os.environ.get("DB_HOST", ""),
    "password": os.environ.get("DB_PASSWORD", ""),
    "read_timeout": timeout,
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", ""),
    "write_timeout": timeout,
}

UPLOAD_FOLDER = "uploads"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
ALLOWED_AUDIO_EXTENSIONS = {"mp3", "wav", "ogg", "m4a", "aac"}

BUZZER_COUNTDOWN_MS = 3000
BUZZER_COLLECTION_MS = 500
BUZZER_REOPEN_DELAY_SECONDS = 3
BUZZER_TIMEOUT_REOPEN_DELAY_SECONDS = 1
BUZZER_PLAYER_LOCKOUT_SECONDS = 10

ANSWER_TIMEOUT_MS = 30000
BUZZ_GRACE_MS = 150
PLAYER_PRESENT_MS = 10000
