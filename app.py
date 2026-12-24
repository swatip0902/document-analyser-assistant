"""Main Flask application for Document Intelligence Assistant."""

import io
import os
import pymysql
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, jsonify
from config import Config
from modules.auth import (
    register_user,
    authenticate_user,
    get_user_by_id,
    get_user_settings,
    update_user_profile,
    change_user_password,
    update_user_settings,
    request_password_reset,
    reset_password_with_otp,
)
from utils.database import test_connection
from utils.mailer import get_email_provider_status
from modules.document_processor import (
    save_and_process_pdf,
    get_user_documents,
    get_user_document_by_id,
    delete_user_document,
    get_dashboard_stats,
    _is_safe_upload_path,
)
from modules.ai_assistant import ask_document_question, get_chat_history, clear_chat_history
from modules.summarizer import (
    SUMMARY_MODES,
    generate_document_summary,
    get_user_summaries,
    get_summary_by_id,
    delete_summary,
    build_summary_txt_bytes,
    build_summary_pdf_bytes,
)
from modules.quiz_generator import (
    QUESTION_TYPES,
    generate_quiz,
    get_user_quiz_questions,
    get_quiz_counts_by_type,
    grade_quiz_attempt,
    clear_document_quiz,
)
from modules.search_engine import search_user_documents
from utils.helpers import login_required, format_file_size

app = Flask(__name__)
app.config.from_object(Config)

# Ensure uploads folder exists at startup
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# ---------------------------------------------------------------------------
# Template Helpers & Security Headers
# ---------------------------------------------------------------------------
@app.context_processor
def inject_current_user():
    """Make basic logged-in user details available to all templates."""
    return {
        "current_user_id": session.get("user_id"),
        "current_user_name": session.get("user_name"),
        "current_user_email": session.get("user_email"),
    }


@app.template_filter("format_size")
def format_size_filter(num_bytes):
    return format_file_size(num_bytes)


@app.after_request
def add_security_headers(response):
    """Apply basic browser security headers to every response."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


# ---------------------------------------------------------------------------
# Public & Authentication Routes
# ---------------------------------------------------------------------------
@app.route("/favicon.ico")
def favicon():
    """Serve the app favicon directly for legacy browser requests."""
    return send_file(
        os.path.join(app.root_path, "static", "images", "favicon.ico"),
        mimetype="image/vnd.microsoft.icon",
    )


@app.route("/health")
def health_check():
    """Lightweight health check endpoint for Render deployment."""
    return jsonify({"status": "ok"}), 200


@app.route("/")
def index():
    """Public SaaS landing page."""
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user account."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        try:
            ok, message, user_id = register_user(name, email, password, confirm_password)
        except pymysql.MySQLError:
            flash("Database connection failed. Please ensure WAMP MySQL is running.", "error")
            return render_template("register.html", form_name=name, form_email=email), 500

        if ok:
            session.clear()
            session.permanent = True
            session["user_id"] = user_id
            session["user_name"] = name.strip()
            session["user_email"] = email.strip().lower()
            flash(message, "success")
            return redirect(url_for("dashboard"))

        flash(message, "error")
        return render_template("register.html", form_name=name, form_email=email), 400

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Log in an existing user."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        try:
            ok, message, user = authenticate_user(email, password)
        except pymysql.MySQLError:
            flash("Database connection failed. Please ensure WAMP MySQL is running.", "error")
            return render_template("login.html", form_email=email), 500

        if ok:
            session.clear()
            session.permanent = True
            session["user_id"] = user["user_id"]
            session["user_name"] = user["name"]
            session["user_email"] = user["email"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("dashboard"))

        flash(message, "error")
        return render_template("login.html", form_email=email), 401

    return render_template("login.html")


@app.route("/logout")
def logout():
    """Log out the current user and clear session data."""
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("login"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Request a 6-digit email OTP verification code to reset password."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        try:
            ok, message = request_password_reset(email)
        except pymysql.MySQLError:
            flash("Database connection failed. Please try again shortly.", "error")
            return render_template("forgot_password.html", form_email=email), 500

        if ok:
            session["reset_email"] = email
            flash(message, "success")
            return redirect(url_for("reset_password"))

        flash(message, "error")
        return render_template("forgot_password.html", form_email=email), 400

    return render_template("forgot_password.html", form_email=session.get("reset_email", ""))


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    """Verify the 6-digit email OTP and save the user's new password."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        otp_code = (request.form.get("otp_code") or "").strip()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        try:
            ok, message = reset_password_with_otp(email, otp_code, new_password, confirm_password)
        except pymysql.MySQLError:
            flash("Database connection failed. Please try again shortly.", "error")
            return render_template("reset_password.html", form_email=email), 500

        if ok:
            session.pop("reset_email", None)
            flash(message, "success")
            return redirect(url_for("login"))

        flash(message, "error")
        return render_template("reset_password.html", form_email=email), 400

    return render_template("reset_password.html", form_email=session.get("reset_email", ""))


# ---------------------------------------------------------------------------
# Authenticated Workspace Routes (Implemented step-by-step in Milestones 3-8)
# ---------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    try:
        stats = get_dashboard_stats(session["user_id"])
    except pymysql.MySQLError:
        flash("Could not load dashboard stats. Please verify WAMP MySQL is running.", "error")
        stats = {
            "total_documents": 0,
            "completed_documents": 0,
            "total_bytes": 0,
            "total_questions": 0,
            "total_summaries": 0,
            "recent_documents": [],
            "recent_activities": [],
            "latest_summary": None,
        }
    return render_template("dashboard.html", stats=stats)


@app.route("/documents")
@login_required
def documents():
    try:
        docs = get_user_documents(session["user_id"])
    except pymysql.MySQLError:
        flash("Database error while loading your documents.", "error")
        docs = []
    total_bytes = sum(int(d.get("file_size_bytes") or 0) for d in docs)
    return render_template(
        "documents.html",
        documents=docs,
        total_bytes=total_bytes,
        max_upload_mb=Config.MAX_UPLOAD_MB,
    )


@app.route("/documents/upload", methods=["POST"])
@login_required
def upload_document():
    file_storage = request.files.get("pdf_file")
    try:
        ok, message, _doc_id = save_and_process_pdf(file_storage, session["user_id"])
    except pymysql.MySQLError:
        flash("Database connection failed while saving your document.", "error")
        return redirect(url_for("documents"))

    flash(message, "success" if ok else "error")
    return redirect(url_for("documents"))


@app.route("/documents/<int:document_id>/view")
@login_required
def view_document(document_id):
    doc = get_user_document_by_id(document_id, session["user_id"], include_text=False)
    if not doc or not doc.get("file_path"):
        flash("Document not found or access denied.", "error")
        return redirect(url_for("documents"))
    if not _is_safe_upload_path(doc["file_path"]) or not os.path.exists(doc["file_path"]):
        flash("The PDF file is missing on the server.", "error")
        return redirect(url_for("documents"))
    return send_file(
        doc["file_path"],
        mimetype="application/pdf",
        download_name=doc["document_name"],
        as_attachment=False,
    )


@app.route("/documents/<int:document_id>/delete", methods=["POST"])
@login_required
def delete_document(document_id):
    try:
        ok, message = delete_user_document(document_id, session["user_id"])
    except pymysql.MySQLError:
        flash("Database error while deleting the document.", "error")
        return redirect(url_for("documents"))

    flash(message, "success" if ok else "error")
    return redirect(url_for("documents"))


@app.route("/chat")
@login_required
def document_chat():
    user_id = session["user_id"]
    docs = get_user_documents(user_id, status_filter="completed")
    selected_id = request.args.get("doc_id", type=int)

    active_doc = None
    history = []
    if docs:
        if selected_id:
            active_doc = next((d for d in docs if d["document_id"] == selected_id), None)
        if not active_doc:
            active_doc = docs[0]
        history = get_chat_history(user_id, active_doc["document_id"])

    return render_template(
        "document_chat.html",
        documents=docs,
        active_doc=active_doc,
        history=history,
    )


@app.route("/api/chat/ask", methods=["POST"])
@login_required
def api_chat_ask():
    data = request.get_json(silent=True) or {}
    document_id = data.get("document_id")
    question = data.get("question", "")

    try:
        document_id = int(document_id)
    except (TypeError, ValueError):
        return jsonify({"error": "Please select a valid document."}), 400

    try:
        ok, payload = ask_document_question(session["user_id"], document_id, question)
    except pymysql.MySQLError:
        return jsonify({"error": "Database error while saving your question."}), 500

    if not ok:
        return jsonify(payload), 400
    return jsonify(payload), 200


@app.route("/chat/<int:document_id>/clear", methods=["POST"])
@login_required
def clear_chat(document_id):
    ok, message = clear_chat_history(session["user_id"], document_id)
    flash(message, "success" if ok else "error")
    return redirect(url_for("document_chat", doc_id=document_id))


@app.route("/summarizer")
@login_required
def summarizer():
    user_id = session["user_id"]
    docs = get_user_documents(user_id, status_filter="completed")
    summaries = get_user_summaries(user_id)
    user_prefs = get_user_settings(user_id)

    selected_doc_id = request.args.get("doc_id", type=int)
    selected_summary_id = request.args.get("summary_id", type=int)

    active_summary = None
    if summaries:
        if selected_summary_id:
            active_summary = next(
                (s for s in summaries if s["summary_id"] == selected_summary_id), None
            )
        if not active_summary:
            active_summary = summaries[0]

    if not selected_doc_id and docs:
        selected_doc_id = docs[0]["document_id"]

    return render_template(
        "summarizer.html",
        documents=docs,
        summaries=summaries,
        active_summary=active_summary,
        selected_doc_id=selected_doc_id,
        default_summary_type=user_prefs.get("default_summary_type", "short"),
        summary_modes=SUMMARY_MODES,
    )


@app.route("/summarizer/generate", methods=["POST"])
@login_required
def generate_summary():
    document_id = request.form.get("document_id", type=int)
    summary_type = request.form.get("summary_type", "short")

    if not document_id:
        flash("Please select a valid document.", "error")
        return redirect(url_for("summarizer"))

    try:
        ok, message, summary_id = generate_document_summary(
            session["user_id"], document_id, summary_type
        )
    except pymysql.MySQLError:
        flash("Database error while saving summary.", "error")
        return redirect(url_for("summarizer"))

    flash(message, "success" if ok else "error")
    if ok and summary_id:
        return redirect(url_for("summarizer", summary_id=summary_id))
    return redirect(url_for("summarizer", doc_id=document_id))


@app.route("/summarizer/<int:summary_id>/download/txt")
@login_required
def download_summary_txt(summary_id):
    summary = get_summary_by_id(summary_id, session["user_id"])
    if not summary:
        flash("Summary not found or access denied.", "error")
        return redirect(url_for("summarizer"))

    txt_bytes = build_summary_txt_bytes(summary)
    base_name = os.path.splitext(summary["document_name"])[0]
    return send_file(
        io.BytesIO(txt_bytes),
        mimetype="text/plain; charset=utf-8",
        as_attachment=True,
        download_name=f"{base_name}_{summary['summary_type']}_summary.txt",
    )


@app.route("/summarizer/<int:summary_id>/download/pdf")
@login_required
def download_summary_pdf(summary_id):
    summary = get_summary_by_id(summary_id, session["user_id"])
    if not summary:
        flash("Summary not found or access denied.", "error")
        return redirect(url_for("summarizer"))

    pdf_bytes = build_summary_pdf_bytes(summary)
    base_name = os.path.splitext(summary["document_name"])[0]
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{base_name}_{summary['summary_type']}_summary.pdf",
    )


@app.route("/summarizer/<int:summary_id>/delete", methods=["POST"])
@login_required
def delete_summary_route(summary_id):
    ok, message = delete_summary(summary_id, session["user_id"])
    flash(message, "success" if ok else "error")
    return redirect(url_for("summarizer"))


@app.route("/quiz")
@login_required
def quiz():
    user_id = session["user_id"]
    docs = get_user_documents(user_id, status_filter="completed")
    user_prefs = get_user_settings(user_id)

    selected_doc_id = request.args.get("doc_id", type=int)
    selected_type = request.args.get("qtype", "mcq")
    if selected_type not in QUESTION_TYPES:
        selected_type = "mcq"

    questions = []
    counts = {"mcq": 0, "true_false": 0, "short_answer": 0}
    if docs:
        if not selected_doc_id or not any(d["document_id"] == selected_doc_id for d in docs):
            selected_doc_id = docs[0]["document_id"]
        questions = get_user_quiz_questions(user_id, selected_doc_id, selected_type)
        counts = get_quiz_counts_by_type(user_id, selected_doc_id)

    return render_template(
        "quiz.html",
        documents=docs,
        selected_doc_id=selected_doc_id,
        selected_type=selected_type,
        question_types=QUESTION_TYPES,
        default_quiz_count=user_prefs.get("default_quiz_count", 5),
        questions=questions,
        counts=counts,
        quiz_result=None,
    )


@app.route("/quiz/generate", methods=["POST"])
@login_required
def generate_quiz_route():
    document_id = request.form.get("document_id", type=int)
    question_type = request.form.get("question_type", "mcq")
    num_questions = request.form.get("num_questions", 5, type=int)

    if not document_id:
        flash("Please select a valid document.", "error")
        return redirect(url_for("quiz"))

    try:
        ok, message, _count = generate_quiz(
            session["user_id"], document_id, question_type, num_questions
        )
    except pymysql.MySQLError:
        flash("Database error while saving quiz questions.", "error")
        return redirect(url_for("quiz"))

    flash(message, "success" if ok else "error")
    return redirect(url_for("quiz", doc_id=document_id, qtype=question_type))


@app.route("/quiz/submit", methods=["POST"])
@login_required
def submit_quiz_route():
    user_id = session["user_id"]
    document_id = request.form.get("document_id", type=int)
    question_type = request.form.get("question_type", "mcq")
    if question_type not in QUESTION_TYPES:
        question_type = "mcq"

    docs = get_user_documents(user_id, status_filter="completed")
    user_prefs = get_user_settings(user_id)
    if not document_id or not any(d["document_id"] == document_id for d in docs):
        flash("Invalid document selected.", "error")
        return redirect(url_for("quiz"))

    questions = get_user_quiz_questions(user_id, document_id, question_type)
    counts = get_quiz_counts_by_type(user_id, document_id)
    quiz_result = grade_quiz_attempt(questions, request.form)

    return render_template(
        "quiz.html",
        documents=docs,
        selected_doc_id=document_id,
        selected_type=question_type,
        question_types=QUESTION_TYPES,
        default_quiz_count=user_prefs.get("default_quiz_count", 5),
        questions=questions,
        counts=counts,
        quiz_result=quiz_result,
    )


@app.route("/quiz/<int:document_id>/clear", methods=["POST"])
@login_required
def clear_quiz_route(document_id):
    question_type = request.form.get("question_type")
    ok, message = clear_document_quiz(session["user_id"], document_id, question_type)
    flash(message, "success" if ok else "error")
    return redirect(url_for("quiz", doc_id=document_id, qtype=question_type or "mcq"))


@app.route("/search")
@login_required
def search():
    user_id = session["user_id"]
    query = (request.args.get("q") or "").strip()
    selected_doc_id = request.args.get("doc_id", type=int)

    docs = get_user_documents(user_id, status_filter="completed")
    results = []
    if query:
        try:
            results = search_user_documents(user_id, query, document_id=selected_doc_id)
        except pymysql.MySQLError:
            flash("Database error while searching your documents.", "error")

    return render_template(
        "search.html",
        documents=docs,
        query=query,
        selected_doc_id=selected_doc_id,
        results=results,
    )


@app.route("/profile")
@login_required
def profile():
    user_id = session["user_id"]
    user = get_user_by_id(user_id)
    if not user:
        session.clear()
        flash("Account not found. Please log in again.", "warning")
        return redirect(url_for("login"))
    stats = get_dashboard_stats(user_id)
    return render_template("profile.html", user=user, stats=stats)


@app.route("/profile/update", methods=["POST"])
@login_required
def update_profile_route():
    name = request.form.get("name", "")
    email = request.form.get("email", "")
    ok, message = update_user_profile(session["user_id"], name, email)
    if ok:
        session["user_name"] = name.strip()
        session["user_email"] = email.strip().lower()
    flash(message, "success" if ok else "error")
    return redirect(url_for("profile"))


@app.route("/profile/password", methods=["POST"])
@login_required
def change_password_route():
    ok, message = change_user_password(
        session["user_id"],
        request.form.get("current_password", ""),
        request.form.get("new_password", ""),
        request.form.get("confirm_password", ""),
    )
    flash(message, "success" if ok else "error")
    return redirect(url_for("profile"))


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    user_id = session["user_id"]
    if request.method == "POST":
        default_summary_type = request.form.get("default_summary_type", "short")
        default_quiz_count = request.form.get("default_quiz_count", 5)
        show_page_references = request.form.get("show_page_references") == "on"
        ok, message = update_user_settings(
            user_id, default_summary_type, default_quiz_count, show_page_references
        )
        flash(message, "success" if ok else "error")
        return redirect(url_for("settings"))

    prefs = get_user_settings(user_id)
    db_ok, db_status_msg = test_connection()
    email_configured, email_provider = get_email_provider_status()
    gemini_configured = bool(
        Config.GEMINI_API_KEY and Config.GEMINI_API_KEY != "your_gemini_api_key_here"
    )
    return render_template(
        "settings.html",
        prefs=prefs,
        summary_modes=SUMMARY_MODES,
        db_ok=db_ok,
        db_status_msg=db_status_msg,
        email_configured=email_configured,
        email_provider=email_provider,
        gemini_configured=gemini_configured,
        gemini_model=Config.GEMINI_MODEL,
        max_upload_mb=Config.MAX_UPLOAD_MB,
    )


# ---------------------------------------------------------------------------
# Friendly Error Handlers
# ---------------------------------------------------------------------------
@app.errorhandler(404)
def not_found_error(_error):
    flash("The page you requested was not found.", "warning")
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("index"))


@app.errorhandler(413)
def file_too_large_error(_error):
    flash(f"File is too large. Maximum allowed size is {Config.MAX_UPLOAD_MB} MB.", "error")
    return redirect(request.referrer or url_for("documents"))


@app.errorhandler(500)
def internal_server_error(_error):
    flash("Something went wrong on the server. Please try again.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=Config.DEBUG)
