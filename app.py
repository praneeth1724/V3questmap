import base64
import hashlib
import hmac
import html
import os
import random
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import List, Literal
from urllib.parse import urlencode

import plotly.graph_objects as go
import requests
import streamlit as st
from dotenv import load_dotenv
from openai import OpenAI
from plotly.subplots import make_subplots
from pydantic import BaseModel, Field

load_dotenv()

st.set_page_config(
    page_title="QuestMap — Structured Learning Paths",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = "questmap_studio_v3.db"
MAP_IMAGE_PATH = Path(__file__).parent / "assets" / "quest_map.jpg"

# Natural circular stone plaza coordinates (0..100, bottom-left origin)
MAP_LANDMARKS = [
    (12.5, 29.0, "Harbor Village"),
    (22.4, 65.8, "Cliffside Overlook"),
    (35.3, 46.8, "Meadow Terrace"),
    (30.8, 22.0, "Millstone Crossing"),
    (43.2, 38.4, "Acacia Clearing"),
    (53.4, 27.0, "Lantern Sanctuary"),
    (49.4, 57.4, "Sunstone Dunes"),
    (66.1, 58.6, "Emerald Bridge"),
    (81.7, 74.8, "Highland Grove"),
    (89.0, 50.8, "Lighthouse Cove"),
]

# Daylight Atlas palette
C_BG = "#F6F5F0"
C_SIDEBAR = "#EFECE4"
C_SURFACE = "#FFFFFF"
C_BORDER = "#E1DDD2"
C_INK = "#1C2629"
C_MUTED = "#5C6B6E"
C_TEAL = "#1D5A5D"
C_TEAL_DARK = "#164547"
C_AMBER = "#C47B2B"
C_EMERALD = "#2D7A52"
C_SLATE = "#7A898C"
C_TERRA = "#B54B3B"

CSS_PATH = Path(__file__).parent / "assets" / "styles.css"


def esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


@st.cache_data(show_spinner=False)
def load_css() -> str:
    return CSS_PATH.read_text(encoding="utf-8") if CSS_PATH.exists() else ""


@st.cache_data(show_spinner=False)
def load_map_data_uri() -> str:
    if not MAP_IMAGE_PATH.exists():
        return ""
    return f"data:image/jpeg;base64,{base64.b64encode(MAP_IMAGE_PATH.read_bytes()).decode('ascii')}"


st.markdown(f"<style>{load_css()}</style>", unsafe_allow_html=True)


# ==============================================================================
# DATABASE LAYER
# ==============================================================================
@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT,
                salt TEXT,
                google_sub TEXT UNIQUE,
                google_email TEXT,
                avatar_url TEXT DEFAULT '',
                full_name TEXT DEFAULT '',
                age INTEGER DEFAULT NULL,
                xp INTEGER DEFAULT 0,
                daily_goal_xp INTEGER DEFAULT 150,
                streak_days INTEGER DEFAULT 1,
                last_active_date TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS password_otps (
                email TEXT PRIMARY KEY,
                otp_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS syllabus_cache (
                cache_key TEXT PRIMARY KEY,
                goal TEXT NOT NULL,
                current_level TEXT NOT NULL,
                roadmap_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS study_maps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                goal TEXT NOT NULL,
                current_level TEXT NOT NULL,
                timeline TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS levels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                map_id INTEGER NOT NULL,
                level_number INTEGER NOT NULL,
                title TEXT NOT NULL,
                short_description TEXT NOT NULL,
                study_content TEXT DEFAULT '',
                is_content_generated INTEGER DEFAULT 0,
                best_quiz_score REAL DEFAULT 0.0,
                quiz_passed INTEGER DEFAULT 0,
                is_completed INTEGER DEFAULT 0,
                xp_awarded INTEGER DEFAULT 0,
                UNIQUE(map_id, level_number),
                FOREIGN KEY (map_id) REFERENCES study_maps(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS quiz_questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level_id INTEGER NOT NULL,
                question_text TEXT NOT NULL,
                option_a TEXT NOT NULL,
                option_b TEXT NOT NULL,
                option_c TEXT NOT NULL,
                option_d TEXT NOT NULL,
                correct_option TEXT NOT NULL,
                explanation TEXT NOT NULL,
                last_missed INTEGER DEFAULT 0,
                FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS quiz_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                map_id INTEGER NOT NULL,
                level_id INTEGER NOT NULL,
                level_number INTEGER NOT NULL,
                level_title TEXT NOT NULL,
                mode TEXT NOT NULL,
                score_pct REAL NOT NULL,
                correct_count INTEGER NOT NULL,
                total_count INTEGER NOT NULL,
                duration_sec INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS flashcards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level_id INTEGER NOT NULL,
                front_text TEXT NOT NULL,
                back_text TEXT NOT NULL,
                FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS tutor_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE
            );
            """
        )
        # Safe migration for pre-existing databases without xp_awarded
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(levels)").fetchall()}
        if "xp_awarded" not in cols:
            conn.execute("ALTER TABLE levels ADD COLUMN xp_awarded INTEGER DEFAULT 0")
            conn.execute("UPDATE levels SET xp_awarded = 1 WHERE is_completed = 1")


init_db()


# ==============================================================================
# CONFIG, AUTH, OTP & OAUTH
# ==============================================================================
def get_config(key: str, default: str = "") -> str:
    if st.session_state.get(key):
        return str(st.session_state[key]).strip()
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


def validate_password(password: str) -> tuple[bool, str]:
    if len(password) < 12:
        return False, "Password must be at least 12 characters long."
    if not re.search(r"[A-Z]", password):
        return False, "Password must include at least one uppercase letter."
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\\/~`';]", password):
        return False, "Password must include at least one special character."
    return True, ""


def is_valid_gmail(email: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9._%+-]+@gmail\.com$", email.strip().lower()))


def hash_secret(val: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", val.encode("utf-8"), bytes.fromhex(salt), 100_000).hex()
    return digest, salt


def verify_secret(val: str, expected_hash: str, salt: str) -> bool:
    check_hash, _ = hash_secret(val, salt)
    return hmac.compare_digest(check_hash, expected_hash)


def create_session_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    with get_conn() as conn:
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))
    return token


def get_user_by_session(token: str) -> dict | None:
    if not token:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT u.* FROM users u JOIN sessions s ON s.user_id = u.id WHERE s.token = ?",
            (token,),
        ).fetchone()
    return dict(row) if row else None


def delete_session_token(token: str):
    if token:
        with get_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def register_user(username: str, gmail: str, full_name: str, age: int, password: str) -> tuple[bool, str]:
    username, gmail = username.strip().lower(), gmail.strip().lower()
    if len(username) < 3 or not re.match(r"^[a-z0-9_]+$", username):
        return False, "Username must be at least 3 characters (letters, numbers, or underscores)."
    if not is_valid_gmail(gmail):
        return False, "Please enter a valid @gmail.com address."
    ok, msg = validate_password(password)
    if not ok:
        return False, msg

    pwd_hash, salt = hash_secret(password)
    try:
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO users (username, email, password_hash, salt, full_name, age, xp, streak_days, last_active_date)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)""",
                (username, gmail, pwd_hash, salt, full_name.strip(), int(age), date.today().isoformat()),
            )
        return True, "Account created. Please sign in."
    except sqlite3.IntegrityError:
        return False, "That username or Gmail address is already registered."


def authenticate_user(identifier: str, password: str) -> dict | None:
    ident = identifier.strip().lower()
    with get_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ? OR email = ?", (ident, ident)).fetchone()
    if not user or not user["password_hash"]:
        return None
    return dict(user) if verify_secret(password, user["password_hash"], user["salt"]) else None


def send_gmail_otp(recipient_gmail: str) -> tuple[bool, str]:
    gmail = recipient_gmail.strip().lower()
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM users WHERE email = ?", (gmail,)).fetchone():
            return False, "No account is registered with that Gmail address."

    sender = get_config("SMTP_GMAIL_USER")
    app_pwd = get_config("SMTP_GMAIL_APP_PASSWORD").replace(" ", "")
    if not sender or not app_pwd:
        return False, "Email delivery is not configured. Set SMTP_GMAIL_USER and SMTP_GMAIL_APP_PASSWORD in .env or Secrets."

    otp_code = f"{random.SystemRandom().randint(0, 999999):06d}"
    otp_hash, salt = hash_secret(otp_code)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO password_otps (email, otp_hash, salt, expires_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(email) DO UPDATE SET otp_hash=excluded.otp_hash, salt=excluded.salt, expires_at=excluded.expires_at""",
            (gmail, otp_hash, salt, int(time.time()) + 600),
        )

    from email.message import EmailMessage

    msg = EmailMessage()
    msg["Subject"] = f"{otp_code} is your QuestMap password reset code"
    msg["From"] = f"QuestMap <{sender}>"
    msg["To"] = gmail
    msg.set_content(f"Your 6-digit password reset code is: {otp_code}\n\nThis code expires in 10 minutes.")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=15) as srv:
            srv.login(sender, app_pwd)
            srv.send_message(msg)
        return True, f"A 6-digit code was sent to {gmail}."
    except Exception as exc:
        return False, f"Could not send email: {exc}"


def verify_otp_and_reset(recipient_gmail: str, otp_input: str, new_password: str) -> tuple[bool, str]:
    gmail = recipient_gmail.strip().lower()
    ok, msg = validate_password(new_password)
    if not ok:
        return False, msg

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM password_otps WHERE email = ?", (gmail,)).fetchone()
        if not row:
            return False, "Request a verification code first."
        if int(time.time()) > row["expires_at"]:
            conn.execute("DELETE FROM password_otps WHERE email = ?", (gmail,))
            return False, "That code has expired. Please request a new one."
        if not verify_secret(otp_input.strip(), row["otp_hash"], row["salt"]):
            return False, "Incorrect 6-digit code."
        new_hash, new_salt = hash_secret(new_password)
        conn.execute("UPDATE users SET password_hash = ?, salt = ? WHERE email = ?", (new_hash, new_salt, gmail))
        conn.execute("DELETE FROM password_otps WHERE email = ?", (gmail,))
    return True, "Password updated. You can now sign in."


def build_google_auth_url(state_val: str = "login") -> str | None:
    cid, ruri = get_config("GOOGLE_CLIENT_ID"), get_config("GOOGLE_REDIRECT_URI")
    if not (cid and ruri):
        return None
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": cid,
            "redirect_uri": ruri,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "offline",
            "prompt": "select_account",
            "state": state_val,
        }
    )


def handle_google_oauth_callback(code: str, state: str) -> tuple[str | None, str | None]:
    cid, csec, ruri = get_config("GOOGLE_CLIENT_ID"), get_config("GOOGLE_CLIENT_SECRET"), get_config("GOOGLE_REDIRECT_URI")
    if not (cid and csec and ruri):
        return None, "Google sign-in is not configured."

    try:
        tok_resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={"code": code, "client_id": cid, "client_secret": csec, "redirect_uri": ruri, "grant_type": "authorization_code"},
            timeout=15,
        )
        if tok_resp.status_code != 200:
            return None, "Google sign-in token exchange failed."
        access_token = tok_resp.json().get("access_token")
        info_resp = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if info_resp.status_code != 200:
            return None, "Could not retrieve your Google profile."
        g = info_resp.json()
    except requests.RequestException as exc:
        return None, f"Network error during Google sign-in: {exc}"

    g_sub, g_email = g.get("sub"), (g.get("email") or "").lower()
    g_name, g_pic = g.get("name") or g_email.split("@")[0], g.get("picture") or ""
    if not g_sub or not g_email:
        return None, "Incomplete profile returned by Google."

    if state.startswith("link:"):
        existing_sid = state.split("link:", 1)[1]
        current_user = get_user_by_session(existing_sid)
        if current_user:
            with get_conn() as conn:
                conflict = conn.execute("SELECT id FROM users WHERE google_sub = ? AND id != ?", (g_sub, current_user["id"])).fetchone()
                if conflict:
                    return existing_sid, "That Google account is already linked to another profile."
                conn.execute(
                    "UPDATE users SET google_sub = ?, google_email = ?, avatar_url = ? WHERE id = ?",
                    (g_sub, g_email, g_pic, current_user["id"]),
                )
            return existing_sid, f"Linked Google account ({g_email})."

    with get_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE google_sub = ? OR email = ?", (g_sub, g_email)).fetchone()
        if user:
            conn.execute(
                "UPDATE users SET google_sub = ?, google_email = ?, avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE id = ?",
                (g_sub, g_email, g_pic, user["id"]),
            )
            uid = user["id"]
        else:
            base = "".join(c for c in g_email.split("@")[0] if c.isalnum() or c == "_")[:16] or "learner"
            uname, suffix = base, 1
            while conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone():
                uname, suffix = f"{base}{suffix}", suffix + 1
            cur = conn.execute(
                """INSERT INTO users (username, email, google_sub, google_email, avatar_url, full_name, xp, streak_days, last_active_date)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)""",
                (uname, g_email, g_sub, g_email, g_pic, g_name, date.today().isoformat()),
            )
            uid = cur.lastrowid

    return create_session_token(uid), None


# ==============================================================================
# PROGRESSION & ROADMAP HELPERS
# ==============================================================================
def record_activity_and_xp(user_id: int, xp_earned: int = 0):
    today = date.today()
    today_str, yday_str = today.isoformat(), (today - timedelta(days=1)).isoformat()
    with get_conn() as conn:
        u = conn.execute("SELECT xp, streak_days, last_active_date FROM users WHERE id = ?", (user_id,)).fetchone()
        if not u:
            return
        last_str, streak = u["last_active_date"] or "", u["streak_days"] or 1
        new_streak = streak if last_str == today_str else (streak + 1 if last_str == yday_str else 1)
        conn.execute(
            "UPDATE users SET xp = ?, streak_days = ?, last_active_date = ? WHERE id = ?",
            ((u["xp"] or 0) + xp_earned, new_streak, today_str, user_id),
        )


def get_rank_info(xp: int) -> tuple[str, int]:
    for low, high, title in [
        (0, 300, "Explorer"),
        (300, 800, "Pathfinder"),
        (800, 1500, "Specialist"),
        (1500, 2500, "Architect"),
    ]:
        if low <= xp < high:
            return title, high
    return "Master", 2500


def get_user_maps(user_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM study_maps WHERE user_id = ? ORDER BY is_active DESC, id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]


def set_active_map(user_id: int, map_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE study_maps SET is_active = 0 WHERE user_id = ?", (user_id,))
        conn.execute("UPDATE study_maps SET is_active = 1 WHERE id = ? AND user_id = ?", (map_id, user_id))


def delete_map_by_id(user_id: int, map_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM study_maps WHERE id = ? AND user_id = ?", (map_id, user_id))
        rem = conn.execute("SELECT id FROM study_maps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        if rem:
            conn.execute("UPDATE study_maps SET is_active = 1 WHERE id = ?", (rem["id"],))


def get_active_map_and_levels(user_id: int) -> tuple[dict | None, list[dict]]:
    with get_conn() as conn:
        smap = conn.execute(
            "SELECT * FROM study_maps WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone() or conn.execute(
            "SELECT * FROM study_maps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
        if not smap:
            return None, []
        levels = conn.execute("SELECT * FROM levels WHERE map_id = ? ORDER BY level_number ASC", (smap["id"],)).fetchall()
    return dict(smap), [dict(l) for l in levels]


def is_level_unlocked(levels: list[dict], level_number: int) -> bool:
    if level_number == 1:
        return True
    prev = next((l for l in levels if l["level_number"] == level_number - 1), None)
    return bool(prev and prev["is_completed"] == 1)


def get_landmark_assignments(n: int) -> list[tuple[float, float, str]]:
    total = len(MAP_LANDMARKS)
    if n >= total:
        return MAP_LANDMARKS[:n]
    if n <= 1:
        return [MAP_LANDMARKS[0]]
    idxs = [round(i * (total - 1) / (n - 1)) for i in range(n)]
    return [MAP_LANDMARKS[i] for i in idxs]


# ==============================================================================
# CURRICULUM GENERATION SERVICE (GROQ)
# ==============================================================================
class LevelOutline(BaseModel):
    level_number: int
    title: str
    short_description: str = Field(description="2 concise sentences previewing the topics covered.")


class RoadmapPlan(BaseModel):
    levels: List[LevelOutline] = Field(min_length=7, max_length=10)


class StudyNotesOnly(BaseModel):
    study_content: str = Field(
        description="Structured Markdown study guide with headings, bullet points, practical examples, and a quick summary."
    )


class QuizItem(BaseModel):
    question_text: str
    option_a: str
    option_b: str
    option_c: str
    option_d: str
    correct_option: Literal["A", "B", "C", "D"]
    explanation: str


class FlashcardItem(BaseModel):
    front_text: str
    back_text: str


class AssessmentOnly(BaseModel):
    flashcards: List[FlashcardItem] = Field(min_length=8, max_length=10)
    questions: List[QuizItem] = Field(min_length=16, max_length=18)


MODEL_CHOICES = [
    "Auto (Recommended)",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "qwen/qwen3.6-27b",
    "qwen/qwen3.8-27b",
]


@st.cache_resource(show_spinner=False)
def _build_client(api_key: str) -> OpenAI:
    return OpenAI(base_url="https://api.groq.com/openai/v1", api_key=api_key)


def get_client() -> OpenAI:
    api_key = get_config("GROQ_API_KEY")
    if not api_key:
        raise ValueError("Missing API key. Add GROQ_API_KEY in the sidebar Settings panel or .env file.")
    return _build_client(api_key)


def get_model_list() -> list[str]:
    choice = st.session_state.get("selected_model", MODEL_CHOICES[0])
    defaults = MODEL_CHOICES[1:]
    return [choice] + [m for m in defaults if m != choice] if choice in defaults else defaults


def call_structured(prompt: str, schema_cls):
    client = get_client()
    sys_msg = (
        "You are an expert curriculum designer. Output ONLY a valid JSON object matching this schema:\n"
        f"{schema_cls.model_json_schema()}"
    )
    errors = []
    for model_name in get_model_list():
        for attempt in range(2):
            try:
                kwargs = {
                    "model": model_name,
                    "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.3,
                }
                if "gpt-oss" in model_name:
                    kwargs["reasoning_effort"] = "low"
                resp = client.chat.completions.create(**kwargs)
                return schema_cls.model_validate_json(resp.choices[0].message.content)
            except Exception as exc:
                err_str = str(exc)
                if "reasoning_effort" in err_str:
                    kwargs.pop("reasoning_effort", None)
                    try:
                        resp = client.chat.completions.create(**kwargs)
                        return schema_cls.model_validate_json(resp.choices[0].message.content)
                    except Exception as retry_exc:
                        err_str = str(retry_exc)
                errors.append(f"{model_name}: {err_str[:120]}")
                if ("429" in err_str or "503" in err_str) and attempt == 0:
                    time.sleep(1.0)
                    continue
                break
    raise RuntimeError("Could not reach content service:\n" + "\n".join(errors))


def generate_and_save_roadmap(user_id: int, full_name: str, age: int, goal: str, current_level: str, timeline: str) -> bool:
    cache_key = hashlib.sha256(f"{goal.strip().lower()}::{current_level.lower()}".encode()).hexdigest()[:24]
    with get_conn() as conn:
        cached = conn.execute("SELECT roadmap_json FROM syllabus_cache WHERE cache_key = ?", (cache_key,)).fetchone()

    if cached:
        plan = RoadmapPlan.model_validate_json(cached["roadmap_json"])
    else:
        prompt = (
            f"Design a structured learning roadmap for:\n"
            f"- Target Goal: {goal}\n- Current Level: {current_level}\n- Timeline: {timeline}\n\n"
            "Create 8 to 10 progressive stages from fundamentals (Level 1) to mastery (Final Level)."
        )
        plan = call_structured(prompt, RoadmapPlan)
        with get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO syllabus_cache (cache_key, goal, current_level, roadmap_json) VALUES (?, ?, ?, ?)",
                (cache_key, goal.strip(), current_level, plan.model_dump_json()),
            )

    with get_conn() as conn:
        conn.execute("UPDATE users SET full_name = ?, age = ? WHERE id = ?", (full_name.strip(), int(age), user_id))
        conn.execute("UPDATE study_maps SET is_active = 0 WHERE user_id = ?", (user_id,))
        cur = conn.execute(
            "INSERT INTO study_maps (user_id, goal, current_level, timeline, is_active) VALUES (?, ?, ?, ?, 1)",
            (user_id, goal.strip(), current_level, timeline.strip()),
        )
        map_id = cur.lastrowid
        for idx, lvl in enumerate(plan.levels, start=1):
            conn.execute(
                "INSERT INTO levels (map_id, level_number, title, short_description) VALUES (?, ?, ?, ?)",
                (map_id, idx, lvl.title, lvl.short_description),
            )
    record_activity_and_xp(user_id, xp_earned=50)
    return bool(cached)


def ensure_stage_notes(level: dict, goal: str, current_level: str) -> str:
    if level["is_content_generated"] == 1 and level["study_content"]:
        return level["study_content"]
    prompt = (
        f"Write a clear, well-organized Markdown study guide for Stage {level['level_number']}: '{level['title']}' "
        f"(Goal: {goal}, Level: {current_level}). Topics: {level['short_description']}. "
        "Include clean headings, concise explanations, 1–2 concrete practical examples, and a brief summary."
    )
    res = call_structured(prompt, StudyNotesOnly)
    with get_conn() as conn:
        conn.execute("UPDATE levels SET study_content = ?, is_content_generated = 1 WHERE id = ?", (res.study_content, level["id"]))
    return res.study_content


def ensure_stage_assessment(level: dict, goal: str, current_level: str) -> tuple[list[dict], list[dict]]:
    with get_conn() as conn:
        qs = conn.execute("SELECT * FROM quiz_questions WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
        cards = conn.execute("SELECT * FROM flashcards WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
    if len(qs) >= 15 and len(cards) >= 6:
        return [dict(c) for c in cards], [dict(q) for q in qs]

    prompt = (
        f"For Stage {level['level_number']}: '{level['title']}' (Goal: {goal}, Level: {current_level}, "
        f"Topics: {level['short_description']}), generate:\n"
        "1. 8 active-recall flashcards (front_text and concise back_text).\n"
        "2. 16 to 18 multiple-choice questions (option_a..option_d, correct_option A/B/C/D, 1-sentence explanation)."
    )
    res = call_structured(prompt, AssessmentOnly)
    with get_conn() as conn:
        conn.execute("DELETE FROM flashcards WHERE level_id = ?", (level["id"],))
        conn.executemany(
            "INSERT INTO flashcards (level_id, front_text, back_text) VALUES (?, ?, ?)",
            [(level["id"], c.front_text, c.back_text) for c in res.flashcards],
        )
        conn.execute("DELETE FROM quiz_questions WHERE level_id = ?", (level["id"],))
        conn.executemany(
            """INSERT INTO quiz_questions
               (level_id, question_text, option_a, option_b, option_c, option_d, correct_option, explanation)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(level["id"], q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, q.correct_option, q.explanation) for q in res.questions],
        )
        qs = conn.execute("SELECT * FROM quiz_questions WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
        cards = conn.execute("SELECT * FROM flashcards WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
    return [dict(c) for c in cards], [dict(q) for q in qs]


def ask_study_tutor(level: dict, goal: str, question: str) -> str:
    client = get_client()
    prompt = (
        f"You are a concise, knowledgeable tutor helping a student with '{goal}', "
        f"Stage {level['level_number']}: {level['title']}.\n"
        f"Context: {level['study_content'][:2500]}\n\nQuestion: {question}\n"
        "Answer clearly with one practical example."
    )
    for model_name in get_model_list():
        try:
            kwargs = {"model": model_name, "messages": [{"role": "user", "content": prompt}], "temperature": 0.4}
            if "gpt-oss" in model_name:
                kwargs["reasoning_effort"] = "low"
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content
        except Exception:
            continue
    return "The tutor is temporarily unavailable. Please try again in a moment."


# ==============================================================================
# ILLUSTRATED INTERACTIVE ARCHIPELAGO QUEST MAP
# ==============================================================================
def build_quest_map_figure(levels: list[dict], selected_level_num: int) -> go.Figure:
    img_uri = load_map_data_uri()
    coords = get_landmark_assignments(len(levels))

    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]

    fig = go.Figure()

    if img_uri:
        fig.add_layout_image(
            dict(
                source=img_uri,
                xref="x",
                yref="y",
                x=0,
                y=100,
                sizex=100,
                sizey=100,
                sizing="stretch",
                opacity=1.0,
                layer="below",
            )
        )

    # Upcoming dashed parchment trail underneath all nodes
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines",
            line=dict(color="rgba(255, 248, 224, 0.85)", width=3.5, dash="dot", shape="spline", smoothing=0.65),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    # Completed path highlight segments
    done_idx = 0
    for i, lvl in enumerate(levels):
        if lvl["is_completed"] == 1:
            done_idx = i + 1
        else:
            break
    if done_idx >= 1 and len(levels) > 1:
        end = min(done_idx, len(levels) - 1)
        fig.add_trace(
            go.Scatter(
                x=xs[: end + 1],
                y=ys[: end + 1],
                mode="lines",
                line=dict(color="#E6A13E", width=5, shape="spline", smoothing=0.65),
                hoverinfo="skip",
                showlegend=False,
            )
        )

    # Active halo ring
    active_i = next((i for i, l in enumerate(levels) if l["level_number"] == selected_level_num), 0)
    fig.add_trace(
        go.Scatter(
            x=[xs[active_i]],
            y=[ys[active_i]],
            mode="markers",
            marker=dict(size=52, color="rgba(196, 123, 43, 0.28)", line=dict(color="rgba(255, 243, 214, 0.9)", width=2)),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    # Soft shadow halo behind pins for figure-ground contrast on painted terrain
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=[y - 0.5 for y in ys],
            mode="markers",
            marker=dict(size=36, color="rgba(18, 28, 32, 0.36)"),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    # Clickable stage medallions (single trace => clean point selection)
    pin_colors, line_colors, line_widths, sizes, labels, hovers = [], [], [], [], [], []
    for i, lvl in enumerate(levels):
        unlocked = is_level_unlocked(levels, lvl["level_number"])
        done = lvl["is_completed"] == 1
        is_sel = lvl["level_number"] == selected_level_num
        region = coords[i][2]

        if is_sel:
            pin_colors.append(C_AMBER)
            line_colors.append("#FFFFFF")
            line_widths.append(3.5)
            sizes.append(34)
            status = "Current stage"
        elif done:
            pin_colors.append(C_EMERALD)
            line_colors.append("#FFFFFF")
            line_widths.append(2.8)
            sizes.append(30)
            status = f"Cleared · {lvl['best_quiz_score']:.0f}%"
        elif unlocked:
            pin_colors.append(C_TEAL)
            line_colors.append("#FFFFFF")
            line_widths.append(2.8)
            sizes.append(30)
            status = "Available · Click to open"
        else:
            pin_colors.append("#5A686B")
            line_colors.append("rgba(255,255,255,0.7)")
            line_widths.append(2)
            sizes.append(26)
            status = f"Locked · Pass stage {lvl['level_number'] - 1} first"

        labels.append(str(lvl["level_number"]))
        hovers.append(
            f"<b style='font-size:13px;color:{C_INK};'>Stage {lvl['level_number']}: {esc(lvl['title'])}</b><br>"
            f"<span style='font-size:11px;color:{C_MUTED};'>{esc(region)} · {status}</span><br>"
            f"<span style='font-size:11px;color:{C_INK};'>{esc(lvl['short_description'][:110])}</span>"
        )

    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="markers+text",
            marker=dict(size=sizes, color=pin_colors, line=dict(color=line_colors, width=line_widths), opacity=1.0),
            text=labels,
            textposition="middle center",
            textfont=dict(family="Plus Jakarta Sans, sans-serif", size=13, color="#FFFFFF"),
            customdata=[lvl["level_number"] for lvl in levels],
            hovertext=hovers,
            hoverinfo="text",
            showlegend=False,
            selected=dict(marker=dict(opacity=1.0)),
            unselected=dict(marker=dict(opacity=1.0)),
        )
    )

    # Compact name tag for the active stage pill directly below/above its pin
    tag_y = ys[active_i] - 9.5 if ys[active_i] > 28 else ys[active_i] + 9.5
    active_title = levels[active_i]["title"]
    if len(active_title) > 38:
        active_title = active_title[:37].rstrip() + "…"
    fig.add_annotation(
        x=xs[active_i],
        y=tag_y,
        text=f"<b>{esc(active_title)}</b>",
        showarrow=False,
        font=dict(family="Plus Jakarta Sans, sans-serif", size=12, color=C_INK),
        bgcolor="rgba(255, 255, 255, 0.95)",
        bordercolor=C_AMBER,
        borderwidth=1.5,
        borderpad=5,
        xanchor="center" if 15 < xs[active_i] < 85 else ("left" if xs[active_i] <= 15 else "right"),
    )

    fig.update_layout(
        xaxis=dict(range=[0, 100], visible=False, fixedrange=True),
        yaxis=dict(range=[0, 100], visible=False, fixedrange=True),
        margin=dict(l=0, r=0, t=0, b=0, pad=0),
        paper_bgcolor="rgba(35,87,121,0)",
        plot_bgcolor="#235779",
        height=495,
        clickmode="event+select",
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor=C_BORDER, font=dict(family="Plus Jakarta Sans, sans-serif", color=C_INK, size=12)),
    )
    return fig


# ==============================================================================
# AUTHENTICATION VIEWS
# ==============================================================================
def render_auth_page():
    st.session_state.setdefault("auth_screen", "login")
    flash = st.session_state.pop("auth_flash", None)

    st.markdown(
        '<div class="brand-mark" style="margin-bottom:18px;">🧭 QuestMap</div>',
        unsafe_allow_html=True,
    )

    col_form, col_art = st.columns([1.0, 1.35], gap="large")

    with col_form:
        if flash:
            st.success(flash)

        screen = st.session_state["auth_screen"]
        with st.container(border=True):
            if screen == "login":
                st.markdown("## Sign in")
                st.caption("Pick up your study path where you left off.")

                google_url = build_google_auth_url("login")
                if google_url:
                    st.markdown(
                        f'<a href="{esc(google_url)}" target="_self" class="google-btn">'
                        '<img src="https://www.gstatic.com/firebasejs/ui/2.0.0/images/auth/google.svg" width="16" height="16" alt="">'
                        '<span>Continue with Google</span></a>'
                        f'<div style="text-align:center;color:{C_MUTED};font-size:0.74rem;margin:12px 0;">OR</div>',
                        unsafe_allow_html=True,
                    )

                with st.form("login_form"):
                    ident = st.text_input("Username or Gmail", placeholder="you@gmail.com")
                    pwd = st.text_input("Password", type="password", placeholder="Enter password")
                    if st.form_submit_button("Sign in", width="stretch", type="primary"):
                        user = authenticate_user(ident, pwd)
                        if user:
                            st.query_params["sid"] = create_session_token(user["id"])
                            st.session_state["nav_page"] = "Learning Map"
                            st.rerun()
                        st.error("Invalid username, Gmail, or password.")

                b1, b2 = st.columns(2)
                if b1.button("Create account", width="stretch"):
                    st.session_state["auth_screen"] = "signup"
                    st.rerun()
                if b2.button("Forgot password?", width="stretch"):
                    st.session_state["auth_screen"] = "reset"
                    st.rerun()

            elif screen == "signup":
                if st.button("← Back to sign in"):
                    st.session_state["auth_screen"] = "login"
                    st.rerun()
                st.markdown("## Create account")
                with st.form("signup_form"):
                    c1, c2 = st.columns([2, 1])
                    s_name = c1.text_input("Full name", placeholder="Alex Rivera")
                    s_age = c2.number_input("Age", min_value=8, max_value=100, value=20)
                    s_user = st.text_input("Username", placeholder="alex_r")
                    s_gmail = st.text_input("Gmail address", placeholder="alex@gmail.com")
                    s_pass = st.text_input("Password (12+ chars, 1 uppercase, 1 symbol)", type="password")
                    s_pass2 = st.text_input("Confirm password", type="password")
                    if st.form_submit_button("Create account", width="stretch", type="primary"):
                        if not s_name.strip():
                            st.error("Please enter your name.")
                        elif s_pass != s_pass2:
                            st.error("Passwords do not match.")
                        else:
                            ok, msg = register_user(s_user, s_gmail, s_name, s_age, s_pass)
                            if ok:
                                st.session_state["auth_flash"] = msg
                                st.session_state["auth_screen"] = "login"
                                st.rerun()
                            st.error(msg)

            elif screen == "reset":
                if st.button("← Back to sign in"):
                    st.session_state["auth_screen"] = "login"
                    st.rerun()
                st.markdown("## Reset password")
                st.caption("We'll email a 6-digit verification code to your registered Gmail.")
                with st.form("send_otp_form"):
                    otp_gmail = st.text_input("Registered Gmail", value=st.session_state.get("otp_target_gmail", ""))
                    if st.form_submit_button("Send verification code", width="stretch"):
                        if not is_valid_gmail(otp_gmail):
                            st.error("Enter a valid @gmail.com address.")
                        else:
                            ok, msg = send_gmail_otp(otp_gmail)
                            if ok:
                                st.session_state["otp_target_gmail"] = otp_gmail.strip().lower()
                                st.success(msg)
                            else:
                                st.error(msg)

                with st.form("verify_otp_form"):
                    v_gmail = st.text_input("Gmail", value=st.session_state.get("otp_target_gmail", ""))
                    v_otp = st.text_input("6-digit code", max_chars=6)
                    v_new = st.text_input("New password (12+ chars, 1 uppercase, 1 symbol)", type="password")
                    v_conf = st.text_input("Confirm new password", type="password")
                    if st.form_submit_button("Update password", width="stretch", type="primary"):
                        if v_new != v_conf:
                            st.error("Passwords do not match.")
                        else:
                            ok, msg = verify_otp_and_reset(v_gmail, v_otp, v_new)
                            if ok:
                                st.session_state["auth_flash"] = msg
                                st.session_state["auth_screen"] = "login"
                                st.rerun()
                            st.error(msg)

    with col_art:
        img_uri = load_map_data_uri()
        if img_uri:
            st.markdown(
                f'<div class="map-frame"><img src="{img_uri}" alt="Illustrated learning path archipelago map"></div>',
                unsafe_allow_html=True,
            )
        st.markdown(
            f'<h3 style="margin:18px 0 6px;font-size:1.35rem;">Turn any subject into a structured journey.</h3>'
            f'<p style="color:{C_MUTED};font-size:0.93rem;line-height:1.55;margin:0;">'
            'Break complex exams and skills into clear milestones, study concise guides, practice with flashcards and quizzes, and track mastery across every stage.'
            '</p>',
            unsafe_allow_html=True,
        )

    render_footer()


def render_footer():
    st.markdown(
        '<div class="site-footer"><span>© 2026 QuestMap</span><span>Personal Learning Workspace</span></div>',
        unsafe_allow_html=True,
    )


# ==============================================================================
# SIDEBAR NAVIGATION
# ==============================================================================
def render_sidebar(user: dict, user_maps: list[dict], active_map: dict | None, session_token: str):
    rank_title, _ = get_rank_info(user["xp"] or 0)
    display_name = user["full_name"] or user["username"]

    with st.sidebar:
        st.markdown('<div class="brand-mark" style="margin-bottom:14px;">🧭 QuestMap</div>', unsafe_allow_html=True)

        avatar_html = (
            f'<img src="{esc(user["avatar_url"])}" class="avatar-circle" alt="">'
            if user.get("avatar_url")
            else f'<div class="avatar-circle">{esc(display_name[0].upper())}</div>'
        )
        st.markdown(
            f'<div class="sidebar-profile">{avatar_html}'
            f'<div><div style="font-weight:700;font-size:0.92rem;color:{C_INK};">{esc(display_name)}</div>'
            f'<div style="font-size:0.78rem;color:{C_MUTED};">{rank_title} · {user["xp"] or 0} XP · {user["streak_days"] or 1}d streak</div>'
            '</div></div>',
            unsafe_allow_html=True,
        )

        cur_nav = st.session_state.get("nav_page", "Learning Map")
        for label, key in [("Learning Map", "Learning Map"), ("Progress & Export", "Analytics"), ("Account", "Account")]:
            if st.button(label, width="stretch", type="primary" if cur_nav == key else "secondary", key=f"nav_{key}"):
                st.session_state["nav_page"] = key
                st.session_state["creating_new_map"] = False
                st.rerun()

        st.markdown("---")
        st.caption("ROADMAPS")
        if user_maps:
            map_options = {m["id"]: m["goal"] for m in user_maps}
            ids = list(map_options.keys())
            current_id = active_map["id"] if active_map and active_map["id"] in ids else ids[0]
            picked_id = st.selectbox(
                "Active Roadmap",
                options=ids,
                format_func=lambda mid: map_options[mid],
                index=ids.index(current_id),
                label_visibility="collapsed",
            )
            if active_map and picked_id != active_map["id"]:
                set_active_map(user["id"], picked_id)
                st.session_state["selected_level"] = None
                st.session_state["creating_new_map"] = False
                st.session_state["confirm_del_map"] = False
                st.rerun()

            c_new, c_del = st.columns(2)
            if c_new.button("New plan", width="stretch"):
                st.session_state["creating_new_map"] = True
                st.session_state["nav_page"] = "Learning Map"
                st.rerun()
            if c_del.button("Delete", width="stretch"):
                st.session_state["confirm_del_map"] = True

            if st.session_state.get("confirm_del_map") and active_map:
                st.warning(f"Delete '{active_map['goal']}'?")
                y_c, n_c = st.columns(2)
                if y_c.button("Confirm", width="stretch"):
                    delete_map_by_id(user["id"], active_map["id"])
                    st.session_state["confirm_del_map"] = False
                    st.session_state["selected_level"] = None
                    st.rerun()
                if n_c.button("Cancel", width="stretch"):
                    st.session_state["confirm_del_map"] = False
                    st.rerun()
        else:
            st.caption("No study plans yet.")

        st.markdown("---")
        with st.expander("Settings", expanded=not bool(get_config("GROQ_API_KEY"))):
            st.selectbox("Model", options=MODEL_CHOICES, key="selected_model")
            if not get_config("GROQ_API_KEY"):
                key_in = st.text_input("Groq API Key", type="password", placeholder="gsk_...")
                if key_in:
                    st.session_state["GROQ_API_KEY"] = key_in
                    st.rerun()
            else:
                st.caption("API key configured.")

        if st.button("Sign out", width="stretch"):
            delete_session_token(session_token)
            st.query_params.clear()
            st.session_state.clear()
            st.rerun()


# ==============================================================================
# CREATE ROADMAP VIEW
# ==============================================================================
def render_create_map_view(user: dict, has_existing_maps: bool):
    st.markdown(
        '<div class="page-header"><div>'
        '<h1 style="margin:0;font-size:1.9rem;">New learning path</h1>'
        '<p class="page-subtitle">Define your goal and current level to lay out a step-by-step roadmap.</p>'
        '</div></div>',
        unsafe_allow_html=True,
    )
    if has_existing_maps and st.button("← Back to map"):
        st.session_state["creating_new_map"] = False
        st.rerun()

    col_l, col_m, col_r = st.columns([0.4, 2.2, 0.4])
    with col_m:
        with st.container(border=True):
            with st.form("create_map_form"):
                c1, c2 = st.columns([2, 1])
                full_name = c1.text_input("Your name", value=user["full_name"] or "")
                age = c2.number_input("Age", min_value=8, max_value=100, value=user["age"] or 20)
                goal = st.text_input("Subject, exam, or skill", placeholder="e.g. Cisco CCNA 200-301, Python DSA, System Design")
                c3, c4 = st.columns(2)
                current_level = c3.selectbox("Current level", ["Beginner", "Intermediate", "Advanced"])
                timeline = c4.text_input("Target timeline", placeholder="e.g. 6 weeks, 45 days")

                if st.form_submit_button("Create learning path (+50 XP)", width="stretch", type="primary"):
                    if not full_name.strip() or not goal.strip() or not timeline.strip():
                        st.error("Please fill in your name, goal, and timeline.")
                    else:
                        with st.spinner("Building your learning path…"):
                            try:
                                from_cache = generate_and_save_roadmap(user["id"], full_name, age, goal, current_level, timeline)
                                st.session_state["creating_new_map"] = False
                                st.session_state["selected_level"] = 1
                                st.toast("Loaded roadmap from cache." if from_cache else "Your new roadmap is ready.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Could not create roadmap: {exc}")
    render_footer()


# ==============================================================================
# MAIN MAP & STAGE WORKSPACE
# ==============================================================================
def render_learning_map_view(user: dict, study_map: dict, levels: list[dict]):
    done_count = sum(1 for l in levels if l["is_completed"] == 1)
    total_count = len(levels)
    pct = int((done_count / total_count) * 100) if total_count else 0

    st.markdown(
        f'<div class="page-header">'
        f'<div style="flex:1;min-width:260px;">'
        f'<h1 style="margin:0;font-size:1.9rem;">{esc(study_map["goal"])}</h1>'
        f'<p class="page-subtitle">{esc(study_map["current_level"])} · {esc(study_map["timeline"])} · {done_count} of {total_count} milestones cleared ({pct}%)</p>'
        f'<div class="progress-track"><div class="progress-fill" style="width:{pct}%;"></div></div>'
        f'</div>'
        f'<div class="stat-chip"><span>XP <strong>{user["xp"] or 0}</strong></span>'
        f'<span>Streak <strong>{user["streak_days"] or 1}d</strong></span></div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if st.session_state.get("selected_level") is None:
        st.session_state["selected_level"] = next((l["level_number"] for l in levels if l["is_completed"] == 0), 1)
    selected_num = st.session_state["selected_level"]
    if not is_level_unlocked(levels, selected_num):
        selected_num = 1
        st.session_state["selected_level"] = 1

    # Illustrated Interactive Archipelago Map
    fig = build_quest_map_figure(levels, selected_num)
    map_event = st.plotly_chart(
        fig,
        width="stretch",
        theme=None,
        on_select="rerun",
        selection_mode=("points",),
        config={"displayModeBar": False, "scrollZoom": False, "doubleClick": False},
        key=f"qmap_{study_map['id']}",
    )

    if map_event and getattr(map_event, "selection", None) and map_event.selection.get("points"):
        pt = map_event.selection["points"][0]
        raw_cd = pt.get("customdata")
        if raw_cd is not None:
            clicked_lvl = int(raw_cd[0] if isinstance(raw_cd, list) else raw_cd)
            click_sig = f"{study_map['id']}:{clicked_lvl}"
            if st.session_state.get("_last_map_click") != click_sig:
                st.session_state["_last_map_click"] = click_sig
                if clicked_lvl != selected_num and is_level_unlocked(levels, clicked_lvl):
                    st.session_state["selected_level"] = clicked_lvl
                    st.rerun()
                elif not is_level_unlocked(levels, clicked_lvl):
                    st.toast(f"Stage {clicked_lvl} is locked. Pass stage {clicked_lvl - 1} with 70%+ first.")

    st.markdown(
        f'<div class="map-legend">'
        f'<span><span class="legend-dot" style="background:{C_EMERALD};"></span>Cleared</span>'
        f'<span><span class="legend-dot" style="background:{C_AMBER};"></span>Selected</span>'
        f'<span><span class="legend-dot" style="background:{C_TEAL};"></span>Available</span>'
        f'<span><span class="legend-dot" style="background:#5A686B;"></span>Locked</span>'
        f'<span style="margin-left:auto;">Click a map marker or stage button below</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # Compact horizontal stage switcher
    btn_cols = st.columns(len(levels))
    for i, lvl in enumerate(levels):
        unlocked = is_level_unlocked(levels, lvl["level_number"])
        is_sel = lvl["level_number"] == selected_num
        prefix = "✓ " if lvl["is_completed"] == 1 else ""
        if btn_cols[i].button(
            f"{prefix}{lvl['level_number']}",
            key=f"pill_{study_map['id']}_{lvl['level_number']}",
            disabled=not unlocked,
            type="primary" if is_sel else "secondary",
            help=f"Stage {lvl['level_number']}: {lvl['title']}",
            width="stretch",
        ):
            st.session_state["selected_level"] = lvl["level_number"]
            st.rerun()

    with st.expander("All milestones & overview", expanded=False):
        cols = st.columns(2)
        for idx, lvl in enumerate(levels):
            unlocked = is_level_unlocked(levels, lvl["level_number"])
            completed = lvl["is_completed"] == 1
            cls = "done" if completed else ("" if unlocked else "locked")
            st_lbl = f"<span class='status-label' style='color:{C_EMERALD};'>Cleared</span>" if completed else (
                f"<span class='status-label' style='color:{C_TEAL};'>Open</span>" if unlocked else f"<span class='status-label' style='color:{C_MUTED};'>Locked</span>"
            )
            with cols[idx % 2]:
                st.markdown(
                    f'<div class="stage-card {cls}">'
                    f'<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">'
                    f'<strong>{lvl["level_number"]}. {esc(lvl["title"])}</strong>{st_lbl}</div>'
                    f'<p style="margin:5px 0 0;font-size:0.84rem;color:{C_MUTED};">{esc(lvl["short_description"])}</p></div>',
                    unsafe_allow_html=True,
                )

    st.markdown("---")
    active_lvl = next((l for l in levels if l["level_number"] == selected_num), levels[0])
    st.markdown(f"## Stage {active_lvl['level_number']}: {active_lvl['title']}")
    st.caption(active_lvl["short_description"])

    with st.spinner("Loading study guide…"):
        try:
            study_notes = ensure_stage_notes(active_lvl, study_map["goal"], study_map["current_level"])
            active_lvl["study_content"] = study_notes
        except Exception as exc:
            st.error(f"Could not load study guide: {exc}")
            return

    tab_notes, tab_cards, tab_quiz, tab_tutor = st.tabs(
        ["Study Guide", "Flashcards", "Quiz", "Study Tutor"]
    )

    with tab_notes:
        dl1, dl2 = st.columns([3.5, 1])
        dl1.caption("Saved locally for fast access offline.")
        dl2.download_button(
            "Download (.md)",
            data=f"# Stage {active_lvl['level_number']}: {active_lvl['title']}\n\n{study_notes}",
            file_name=f"Stage_{active_lvl['level_number']}_{re.sub(r'[^A-Za-z0-9]+', '_', active_lvl['title'][:24])}.md",
            mime="text/markdown",
            width="stretch",
        )
        with st.container(border=True):
            st.markdown(study_notes)

    # Load flashcards & quiz once per stage render
    flashcards, questions, assess_err = [], [], None
    with st.spinner("Preparing flashcards and quiz…"):
        try:
            flashcards, questions = ensure_stage_assessment(active_lvl, study_map["goal"], study_map["current_level"])
        except Exception as exc:
            assess_err = str(exc)

    with tab_cards:
        if flashcards:
            idx_k, flip_k = f"fc_idx_{active_lvl['id']}", f"fc_flip_{active_lvl['id']}"
            st.session_state.setdefault(idx_k, 0)
            st.session_state.setdefault(flip_k, False)
            cur_idx = st.session_state[idx_k] % len(flashcards)
            card = flashcards[cur_idx]
            is_flipped = st.session_state[flip_k]

            st.markdown(
                f'<div class="flashcard {"answer" if is_flipped else ""}">'
                f'<div class="flashcard-meta">Card {cur_idx + 1} of {len(flashcards)} · {"Answer" if is_flipped else "Prompt"}</div>'
                f'<div class="flashcard-text">{esc(card["back_text"] if is_flipped else card["front_text"])}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            b1, b2, b3 = st.columns([1, 1.3, 1])
            if b1.button("Previous", key=f"prev_fc_{active_lvl['id']}", width="stretch"):
                st.session_state[idx_k] = (cur_idx - 1) % len(flashcards)
                st.session_state[flip_k] = False
                st.rerun()
            if b2.button("Show prompt" if is_flipped else "Reveal answer", key=f"flip_fc_{active_lvl['id']}", type="primary", width="stretch"):
                st.session_state[flip_k] = not is_flipped
                st.rerun()
            if b3.button("Next", key=f"next_fc_{active_lvl['id']}", width="stretch"):
                st.session_state[idx_k] = (cur_idx + 1) % len(flashcards)
                st.session_state[flip_k] = False
                st.rerun()
        else:
            st.info(assess_err or "Flashcards are not available for this stage yet.")

    with tab_quiz:
        if questions:
            missed_qs = [q for q in questions if q["last_missed"] == 1]
            m1, m2, m3 = st.columns([1.6, 1.1, 0.9])
            mode_opts = ["Full quiz", f"Retry missed ({len(missed_qs)})"]
            quiz_mode = m1.radio("Mode", mode_opts, horizontal=True, key=f"qmode_{active_lvl['id']}", label_visibility="collapsed")
            use_timer = m2.checkbox("15-minute timer", key=f"timer_{active_lvl['id']}")
            m3.markdown(
                f"<div style='text-align:right;font-size:0.85rem;color:{C_MUTED};padding-top:4px;'>Best score: <strong style='color:{C_INK};'>{active_lvl['best_quiz_score']:.0f}%</strong></div>",
                unsafe_allow_html=True,
            )

            t_key = f"q_start_{active_lvl['id']}"
            prev_timer_key = f"q_timer_on_{active_lvl['id']}"
            if use_timer and not st.session_state.get(prev_timer_key):
                st.session_state[t_key] = time.time()
            st.session_state[prev_timer_key] = use_timer
            st.session_state.setdefault(t_key, time.time())

            is_retry = quiz_mode.startswith("Retry")
            if is_retry and not missed_qs:
                st.info("No missed questions to retry yet. Showing the full quiz instead.")
            active_qs = missed_qs if (is_retry and missed_qs) else questions

            if use_timer:
                rem = max(0, 900 - int(time.time() - st.session_state[t_key]))
                st.caption(f"Time remaining: **{rem // 60:02d}:{rem % 60:02d}**")

            with st.form(f"quiz_{active_lvl['id']}"):
                user_ans = {}
                for i, q in enumerate(active_qs, 1):
                    st.markdown(f"**{i}. {q['question_text']}**")
                    opts = {k: f"{k}. {q['option_' + k.lower()]}" for k in ("A", "B", "C", "D")}
                    user_ans[q["id"]] = st.radio(
                        f"Q{i}",
                        list(opts.keys()),
                        format_func=lambda k, m=opts: m[k],
                        index=None,
                        key=f"ans_{active_lvl['id']}_{q['id']}",
                        label_visibility="collapsed",
                    )
                    if i < len(active_qs):
                        st.markdown(f"<hr style='border:none;border-top:1px solid {C_BORDER};margin:10px 0;'>", unsafe_allow_html=True)
                submitted = st.form_submit_button("Submit answers", width="stretch", type="primary")

            if submitted:
                unans = sum(1 for v in user_ans.values() if v is None)
                if unans > 0:
                    st.warning(f"Please answer all {len(active_qs)} questions ({unans} left).")
                else:
                    dur = int(time.time() - st.session_state.get(t_key, time.time()))
                    st.session_state[t_key] = time.time()
                    hits, rows = 0, []
                    with get_conn() as conn:
                        for i, q in enumerate(active_qs, 1):
                            pick = user_ans[q["id"]]
                            ok = pick == q["correct_option"]
                            hits += int(ok)
                            conn.execute("UPDATE quiz_questions SET last_missed = ? WHERE id = ?", (0 if ok else 1, q["id"]))
                            rows.append((i, q, pick, ok))
                        score = round((hits / len(active_qs)) * 100.0, 1)
                        new_best = max(active_lvl["best_quiz_score"], score) if len(active_qs) >= 15 else active_lvl["best_quiz_score"]
                        passed = 1 if new_best >= 70.0 else 0
                        conn.execute("UPDATE levels SET best_quiz_score=?, quiz_passed=? WHERE id=?", (new_best, passed, active_lvl["id"]))
                        conn.execute(
                            """INSERT INTO quiz_attempts
                               (user_id, map_id, level_id, level_number, level_title, mode, score_pct, correct_count, total_count, duration_sec)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (user["id"], study_map["id"], active_lvl["id"], active_lvl["level_number"], active_lvl["title"],
                             "Retry Missed" if (is_retry and missed_qs) else "Full Quiz", score, hits, len(active_qs), dur),
                        )
                    xp = hits * 10
                    record_activity_and_xp(user["id"], xp_earned=xp)
                    st.session_state[f"res_{active_lvl['id']}"] = {"score": score, "hits": hits, "total": len(active_qs), "xp": xp, "rows": rows}
                    st.rerun()

            res = st.session_state.get(f"res_{active_lvl['id']}")
            if res:
                summary = f"**{res['score']}%** ({res['hits']}/{res['total']}) · +{res['xp']} XP"
                if res["score"] >= 70:
                    st.success(f"Passed — {summary}")
                else:
                    st.error(f"Score: {summary}. Reach 70% to unlock the next milestone.")
                with st.expander("Review explanations", expanded=False):
                    for i, q, pick, ok in res["rows"]:
                        mark = "Correct" if ok else "Missed"
                        st.markdown(f"**{i}. [{mark}]** Your answer: `{pick}` · Correct: `{q['correct_option']}` — {q['explanation']}")
        else:
            st.info(assess_err or "Practice quiz is not available for this stage yet.")

    with tab_tutor:
        with get_conn() as conn:
            hist = conn.execute("SELECT role, content FROM tutor_messages WHERE level_id = ? ORDER BY id ASC", (active_lvl["id"],)).fetchall()
        if not hist:
            st.caption("Ask a follow-up question about anything covered in this stage.")
        for m in hist:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
        with st.form(f"tutor_{active_lvl['id']}", clear_on_submit=True):
            dq = st.text_input("Question", placeholder="Explain this concept with a simple example…", label_visibility="collapsed")
            if st.form_submit_button("Send question (+15 XP)", width="stretch", type="primary") and dq.strip():
                with get_conn() as conn:
                    conn.execute("INSERT INTO tutor_messages (level_id, role, content) VALUES (?, 'user', ?)", (active_lvl["id"], dq.strip()))
                with st.spinner("Writing response…"):
                    reply = ask_study_tutor(active_lvl, study_map["goal"], dq.strip())
                with get_conn() as conn:
                    conn.execute("INSERT INTO tutor_messages (level_id, role, content) VALUES (?, 'assistant', ?)", (active_lvl["id"], reply))
                record_activity_and_xp(user["id"], xp_earned=15)
                st.rerun()

    st.markdown("---")
    can_complete = active_lvl["quiz_passed"] == 1 or active_lvl["best_quiz_score"] >= 70.0
    if not can_complete:
        st.checkbox(
            f"Pass Stage {active_lvl['level_number']} quiz with 70%+ to mark complete (best: {active_lvl['best_quiz_score']:.0f}%)",
            value=False,
            disabled=True,
            key=f"gl_{active_lvl['id']}",
        )
    else:
        chk = st.checkbox(
            f"Mark Stage {active_lvl['level_number']} complete" + ("" if active_lvl.get("xp_awarded") else " (+150 XP)"),
            value=bool(active_lvl["is_completed"]),
            key=f"go_{active_lvl['id']}",
        )
        if chk != bool(active_lvl["is_completed"]):
            award_xp = chk and not active_lvl.get("xp_awarded")
            with get_conn() as conn:
                conn.execute(
                    "UPDATE levels SET is_completed = ?, xp_awarded = CASE WHEN ? THEN 1 ELSE xp_awarded END WHERE id = ?",
                    (1 if chk else 0, 1 if award_xp else 0, active_lvl["id"]),
                )
            if award_xp:
                record_activity_and_xp(user["id"], xp_earned=150)
            if chk and active_lvl["level_number"] < len(levels):
                st.session_state["selected_level"] = active_lvl["level_number"] + 1
            st.rerun()

    render_footer()


# ==============================================================================
# ANALYTICS & EXPORT
# ==============================================================================
def render_analytics_view(user: dict, study_map: dict | None, levels: list[dict]):
    st.markdown(
        '<div class="page-header"><div>'
        '<h1 style="margin:0;font-size:1.9rem;">Progress &amp; export</h1>'
        '<p class="page-subtitle">Review quiz performance across stages and download a summary report.</p>'
        '</div></div>',
        unsafe_allow_html=True,
    )
    if not study_map or not levels:
        st.info("Create a learning path first to track your progress.")
        render_footer()
        return

    with get_conn() as conn:
        attempts = [dict(r) for r in conn.execute("SELECT * FROM quiz_attempts WHERE map_id = ? ORDER BY id ASC", (study_map["id"],)).fetchall()]

    done_lvls = sum(1 for l in levels if l["is_completed"] == 1)
    avg_score = sum(a["score_pct"] for a in attempts) / len(attempts) if attempts else 0.0
    rank_title, _ = get_rank_info(user["xp"] or 0)

    st.markdown(
        f'<div class="kpi-grid">'
        f'<div class="kpi-card"><div class="kpi-label">Milestones cleared</div><div class="kpi-value">{done_lvls} / {len(levels)}</div></div>'
        f'<div class="kpi-card"><div class="kpi-label">Quiz attempts</div><div class="kpi-value">{len(attempts)}</div></div>'
        f'<div class="kpi-card"><div class="kpi-label">Average score</div><div class="kpi-value">{avg_score:.1f}%</div></div>'
        f'<div class="kpi-card"><div class="kpi-label">Current rank</div><div class="kpi-value">{esc(rank_title)}</div></div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    p_cnt = sum(1 for a in attempts if a["score_pct"] >= 70)
    f_cnt = max(0, len(attempts) - p_cnt)
    pass_rate = int(round((p_cnt / len(attempts)) * 100)) if attempts else 0

    fig = make_subplots(
        rows=1, cols=2, column_widths=[0.66, 0.34],
        subplot_titles=("Best score by stage (%)", "Attempt outcomes"),
        specs=[[{"type": "xy"}, {"type": "domain"}]],
    )
    fig.add_trace(
        go.Bar(
            x=[f"S{l['level_number']}" for l in levels],
            y=[l["best_quiz_score"] for l in levels],
            marker_color=[C_EMERALD if l["is_completed"] else (C_AMBER if l["best_quiz_score"] >= 70 else C_TEAL) for l in levels],
            text=[f"{l['best_quiz_score']:.0f}%" if l["best_quiz_score"] > 0 else "" for l in levels],
            textposition="outside",
            textfont=dict(color=C_INK, size=11),
            showlegend=False,
        ),
        row=1, col=1,
    )
    fig.add_hline(y=70, line_dash="dash", line_color=C_AMBER, row=1, col=1)

    pie_labels = ["Passed (70%+)", "Below 70%"] if attempts else ["No attempts yet"]
    pie_values = [p_cnt, f_cnt] if attempts else [1]
    pie_colors = [C_EMERALD, C_TERRA] if attempts else ["#DDD8CC"]
    fig.add_trace(
        go.Pie(
            labels=pie_labels,
            values=pie_values,
            hole=0.66,
            marker=dict(colors=pie_colors, line=dict(color=C_SURFACE, width=2)),
            textinfo="none",
            hovertemplate="%{label}: %{value}<extra></extra>",
            sort=False,
            showlegend=True,
        ),
        row=1, col=2,
    )
    pie_cx = sum(fig.data[1].domain.x) / 2
    pie_cy = sum(fig.data[1].domain.y) / 2
    fig.add_annotation(
        x=pie_cx,
        y=pie_cy,
        xref="paper",
        yref="paper",
        xanchor="center",
        yanchor="middle",
        align="center",
        text=f"<b>{pass_rate}%</b><br><span style='font-size:11px;color:{C_MUTED};'>passed</span>" if attempts else f"<span style='font-size:12px;color:{C_MUTED};'>No data</span>",
        showarrow=False,
        font=dict(family="Fraunces, Georgia, serif", size=22, color=C_INK),
    )
    fig.update_layout(
        paper_bgcolor=C_SURFACE,
        plot_bgcolor=C_SURFACE,
        font=dict(color=C_INK, family="Plus Jakarta Sans, sans-serif"),
        height=390,
        margin=dict(l=36, r=24, t=56, b=48),
        legend=dict(orientation="h", x=pie_cx, xanchor="center", y=-0.06, font=dict(size=12, color=C_MUTED)),
        yaxis=dict(range=[0, 118], gridcolor="#ECE9E0", zerolinecolor=C_BORDER),
    )
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False})

    lines = [
        f"# QuestMap Progress Report: {study_map['goal']}",
        f"- Learner: {user['full_name'] or user['username']}",
        f"- XP: {user['xp'] or 0} | Rank: {rank_title} | Average score: {avg_score:.1f}%",
        "",
    ]
    for l in levels:
        lines.append(f"- **Stage {l['level_number']}: {l['title']}** — {'Cleared' if l['is_completed'] else 'Pending'} (Best: {l['best_quiz_score']:.0f}%)")

    st.download_button(
        "Export progress report (.md)",
        data="\n".join(lines),
        file_name=f"QuestMap_{re.sub(r'[^A-Za-z0-9]+', '_', study_map['goal'][:24])}.md",
        mime="text/markdown",
    )
    render_footer()


# ==============================================================================
# ACCOUNT VIEW
# ==============================================================================
def render_account_view(user: dict, user_maps: list[dict], session_token: str):
    st.markdown(
        '<div class="page-header"><div>'
        '<h1 style="margin:0;font-size:1.9rem;">Account</h1>'
        '<p class="page-subtitle">Manage your profile details and connected sign-in options.</p>'
        '</div></div>',
        unsafe_allow_html=True,
    )
    c1, c2 = st.columns([1.2, 1], gap="medium")
    with c1:
        with st.container(border=True):
            st.markdown("#### Profile")
            with st.form("update_profile"):
                nn = st.text_input("Full name", value=user["full_name"] or "")
                na = st.number_input("Age", min_value=8, max_value=100, value=user["age"] or 20)
                st.text_input("Gmail", value=user["email"] or "", disabled=True)
                if st.form_submit_button("Save changes", width="stretch", type="primary"):
                    with get_conn() as conn:
                        conn.execute("UPDATE users SET full_name=?, age=? WHERE id=?", (nn.strip(), int(na), user["id"]))
                    st.success("Profile saved.")
                    st.rerun()
            st.caption(f"Username: `{user['username']}` · Roadmaps: {len(user_maps)}")

    with c2:
        with st.container(border=True):
            st.markdown("#### Sign-in & session")
            if user.get("google_email"):
                st.success(f"Connected Google account: **{user['google_email']}**")
            else:
                lurl = build_google_auth_url(f"link:{session_token}")
                if lurl:
                    st.markdown(f'<a href="{esc(lurl)}" target="_self" class="google-btn">Link Google account</a>', unsafe_allow_html=True)
                else:
                    st.caption("Google sign-in is not configured on this deployment.")
            st.markdown("---")
            if st.button("Sign out", width="stretch"):
                delete_session_token(session_token)
                st.query_params.clear()
                st.session_state.clear()
                st.rerun()
    render_footer()


# ==============================================================================
# ROUTER
# ==============================================================================
def main():
    if st.query_params.get("code"):
        sid, err = handle_google_oauth_callback(st.query_params["code"], st.query_params.get("state", "login"))
        st.query_params.clear()
        if sid:
            st.query_params["sid"] = sid
        if err:
            st.toast(err)
        st.rerun()

    session_token = st.query_params.get("sid", "")
    user = get_user_by_session(session_token)
    if not user:
        render_auth_page()
        return

    user_maps = get_user_maps(user["id"])
    active_map, levels = get_active_map_and_levels(user["id"])
    render_sidebar(user, user_maps, active_map, session_token)

    nav = st.session_state.get("nav_page", "Learning Map")
    if nav == "Analytics":
        render_analytics_view(user, active_map, levels)
    elif nav == "Account":
        render_account_view(user, user_maps, session_token)
    elif not active_map or st.session_state.get("creating_new_map"):
        render_create_map_view(user, bool(user_maps))
    else:
        render_learning_map_view(user, active_map, levels)


if __name__ == "__main__":
    main()
