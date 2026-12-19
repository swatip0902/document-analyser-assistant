"""AI Document Summarizer module with MySQL persistence and TXT/PDF export."""

import io
import re
from xml.sax.saxutils import escape as xml_escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer
from modules.ai_assistant import call_gemini
from modules.document_processor import get_user_document_by_id
from utils.database import execute_query
from utils.helpers import get_plain_text_without_markers

# Safe character cap sent to Gemini (~15k words) to prevent oversized prompt failures
MAX_SUMMARY_INPUT_CHARS = 60000

SUMMARY_MODES = {
    "short": {
        "label": "Short Summary",
        "icon": "bi-text-paragraph",
        "description": "Quick 1–2 paragraph executive overview.",
        "instruction": (
            "Write a concise, easy-to-read short summary in 1 to 2 paragraphs "
            "plus 3 key takeaway bullets. Only use facts from the document."
        ),
    },
    "detailed": {
        "label": "Detailed Summary",
        "icon": "bi-file-text",
        "description": "Comprehensive structured explanation with headings.",
        "instruction": (
            "Write a detailed, well-structured summary with clear section headings "
            "and concise bullet points covering every major concept in the document. "
            "Only use facts from the document."
        ),
    },
    "chapter_wise": {
        "label": "Chapter-wise Summary",
        "icon": "bi-journal-bookmark-fill",
        "description": "Broken down by chapter, section, or page range.",
        "instruction": (
            "Organize the summary chapter-by-chapter or section-by-section using the "
            "headings and [[PAGE N]] markers present in the document. If there are no "
            "explicit chapters, group content logically by page ranges or topics. "
            "Only use facts from the document."
        ),
    },
    "important_points": {
        "label": "Important Points",
        "icon": "bi-list-check",
        "description": "Exam-ready bullet points and key takeaways.",
        "instruction": (
            "Extract the most important points, facts, rules, and takeaways as a clean "
            "bulleted list grouped by topic if helpful. Bold key phrases with **double asterisks**. "
            "Only use facts from the document."
        ),
    },
    "key_definitions": {
        "label": "Key Definitions",
        "icon": "bi-book-half",
        "description": "Glossary of core terms explained simply.",
        "instruction": (
            "Extract all key terms, concepts, acronyms, and definitions explicitly mentioned "
            "in the document. Format each item as a bullet: - **Term:** Clear definition based "
            "on the document. Do not invent definitions not supported by the text."
        ),
    },
}


def generate_document_summary(user_id, document_id, summary_type):
    """
    Generate a summary using Google Gemini and store it in MySQL.

    Returns:
        tuple[bool, str, int | None]: (success, message, summary_id)
    """
    if summary_type not in SUMMARY_MODES:
        return False, "Invalid summary type selected.", None

    doc = get_user_document_by_id(document_id, user_id, include_text=True)
    if not doc:
        return False, "Document not found or you do not have access to it.", None
    if doc["processing_status"] != "completed" or not doc.get("extracted_text"):
        return False, "This document does not have extracted text ready to summarize.", None

    raw_text = doc["extracted_text"]
    if summary_type != "chapter_wise":
        raw_text = get_plain_text_without_markers(raw_text)

    truncated_note = ""
    if len(raw_text) > MAX_SUMMARY_INPUT_CHARS:
        raw_text = raw_text[:MAX_SUMMARY_INPUT_CHARS]
        truncated_note = "\n\n(Note: This document was very large, so only the first portion was summarized.)"

    mode = SUMMARY_MODES[summary_type]
    system_instruction = (
        "You are DocIntel AI, an academic summarization assistant. "
        "Summarize ONLY information contained in the provided document text. "
        "Never fabricate facts or external details. "
        "Use clean plain-text headings and '- ' bullet lists with **bold** key terms."
    )
    prompt = (
        f"DOCUMENT NAME: {doc['document_name']}\n"
        f"TASK: {mode['label']}\n"
        f"INSTRUCTIONS: {mode['instruction']}\n\n"
        f"DOCUMENT CONTENT:\n{raw_text}"
    )

    ok, result_text = call_gemini(
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=0.3,
    )
    if not ok:
        return False, result_text, None

    final_content = result_text + truncated_note

    summary_id = execute_query(
        """
        INSERT INTO summaries (document_id, summary_type, summary_content)
        VALUES (%s, %s, %s)
        """,
        (document_id, summary_type, final_content),
        commit=True,
    )
    return True, f"{mode['label']} generated successfully!", summary_id


def get_user_summaries(user_id, document_id=None):
    """Fetch saved summaries belonging strictly to user_id."""
    params = [user_id]
    doc_filter = ""
    if document_id:
        doc_filter = "AND s.document_id = %s"
        params.append(int(document_id))

    return execute_query(
        f"""
        SELECT s.summary_id, s.document_id, s.summary_type, s.summary_content, s.created_at,
               d.document_name, d.page_count
        FROM summaries s
        INNER JOIN documents d ON s.document_id = d.document_id
        WHERE d.user_id = %s {doc_filter}
        ORDER BY s.created_at DESC, s.summary_id DESC
        """,
        tuple(params),
        fetch_all=True,
    )


def get_summary_by_id(summary_id, user_id):
    """Fetch a single summary only if its parent document belongs to user_id."""
    return execute_query(
        """
        SELECT s.summary_id, s.document_id, s.summary_type, s.summary_content, s.created_at,
               d.document_name, d.page_count
        FROM summaries s
        INNER JOIN documents d ON s.document_id = d.document_id
        WHERE s.summary_id = %s AND d.user_id = %s
        """,
        (summary_id, user_id),
        fetch_one=True,
    )


def delete_summary(summary_id, user_id):
    """Delete a summary strictly owned by user_id."""
    summary = get_summary_by_id(summary_id, user_id)
    if not summary:
        return False, "Summary not found or access denied."
    execute_query(
        "DELETE FROM summaries WHERE summary_id = %s",
        (summary_id,),
        commit=True,
    )
    return True, "Summary deleted successfully."


def build_summary_txt_bytes(summary_row):
    """Format a saved summary as clean UTF-8 text bytes."""
    mode_label = SUMMARY_MODES.get(summary_row["summary_type"], {}).get(
        "label", summary_row["summary_type"].replace("_", " ").title()
    )
    created = (
        summary_row["created_at"].strftime("%d %b %Y, %I:%M %p")
        if summary_row.get("created_at")
        else ""
    )
    header = (
        f"DOCUMENT INTELLIGENCE ASSISTANT — {mode_label.upper()}\n"
        f"Document: {summary_row['document_name']}\n"
        f"Generated: {created}\n"
        f"{'-' * 60}\n\n"
    )
    return (header + (summary_row["summary_content"] or "")).encode("utf-8")


def _inline_md_to_reportlab(text):
    """Safely convert **bold** text to ReportLab <b> tags after XML escaping."""
    escaped = xml_escape(text or "")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)


def build_summary_pdf_bytes(summary_row):
    """Render a clean downloadable PDF summary using ReportLab."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=f"{summary_row['document_name']} - Summary",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocIntelTitle",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#1d4ed8"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "DocIntelMeta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#64748b"),
        spaceAfter=10,
    )
    heading_style = ParagraphStyle(
        "DocIntelHeading",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "DocIntelBody",
        parent=styles["Normal"],
        fontSize=10,
        leading=15,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=6,
    )
    bullet_style = ParagraphStyle(
        "DocIntelBullet",
        parent=body_style,
        leftIndent=16,
        bulletIndent=6,
        spaceAfter=4,
    )

    mode_label = SUMMARY_MODES.get(summary_row["summary_type"], {}).get(
        "label", summary_row["summary_type"].replace("_", " ").title()
    )
    created = (
        summary_row["created_at"].strftime("%d %b %Y, %I:%M %p")
        if summary_row.get("created_at")
        else ""
    )

    story = [
        Paragraph(xml_escape(mode_label), title_style),
        Paragraph(
            xml_escape(f"Document: {summary_row['document_name']}  |  Generated: {created}"),
            meta_style,
        ),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#bfdbfe"), spaceAfter=12),
    ]

    for raw_line in (summary_row["summary_content"] or "").splitlines():
        line = raw_line.strip()
        if not line:
            story.append(Spacer(1, 4))
        elif line.startswith("#"):
            clean_h = line.lstrip("#").strip()
            story.append(Paragraph(_inline_md_to_reportlab(clean_h), heading_style))
        elif re.match(r"^[-*•]\s+", line):
            clean_b = re.sub(r"^[-*•]\s+", "", line)
            story.append(Paragraph(_inline_md_to_reportlab(clean_b), bullet_style, bulletText="•"))
        else:
            story.append(Paragraph(_inline_md_to_reportlab(line), body_style))

    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
