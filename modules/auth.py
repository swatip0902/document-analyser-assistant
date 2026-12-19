"""Authentication and user account management module."""

import pymysql
from werkzeug.security import generate_password_hash, check_password_hash
from utils.database import execute_query
from utils.helpers import validate_email, validate_password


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
