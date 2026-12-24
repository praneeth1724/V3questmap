import os
import re
import ssl
import time
import random
import smtplib
import secrets
import hashlib
import sqlite3
from email.message import EmailMessage
from datetime import date, timedelta
from urllib.parse import urlencode
from typing import List, Literal

import requests
import pydeck as pdk
import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from openai import OpenAI

load_dotenv()

# ==============================================================================
# PAGE CONFIG & STRICT 6-COLOR OCEAN / SUNSET SWISS-EDITORIAL THEME
# ==============================================================================
# Deep Ocean:   #213843 (~45%)
# Ocean Teal:   #468D8B (~20%)
# Soft Sage:    #74B3A8 (~15%)
# Warm Cream:   #F6DAC0 (~10%)
# Sunset Peach: #FEAF76 (~5%)
# Coral Red:    #DA6D58 (~5%)
# ==============================================================================
st.set_page_config(
    page_title="QuestMap Studio v3 | Ocean & Sunset Edition",
    page_icon="🗺️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def clean_html(raw: str) -> str:
    return "\n".join(line.strip() for line in raw.splitlines() if line.strip())


THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap');

:root {
    --deep-ocean: #213843;
    --ocean-teal: #468D8B;
    --soft-sage: #74B3A8;
    --warm-cream: #F6DAC0;
    --sunset-peach: #FEAF76;
    --coral-red: #DA6D58;
}

@keyframes horizonShift {
    0%   { background-position: 0% 50%; }
    50%  { background-position: 100% 50%; }
    100% { background-position: 0% 50%; }
}

@keyframes fadeSlideUp {
    from { opacity: 0; transform: translateY(14px); }
    to   { opacity: 1; transform: translateY(0); }
}

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    color: var(--warm-cream);
}

h1, h2, h3, h4, h5 {
    font-family: 'Space Grotesk', sans-serif !important;
    letter-spacing: -0.02em;
    color: var(--warm-cream) !important;
}

.stApp {
    background:
        radial-gradient(circle at 85% 12%, rgba(254, 175, 118, 0.16) 0%, transparent 38%),
        radial-gradient(circle at 12% 28%, rgba(70, 141, 139, 0.24) 0%, transparent 45%),
        radial-gradient(circle at 50% 90%, rgba(218, 109, 88, 0.10) 0%, transparent 45%),
        linear-gradient(160deg, #1b2f38 0%, var(--deep-ocean) 55%, #192b33 100%);
    background-size: 160% 160%;
    animation: horizonShift 24s ease infinite;
    overflow-x: hidden;
}

/* Subtle organic grain overlay */
.stApp::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    opacity: 0.035;
    background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='3' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
}

section[data-testid="stSidebar"] {
    background: rgba(25, 43, 51, 0.88) !important;
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    border-right: 1px solid rgba(116, 179, 168, 0.22);
}

section[data-testid="stSidebar"] * {
    color: var(--warm-cream);
}

/* Hero Banner with layered mountain silhouette */
.hero-shell {
    position: relative;
    overflow: hidden;
    background: linear-gradient(125deg, rgba(33, 56, 67, 0.92) 0%, rgba(70, 141, 139, 0.42) 68%, rgba(218, 109, 88, 0.28) 100%);
    border: 1px solid rgba(116, 179, 168, 0.30);
    border-radius: 20px;
    padding: 28px 32px;
    margin-bottom: 22px;
    backdrop-filter: blur(14px);
    box-shadow: 0 20px 48px rgba(10, 18, 22, 0.35);
    animation: fadeSlideUp 0.65s ease both;
}

.hero-mountains {
    position: absolute;
    bottom: 0;
    left: 0;
    width: 100%;
    height: 85px;
    opacity: 0.28;
    pointer-events: none;
}

/* Glassmorphism Cards */
.glass-panel {
    background: rgba(33, 56, 67, 0.62);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid rgba(116, 179, 168, 0.24);
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 16px;
    box-shadow: 0 12px 32px rgba(10, 18, 22, 0.22);
    transition: transform 0.24s ease, border-color 0.24s ease, box-shadow 0.24s ease;
    animation: fadeSlideUp 0.55s ease both;
}
.glass-panel:hover {
    border-color: rgba(254, 175, 118, 0.45);
    box-shadow: 0 16px 38px rgba(10, 18, 22, 0.32);
}

/* Stage Cards */
.stage-tile {
    background: rgba(33, 56, 67, 0.68);
    border: 1px solid rgba(116, 179, 168, 0.24);
    border-left: 4px solid var(--soft-sage);
    border-radius: 14px;
    padding: 16px 18px;
    margin-bottom: 10px;
    transition: transform 0.2s ease, border-color 0.2s ease;
}
.stage-tile:hover {
    transform: translateY(-2px);
    border-color: var(--sunset-peach);
}
.stage-tile-done {
    background: rgba(70, 141, 139, 0.22);
    border: 1px solid rgba(116, 179, 168, 0.42);
    border-left: 4px solid var(--ocean-teal);
    border-radius: 14px;
    padding: 16px 18px;
    margin-bottom: 10px;
}
.stage-tile-locked {
    background: rgba(25, 43, 51, 0.55);
    border: 1px solid rgba(116, 179, 168, 0.14);
    border-left: 4px solid var(--coral-red);
    border-radius: 14px;
    padding: 16px 18px;
    margin-bottom: 10px;
    opacity: 0.78;
}

/* Badges */
.pill {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
}
.pill-sage   { background: rgba(116, 179, 168, 0.18); color: var(--soft-sage); border: 1px solid rgba(116, 179, 168, 0.42); }
.pill-peach  { background: rgba(254, 175, 118, 0.16); color: var(--sunset-peach); border: 1px solid rgba(254, 175, 118, 0.42); }
.pill-coral  { background: rgba(218, 109, 88, 0.18); color: var(--coral-red); border: 1px solid rgba(218, 109, 88, 0.42); }
.pill-teal   { background: rgba(70, 141, 139, 0.28); color: var(--warm-cream); border: 1px solid var(--ocean-teal); }

/* Palette Swatch Strip */
.swatch-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 10px;
    margin-top: 12px;
}
.swatch-item {
    border-radius: 12px;
    padding: 12px;
    border: 1px solid rgba(246, 218, 192, 0.18);
    transition: transform 0.2s ease;
}
.swatch-item:hover {
    transform: translateY(-3px);
}

/* Buttons */
.stButton > button, .stDownloadButton > button {
    background: linear-gradient(135deg, var(--ocean-teal) 0%, #377371 100%) !important;
    color: var(--warm-cream) !important;
    border: 1px solid rgba(116, 179, 168, 0.45) !important;
    border-radius: 12px !important;
    font-weight: 600 !important;
    padding: 0.56rem 1.05rem !important;
    transition: all 0.22s ease !important;
}
.stButton > button:hover, .stDownloadButton > button:hover {
    background: linear-gradient(135deg, var(--sunset-peach) 0%, var(--coral-red) 100%) !important;
    color: #1b2f38 !important;
    border-color: var(--sunset-peach) !important;
    transform: translateY(-2px);
    box-shadow: 0 8px 20px rgba(218, 109, 88, 0.30);
}
.stButton > button:disabled {
    background: rgba(33, 56, 67, 0.45) !important;
    color: rgba(246, 218, 192, 0.40) !important;
    border-color: rgba(116, 179, 168, 0.15) !important;
    transform: none !important;
    box-shadow: none !important;
}

.google-oauth-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    width: 100%;
    padding: 11px 16px;
    background: rgba(246, 218, 192, 0.12);
    color: var(--warm-cream) !important;
    border: 1px solid rgba(246, 218, 192, 0.32);
    border-radius: 12px;
    font-weight: 600;
    font-size: 0.94rem;
    text-decoration: none !important;
    transition: all 0.2s ease;
}
.google-oauth-btn:hover {
    background: rgba(246, 218, 192, 0.22);
    border-color: var(--sunset-peach);
}

/* Inputs */
.stTextInput > div > div > input,
.stNumberInput > div > div > input,
.stSelectbox > div > div > div,
.stTextArea > div > div > textarea {
    background-color: rgba(25, 43, 51, 0.78) !important;
    color: var(--warm-cream) !important;
    border: 1px solid rgba(116, 179, 168, 0.35) !important;
    border-radius: 11px !important;
}
.stTextInput > div > div > input:focus,
.stTextArea > div > div > textarea:focus {
    border-color: var(--sunset-peach) !important;
    box-shadow: 0 0 0 2px rgba(254, 175, 118, 0.20) !important;
}

/* Tabs */
.stTabs [data-baseweb="tab-list"] {
    gap: 6px;
    background: rgba(25, 43, 51, 0.72);
    border: 1px solid rgba(116, 179, 168, 0.22);
    padding: 5px;
    border-radius: 12px;
}
.stTabs [data-baseweb="tab"] {
    color: var(--soft-sage) !important;
    border-radius: 9px;
    font-weight: 600;
}
.stTabs [aria-selected="true"] {
    background: var(--ocean-teal) !important;
    color: var(--warm-cream) !important;
}

/* Flashcard */
.flashcard-shell {
    background: linear-gradient(155deg, rgba(70, 141, 139, 0.26) 0%, rgba(33, 56, 67, 0.88) 65%, rgba(218, 109, 88, 0.16) 100%);
    border: 1px solid rgba(254, 175, 118, 0.42);
    border-radius: 18px;
    padding: 46px 32px;
    min-height: 225px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
    box-shadow: 0 18px 40px rgba(10, 18, 22, 0.30);
    margin: 12px 0;
}

/* Metrics */
div[data-testid="stMetric"] {
    background: rgba(33, 56, 67, 0.65);
    border: 1px solid rgba(116, 179, 168, 0.26);
    padding: 16px 18px;
    border-radius: 14px;
    backdrop-filter: blur(12px);
}
div[data-testid="stMetricValue"] {
    color: var(--sunset-peach) !important;
    font-family: 'Space Grotesk', sans-serif !important;
}
div[data-testid="stMetricLabel"] {
    color: var(--soft-sage) !important;
}

.studio-footer {
    text-align: center;
    padding: 20px 10px 10px;
    margin-top: 32px;
    border-top: 1px solid rgba(116, 179, 168, 0.18);
    color: var(--soft-sage);
    font-size: 0.82rem;
}

@media (max-width: 768px) {
    .hero-shell { padding: 20px 18px; }
    .glass-panel { padding: 16px; }
}
</style>
"""
st.markdown(clean_html(THEME_CSS), unsafe_allow_html=True)

DB_PATH = "questmap_studio_v3.db"


def hero_mountain_svg() -> str:
    return (
        '<svg class="hero-mountains" viewBox="0 0 1200 120" preserveAspectRatio="none">'
        '<path d="M0,120 L140,48 L290,92 L460,24 L640,84 L820,18 L1010,74 L1200,36 L1200,120 Z" fill="#468D8B"/>'
        '<path d="M0,120 L190,68 L360,104 L560,46 L760,96 L960,52 L1200,82 L1200,120 Z" fill="#74B3A8" opacity="0.65"/>'
        '<path d="M0,120 L260,86 L490,112 L720,76 L980,106 L1200,90 L1200,120 Z" fill="#213843"/>'
        '</svg>'
    )


# ==============================================================================
# DATABASE LAYER (SQLite WAL MODE + SHARED SYLLABUS CACHE)
# ==============================================================================
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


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


init_db()


# ==============================================================================
# CONFIGURATION, AUTH, STRICT PASSWORD VALIDATION, GMAIL OTP & GOOGLE OAUTH
# ==============================================================================
def get_config(key: str, default: str = "") -> str:
    if key in st.session_state and st.session_state[key]:
        return str(st.session_state[key]).strip()
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


def validate_strict_password(password: str) -> tuple[bool, str]:
    if len(password) < 12:
        return False, "Password must be at least 12 characters long."
    if not re.search(r"[A-Z]", password):
        return False, "Password must include at least one uppercase letter (A–Z)."
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\\/~`';]", password):
        return False, "Password must include at least one special character (e.g. ! @ # $ % & *)."
    return True, "Strong password verified."


def is_valid_gmail(email: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9._%+-]+@gmail\.com$", email.strip().lower()))


def hash_secret(secret_val: str, salt: str = None) -> tuple[str, str]:
    if salt is None:
        salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256", secret_val.encode("utf-8"), bytes.fromhex(salt), 100_000
    ).hex()
    return digest, salt


def create_session_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    with get_conn() as conn:
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))
    return token


def get_user_by_session(token: str):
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


def register_user_with_gmail(username: str, gmail: str, full_name: str, age: int, password: str) -> tuple[bool, str]:
    username = username.strip().lower()
    gmail = gmail.strip().lower()
    if len(username) < 3 or not re.match(r"^[a-z0-9_]+$", username):
        return False, "Username must be at least 3 characters (letters, numbers, or underscores only)."
    if not is_valid_gmail(gmail):
        return False, "Please enter a valid Gmail address ending with @gmail.com."
    valid_pwd, pwd_msg = validate_strict_password(password)
    if not valid_pwd:
        return False, pwd_msg

    pwd_hash, salt = hash_secret(password)
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO users (username, email, password_hash, salt, full_name, age, xp, streak_days, last_active_date)
                VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)
                """,
                (username, gmail, pwd_hash, salt, full_name.strip(), int(age), date.today().isoformat()),
            )
        return True, "Account created! You can now log in."
    except sqlite3.IntegrityError:
        return False, "That username or Gmail address is already registered."


def authenticate_user(identifier: str, password: str):
    ident = identifier.strip().lower()
    with get_conn() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?", (ident, ident)
        ).fetchone()
    if not user or not user["password_hash"]:
        return None
    check_hash, _ = hash_secret(password, user["salt"])
    return dict(user) if check_hash == user["password_hash"] else None


def send_gmail_otp(recipient_gmail: str) -> tuple[bool, str]:
    gmail = recipient_gmail.strip().lower()
    with get_conn() as conn:
        user = conn.execute("SELECT id, full_name FROM users WHERE email = ?", (gmail,)).fetchone()
    if not user:
        return False, "No account is registered with that Gmail address."

    sender_email = get_config("SMTP_GMAIL_USER")
    sender_app_pwd = get_config("SMTP_GMAIL_APP_PASSWORD").replace(" ", "")
    if not sender_email or not sender_app_pwd:
        return False, "Gmail SMTP is not configured. Add `SMTP_GMAIL_USER` and `SMTP_GMAIL_APP_PASSWORD` to `.env` or Secrets."

    otp_code = f"{random.SystemRandom().randint(0, 999999):06d}"
    otp_hash, salt = hash_secret(otp_code)
    expires_at = int(time.time()) + 600

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO password_otps (email, otp_hash, salt, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET otp_hash=excluded.otp_hash, salt=excluded.salt, expires_at=excluded.expires_at
            """,
            (gmail, otp_hash, salt, expires_at),
        )

    msg = EmailMessage()
    msg["Subject"] = f"{otp_code} is your QuestMap Studio v3 reset code"
    msg["From"] = f"QuestMap Studio <{sender_email}>"
    msg["To"] = gmail
    msg.set_content(f"Your 6-digit password reset code is: {otp_code}\n\nThis code expires in 10 minutes.")

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context, timeout=15) as server:
            server.login(sender_email, sender_app_pwd)
            server.send_message(msg)
        return True, f"A 6-digit OTP was sent to {gmail}."
    except Exception as e:
        return False, f"Failed to send Gmail OTP: {e}"


def verify_otp_and_reset_password(recipient_gmail: str, otp_input: str, new_password: str) -> tuple[bool, str]:
    gmail = recipient_gmail.strip().lower()
    valid_pwd, pwd_msg = validate_strict_password(new_password)
    if not valid_pwd:
        return False, pwd_msg

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM password_otps WHERE email = ?", (gmail,)).fetchone()
        if not row:
            return False, "Please request an OTP first."
        if int(time.time()) > row["expires_at"]:
            conn.execute("DELETE FROM password_otps WHERE email = ?", (gmail,))
            return False, "This OTP expired. Request a new code."
        check_hash, _ = hash_secret(otp_input.strip(), row["salt"])
        if check_hash != row["otp_hash"]:
            return False, "Incorrect 6-digit OTP."
        new_hash, new_salt = hash_secret(new_password)
        conn.execute("UPDATE users SET password_hash = ?, salt = ? WHERE email = ?", (new_hash, new_salt, gmail))
        conn.execute("DELETE FROM password_otps WHERE email = ?", (gmail,))
    return True, "Password updated! Log in with your new password."


def build_google_auth_url(state_val: str = "login") -> str | None:
    client_id = get_config("GOOGLE_CLIENT_ID")
    redirect_uri = get_config("GOOGLE_REDIRECT_URI")
    if not client_id or not redirect_uri:
        return None
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "select_account",
        "state": state_val,
    }
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"


def handle_google_oauth_callback(code: str, state: str):
    client_id = get_config("GOOGLE_CLIENT_ID")
    client_secret = get_config("GOOGLE_CLIENT_SECRET")
    redirect_uri = get_config("GOOGLE_REDIRECT_URI")
    if not (client_id and client_secret and redirect_uri):
        return None, "Google OAuth credentials are not configured."

    token_resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=15,
    )
    if token_resp.status_code != 200:
        return None, f"Google token exchange failed: {token_resp.text}"

    access_token = token_resp.json().get("access_token")
    info_resp = requests.get(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    if info_resp.status_code != 200:
        return None, "Could not fetch Google user profile."

    g_info = info_resp.json()
    g_sub = g_info.get("sub")
    g_email = (g_info.get("email") or "").lower()
    g_name = g_info.get("name") or g_email.split("@")[0]
    g_pic = g_info.get("picture") or ""

    if state.startswith("link:"):
        existing_sid = state.split("link:", 1)[1]
        current_user = get_user_by_session(existing_sid)
        if current_user:
            with get_conn() as conn:
                conflict = conn.execute(
                    "SELECT id FROM users WHERE google_sub = ? AND id != ?", (g_sub, current_user["id"])
                ).fetchone()
                if conflict:
                    return existing_sid, "That Google account is already linked to another user."
                conn.execute(
                    "UPDATE users SET google_sub = ?, google_email = ?, avatar_url = ? WHERE id = ?",
                    (g_sub, g_email, g_pic, current_user["id"]),
                )
            return existing_sid, f"Linked Google account ({g_email})!"

    with get_conn() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE google_sub = ? OR email = ?", (g_sub, g_email)
        ).fetchone()
        if user:
            conn.execute(
                "UPDATE users SET google_sub = ?, google_email = ?, avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE id = ?",
                (g_sub, g_email, g_pic, user["id"]),
            )
            uid = user["id"]
        else:
            base_uname = "".join(c for c in g_email.split("@")[0] if c.isalnum() or c == "_")[:16] or "learner"
            uname = base_uname
            suffix = 1
            while conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone():
                uname = f"{base_uname}{suffix}"
                suffix += 1
            cur = conn.execute(
                """
                INSERT INTO users (username, email, google_sub, google_email, avatar_url, full_name, xp, streak_days, last_active_date)
                VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)
                """,
                (uname, g_email, g_sub, g_email, g_pic, g_name, date.today().isoformat()),
            )
            uid = cur.lastrowid

    return create_session_token(uid), None


# ==============================================================================
# PROGRESSION & ROADMAP HELPERS
# ==============================================================================
def record_activity_and_xp(user_id: int, xp_earned: int = 0):
    today = date.today()
    today_str = today.isoformat()
    yesterday_str = (today - timedelta(days=1)).isoformat()

    with get_conn() as conn:
        u = conn.execute("SELECT xp, streak_days, last_active_date FROM users WHERE id = ?", (user_id,)).fetchone()
        if not u:
            return
        last_str = u["last_active_date"] or ""
        streak = u["streak_days"] or 1
        if last_str == today_str:
            new_streak = streak
        elif last_str == yesterday_str:
            new_streak = streak + 1
        else:
            new_streak = 1

        conn.execute(
            "UPDATE users SET xp = ?, streak_days = ?, last_active_date = ? WHERE id = ?",
            ((u["xp"] or 0) + xp_earned, new_streak, today_str, user_id),
        )


def get_rank_info(xp: int) -> tuple[str, int, str]:
    tiers = [
        (0, 300, "Novice Explorer", "Path Seeker"),
        (300, 800, "Path Seeker", "Domain Specialist"),
        (800, 1500, "Domain Specialist", "Systems Architect"),
        (1500, 2500, "Systems Architect", "Grandmaster"),
        (2500, 999999, "Grandmaster", "Max Rank"),
    ]
    for low, high, title, nxt in tiers:
        if low <= xp < high:
            return title, high, nxt
    return "Grandmaster", 2500, "Max Rank"


def get_user_maps(user_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM study_maps WHERE user_id = ? ORDER BY is_active DESC, id DESC", (user_id,)
        ).fetchall()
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


def get_active_map_and_levels(user_id: int):
    with get_conn() as conn:
        smap = conn.execute(
            "SELECT * FROM study_maps WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
        if not smap:
            smap = conn.execute(
                "SELECT * FROM study_maps WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)
            ).fetchone()
        if not smap:
            return None, []
        levels = conn.execute(
            "SELECT * FROM levels WHERE map_id = ? ORDER BY level_number ASC", (smap["id"],)
        ).fetchall()
    return dict(smap), [dict(l) for l in levels]


def is_level_unlocked(levels: list[dict], level_number: int) -> bool:
    if level_number == 1:
        return True
    prev = next((l for l in levels if l["level_number"] == level_number - 1), None)
    return bool(prev and prev["is_completed"] == 1)


# ==============================================================================
# ACTIVE GROQ AI ENGINE + SHARED SYLLABUS CACHING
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


@st.cache_resource(show_spinner=False)
def _build_cached_groq_client(api_key: str) -> OpenAI:
    return OpenAI(base_url="https://api.groq.com/openai/v1", api_key=api_key)


def get_groq_client() -> OpenAI:
    api_key = get_config("GROQ_API_KEY")
    if not api_key:
        raise ValueError("Missing GROQ_API_KEY. Paste it in the sidebar or set it in `.env` / Secrets.")
    return _build_cached_groq_client(api_key)


def get_groq_model_list() -> list[str]:
    choice = st.session_state.get("selected_ai_model", "Auto (Groq Fastest)")
    default_order = [
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
    ]
    if choice != "Auto (Groq Fastest)" and choice in default_order:
        return [choice] + [m for m in default_order if m != choice]
    return default_order


def call_groq_structured(prompt: str, schema_cls):
    client = get_groq_client()
    sys_msg = (
        "You are an expert curriculum architect. Output ONLY a valid JSON object matching this JSON Schema:\n"
        f"{schema_cls.model_json_schema()}"
    )
    errors = []

    for model_name in get_groq_model_list():
        for attempt in range(2):
            try:
                kwargs = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": sys_msg},
                        {"role": "user", "content": prompt},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.3,
                }
                if "gpt-oss" in model_name:
                    kwargs["reasoning_effort"] = "low"

                resp = client.chat.completions.create(**kwargs)
                return schema_cls.model_validate_json(resp.choices[0].message.content)
            except Exception as e:
                err_str = str(e)
                errors.append(f"{model_name} (try {attempt + 1}): {err_str[:140]}")
                if ("429" in err_str or "503" in err_str) and attempt == 0:
                    time.sleep(1.0)
                    continue
                break

    raise RuntimeError("Groq AI request failed:\n" + "\n".join(errors))


def generate_and_save_roadmap(user_id: int, full_name: str, age: int, goal: str, current_level: str, timeline: str):
    cache_key = hashlib.sha256(f"{goal.strip().lower()}::{current_level.lower()}".encode()).hexdigest()[:24]

    with get_conn() as conn:
        cached = conn.execute(
            "SELECT roadmap_json FROM syllabus_cache WHERE cache_key = ?", (cache_key,)
        ).fetchone()

    if cached:
        plan = RoadmapPlan.model_validate_json(cached["roadmap_json"])
    else:
        prompt = (
            f"Design a structured learning roadmap for:\n"
            f"- Target Goal: {goal}\n"
            f"- Current Level: {current_level}\n"
            f"- Timeline: {timeline}\n\n"
            "Create 8 to 10 progressive stages from fundamentals (Level 1) to mastery (Final Level)."
        )
        plan = call_groq_structured(prompt, RoadmapPlan)
        with get_conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO syllabus_cache (cache_key, goal, current_level, roadmap_json)
                VALUES (?, ?, ?, ?)
                """,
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
        f"Write a crisp, well-organized Markdown study guide for Stage {level['level_number']}: '{level['title']}' "
        f"(Goal: {goal}, Level: {current_level}). Topics: {level['short_description']}. "
        "Include clear headings, intuitive explanations, 1–2 concrete practical examples, and a quick summary."
    )
    res = call_groq_structured(prompt, StudyNotesOnly)
    with get_conn() as conn:
        conn.execute(
            "UPDATE levels SET study_content = ?, is_content_generated = 1 WHERE id = ?",
            (res.study_content, level["id"]),
        )
    return res.study_content


def ensure_stage_assessment(level: dict, goal: str, current_level: str):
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
    res = call_groq_structured(prompt, AssessmentOnly)

    with get_conn() as conn:
        conn.execute("DELETE FROM flashcards WHERE level_id = ?", (level["id"],))
        for card in res.flashcards:
            conn.execute(
                "INSERT INTO flashcards (level_id, front_text, back_text) VALUES (?, ?, ?)",
                (level["id"], card.front_text, card.back_text),
            )
        conn.execute("DELETE FROM quiz_questions WHERE level_id = ?", (level["id"],))
        for q in res.questions:
            conn.execute(
                """
                INSERT INTO quiz_questions
                (level_id, question_text, option_a, option_b, option_c, option_d, correct_option, explanation)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (level["id"], q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, q.correct_option, q.explanation),
            )
        qs = conn.execute("SELECT * FROM quiz_questions WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
        cards = conn.execute("SELECT * FROM flashcards WHERE level_id = ? ORDER BY id ASC", (level["id"],)).fetchall()
    return [dict(c) for c in cards], [dict(q) for q in qs]


def ask_ai_doubt_tutor(level: dict, goal: str, question: str) -> str:
    client = get_groq_client()
    prompt = (
        f"You are an insightful personal tutor for '{goal}', Stage {level['level_number']}: {level['title']}.\n"
        f"Context: {level['study_content'][:2500]}\n\nQuestion: {question}\n"
        "Explain clearly and concisely with one concrete real-world example."
    )
    for model_name in get_groq_model_list():
        try:
            kwargs = {"model": model_name, "messages": [{"role": "user", "content": prompt}], "temperature": 0.4}
            if "gpt-oss" in model_name:
                kwargs["reasoning_effort"] = "low"
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content
        except Exception:
            continue
    return "AI Tutor is momentarily busy. Please try again in a few seconds."


# ==============================================================================
# INTERACTIVE 3D PYDECK ARCHIPELAGO MAP (OCEAN & SUNSET PALETTE)
# ==============================================================================
def build_pydeck_roadmap(levels: list[dict], selected_level_num: int) -> pdk.Deck:
    # Colors in RGB matching the strict 6-color palette
    DEEP_OCEAN = [33, 56, 67]
    OCEAN_TEAL = [70, 141, 139]
    SOFT_SAGE = [116, 179, 168]
    WARM_CREAM = [246, 218, 192]
    SUNSET_PEACH = [254, 175, 118]
    CORAL_RED = [218, 109, 88]

    nodes = []
    arcs = []
    n = len(levels)

    # Winding ridge coordinates across a clean 3D studio basin
    base_lon, base_lat = 0.0, 0.0
    for i, lvl in enumerate(levels):
        t = i / max(1, n - 1)
        lon = base_lon + (t - 0.5) * 1.45
        lat = base_lat + (0.28 if i % 2 == 0 else -0.28) * (0.85 if i not in (0, n - 1) else 0.4)
        unlocked = is_level_unlocked(levels, lvl["level_number"])
        completed = lvl["is_completed"] == 1
        is_sel = lvl["level_number"] == selected_level_num

        if completed:
            col = OCEAN_TEAL
            elev = 26000
            status = f"CLEARED • {lvl['best_quiz_score']:.0f}%"
        elif is_sel:
            col = SUNSET_PEACH
            elev = 34000
            status = "ACTIVE STAGE"
        elif unlocked:
            col = SOFT_SAGE
            elev = 18000
            status = "UNLOCKED • CLICK TO ENTER"
        else:
            col = DEEP_OCEAN
            elev = 9000
            status = "LOCKED"

        nodes.append(
            {
                "level_number": lvl["level_number"],
                "title": lvl["title"],
                "label": f"L{lvl['level_number']} • {lvl['title'][:22]}",
                "short_description": lvl["short_description"],
                "status": status,
                "lon": lon,
                "lat": lat,
                "elevation": elev,
                "color": col,
                "line_color": SUNSET_PEACH if is_sel else (CORAL_RED if not unlocked else WARM_CREAM),
                "radius": 6200 if is_sel else 5000,
            }
        )

    for i in range(n - 1):
        completed_edge = levels[i]["is_completed"] == 1
        arcs.append(
            {
                "source": [nodes[i]["lon"], nodes[i]["lat"]],
                "target": [nodes[i + 1]["lon"], nodes[i + 1]["lat"]],
                "src_color": SUNSET_PEACH if completed_edge else SOFT_SAGE,
                "tgt_color": OCEAN_TEAL if completed_edge else DEEP_OCEAN,
            }
        )

    backdrop_poly = [
        {
            "polygon": [
                [-1.15, -0.62],
                [1.15, -0.62],
                [1.15, 0.62],
                [-1.15, 0.62],
            ]
        }
    ]

    ocean_layer = pdk.Layer(
        "PolygonLayer",
        id="ocean-backdrop",
        data=backdrop_poly,
        get_polygon="polygon",
        get_fill_color=[33, 56, 67, 235],
        get_line_color=[70, 141, 139, 140],
        line_width_min_pixels=1,
        pickable=False,
    )

    arc_layer = pdk.Layer(
        "ArcLayer",
        id="route-arcs",
        data=arcs,
        get_source_position="source",
        get_target_position="target",
        get_source_color="src_color",
        get_target_color="tgt_color",
        get_width=4,
        get_height=0.35,
        pickable=False,
    )

    column_layer = pdk.Layer(
        "ColumnLayer",
        id="stage-columns",
        data=nodes,
        get_position="[lon, lat]",
        get_elevation="elevation",
        elevation_scale=1,
        radius=4800,
        get_fill_color="color",
        get_line_color="line_color",
        line_width_min_pixels=2,
        extruded=True,
        pickable=True,
        auto_highlight=True,
    )

    ring_layer = pdk.Layer(
        "ScatterplotLayer",
        id="stage-rings",
        data=nodes,
        get_position="[lon, lat]",
        get_radius="radius",
        get_fill_color="[0, 0, 0, 0]",
        get_line_color="line_color",
        stroked=True,
        line_width_min_pixels=2,
        pickable=True,
    )

    text_layer = pdk.Layer(
        "TextLayer",
        id="stage-labels",
        data=nodes,
        get_position="[lon, lat]",
        get_text="label",
        get_color=WARM_CREAM,
        get_size=13,
        get_alignment_baseline="'bottom'",
        get_pixel_offset=[0, -28],
        font_family="'Space Grotesk', sans-serif",
        font_weight=600,
        pickable=False,
    )

    view_state = pdk.ViewState(
        longitude=0.0,
        latitude=-0.03,
        zoom=7.3,
        pitch=48,
        bearing=-10,
    )

    return pdk.Deck(
        layers=[ocean_layer, arc_layer, ring_layer, column_layer, text_layer],
        initial_view_state=view_state,
        map_style=None,
        tooltip={
            "html": (
                "<div style='font-family:Inter,sans-serif; padding:6px 8px;'>"
                "<b style='color:#FEAF76;'>Stage {level_number}: {title}</b><br/>"
                "<span style='color:#74B3A8; font-size:11px;'>{status}</span><br/>"
                "<span style='color:#F6DAC0; font-size:12px;'>{short_description}</span>"
                "</div>"
            ),
            "style": {
                "backgroundColor": "#213843",
                "border": "1px solid #468D8B",
                "borderRadius": "10px",
                "color": "#F6DAC0",
            },
        },
    )


# ==============================================================================
# AUTHENTICATION PAGES
# ==============================================================================
def render_auth_page():
    if "auth_screen" not in st.session_state:
        st.session_state["auth_screen"] = "login"

    st.markdown(
        clean_html(
            f"""
            <div class="hero-shell">
                <span class="pill pill-peach">QUESTMAP STUDIO v3 • OCEAN &amp; SUNSET EDITION</span>
                <h1 style="margin:12px 0 8px; font-size:clamp(1.7rem, 3.2vw, 2.5rem); line-height:1.15;">
                    Interactive 3D Study Worlds.<br/>Built for Deep Focus.
                </h1>
                <p style="color:#74B3A8; max-width:640px; margin:0; font-size:0.98rem;">
                    Explore structured AI-generated learning archipelagos, master every island through 18-question quizzes, and track real progress inside a calm, editorial workspace.
                </p>
                {hero_mountain_svg()}
            </div>
            """
        ),
        unsafe_allow_html=True,
    )

    col_l, col_c, col_r = st.columns([0.85, 1.35, 0.85])
    with col_c:
        st.markdown('<div class="glass-panel">', unsafe_allow_html=True)
        screen = st.session_state["auth_screen"]

        if screen == "login":
            st.markdown("### Sign In")
            st.caption("Use your username or Gmail address to enter your studio.")

            google_url = build_google_auth_url(state_val="login")
            if google_url:
                st.markdown(
                    clean_html(
                        f"""
                        <a href="{google_url}" target="_self" class="google-oauth-btn">
                            <img src="https://www.gstatic.com/firebasejs/ui/2.0.0/images/auth/google.svg" width="18" height="18" />
                            <span>Continue with Google</span>
                        </a>
                        <div style="text-align:center; color:#74B3A8; font-size:0.78rem; margin:14px 0;">OR WITH CREDENTIALS</div>
                        """
                    ),
                    unsafe_allow_html=True,
                )

            with st.form("v3_login_form"):
                ident = st.text_input("Username or Gmail", placeholder="e.g. praneeth or you@gmail.com")
                pwd = st.text_input("Password", type="password", placeholder="Enter your password")
                if st.form_submit_button("Enter Studio →", use_container_width=True):
                    user = authenticate_user(ident, pwd)
                    if user:
                        st.query_params["sid"] = create_session_token(user["id"])
                        st.session_state["nav_page"] = "Learning Map"
                        st.rerun()
                    else:
                        st.error("Invalid Username/Gmail or password.")

            b1, b2 = st.columns(2)
            if b1.button("Create Account", use_container_width=True):
                st.session_state["auth_screen"] = "signup"
                st.rerun()
            if b2.button("Reset via Gmail OTP", use_container_width=True):
                st.session_state["auth_screen"] = "reset"
                st.rerun()

        elif screen == "signup":
            if st.button("← Back to Sign In"):
                st.session_state["auth_screen"] = "login"
                st.rerun()
            st.markdown("### Create Account")
            with st.form("v3_signup_form"):
                c1, c2 = st.columns([2, 1])
                s_name = c1.text_input("Full Name", placeholder="Mariyala Praneeth")
                s_age = c2.number_input("Age", min_value=8, max_value=100, value=19)
                s_user = st.text_input("Username", placeholder="praneeth_sec")
                s_gmail = st.text_input("Gmail Address", placeholder="you@gmail.com")
                s_pass = st.text_input("Password (12+ chars, 1 uppercase, 1 special char)", type="password")
                s_pass2 = st.text_input("Confirm Password", type="password")
                if st.form_submit_button("Create Account →", use_container_width=True):
                    if not s_name.strip():
                        st.error("Enter your full name.")
                    elif s_pass != s_pass2:
                        st.error("Passwords do not match.")
                    else:
                        ok, msg = register_user_with_gmail(s_user, s_gmail, s_name, s_age, s_pass)
                        if ok:
                            st.success(msg)
                            st.session_state["auth_screen"] = "login"
                            time.sleep(1.0)
                            st.rerun()
                        else:
                            st.error(msg)

        elif screen == "reset":
            if st.button("← Back to Sign In"):
                st.session_state["auth_screen"] = "login"
                st.rerun()
            st.markdown("### Gmail OTP Password Reset")
            with st.form("send_otp_form"):
                otp_gmail = st.text_input("Registered Gmail", value=st.session_state.get("otp_target_gmail", ""))
                if st.form_submit_button("Send 6-Digit OTP", use_container_width=True):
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
                v_otp = st.text_input("6-Digit OTP", max_chars=6)
                v_new = st.text_input("New Password (12+ chars, 1 uppercase, 1 special)", type="password")
                v_conf = st.text_input("Confirm New Password", type="password")
                if st.form_submit_button("Verify & Reset Password", use_container_width=True):
                    if v_new != v_conf:
                        st.error("Passwords do not match.")
                    else:
                        ok, msg = verify_otp_and_reset_password(v_gmail, v_otp, v_new)
                        if ok:
                            st.success(msg)
                            st.session_state["auth_screen"] = "login"
                            time.sleep(1.0)
                            st.rerun()
                        else:
                            st.error(msg)

        st.markdown("</div>", unsafe_allow_html=True)

    render_palette_showcase_footer()


def render_palette_showcase_footer():
    st.markdown(
        clean_html(
            """
            <div class="glass-panel" style="margin-top:26px;">
                <span class="pill pill-sage">DESIGN SYSTEM • 6-COLOR PALETTE</span>
                <div class="swatch-grid">
                    <div class="swatch-item" style="background:#213843; color:#F6DAC0;"><b>Deep Ocean</b><br/>#213843 • 45%</div>
                    <div class="swatch-item" style="background:#468D8B; color:#F6DAC0;"><b>Ocean Teal</b><br/>#468D8B • 20%</div>
                    <div class="swatch-item" style="background:#74B3A8; color:#213843;"><b>Soft Sage</b><br/>#74B3A8 • 15%</div>
                    <div class="swatch-item" style="background:#F6DAC0; color:#213843;"><b>Warm Cream</b><br/>#F6DAC0 • 10%</div>
                    <div class="swatch-item" style="background:#FEAF76; color:#213843;"><b>Sunset Peach</b><br/>#FEAF76 • 5%</div>
                    <div class="swatch-item" style="background:#DA6D58; color:#F6DAC0;"><b>Coral Red</b><br/>#DA6D58 • 5%</div>
                </div>
            </div>
            <div class="studio-footer">QuestMap Studio v3 • SQLite WAL • Groq LPU • PyDeck 3D Engine</div>
            """
        ),
        unsafe_allow_html=True,
    )


# ==============================================================================
# SIDEBAR NAVIGATION
# ==============================================================================
def render_organized_sidebar(user: dict, user_maps: list[dict], active_map: dict | None, session_token: str):
    rank_title, _, _ = get_rank_info(user["xp"] or 0)

    with st.sidebar:
        avatar_html = (
            f'<img src="{user["avatar_url"]}" style="width:42px; height:42px; border-radius:50%; object-fit:cover; border:2px solid #FEAF76;" />'
            if user.get("avatar_url")
            else f'<div style="width:42px; height:42px; border-radius:50%; background:#468D8B; color:#F6DAC0; display:flex; align-items:center; justify-content:center; font-weight:700; font-size:1.1rem; border:1px solid #74B3A8;">{(user["full_name"] or user["username"])[0].upper()}</div>'
        )
        st.markdown(
            clean_html(
                f"""
                <div class="glass-panel" style="padding:14px; margin-bottom:14px;">
                    <div style="display:flex; align-items:center; gap:10px;">
                        {avatar_html}
                        <div>
                            <div style="font-weight:700; font-size:0.95rem; color:#F6DAC0;">{user['full_name'] or user['username']}</div>
                            <div style="font-size:0.75rem; color:#FEAF76; font-weight:600;">{rank_title}</div>
                        </div>
                    </div>
                    <div style="display:flex; justify-content:space-between; margin-top:10px; padding-top:8px; border-top:1px solid rgba(116,179,168,0.22); font-size:0.8rem; color:#74B3A8;">
                        <span>XP <b style="color:#F6DAC0;">{user['xp'] or 0}</b></span>
                        <span>Streak <b style="color:#FEAF76;">{user['streak_days'] or 1}d</b></span>
                    </div>
                </div>
                """
            ),
            unsafe_allow_html=True,
        )

        st.markdown("##### WORKSPACE")
        if st.button("3D Archipelago Map", use_container_width=True):
            st.session_state["nav_page"] = "Learning Map"
            st.session_state["creating_new_map"] = False
            st.rerun()
        if st.button("Analytics & Export", use_container_width=True):
            st.session_state["nav_page"] = "Analytics"
            st.rerun()
        if st.button("Account & Security", use_container_width=True):
            st.session_state["nav_page"] = "Account"
            st.rerun()

        st.markdown("---")
        st.markdown("##### STUDY ROADMAPS")
        if user_maps:
            map_options = {m["id"]: f"{m['goal'][:26]} ({m['current_level']})" for m in user_maps}
            current_id = active_map["id"] if active_map else user_maps[0]["id"]
            selected_map_id = st.selectbox(
                "Active Roadmap",
                options=list(map_options.keys()),
                format_func=lambda mid: map_options[mid],
                index=list(map_options.keys()).index(current_id),
                label_visibility="collapsed",
            )
            if active_map and selected_map_id != active_map["id"]:
                set_active_map(user["id"], selected_map_id)
                st.session_state["selected_level"] = 1
                st.session_state["creating_new_map"] = False
                st.rerun()

            c_new, c_del = st.columns(2)
            if c_new.button("New Plan", use_container_width=True):
                st.session_state["creating_new_map"] = True
                st.session_state["nav_page"] = "Learning Map"
                st.rerun()
            if c_del.button("Delete", use_container_width=True):
                st.session_state["confirm_del_map"] = True

            if st.session_state.get("confirm_del_map") and active_map:
                st.warning(f"Delete '{active_map['goal']}'?")
                y_c, n_c = st.columns(2)
                if y_c.button("Confirm", use_container_width=True):
                    delete_map_by_id(user["id"], active_map["id"])
                    st.session_state["confirm_del_map"] = False
                    st.session_state["selected_level"] = 1
                    st.rerun()
                if n_c.button("Cancel", use_container_width=True):
                    st.session_state["confirm_del_map"] = False
                    st.rerun()
        else:
            st.caption("No study roadmaps yet.")

        st.markdown("---")
        st.markdown("##### GROQ AI ENGINE")
        st.selectbox(
            "Model",
            options=[
                "Auto (Groq Fastest)",
                "openai/gpt-oss-20b",
                "openai/gpt-oss-120b",
                "qwen/qwen3.8-27b",
            ],
            key="selected_ai_model",
        )
        if not get_config("GROQ_API_KEY"):
            key_in = st.text_input("Groq API Key", type="password", placeholder="gsk_...")
            if key_in:
                st.session_state["GROQ_API_KEY"] = key_in
                st.rerun()
        else:
            st.caption("Groq LPU Ready • SQLite WAL Active")

        if st.button("Log Out", use_container_width=True):
            delete_session_token(session_token)
            st.query_params.clear()
            st.session_state.clear()
            st.rerun()


# ==============================================================================
# ONBOARDING: CREATE NEW ROADMAP
# ==============================================================================
def render_create_map_view(user: dict, has_existing_maps: bool):
    st.markdown(
        clean_html(
            f"""
            <div class="hero-shell">
                <span class="pill pill-peach">NEW ARCHIPELAGO</span>
                <h2 style="margin:10px 0 6px;">Create a 3D Study World</h2>
                <p style="color:#74B3A8; margin:0;">Enter your goal to generate a structured curriculum cached in SQLite WAL and powered by Groq.</p>
                {hero_mountain_svg()}
            </div>
            """
        ),
        unsafe_allow_html=True,
    )

    if has_existing_maps and st.button("← Back to Active Map"):
        st.session_state["creating_new_map"] = False
        st.rerun()

    col_l, col_m, col_r = st.columns([0.4, 2.2, 0.4])
    with col_m:
        st.markdown('<div class="glass-panel">', unsafe_allow_html=True)
        with st.form("v3_create_map_form"):
            c1, c2 = st.columns([2, 1])
            full_name = c1.text_input("Your Name", value=user["full_name"] or "")
            age = c2.number_input("Age", min_value=8, max_value=100, value=user["age"] or 19)
            goal = st.text_input("Target Goal, Exam, or Skill", placeholder="e.g. Cisco CCNA 200-301, Python DSA, Cyber Security")
            c3, c4 = st.columns(2)
            current_level = c3.selectbox("Current Level", ["Beginner", "Intermediate", "Advanced"])
            timeline = c4.text_input("Timeline", placeholder="e.g. 6 Weeks, 45 Days")

            if st.form_submit_button("Generate 3D Archipelago (+50 XP)", use_container_width=True):
                if not full_name.strip() or not goal.strip() or not timeline.strip():
                    st.error("Please fill in Name, Target Goal, and Timeline.")
                else:
                    with st.spinner("Generating roadmap via Groq LPU..."):
                        try:
                            from_cache = generate_and_save_roadmap(user["id"], full_name, age, goal, current_level, timeline)
                            st.session_state["creating_new_map"] = False
                            st.session_state["selected_level"] = 1
                            st.toast("Loaded instantly from shared syllabus cache!" if from_cache else "Generated fresh roadmap with Groq AI!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Failed to generate roadmap: {e}")
        st.markdown("</div>", unsafe_allow_html=True)


# ==============================================================================
# MAIN 3D PYDECK MAP & STAGE ARENA
# ==============================================================================
def render_learning_map_view(user: dict, study_map: dict, levels: list[dict], session_token: str):
    completed_count = sum(1 for l in levels if l["is_completed"] == 1)
    total_count = len(levels)
    pct = int((completed_count / total_count) * 100) if total_count else 0

    st.markdown(
        clean_html(
            f"""
            <div class="hero-shell">
                <div style="display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:14px;">
                    <div>
                        <span class="pill pill-teal">{study_map['current_level']} • {study_map['timeline']}</span>
                        <h2 style="margin:10px 0 4px;">{study_map['goal']}</h2>
                        <p style="color:#74B3A8; margin:0;">Cleared {completed_count} of {total_count} islands ({pct}%). Click any unlocked 3D pedestal to enter.</p>
                    </div>
                    <div style="background:rgba(33,56,67,0.75); border:1px solid rgba(254,175,118,0.4); border-radius:14px; padding:12px 18px; text-align:right;">
                        <div style="font-size:0.72rem; color:#74B3A8; letter-spacing:0.06em;">TOTAL XP</div>
                        <div style="font-family:'Space Grotesk',sans-serif; font-size:1.4rem; font-weight:700; color:#FEAF76;">{user['xp'] or 0} XP</div>
                    </div>
                </div>
                {hero_mountain_svg()}
            </div>
            """
        ),
        unsafe_allow_html=True,
    )

    if st.session_state.get("selected_level") is None:
        st.session_state["selected_level"] = next((l["level_number"] for l in levels if l["is_completed"] == 0), 1)
    selected_num = st.session_state["selected_level"]
    if not is_level_unlocked(levels, selected_num):
        selected_num = 1
        st.session_state["selected_level"] = 1

    # Interactive 3D PyDeck Map with Click-to-Select
    deck = build_pydeck_roadmap(levels, selected_num)
    map_event = st.pydeck_chart(
        deck,
        use_container_width=True,
        height=430,
        on_select="rerun",
        selection_mode="single-object",
        key=f"pydeck_map_{study_map['id']}",
    )

    if map_event and hasattr(map_event, "selection") and map_event.selection.objects:
        picked_objs = (
            map_event.selection.objects.get("stage-columns")
            or map_event.selection.objects.get("stage-rings")
            or []
        )
        if picked_objs:
            clicked_lvl = int(picked_objs[0].get("level_number", selected_num))
            if clicked_lvl != selected_num and is_level_unlocked(levels, clicked_lvl):
                st.session_state["selected_level"] = clicked_lvl
                st.rerun()
            elif not is_level_unlocked(levels, clicked_lvl):
                st.toast(f"Stage {clicked_lvl} is locked. Pass Stage {clicked_lvl - 1} with 70%+ first.")

    # Quick Stage Selector Drawer
    with st.expander("All Stages & Topic Previews", expanded=False):
        cols = st.columns(2)
        for idx, lvl in enumerate(levels):
            unlocked = is_level_unlocked(levels, lvl["level_number"])
            completed = lvl["is_completed"] == 1
            cls = "stage-tile-done" if completed else ("stage-tile" if unlocked else "stage-tile-locked")
            badge = (
                '<span class="pill pill-teal">Cleared</span>'
                if completed
                else ('<span class="pill pill-sage">Unlocked</span>' if unlocked else '<span class="pill pill-coral">Locked</span>')
            )
            with cols[idx % 2]:
                st.markdown(
                    clean_html(
                        f"""
                        <div class="{cls}">
                            <div style="display:flex; justify-content:space-between; align-items:center;">
                                <strong style="color:#F6DAC0;">L{lvl['level_number']}: {lvl['title']}</strong>
                                {badge}
                            </div>
                            <p style="margin:6px 0 0; font-size:0.84rem; color:#74B3A8;">{lvl['short_description']}</p>
                        </div>
                        """
                    ),
                    unsafe_allow_html=True,
                )
                if unlocked and st.button(f"Open Stage {lvl['level_number']}", key=f"open_stg_{lvl['id']}", use_container_width=True):
                    st.session_state["selected_level"] = lvl["level_number"]
                    st.rerun()

    # Active Stage Workspace
    active_lvl = next((l for l in levels if l["level_number"] == selected_num), levels[0])
    st.markdown(f"### Stage {active_lvl['level_number']} Studio: {active_lvl['title']}")

    with st.spinner("Loading study guide..."):
        try:
            study_notes = ensure_stage_notes(active_lvl, study_map["goal"], study_map["current_level"])
            active_lvl["study_content"] = study_notes
        except Exception as e:
            st.error(f"Study Guide Error: {e}")
            return

    tab_notes, tab_cards, tab_quiz, tab_tutor = st.tabs(
        ["Study Guide", "Flashcards", "Mastery Quiz (16–18 Qs)", "AI Tutor"]
    )

    with tab_notes:
        dl1, dl2 = st.columns([3, 1])
        dl1.caption("Structured briefing cached in SQLite WAL for instant offline reloads.")
        dl2.download_button(
            "Download Notes (.md)",
            data=f"# Stage {active_lvl['level_number']}: {active_lvl['title']}\n\n{study_notes}",
            file_name=f"Stage_{active_lvl['level_number']}_{active_lvl['title'][:20].replace(' ', '_')}.md",
            mime="text/markdown",
            use_container_width=True,
        )
        st.markdown('<div class="glass-panel">', unsafe_allow_html=True)
        st.markdown(study_notes)
        st.markdown("</div>", unsafe_allow_html=True)

    with tab_cards:
        with st.spinner("Loading flashcards..."):
            try:
                flashcards, _ = ensure_stage_assessment(active_lvl, study_map["goal"], study_map["current_level"])
            except Exception as e:
                st.error(f"Flashcard Error: {e}")
                flashcards = []

        if flashcards:
            idx_k, flip_k = f"fc_idx_{active_lvl['id']}", f"fc_flip_{active_lvl['id']}"
            st.session_state.setdefault(idx_k, 0)
            st.session_state.setdefault(flip_k, False)
            cur_idx = st.session_state[idx_k] % len(flashcards)
            card = flashcards[cur_idx]
            is_flipped = st.session_state[flip_k]

            st.markdown(
                clean_html(
                    f"""
                    <div class="flashcard-shell">
                        <span class="pill {'pill-peach' if is_flipped else 'pill-sage'}" style="margin-bottom:14px;">
                            CARD {cur_idx + 1} / {len(flashcards)} • {'ANSWER' if is_flipped else 'CONCEPT'}
                        </span>
                        <div style="font-size:1.22rem; font-weight:600; color:#F6DAC0; max-width:680px; line-height:1.5;">
                            {card['back_text'] if is_flipped else card['front_text']}
                        </div>
                    </div>
                    """
                ),
                unsafe_allow_html=True,
            )
            b1, b2, b3 = st.columns([1, 1.4, 1])
            if b1.button("Previous", key=f"prev_fc_{active_lvl['id']}", use_container_width=True):
                st.session_state[idx_k] = (cur_idx - 1) % len(flashcards)
                st.session_state[flip_k] = False
                st.rerun()
            if b2.button("Flip Card", key=f"flip_fc_{active_lvl['id']}", use_container_width=True):
                st.session_state[flip_k] = not is_flipped
                st.rerun()
            if b3.button("Next", key=f"next_fc_{active_lvl['id']}", use_container_width=True):
                st.session_state[idx_k] = (cur_idx + 1) % len(flashcards)
                st.session_state[flip_k] = False
                st.rerun()

    with tab_quiz:
        with st.spinner("Preparing assessment..."):
            try:
                _, questions = ensure_stage_assessment(active_lvl, study_map["goal"], study_map["current_level"])
            except Exception as e:
                st.error(f"Quiz Error: {e}")
                questions = []

        if questions:
            missed_qs = [q for q in questions if q["last_missed"] == 1]
            m1, m2, m3 = st.columns([1.5, 1.1, 1])
            quiz_mode = m1.radio(
                "Mode",
                ["Full Stage Quiz", f"Retry Wrong ({len(missed_qs)})"],
                horizontal=True,
                key=f"qmode_{active_lvl['id']}",
            )
            use_timer = m2.checkbox("15-Min Exam Timer", key=f"timer_{active_lvl['id']}")
            m3.markdown(
                f"<div style='text-align:right; padding-top:6px;'><span class='pill pill-peach'>Best: {active_lvl['best_quiz_score']:.0f}%</span></div>",
                unsafe_allow_html=True,
            )

            active_qs = missed_qs if (quiz_mode.startswith("Retry") and missed_qs) else questions
            t_key = f"q_start_{active_lvl['id']}"
            st.session_state.setdefault(t_key, time.time())
            if use_timer:
                rem = max(0, 900 - int(time.time() - st.session_state[t_key]))
                st.info(f"Time remaining: **{rem // 60:02d}:{rem % 60:02d}**")

            with st.form(f"v3_quiz_{active_lvl['id']}"):
                user_ans = {}
                for i, q in enumerate(active_qs, 1):
                    st.markdown(f"**Q{i}. {q['question_text']}**")
                    opts = {"A": f"A) {q['option_a']}", "B": f"B) {q['option_b']}", "C": f"C) {q['option_c']}", "D": f"D) {q['option_d']}"}
                    user_ans[q["id"]] = st.radio(
                        f"Q{i}",
                        list(opts.keys()),
                        format_func=lambda k, m=opts: m[k],
                        index=None,
                        key=f"ans_{active_lvl['id']}_{q['id']}",
                        label_visibility="collapsed",
                    )
                    st.markdown("<hr style='border-color:rgba(116,179,168,0.18); margin:10px 0;'>", unsafe_allow_html=True)

                sub_q = st.form_submit_button("Submit Assessment & Earn XP", use_container_width=True)

            if sub_q:
                unans = sum(1 for v in user_ans.values() if v is None)
                if unans > 0:
                    st.warning(f"Answer all {len(active_qs)} questions ({unans} remaining).")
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
                            """
                            INSERT INTO quiz_attempts (user_id, map_id, level_id, level_number, level_title, mode, score_pct, correct_count, total_count, duration_sec)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (user["id"], study_map["id"], active_lvl["id"], active_lvl["level_number"], active_lvl["title"],
                             "Retry Wrong" if quiz_mode.startswith("Retry") else "Full Quiz", score, hits, len(active_qs), dur),
                        )
                    xp = hits * 10
                    record_activity_and_xp(user["id"], xp_earned=xp)
                    st.session_state[f"res_{active_lvl['id']}"] = {"score": score, "hits": hits, "total": len(active_qs), "xp": xp, "rows": rows}
                    st.rerun()

            res = st.session_state.get(f"res_{active_lvl['id']}")
            if res:
                if res["score"] >= 70:
                    st.success(f"Passed! **{res['score']}%** ({res['hits']}/{res['total']}) • **+{res['xp']} XP**")
                else:
                    st.error(f"Score: **{res['score']}%** ({res['hits']}/{res['total']}) • **+{res['xp']} XP**. Score 70%+ to unlock the next stage.")
                with st.expander("Answer Explanations"):
                    for i, q, pick, ok in res["rows"]:
                        st.markdown(f"{'✅' if ok else '❌'} **Q{i}:** Picked `{pick}` | Answer `{q['correct_option']}` — *{q['explanation']}*")

    with tab_tutor:
        with get_conn() as conn:
            hist = conn.execute("SELECT role, content FROM tutor_messages WHERE level_id = ? ORDER BY id ASC", (active_lvl["id"],)).fetchall()
        for m in hist:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
        with st.form(f"tutor_{active_lvl['id']}", clear_on_submit=True):
            dq = st.text_input("Ask a question about this stage...")
            if st.form_submit_button("Ask AI Tutor (+15 XP)", use_container_width=True) and dq.strip():
                with get_conn() as conn:
                    conn.execute("INSERT INTO tutor_messages (level_id, role, content) VALUES (?, 'user', ?)", (active_lvl["id"], dq.strip()))
                with st.spinner("Thinking..."):
                    rep = ask_ai_doubt_tutor(active_lvl, study_map["goal"], dq.strip())
                with get_conn() as conn:
                    conn.execute("INSERT INTO tutor_messages (level_id, role, content) VALUES (?, 'assistant', ?)", (active_lvl["id"], rep))
                record_activity_and_xp(user["id"], xp_earned=15)
                st.rerun()

    st.markdown("---")
    can_done = active_lvl["quiz_passed"] == 1 or active_lvl["best_quiz_score"] >= 70.0
    if not can_done:
        st.checkbox(
            f"Stage {active_lvl['level_number']} Completion Gate Locked — Pass quiz with 70%+ (Best: {active_lvl['best_quiz_score']:.0f}%)",
            value=False, disabled=True, key=f"gl_{active_lvl['id']}",
        )
    else:
        chk = st.checkbox(
            f"Mark Stage {active_lvl['level_number']} Completed (+150 XP & Unlock Stage {active_lvl['level_number'] + 1})",
            value=bool(active_lvl["is_completed"]), key=f"go_{active_lvl['id']}",
        )
        if chk != bool(active_lvl["is_completed"]):
            with get_conn() as conn:
                conn.execute("UPDATE levels SET is_completed = ? WHERE id = ?", (1 if chk else 0, active_lvl["id"]))
            if chk:
                record_activity_and_xp(user["id"], xp_earned=150)
                if active_lvl["level_number"] < len(levels):
                    st.session_state["selected_level"] = active_lvl["level_number"] + 1
            st.rerun()


# ==============================================================================
# ANALYTICS, EXPORT & SERVER HEALTH
# ==============================================================================
def render_analytics_view(user: dict, study_map: dict | None, levels: list[dict]):
    st.markdown(
        clean_html(
            f"""
            <div class="hero-shell">
                <span class="pill pill-sage">PERFORMANCE INSIGHTS</span>
                <h2 style="margin:10px 0 6px;">Analytics &amp; Study Export</h2>
                <p style="color:#74B3A8; margin:0;">Track mastery scores, weak topics, and export your full curriculum report.</p>
                {hero_mountain_svg()}
            </div>
            """
        ),
        unsafe_allow_html=True,
    )
    if not study_map or not levels:
        st.info("Create a study roadmap first to view analytics.")
        return

    with get_conn() as conn:
        attempts = [dict(r) for r in conn.execute("SELECT * FROM quiz_attempts WHERE map_id = ? ORDER BY id ASC", (study_map["id"],)).fetchall()]
        cached_syllabi = conn.execute("SELECT COUNT(*) AS c FROM syllabus_cache").fetchone()["c"]

    done_lvls = sum(1 for l in levels if l["is_completed"] == 1)
    avg_score = sum(a["score_pct"] for a in attempts) / len(attempts) if attempts else 0.0
    rank_title, _, _ = get_rank_info(user["xp"] or 0)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Islands Cleared", f"{done_lvls} / {len(levels)}")
    k2.metric("Quiz Attempts", f"{len(attempts)}")
    k3.metric("Avg Score", f"{avg_score:.1f}%")
    k4.metric("Rank", rank_title)

    fig = make_subplots(
        rows=1, cols=2, column_widths=[0.68, 0.32],
        subplot_titles=("Best Score (%) per Stage", "Attempt Outcomes"),
        specs=[[{"type": "xy"}, {"type": "domain"}]],
    )
    fig.add_trace(
        go.Bar(
            x=[f"L{l['level_number']}" for l in levels],
            y=[l["best_quiz_score"] for l in levels],
            marker_color=["#468D8B" if l["is_completed"] else ("#FEAF76" if l["best_quiz_score"] >= 70 else "#DA6D58") for l in levels],
            text=[f"{l['best_quiz_score']:.0f}%" for l in levels],
            textposition="outside",
        ),
        row=1, col=1,
    )
    fig.add_hline(y=70, line_dash="dash", line_color="#FEAF76", row=1, col=1)

    p_cnt = sum(1 for a in attempts if a["score_pct"] >= 70)
    f_cnt = max(0, len(attempts) - p_cnt)
    fig.add_trace(
        go.Pie(
            labels=["Passed (70%+)", "Below 70%"] if attempts else ["No Attempts"],
            values=[p_cnt, f_cnt] if attempts else [1],
            hole=0.62,
            marker=dict(colors=["#468D8B", "#DA6D58"] if attempts else ["#213843"]),
        ),
        row=1, col=2,
    )
    fig.update_layout(
        paper_bgcolor="rgba(33,56,67,0.65)",
        plot_bgcolor="rgba(25,43,51,0.5)",
        font=dict(color="#F6DAC0", family="Inter, sans-serif"),
        height=390,
        showlegend=False,
        yaxis=dict(range=[0, 115], gridcolor="rgba(116,179,168,0.18)"),
    )
    st.plotly_chart(fig, use_container_width=True)

    # Full Progress Export (Markdown)
    report_lines = [f"# QuestMap Progress Report: {study_map['goal']}", f"- Learner: {user['full_name'] or user['username']}", f"- XP: {user['xp'] or 0} | Rank: {rank_title}", f"- Cached Syllabi in WAL DB: {cached_syllabi}", ""]
    for l in levels:
        status = "CLEARED" if l["is_completed"] else "PENDING"
        report_lines.append(f"- **L{l['level_number']}: {l['title']}** — {status} (Best: {l['best_quiz_score']:.0f}%)")
    st.download_button(
        "Export Full Progress Report (.md)",
        data="\n".join(report_lines),
        file_name=f"QuestMap_Report_{study_map['goal'][:20].replace(' ', '_')}.md",
        mime="text/markdown",
    )

    render_palette_showcase_footer()


# ==============================================================================
# ACCOUNT & SECURITY
# ==============================================================================
def render_account_view(user: dict, user_maps: list[dict], session_token: str):
    st.markdown(
        clean_html(
            f"""
            <div class="hero-shell">
                <span class="pill pill-peach">ACCOUNT &amp; SECURITY</span>
                <h2 style="margin:10px 0 6px;">Profile &amp; Session Settings</h2>
                {hero_mountain_svg()}
            </div>
            """
        ),
        unsafe_allow_html=True,
    )
    c1, c2 = st.columns([1.2, 1])
    with c1:
        st.markdown('<div class="glass-panel">', unsafe_allow_html=True)
        with st.form("upd_prof"):
            nn = st.text_input("Full Name", value=user["full_name"] or "")
            na = st.number_input("Age", min_value=8, max_value=100, value=user["age"] or 19)
            st.text_input("Gmail", value=user["email"] or "", disabled=True)
            if st.form_submit_button("Save Profile", use_container_width=True):
                with get_conn() as conn:
                    conn.execute("UPDATE users SET full_name=?, age=? WHERE id=?", (nn.strip(), int(na), user["id"]))
                st.success("Profile updated.")
                st.rerun()
        st.caption(f"Username: `{user['username']}` • Roadmaps: `{len(user_maps)}`")
        st.markdown("</div>", unsafe_allow_html=True)

    with c2:
        st.markdown('<div class="glass-panel">', unsafe_allow_html=True)
        if user.get("google_email"):
            st.success(f"Linked Google: **{user['google_email']}**")
        else:
            lurl = build_google_auth_url(f"link:{session_token}")
            if lurl:
                st.markdown(f'<a href="{lurl}" target="_self" class="google-oauth-btn">Link Google Account</a>', unsafe_allow_html=True)
            else:
                st.caption("Configure GOOGLE_CLIENT_ID / SECRET / REDIRECT_URI to enable one-click Google linking.")
        st.markdown("---")
        if st.button("Log Out", use_container_width=True):
            delete_session_token(session_token)
            st.query_params.clear()
            st.session_state.clear()
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)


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
    render_organized_sidebar(user, user_maps, active_map, session_token)

    nav = st.session_state.get("nav_page", "Learning Map")
    if nav == "Analytics":
        render_analytics_view(user, active_map, levels)
    elif nav == "Account":
        render_account_view(user, user_maps, session_token)
    elif not active_map or st.session_state.get("creating_new_map"):
        render_create_map_view(user, bool(user_maps))
    else:
        render_learning_map_view(user, active_map, levels, session_token)


if __name__ == "__main__":
    main()
