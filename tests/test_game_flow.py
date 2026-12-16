import os, sys, sqlite3, time, json, re
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.chdir(os.path.join(os.path.dirname(__file__), ".."))

DB = sqlite3.connect(":memory:", check_same_thread=False)
DB.row_factory = sqlite3.Row

SCHEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE games (id INTEGER PRIMARY KEY AUTOINCREMENT, room_code TEXT UNIQUE NOT NULL, host_id INT NOT NULL, status TEXT DEFAULT 'waiting',
 current_question_id INT, question_start_time TIMESTAMP, question_start_time_ms BIGINT, buzzer_active BOOLEAN DEFAULT 0, buzzer_timeout INT DEFAULT 3,
 buzzer_opened_at TIMESTAMP, buzzer_opened_at_ms BIGINT, buzzer_reopen_time TIMESTAMP, buzzer_reopen_time_ms BIGINT, buzzer_round INT NOT NULL DEFAULT 1,
 current_buzzer_player_id INT, is_ended BOOLEAN DEFAULT 0, game_name TEXT, game_description TEXT, last_answered_question_id INT, last_correct_player_id INT,
 answer_deadline_ms BIGINT, joining_locked BOOLEAN DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE players (id INTEGER PRIMARY KEY AUTOINCREMENT, game_id INT NOT NULL, name TEXT NOT NULL, score INT DEFAULT 0, buzzer_order INT DEFAULT 0,
 can_buzz BOOLEAN DEFAULT 1, buzzer_reopen_time TIMESTAMP, buzzer_reopen_time_ms BIGINT, rejoin_token_hash TEXT, last_seen_ms BIGINT, is_active BOOLEAN DEFAULT 1);
CREATE TABLE questions (id INTEGER PRIMARY KEY AUTOINCREMENT, game_id INT NOT NULL, category TEXT NOT NULL, value INT NOT NULL, question_text TEXT NOT NULL,
 answer TEXT NOT NULL, question_type TEXT DEFAULT 'type_answer', options TEXT, correct_option_index INT DEFAULT 0, is_answered BOOLEAN DEFAULT 0,
 answered_by_player_id INT, image_path TEXT, audio_path TEXT, alternate_answers TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE answers (id INTEGER PRIMARY KEY AUTOINCREMENT, question_id INT NOT NULL, player_id INT NOT NULL, answer_text TEXT NOT NULL,
 is_correct BOOLEAN DEFAULT 0, points_delta INT DEFAULT 0, answered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE buzz_attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, game_id INT NOT NULL, question_id INT NOT NULL, round_number INT NOT NULL,
 player_id INT NOT NULL, pressed_at_ms BIGINT NOT NULL, received_at_ms BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
 UNIQUE(question_id, round_number, player_id));
"""
DB.executescript(SCHEMA)

class Cursor:
    def __init__(self): self.cur = DB.cursor(); self.lastrowid = None
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def execute(self, sql, params=None):
        sql = sql.replace("FOR UPDATE", "").replace("NOW()", "CURRENT_TIMESTAMP")
        params = list(params) if params else []
        # expand IN %s with tuple
        out = []; pi = 0
        for part in re.split(r'(%s)', sql):
            if part == '%s':
                p = params[pi]; pi += 1
                if isinstance(p, (tuple, list)):
                    out.append("(" + ",".join("?" * len(p)) + ")"); 
                    # flatten later: mark
                    params = params[:pi-1] + list(p) + params[pi:]; pi += len(p) - 1
                else:
                    out.append("?")
            else:
                out.append(part)
        sql = "".join(out)
        # boolean params to int
        params = [int(p) if isinstance(p, bool) else p for p in params]
        try:
            self.cur.execute(sql, params)
        except Exception as e:
            print("SQL ERROR:", e, "\n", sql, params); raise
        self.lastrowid = self.cur.lastrowid
        return self
    def fetchone(self):
        r = self.cur.fetchone(); return dict(r) if r else None
    def fetchall(self):
        return [dict(r) for r in self.cur.fetchall()]

class Conn:
    def cursor(self): return Cursor()
    def commit(self): DB.commit()
    def close(self): pass

def fake_conn(): return Conn()

import jeopardy.database as database
database.get_db_connection = fake_conn
for mod in ["auth", "host_game", "host_play", "player", "questions"]:
    m = __import__(f"jeopardy.routes.{mod}", fromlist=["x"])
    if hasattr(m, "get_db_connection"): m.get_db_connection = fake_conn

from jeopardy import create_app
app = create_app(); app.testing = True

PASS = FAIL = 0
def check(name, cond, extra=""):
    global PASS, FAIL
    if cond: PASS += 1; print("PASS", name)
    else: FAIL += 1; print("FAIL", name, extra)

host = app.test_client(); alice = app.test_client(); bob = app.test_client(); mallory = app.test_client()

r = host.post("/host/register", data={"username": "host1", "password": "password123", "confirm_password": "password123"})
check("register", r.status_code in (200, 302), r.status_code)
row = DB.execute("SELECT password FROM users WHERE username='host1'").fetchone()
check("P3 password hashed", row[0] != "password123" and ("scrypt" in row[0] or "pbkdf2" in row[0]), row[0][:30])

r = host.post("/host/create_game", json={"game_name": "Test", "game_description": "d"})
room = r.get_json()["room_code"]; gid = r.get_json()["game_id"]
check("create game 6-digit code", len(room) == 6 and room.isdigit(), room)

# questions: MC + typed with alternates (direct DB for speed, plus one via API)
DB.execute("INSERT INTO questions (game_id,category,value,question_text,answer,question_type,options,correct_option_index) VALUES (?,?,?,?,?,?,?,?)",
           (gid, "Geo", 150, "Capital of Japan?", "Tokyo", "multiple_choice", json.dumps(["Tokyo", "Seoul", "Beijing"]), 0))
DB.execute("INSERT INTO questions (game_id,category,value,question_text,answer,alternate_answers) VALUES (?,?,?,?,?,?)",
           (gid, "Sci", 100, "Red planet?", "Mars", "the red planet"))
DB.execute("INSERT INTO questions (game_id,category,value,question_text,answer) VALUES (?,?,?,?,?)",
           (gid, "Hist", 200, "Who built Giza?", "Egyptians"))
DB.commit()
q_mc, q_mars, q_giza = [r[0] for r in DB.execute("SELECT id FROM questions ORDER BY id")]

# P2 name stripping + P1 takeover
r = alice.post("/player/join", data={"room_code": room, "player_name": "<b>Alice</b>"})
check("alice join redirect", r.status_code == 302, r.status_code)
names = [r[0] for r in DB.execute("SELECT name FROM players ORDER BY id")]
check("P2 angle brackets stripped", names == ["bAlice/b"], names)
bob.post("/player/join", data={"room_code": room, "player_name": "Bob"})
mallory.post("/player/join", data={"room_code": room, "player_name": "bAlice/b"})
names = [r[0] for r in DB.execute("SELECT name FROM players ORDER BY id")]
check("P1 takeover gets suffixed name", names[-1] == "bAlice/b 2", names)
# alice rejoin with cookie keeps identity
alice2 = app.test_client()
# copy cookies from alice
for c in alice._cookies.values() if hasattr(alice, "_cookies") else []:
    pass
try:
    jar = alice.get_cookie(f"jeopardy_rejoin_{room}")
    alice2.set_cookie(f"jeopardy_rejoin_{room}", jar.value)
    alice2.post("/player/join", data={"room_code": room, "player_name": "bAlice/b"})
    st = alice2.get(f"/player/game_state/{room}").get_json()
    check("P1 token rejoin same player", st["player"]["name"] == "bAlice/b" and st["player"]["id"] == 1, st.get("player"))
except Exception as e:
    check("P1 token rejoin same player", False, repr(e))

# start MC question, fast-forward countdown
r = host.post("/host/start_question", json={"question_id": q_mc})
check("start MC", r.get_json().get("success") is True, r.get_json())
r = host.post("/host/start_question", json={"question_id": q_mars})
check("T4 second start while active blocked", r.status_code == 400, (r.status_code, r.get_json()))
DB.execute("UPDATE games SET question_start_time_ms = question_start_time_ms - 4000 WHERE id=?", (gid,)); DB.commit()

st = alice.get(f"/player/game_state/{room}").get_json()
check("A1 no correct_option_index/answer leak", "correct_option_index" not in json.dumps(st["current_question"]) and "answer" not in st["current_question"], st["current_question"])
check("buzzer open after countdown", st["can_buzz"] is True, st.get("can_buzz"))

# B2: bob buzzes with backdated client timestamp; alice buzzes first honestly
r1 = alice.post("/player/buzz", json={}).get_json()
time.sleep(0.05)
r2 = bob.post("/player/buzz", json={"pressed_at_ms": 1}).get_json()
check("B1 buzz accepted explicit", r1.get("result") == "accepted" and r2.get("result") == "accepted", (r1, r2))
r3 = alice.post("/player/buzz", json={}).get_json()
check("B1 already_buzzed explicit", r3.get("result") == "already_buzzed", r3)
time.sleep(0.6)  # collection window
st = bob.get(f"/player/game_state/{room}").get_json()
check("B2/B7 server resolves, earliest received wins (Alice)", st["current_buzzer_player"]["name"] == "bAlice/b", st.get("current_buzzer_player"))
check("B5 buzz_results margins", len(st["buzz_results"]) == 2 and st["buzz_results"][1]["margin_ms"] >= 30, st["buzz_results"])

# Alice answers wrong, Bob promoted from queue
r = alice.post("/player/submit_answer", json={"answer_text": "Seoul"}).get_json()
check("wrong answer feedback", r["is_correct"] is False and r["points_delta"] == 0, r)
st = bob.get(f"/player/game_state/{room}").get_json()
check("queue promotion + B4 latest_answer", st["is_current_buzzer"] is True and st["latest_answer"]["answer_text"] == "Seoul", (st.get("is_current_buzzer"), st.get("latest_answer")))
r = bob.post("/player/submit_answer", json={"answer_text": "Tokyo"}).get_json()
check("MC correct +points", r["is_correct"] is True and r["points_delta"] == 150, r)

# T4 re-score answered
r = host.post("/host/start_question", json={"question_id": q_mc})
check("T4 answered question cannot restart", r.status_code == 400, r.status_code)

# Mars question: A2 tolerant + host override path later
host.post("/host/start_question", json={"question_id": q_mars})
DB.execute("UPDATE games SET question_start_time_ms = question_start_time_ms - 4000 WHERE id=?", (gid,)); DB.commit()
alice.get(f"/player/game_state/{room}")
alice.post("/player/buzz", json={}); time.sleep(0.6); alice.get(f"/player/game_state/{room}")
r = alice.post("/player/submit_answer", json={"answer_text": "Mars."}).get_json()
check("A2 'Mars.' accepted", r["is_correct"] is True, r)

# Giza: wrong, host override flips to correct
host.post("/host/start_question", json={"question_id": q_giza})
DB.execute("UPDATE games SET question_start_time_ms = question_start_time_ms - 4000 WHERE id=?", (gid,)); DB.commit()
bob.get(f"/player/game_state/{room}")
bob.post("/player/buzz", json={}); time.sleep(0.6); bob.get(f"/player/game_state/{room}")
r = bob.post("/player/submit_answer", json={"answer_text": "Ancient Egyptians"}).get_json()
check("A2 non-alternate rejected", r["is_correct"] is False, r)
r = host.post("/host/submit_answer", json={"room_code": room, "is_correct": True}).get_json()
check("H1 host override flips wrong to correct", r.get("success") is True, r)
score = DB.execute("SELECT score FROM players WHERE name='Bob'").fetchone()[0]
check("override awards once (150+200)", score == 350, score)
st = bob.get(f"/player/game_state/{room}").get_json()
check("H3 game_finished + standings", st["game_finished"] is True and st["standings"][0]["name"] == "Bob", (st.get("game_finished"), st.get("standings")))

# AFK timeout + skip + kick on a fresh game
r = host.post("/host/create_game", json={"game_name": "G2"}); room2 = r.get_json()["room_code"]; gid2 = r.get_json()["game_id"]
DB.execute("INSERT INTO questions (game_id,category,value,question_text,answer) VALUES (?,?,?,?,?)", (gid2, "X", 100, "Q?", "A")); DB.commit()
q2 = DB.execute("SELECT id FROM questions WHERE game_id=?", (gid2,)).fetchone()[0]
carol = app.test_client(); dave = app.test_client()
carol.post("/player/join", data={"room_code": room2, "player_name": "Carol"})
dave.post("/player/join", data={"room_code": room2, "player_name": "Dave"})
host.post("/host/start_question", json={"question_id": q2})
DB.execute("UPDATE games SET question_start_time_ms = question_start_time_ms - 4000 WHERE id=?", (gid2,)); DB.commit()
carol.get(f"/player/game_state/{room2}"); carol.post("/player/buzz", json={}); time.sleep(0.6)
st = carol.get(f"/player/game_state/{room2}").get_json()
check("answer deadline set", st["is_current_buzzer"] and st["answer_remaining_ms"] > 0, st.get("answer_remaining_ms"))
DB.execute("UPDATE games SET answer_deadline_ms = 1 WHERE id=?", (gid2,)); DB.commit()
st = dave.get(f"/player/game_state/{room2}").get_json()
check("H1 AFK timeout recorded + cleared", st["latest_answer"] and "timed out" in st["latest_answer"]["answer_text"] and st["current_buzzer_player"] is None, st.get("latest_answer"))
# kick dave
dave_id = DB.execute("SELECT id FROM players WHERE name='Dave'").fetchone()[0]
r = host.post("/host/kick_player", json={"player_id": dave_id}).get_json()
check("H1 kick", r.get("success") is True, r)
r = dave.get(f"/player/game_state/{room2}")
check("kicked player 404", r.status_code == 404, r.status_code)
# close question
r = host.post("/host/close_question", json={"room_code": room2}).get_json()
check("H1 close question", r.get("success") is True, r)
# lock joining
host.post("/host/toggle_joining", json={"room_code": room2})
eve = app.test_client(); r = eve.post("/player/join", data={"room_code": room2, "player_name": "Eve"})
check("P5 locked joining blocks new player", b"locked" in r.data.lower(), r.status_code)
# generic join error
r = eve.post("/player/join", data={"room_code": "000000", "player_name": "Eve"})
check("P5 generic invalid code error + name preserved", b"Invalid room code or game unavailable" in r.data and b"Eve" in r.data, r.data[:200])

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
