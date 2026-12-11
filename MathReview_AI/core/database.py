import sqlite3, hashlib, os, secrets, json
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "mathreview.db"

def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def _hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 180000).hex()
    return salt, digest

def init_db():
    with _connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student', created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS attempts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            problem TEXT NOT NULL, solution TEXT, topic TEXT, total_steps INTEGER DEFAULT 0,
            errors INTEGER DEFAULT 0, unverifiable INTEGER DEFAULT 0, category TEXT,
            created_at TEXT NOT NULL, verification_json TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id))""")
        # Seed a demo teacher only if it does not already exist.
        row = con.execute("SELECT id FROM users WHERE email=?", ("teacher@mathreview.ai",)).fetchone()
        if not row:
            salt, digest = _hash_password("Teacher@123")
            con.execute("INSERT INTO users(name,email,salt,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                        ("Demo Teacher", "teacher@mathreview.ai", salt, digest, "teacher", datetime.now().isoformat(timespec="seconds")))

def register_user(name, email, password):
    name, email = name.strip(), email.strip().lower()
    if not name or not email or len(password) < 8:
        return False, "Enter your name and email, and use a password with at least 8 characters."
    salt, digest = _hash_password(password)
    try:
        with _connect() as con:
            con.execute("INSERT INTO users(name,email,salt,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                        (name, email, salt, digest, "student", datetime.now().isoformat(timespec="seconds")))
        return True, "Student account created. You can now log in."
    except sqlite3.IntegrityError:
        return False, "An account with this email already exists."

def authenticate(email, password):
    with _connect() as con:
        row = con.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    if not row:
        return None
    _, digest = _hash_password(password, row["salt"])
    if secrets.compare_digest(digest, row["password_hash"]):
        return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}
    return None

def save_attempt(user_id, problem, solution, topic, total_steps, errors, unverifiable, category, verification):
    with _connect() as con:
        con.execute("""INSERT INTO attempts(user_id,problem,solution,topic,total_steps,errors,unverifiable,category,created_at,verification_json)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (user_id, problem, solution, topic, total_steps, errors, unverifiable, category,
         datetime.now().isoformat(timespec="seconds"), json.dumps(verification, default=str)))

def get_attempts(user_id=None, limit=500):
    with _connect() as con:
        if user_id is None:
            rows = con.execute("""SELECT a.*,u.name AS student_name,u.email AS student_email
                                  FROM attempts a JOIN users u ON a.user_id=u.id
                                  ORDER BY a.id DESC LIMIT ?""", (limit,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM attempts WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    return [dict(r) for r in rows]

def get_users():
    with _connect() as con:
        return [dict(r) for r in con.execute("SELECT id,name,email,role,created_at FROM users ORDER BY id").fetchall()]
