"""PDF validation, secure storage, PyMuPDF text extraction, and document queries."""

import os
import uuid
import pymupdf
from werkzeug.utils import secure_filename
from config import Config
from utils.database import execute_query
from utils.helpers import allowed_file, sanitize_page_text

PDF_MAGIC_BYTES = b"%PDF-"


def _is_safe_upload_path(file_path):
    """Ensure a file path resolves strictly inside Config.UPLOAD_FOLDER."""
    upload_root = os.path.abspath(Config.UPLOAD_FOLDER)
    target = os.path.abspath(file_path)
    return os.path.commonpath([upload_root, target]) == upload_root


def _read_and_validate_pdf_header(file_storage):
    """Check that the uploaded stream starts with %PDF- magic bytes and is non-empty."""
    stream = file_storage.stream
    current_pos = stream.tell()
    stream.seek(0)
    header = stream.read(5)
    stream.seek(0, os.SEEK_END)
    file_size = stream.tell()
    stream.seek(current_pos)

    if file_size == 0:
        return False, 0, "The uploaded file is empty."
    if file_size > Config.MAX_CONTENT_LENGTH:
        return False, file_size, f"File exceeds the {Config.MAX_UPLOAD_MB} MB upload limit."
    if header != PDF_MAGIC_BYTES:
        return False, file_size, "Invalid PDF file. Please upload a genuine PDF document."
    return True, file_size, ""


def extract_text_from_pdf(file_path):
    """
    Extract text page by page from a PDF using PyMuPDF.

    Returns:
        tuple[str, int]: (page_marked_text, page_count)

    Raises:
        ValueError: If PDF is encrypted, corrupt, empty, or scanned with no text.
    """
    try:
        doc = pymupdf.open(file_path)
    except Exception as exc:
        raise ValueError(f"Could not open PDF file (it may be corrupted): {exc}") from exc

    try:
        if doc.is_encrypted:
            raise ValueError(
                "This PDF is password-protected. Please unlock it and upload again."
            )

        page_count = len(doc)
        if page_count == 0:
            raise ValueError("This PDF has no pages.")

        page_blocks = []
        total_chars = 0

        for index in range(page_count):
            raw_text = doc[index].get_text("text") or ""
            cleaned = sanitize_page_text(raw_text)
            if cleaned:
                total_chars += len(cleaned)
                page_blocks.append(f"[[PAGE {index + 1}]]\n{cleaned}")

        if total_chars == 0:
            raise ValueError(
                "No extractable text found. This appears to be a scanned or image-only PDF."
            )

        return "\n\n".join(page_blocks), page_count
    finally:
        doc.close()


def save_and_process_pdf(file_storage, user_id):
    """
    Validate, securely store, record in MySQL, and extract text from an uploaded PDF.

    Returns:
        tuple[bool, str, int | None]: (success, message, document_id)
    """
    if not file_storage or not file_storage.filename:
        return False, "Please choose a PDF file to upload.", None

    original_name = os.path.basename(file_storage.filename).strip()
    if not allowed_file(original_name):
        return False, "Only PDF files (.pdf) are allowed.", None

    valid_header, file_size, header_error = _read_and_validate_pdf_header(file_storage)
    if not valid_header:
        return False, header_error, None

    # Clean display name (keep safe readable filename)
    display_name = secure_filename(original_name) or "document.pdf"
    if not display_name.lower().endswith(".pdf"):
        display_name += ".pdf"

    # Store on disk using a unique UUID name (prevents overwriting & path attacks)
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    stored_filename = f"u{user_id}_{uuid.uuid4().hex}.pdf"
    full_path = os.path.join(Config.UPLOAD_FOLDER, stored_filename)

    file_storage.stream.seek(0)
    file_storage.save(full_path)

    # Create DB record with 'processing' status first
    document_id = execute_query(
        """
        INSERT INTO documents
            (user_id, document_name, stored_filename, file_path, file_size_bytes, processing_status)
        VALUES (%s, %s, %s, %s, %s, 'processing')
        """,
        (user_id, display_name, stored_filename, full_path, file_size),
        commit=True,
    )

    try:
        extracted_text, page_count = extract_text_from_pdf(full_path)
        execute_query(
            """
            UPDATE documents
            SET extracted_text = %s,
                page_count = %s,
                processing_status = 'completed',
                error_message = NULL
            WHERE document_id = %s AND user_id = %s
            """,
            (extracted_text, page_count, document_id, user_id),
            commit=True,
        )
        return (
            True,
            f"'{display_name}' uploaded and processed ({page_count} page{'s' if page_count != 1 else ''}).",
            document_id,
        )
    except ValueError as exc:
        execute_query(
            """
            UPDATE documents
            SET processing_status = 'failed',
                error_message = %s
            WHERE document_id = %s AND user_id = %s
            """,
            (str(exc), document_id, user_id),
            commit=True,
        )
        return False, str(exc), document_id
    except Exception:
        execute_query(
            """
            UPDATE documents
            SET processing_status = 'failed',
                error_message = 'Unexpected error while processing this PDF.'
            WHERE document_id = %s AND user_id = %s
            """,
            (document_id, user_id),
            commit=True,
        )
        return False, "Unexpected error while processing this PDF.", document_id


def get_user_documents(user_id, status_filter=None, limit=None):
    """Fetch documents belonging strictly to the given user (no heavy text blob)."""
    params = [user_id]
    where = "WHERE user_id = %s"
    if status_filter:
        where += " AND processing_status = %s"
        params.append(status_filter)

    limit_clause = ""
    if limit:
        limit_clause = "LIMIT %s"
        params.append(int(limit))

    return execute_query(
        f"""
        SELECT document_id, user_id, document_name, stored_filename, file_path,
               file_size_bytes, page_count, upload_date, processing_status, error_message
        FROM documents
        {where}
        ORDER BY upload_date DESC, document_id DESC
        {limit_clause}
        """,
        tuple(params),
        fetch_all=True,
    )


def get_user_document_by_id(document_id, user_id, include_text=False):
    """Fetch a single document only if it belongs to user_id."""
    text_col = ", extracted_text" if include_text else ""
    return execute_query(
        f"""
        SELECT document_id, user_id, document_name, stored_filename, file_path,
               file_size_bytes, page_count, upload_date, processing_status, error_message
               {text_col}
        FROM documents
        WHERE document_id = %s AND user_id = %s
        """,
        (document_id, user_id),
        fetch_one=True,
    )


def delete_user_document(document_id, user_id):
    """
    Securely delete a user's document file from disk and its row from MySQL.
    ON DELETE CASCADE removes linked chats, summaries, and quiz questions.
    """
    doc = get_user_document_by_id(document_id, user_id, include_text=False)
    if not doc:
        return False, "Document not found or you do not have permission to delete it."

    file_path = doc.get("file_path") or ""
    if file_path and _is_safe_upload_path(file_path) and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass  # Continue removing DB record even if file was already moved

    execute_query(
        "DELETE FROM documents WHERE document_id = %s AND user_id = %s",
        (document_id, user_id),
        commit=True,
    )
    return True, f"'{doc['document_name']}' was deleted successfully."


def get_dashboard_stats(user_id):
    """Aggregate real metrics and recent activity for the user dashboard."""
    doc_stats = execute_query(
        """
        SELECT
            COUNT(*) AS total_documents,
            SUM(CASE WHEN processing_status = 'completed' THEN 1 ELSE 0 END) AS completed_documents,
            COALESCE(SUM(file_size_bytes), 0) AS total_bytes
        FROM documents
        WHERE user_id = %s
        """,
        (user_id,),
        fetch_one=True,
    ) or {"total_documents": 0, "completed_documents": 0, "total_bytes": 0}

    chat_count_row = execute_query(
        "SELECT COUNT(*) AS total_questions FROM chat_history WHERE user_id = %s",
        (user_id,),
        fetch_one=True,
    ) or {"total_questions": 0}

    summary_count_row = execute_query(
        """
        SELECT COUNT(*) AS total_summaries
        FROM summaries s
        INNER JOIN documents d ON s.document_id = d.document_id
        WHERE d.user_id = %s
        """,
        (user_id,),
        fetch_one=True,
    ) or {"total_summaries": 0}

    recent_documents = get_user_documents(user_id, limit=5)

    # Recent AI activities (chats + summaries)
    recent_chats = execute_query(
        """
        SELECT c.question AS title, d.document_name, c.created_at, 'chat' AS activity_type
        FROM chat_history c
        INNER JOIN documents d ON c.document_id = d.document_id
        WHERE c.user_id = %s
        ORDER BY c.created_at DESC
        LIMIT 4
        """,
        (user_id,),
        fetch_all=True,
    )

    recent_summaries = execute_query(
        """
        SELECT s.summary_type, s.summary_content, d.document_name, s.created_at, 'summary' AS activity_type
        FROM summaries s
        INNER JOIN documents d ON s.document_id = d.document_id
        WHERE d.user_id = %s
        ORDER BY s.created_at DESC
        LIMIT 4
        """,
        (user_id,),
        fetch_all=True,
    )

    activities = []
    for c in recent_chats:
        snippet = (c["title"] or "")[:70]
        if len(c["title"] or "") > 70:
            snippet += "..."
        activities.append(
            {
                "type": "chat",
                "icon": "bi-chat-dots-fill",
                "label": f"Asked: \"{snippet}\"",
                "document_name": c["document_name"],
                "created_at": c["created_at"],
            }
        )
    for s in recent_summaries:
        label_type = s["summary_type"].replace("_", " ").title()
        activities.append(
            {
                "type": "summary",
                "icon": "bi-stars",
                "label": f"Generated {label_type} summary",
                "document_name": s["document_name"],
                "created_at": s["created_at"],
            }
        )

    activities.sort(key=lambda item: item["created_at"], reverse=True)
    activities = activities[:6]

    latest_summary = recent_summaries[0] if recent_summaries else None

    return {
        "total_documents": int(doc_stats["total_documents"] or 0),
        "completed_documents": int(doc_stats["completed_documents"] or 0),
        "total_bytes": int(doc_stats["total_bytes"] or 0),
        "total_questions": int(chat_count_row["total_questions"] or 0),
        "total_summaries": int(summary_count_row["total_summaries"] or 0),
        "recent_documents": recent_documents,
        "recent_activities": activities,
        "latest_summary": latest_summary,
    }
