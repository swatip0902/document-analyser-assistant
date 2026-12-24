"""Authentication and user account management module."""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
import pymysql
from werkzeug.security import generate_password_hash, check_password_hash
from utils.database import execute_query
from utils.helpers import validate_email, validate_password
from utils.mailer import send_password_reset_email, get_email_provider_status

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


def register_user(name, email, password, confirm_password):
    """
    Validate and register a new user account.

    Returns:
        tuple[bool, str, int | None]: (success, message, user_id)
    """
    name = (name or "").strip()
    email = (email or "").strip().lower()
    password = password or ""
    confirm_password = confirm_password or ""

    if not name or len(name) < 2:
        return False, "Please enter your full name (at least 2 characters).", None
    if len(name) > 120:
        return False, "Name must be 120 characters or fewer.", None
    if not validate_email(email):
        return False, "Please enter a valid email address.", None

    is_valid_pw, pw_error = validate_password(password)
    if not is_valid_pw:
        return False, pw_error, None
    if password != confirm_password:
        return False, "Passwords do not match.", None

    # Prevent duplicate accounts
    existing = execute_query(
        "SELECT user_id FROM users WHERE email = %s",
        (email,),
        fetch_one=True,
    )
    if existing:
        return False, "An account with this email already exists. Please log in.", None

    password_hash = generate_password_hash(password)

    try:
        user_id = execute_query(
            "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s)",
            (name, email, password_hash),
            commit=True,
        )
        # Create default preferences row for the new user
        execute_query(
            "INSERT INTO user_settings (user_id) VALUES (%s)",
            (user_id,),
            commit=True,
        )
        return True, "Account created successfully! Welcome aboard.", user_id
    except pymysql.IntegrityError:
        return False, "An account with this email already exists.", None


def authenticate_user(email, password):
    """
    Verify user credentials for login.

    Returns:
        tuple[bool, str, dict | None]: (success, message, user_dict)
    """
    email = (email or "").strip().lower()
    password = password or ""

    if not email or not password:
        return False, "Please enter both your email and password.", None

    user = execute_query(
        "SELECT user_id, name, email, password_hash, created_at FROM users WHERE email = %s",
        (email,),
        fetch_one=True,
    )
    if not user or not check_password_hash(user["password_hash"], password):
        return False, "Invalid email or password. Please try again.", None

    # Never pass password_hash into session or templates
    safe_user = {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
        "created_at": user["created_at"],
    }
    return True, "Logged in successfully.", safe_user


def get_user_by_id(user_id):
    """Fetch public profile fields for a user (excludes password_hash)."""
    return execute_query(
        "SELECT user_id, name, email, created_at FROM users WHERE user_id = %s",
        (user_id,),
        fetch_one=True,
    )


def get_user_settings(user_id):
    """Fetch user preferences, creating default settings if missing."""
    settings = execute_query(
        """
        SELECT default_summary_type, default_quiz_count, show_page_references, updated_at
        FROM user_settings
        WHERE user_id = %s
        """,
        (user_id,),
        fetch_one=True,
    )
    if not settings:
        execute_query(
            "INSERT IGNORE INTO user_settings (user_id) VALUES (%s)",
            (user_id,),
            commit=True,
        )
        return {
            "default_summary_type": "short",
            "default_quiz_count": 5,
            "show_page_references": True,
            "updated_at": None,
        }
    return settings


def update_user_profile(user_id, name, email):
    """Update a user's display name and email safely."""
    name = (name or "").strip()
    email = (email or "").strip().lower()

    if not name or len(name) < 2:
        return False, "Name must be at least 2 characters."
    if not validate_email(email):
        return False, "Please enter a valid email address."

    conflict = execute_query(
        "SELECT user_id FROM users WHERE email = %s AND user_id != %s",
        (email, user_id),
        fetch_one=True,
    )
    if conflict:
        return False, "That email is already used by another account."

    execute_query(
        "UPDATE users SET name = %s, email = %s WHERE user_id = %s",
        (name, email, user_id),
        commit=True,
    )
    return True, "Profile updated successfully."


def change_user_password(user_id, current_password, new_password, confirm_password):
    """Verify current password before updating to a new hashed password."""
    user = execute_query(
        "SELECT password_hash FROM users WHERE user_id = %s",
        (user_id,),
        fetch_one=True,
    )
    if not user or not check_password_hash(user["password_hash"], current_password or ""):
        return False, "Current password is incorrect."

    is_valid, err = validate_password(new_password)
    if not is_valid:
        return False, err
    if new_password != confirm_password:
        return False, "New passwords do not match."

    new_hash = generate_password_hash(new_password)
    execute_query(
        "UPDATE users SET password_hash = %s WHERE user_id = %s",
        (new_hash, user_id),
        commit=True,
    )
    return True, "Password changed successfully."


def update_user_settings(user_id, default_summary_type, default_quiz_count, show_page_references):
    """Save AI preference settings for the logged-in user."""
    allowed_summaries = {
        "short",
        "detailed",
        "chapter_wise",
        "important_points",
        "key_definitions",
    }
    if default_summary_type not in allowed_summaries:
        default_summary_type = "short"

    try:
        quiz_count = int(default_quiz_count)
    except (TypeError, ValueError):
        quiz_count = 5
    quiz_count = max(1, min(15, quiz_count))

    show_refs = 1 if show_page_references else 0

    execute_query(
        """
        INSERT INTO user_settings
            (user_id, default_summary_type, default_quiz_count, show_page_references)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            default_summary_type = VALUES(default_summary_type),
            default_quiz_count = VALUES(default_quiz_count),
            show_page_references = VALUES(show_page_references)
        """,
        (user_id, default_summary_type, quiz_count, show_refs),
        commit=True,
    )
    return True, "Settings saved successfully."


def ensure_reset_table():
    """Auto-create password_reset_tokens table if not yet present in DB."""
    execute_query(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            token_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            otp_hash CHAR(64) NOT NULL,
            expires_at DATETIME NOT NULL,
            attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
            used BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_reset_user
                FOREIGN KEY (user_id) REFERENCES users(user_id)
                ON DELETE CASCADE,
            INDEX idx_reset_user_active (user_id, used, expires_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        commit=True,
    )


def _hash_otp(otp_code):
    """Hash a 6-digit OTP using SHA-256 before storing in MySQL."""
    return hashlib.sha256(str(otp_code).strip().encode("utf-8")).hexdigest()


def request_password_reset(email):
    """
    Generate a secure 6-digit OTP and email it to the registered address.

    Uses generic confirmation text when email is not found to prevent
    account enumeration attacks.
    """
    email = (email or "").strip().lower()
    if not validate_email(email):
        return False, "Please enter a valid email address."

    mail_ready, _provider = get_email_provider_status()
    if not mail_ready:
        return (
            False,
            "Password reset email service is not configured yet. Please contact the administrator.",
        )

    ensure_reset_table()

    user = execute_query(
        "SELECT user_id, name, email FROM users WHERE email = %s",
        (email,),
        fetch_one=True,
    )
    if not user:
        # Generic success message prevents attackers from probing registered emails
        return (
            True,
            "If an account exists for that email, a 6-digit verification code has been sent.",
        )

    # Cooldown check (prevent rapid spam requests)
    recent = execute_query(
        """
        SELECT created_at FROM password_reset_tokens
        WHERE user_id = %s
        ORDER BY created_at DESC, token_id DESC
        LIMIT 1
        """,
        (user["user_id"],),
        fetch_one=True,
    )
    if recent and recent.get("created_at"):
        elapsed = (datetime.now() - recent["created_at"]).total_seconds()
        if 0 <= elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait_sec = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            return False, f"Please wait {wait_sec} seconds before requesting another code."

    # Invalidate older active codes for this user
    execute_query(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = %s AND used = 0",
        (user["user_id"],),
        commit=True,
    )

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = _hash_otp(otp_code)
    expires_at = datetime.now() + timedelta(minutes=OTP_EXPIRY_MINUTES)

    token_id = execute_query(
        """
        INSERT INTO password_reset_tokens (user_id, otp_hash, expires_at)
        VALUES (%s, %s, %s)
        """,
        (user["user_id"], otp_hash, expires_at),
        commit=True,
    )

    sent, send_msg = send_password_reset_email(
        user["email"], user["name"], otp_code, expires_minutes=OTP_EXPIRY_MINUTES
    )
    if not sent:
        # Roll back unused token if delivery failed
        execute_query(
            "DELETE FROM password_reset_tokens WHERE token_id = %s",
            (token_id,),
            commit=True,
        )
        return False, send_msg

    return (
        True,
        "If an account exists for that email, a 6-digit verification code has been sent.",
    )


def reset_password_with_otp(email, otp_code, new_password, confirm_password):
    """Verify the emailed 6-digit OTP and reset the user's password securely."""
    email = (email or "").strip().lower()
    otp_code = (otp_code or "").strip()

    if not validate_email(email):
        return False, "Please enter a valid email address."
    if not (otp_code.isdigit() and len(otp_code) == 6):
        return False, "Please enter the 6-digit verification code from your email."

    is_valid_pw, pw_err = validate_password(new_password)
    if not is_valid_pw:
        return False, pw_err
    if new_password != confirm_password:
        return False, "New passwords do not match."

    ensure_reset_table()

    user = execute_query(
        "SELECT user_id FROM users WHERE email = %s",
        (email,),
        fetch_one=True,
    )
    if not user:
        return False, "Invalid or expired verification code."

    token = execute_query(
        """
        SELECT token_id, otp_hash, expires_at, attempts
        FROM password_reset_tokens
        WHERE user_id = %s AND used = 0
        ORDER BY token_id DESC
        LIMIT 1
        """,
        (user["user_id"],),
        fetch_one=True,
    )
    if not token:
        return False, "Invalid or expired verification code. Please request a new one."

    if datetime.now() > token["expires_at"]:
        execute_query(
            "UPDATE password_reset_tokens SET used = 1 WHERE token_id = %s",
            (token["token_id"],),
            commit=True,
        )
        return False, "Your verification code has expired. Please request a new one."

    if int(token["attempts"]) >= OTP_MAX_ATTEMPTS:
        execute_query(
            "UPDATE password_reset_tokens SET used = 1 WHERE token_id = %s",
            (token["token_id"],),
            commit=True,
        )
        return False, "Too many incorrect attempts. Please request a new verification code."

    expected_hash = token["otp_hash"]
    submitted_hash = _hash_otp(otp_code)

    if not hmac.compare_digest(expected_hash, submitted_hash):
        new_attempts = int(token["attempts"]) + 1
        mark_used = 1 if new_attempts >= OTP_MAX_ATTEMPTS else 0
        execute_query(
            "UPDATE password_reset_tokens SET attempts = %s, used = %s WHERE token_id = %s",
            (new_attempts, mark_used, token["token_id"]),
            commit=True,
        )
        remaining = max(0, OTP_MAX_ATTEMPTS - new_attempts)
        if remaining == 0:
            return False, "Too many incorrect attempts. Please request a new verification code."
        return False, f"Incorrect verification code. {remaining} attempt(s) remaining."

    new_hash = generate_password_hash(new_password)
    execute_query(
        "UPDATE users SET password_hash = %s WHERE user_id = %s",
        (new_hash, user["user_id"]),
        commit=True,
    )
    # Invalidate all open reset codes for this user
    execute_query(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = %s AND used = 0",
        (user["user_id"],),
        commit=True,
    )
    return True, "Your password has been reset successfully! You can now log in."
