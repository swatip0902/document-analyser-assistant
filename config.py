"""Application configuration loaded from environment variables (.env)."""

import os
from datetime import timedelta
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Load values from .env into environment variables
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    """Central settings class used by Flask and helper modules."""

    # Flask security & session settings
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-change-this-secret-key")
    DEBUG = os.getenv("FLASK_DEBUG", "False").lower() == "true"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=24)

    # MySQL database connection settings
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "document_intelligence_db")
    DB_SSL = os.getenv("DB_SSL", "False").lower() == "true"
    DB_SSL_CA = os.getenv("DB_SSL_CA", "").strip()

    # File upload settings
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    ALLOWED_EXTENSIONS = {"pdf"}
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "16"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024  # bytes (Flask enforces this)

    # Google Gemini API settings (server-side only, never exposed to JS)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    # Email settings for Forgot Password verification
    # Priority 1: Brevo HTTP API (recommended for Render Free - uses HTTPS port 443)
    # Priority 2: Resend HTTP API (HTTPS port 443)
    # Priority 3: Standard SMTP (local dev / paid plans; Render Free blocks SMTP ports)
    MAIL_FROM = os.getenv("MAIL_FROM", "").strip()
    MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME", "DocIntel AI").strip()
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
    RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER = os.getenv("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "True").lower() == "true"
