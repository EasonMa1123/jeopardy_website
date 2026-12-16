import pymysql

from .config import DB_CONFIG

def get_db_connection():
    """Create and return a database connection"""
    return pymysql.connect(**DB_CONFIG)

def init_db():
    """Initialize database tables"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            migrate_game_timing = False
            migrate_player_timing = False

            # Users table (hosts)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    password VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Games table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS games (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    room_code VARCHAR(10) UNIQUE NOT NULL,
                    host_id INT NOT NULL,
                    status VARCHAR(20) DEFAULT 'waiting',
                    current_question_id INT,
                    question_start_time TIMESTAMP NULL,
                    question_start_time_ms BIGINT NULL,
                    buzzer_active BOOLEAN DEFAULT FALSE,
                    buzzer_timeout INT DEFAULT 3,
                    buzzer_opened_at TIMESTAMP NULL,
                    buzzer_opened_at_ms BIGINT NULL,
                    buzzer_reopen_time TIMESTAMP NULL,
                    buzzer_reopen_time_ms BIGINT NULL,
                    buzzer_round INT NOT NULL DEFAULT 1,
                    current_buzzer_player_id INT,
                    answer_deadline_ms BIGINT NULL,
                    joining_locked BOOLEAN DEFAULT FALSE,
                    is_ended BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (host_id) REFERENCES users(id),
                    INDEX idx_room_code (room_code)
                )
            """)
            
            # Add is_ended column if it doesn't exist
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN is_ended BOOLEAN DEFAULT FALSE")
            except:
                pass
            
            # Add game_name and game_description columns if they don't exist
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN game_name VARCHAR(255) DEFAULT NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN game_description TEXT DEFAULT NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN answer_deadline_ms BIGINT NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN joining_locked BOOLEAN DEFAULT FALSE")
            except:
                pass

            cursor.execute("SHOW COLUMNS FROM games LIKE 'buzzer_reopen_time'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE games ADD COLUMN buzzer_reopen_time TIMESTAMP NULL")
            cursor.execute("SHOW COLUMNS FROM games LIKE 'question_start_time'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE games ADD COLUMN question_start_time TIMESTAMP NULL")
            cursor.execute("SHOW COLUMNS FROM games LIKE 'buzzer_opened_at'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE games ADD COLUMN buzzer_opened_at TIMESTAMP NULL")
            for column in ('question_start_time_ms', 'buzzer_opened_at_ms', 'buzzer_reopen_time_ms'):
                cursor.execute("SHOW COLUMNS FROM games LIKE %s", (column,))
                if not cursor.fetchone():
                    cursor.execute(f"ALTER TABLE games ADD COLUMN {column} BIGINT NULL")
                    migrate_game_timing = True
            cursor.execute("SHOW COLUMNS FROM games LIKE 'buzzer_round'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE games ADD COLUMN buzzer_round INT NOT NULL DEFAULT 1")
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN last_answered_question_id INT DEFAULT NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE games ADD COLUMN last_correct_player_id INT DEFAULT NULL")
            except:
                pass
            
            # Players table (temporary players in game)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS players (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    game_id INT NOT NULL,
                    name VARCHAR(50) NOT NULL,
                    score INT DEFAULT 0,
                    buzzer_order INT DEFAULT 0,
                    can_buzz BOOLEAN DEFAULT TRUE,
                    buzzer_reopen_time TIMESTAMP NULL,
                    buzzer_reopen_time_ms BIGINT NULL,
                    rejoin_token_hash VARCHAR(64) NULL,
                    last_seen_ms BIGINT NULL,
                    is_active BOOLEAN DEFAULT TRUE,
                    FOREIGN KEY (game_id) REFERENCES games(id),
                    INDEX idx_game_id (game_id)
                )
            """)

            try:
                cursor.execute("ALTER TABLE players ADD COLUMN rejoin_token_hash VARCHAR(64) NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE players ADD COLUMN last_seen_ms BIGINT NULL")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE players ADD COLUMN is_active BOOLEAN DEFAULT TRUE")
            except:
                pass

            # Questions table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS questions (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    game_id INT NOT NULL,
                    category VARCHAR(100) NOT NULL,
                    value INT NOT NULL,
                    question_text TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    alternate_answers TEXT NULL,
                    question_type VARCHAR(20) DEFAULT 'type_answer',
                    options TEXT,
                    correct_option_index INT DEFAULT 0,
                    is_answered BOOLEAN DEFAULT FALSE,
                    answered_by_player_id INT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (game_id) REFERENCES games(id),
                    FOREIGN KEY (answered_by_player_id) REFERENCES players(id)
                )
            """)
            
            # Add correct_option_index column if it doesn't exist
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN correct_option_index INT DEFAULT 0")
            except:
                pass
            
            # Add new columns if they don't exist (for existing databases)
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN question_type VARCHAR(20) DEFAULT 'type_answer'")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN options TEXT")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN answered_by_player_id INT")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN image_path VARCHAR(255)")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN audio_path VARCHAR(255)")
            except:
                pass
            try:
                cursor.execute("ALTER TABLE questions ADD COLUMN alternate_answers TEXT NULL")
            except:
                pass

            # Add buzzer_reopen_time column if it doesn't exist
            cursor.execute("SHOW COLUMNS FROM players LIKE 'buzzer_reopen_time'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE players ADD COLUMN buzzer_reopen_time TIMESTAMP NULL")
            cursor.execute("SHOW COLUMNS FROM players LIKE 'buzzer_reopen_time_ms'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE players ADD COLUMN buzzer_reopen_time_ms BIGINT NULL")
                migrate_player_timing = True

            if migrate_game_timing:
                cursor.execute("""
                    UPDATE games
                    SET question_start_time_ms = UNIX_TIMESTAMP(question_start_time) * 1000
                    WHERE question_start_time_ms IS NULL AND question_start_time IS NOT NULL
                """)
                cursor.execute("""
                    UPDATE games
                    SET buzzer_opened_at_ms = UNIX_TIMESTAMP(buzzer_opened_at) * 1000
                    WHERE buzzer_opened_at_ms IS NULL AND buzzer_opened_at IS NOT NULL
                """)
                cursor.execute("""
                    UPDATE games
                    SET buzzer_reopen_time_ms = UNIX_TIMESTAMP(buzzer_reopen_time) * 1000
                    WHERE buzzer_reopen_time_ms IS NULL AND buzzer_reopen_time IS NOT NULL
                """)
            if migrate_player_timing:
                cursor.execute("""
                    UPDATE players
                    SET buzzer_reopen_time_ms = UNIX_TIMESTAMP(buzzer_reopen_time) * 1000
                    WHERE buzzer_reopen_time_ms IS NULL AND buzzer_reopen_time IS NOT NULL
                """)
            
            # Answers table (track answer attempts)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS answers (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    question_id INT NOT NULL,
                    player_id INT NOT NULL,
                    answer_text TEXT NOT NULL,
                    is_correct BOOLEAN DEFAULT FALSE,
                    points_delta INT DEFAULT 0,
                    answered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (question_id) REFERENCES questions(id),
                    FOREIGN KEY (player_id) REFERENCES players(id)
                )
            """)

            try:
                cursor.execute("ALTER TABLE answers ADD COLUMN points_delta INT DEFAULT 0")
            except:
                pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS buzz_attempts (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    game_id INT NOT NULL,
                    question_id INT NOT NULL,
                    round_number INT NOT NULL,
                    player_id INT NOT NULL,
                    pressed_at_ms BIGINT NOT NULL,
                    received_at_ms BIGINT NOT NULL,
                    status VARCHAR(16) NOT NULL DEFAULT 'pending',
                    UNIQUE KEY uq_buzz_attempt_round_player (question_id, round_number, player_id),
                    INDEX idx_buzz_attempt_order (question_id, round_number, status, pressed_at_ms, received_at_ms, id)
                )
            """)
            
            conn.commit()
    finally:
        conn.close()
