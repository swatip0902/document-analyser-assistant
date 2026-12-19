"""Shared helper utilities for validation, auth guards, and text parsing."""

import re
from functools import wraps
from flask import session, redirect, url_for, flash, request, jsonify
from config import Config

# Marker format used when saving extracted PDF text per page
PAGE_MARKER_PATTERN = re.compile(r"\[\[PAGE\s+(\d+)\]\]\s*")
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def login_required(view_func):
    """Protect routes so only authenticated users can access them."""

    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            # Return JSON 401 for AJAX/API calls instead of redirecting to HTML
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Please log in to continue."}), 401
            flash("Please log in to access that page.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped_view


def allowed_file(filename):
    """Return True only if filename has an allowed extension (.pdf)."""
    if not filename or "." not in filename:
        return False
    extension = filename.rsplit(".", 1)[1].lower()
    return extension in Config.ALLOWED_EXTENSIONS


def format_file_size(num_bytes):
    """Convert raw byte counts into readable strings (e.g., '2.4 MB')."""
    if not num_bytes or num_bytes < 0:
        return "0 B"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} TB"


def validate_email(email):
    """Return True if email looks valid."""
    return bool(email and EMAIL_PATTERN.match(email.strip()))


def validate_password(password):
    """Validate password strength (beginner-friendly minimum rules)."""
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    return True, ""


def sanitize_page_text(text):
    """Clean control characters and normalize excessive whitespace."""
    if not text:
        return ""
    cleaned = text.replace("\x00", " ")
    # Normalize Windows/old Mac line endings
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse 3+ blank lines down to 2
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_pages_from_stored_text(extracted_text):
    """
    Parse stored page-marked text back into a list of (page_number, text) tuples.

    Example stored format:
        [[PAGE 1]]
        First page content...
        [[PAGE 2]]
        Second page content...
    """
    if not extracted_text:
        return []

    parts = PAGE_MARKER_PATTERN.split(extracted_text)
    if len(parts) < 3:
        # Fallback if text has no markers
        return [(1, extracted_text.strip())]

    pages = []
    # parts looks like: [prefix, "1", page1_text, "2", page2_text, ...]
    for i in range(1, len(parts) - 1, 2):
        page_num = int(parts[i])
        page_text = parts[i + 1].strip()
        if page_text:
            pages.append((page_num, page_text))
    return pages


def get_plain_text_without_markers(extracted_text):
    """Return extracted text stripped of [[PAGE N]] markers."""
    if not extracted_text:
        return ""
    return PAGE_MARKER_PATTERN.sub("", extracted_text).strip()
