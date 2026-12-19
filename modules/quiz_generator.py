"""AI Quiz Generator module supporting MCQs, True/False, and Short Answer quizzes."""

import json
import re
from modules.ai_assistant import call_gemini, _tokenize
from modules.document_processor import get_user_document_by_id
from utils.database import execute_query
from utils.helpers import get_plain_text_without_markers

MAX_QUIZ_INPUT_CHARS = 50000

QUESTION_TYPES = {
    "mcq": {
        "label": "Multiple Choice (MCQ)",
        "short_label": "MCQs",
        "icon": "bi-ui-radios",
    },
    "true_false": {
        "label": "True / False",
        "short_label": "True / False",
        "icon": "bi-toggle-on",
    },
    "short_answer": {
        "label": "Short Answer",
        "short_label": "Short Answer",
        "icon": "bi-pencil-square",
    },
}


def _extract_json_array(raw_text):
    """Extract and parse a JSON array from Gemini's response (handles code fences)."""
    cleaned = (raw_text or "").strip()
    # Strip ```json ... ``` fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        data = json.loads(cleaned)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass

    # Fallback: extract substring from first '[' to last ']'
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(cleaned[start : end + 1])
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
    return None


def _build_quiz_prompt(doc_name, doc_text, question_type, num_questions):
    """Create a strict JSON-output prompt tailored to the chosen question type."""
    if question_type == "mcq":
        schema_example = """[
  {
    "question": "What is the main purpose of database normalization?",
    "option_a": "Increase data redundancy",
    "option_b": "Reduce data redundancy and anomalies",
    "option_c": "Remove primary keys",
    "option_d": "Delete foreign keys",
    "correct_answer": "B",
    "explanation": "Normalization organizes relational tables to minimize duplication and update anomalies."
  }
]"""
        rules = (
            f"Generate exactly {num_questions} multiple-choice questions strictly from the document. "
            "Each item must have 'question', 'option_a', 'option_b', 'option_c', 'option_d', "
            "'correct_answer' (ONLY 'A', 'B', 'C', or 'D'), and 'explanation'."
        )
    elif question_type == "true_false":
        schema_example = """[
  {
    "question": "Second Normal Form (2NF) removes partial dependency.",
    "correct_answer": "True",
    "explanation": "As stated in the document, 2NF eliminates partial dependencies on a composite key."
  }
]"""
        rules = (
            f"Generate exactly {num_questions} True/False statements strictly from the document. "
            "Each item must have 'question', 'correct_answer' (ONLY 'True' or 'False'), and 'explanation'. "
            "Include a balanced mix of True and False statements when possible."
        )
    else:
        schema_example = """[
  {
    "question": "Explain what 2NF removes in relational databases.",
    "correct_answer": "2NF removes partial dependency on a composite primary key.",
    "explanation": "A table in 1NF enters 2NF when every non-key attribute depends on the entire primary key."
  }
]"""
        rules = (
            f"Generate exactly {num_questions} concise short-answer study questions strictly from the document. "
            "Each item must have 'question', 'correct_answer' (a clear 1-3 sentence model answer), "
            "and 'explanation' (key concept hint or context)."
        )

    return (
        f"DOCUMENT NAME: {doc_name}\n\n"
        f"TASK: {rules}\n"
        "Return ONLY a valid JSON array matching this exact structure (no extra commentary):\n"
        f"{schema_example}\n\n"
        f"DOCUMENT CONTENT:\n{doc_text}"
    )


def generate_quiz(user_id, document_id, question_type, num_questions):
    """
    Generate quiz questions from a document via Gemini and save them in MySQL.

    Returns:
        tuple[bool, str, int]: (success, message, count_saved)
    """
    if question_type not in QUESTION_TYPES:
        return False, "Invalid question type selected.", 0

    try:
        num_questions = int(num_questions)
    except (TypeError, ValueError):
        num_questions = 5
    num_questions = max(1, min(15, num_questions))

    doc = get_user_document_by_id(document_id, user_id, include_text=True)
    if not doc:
        return False, "Document not found or you do not have access to it.", 0
    if doc["processing_status"] != "completed" or not doc.get("extracted_text"):
        return False, "This document does not have extracted text ready for quiz generation.", 0

    plain_text = get_plain_text_without_markers(doc["extracted_text"])[:MAX_QUIZ_INPUT_CHARS]

    system_instruction = (
        "You are an expert academic quiz creator. "
        "Base EVERY question, answer, and explanation strictly on the provided document content. "
        "Output ONLY valid JSON with no markdown prose before or after."
    )
    prompt = _build_quiz_prompt(doc["document_name"], plain_text, question_type, num_questions)

    ok, raw_response = call_gemini(
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=0.3,
    )
    if not ok:
        return False, raw_response, 0

    items = _extract_json_array(raw_response)
    if not items:
        return False, "AI response could not be parsed into quiz questions. Please try again.", 0

    cleaned_rows = []
    for item in items[:num_questions]:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or "").strip()
        correct = str(item.get("correct_answer") or "").strip()
        explanation = str(item.get("explanation") or "").strip()
        if not q_text or not correct:
            continue

        if question_type == "mcq":
            opt_a = str(item.get("option_a") or "").strip()
            opt_b = str(item.get("option_b") or "").strip()
            opt_c = str(item.get("option_c") or "").strip()
            opt_d = str(item.get("option_d") or "").strip()
            if not all([opt_a, opt_b, opt_c, opt_d]):
                continue
            correct_letter = correct[:1].upper()
            if correct_letter not in {"A", "B", "C", "D"}:
                correct_letter = "A"
            cleaned_rows.append(
                (document_id, "mcq", q_text, opt_a, opt_b, opt_c, opt_d, correct_letter, explanation)
            )
        elif question_type == "true_false":
            norm_tf = "True" if correct.lower().startswith("t") else "False"
            cleaned_rows.append(
                (document_id, "true_false", q_text, "True", "False", None, None, norm_tf, explanation)
            )
        else:
            cleaned_rows.append(
                (document_id, "short_answer", q_text, None, None, None, None, correct, explanation)
            )

    if not cleaned_rows:
        return False, "No valid questions could be generated from this document. Please try again.", 0

    # Replace previous batch of the same document + type so the quiz matches the requested count
    execute_query(
        "DELETE FROM quiz_questions WHERE document_id = %s AND question_type = %s",
        (document_id, question_type),
        commit=True,
    )

    for row in cleaned_rows:
        execute_query(
            """
            INSERT INTO quiz_questions
                (document_id, question_type, question, option_a, option_b, option_c, option_d, correct_answer, explanation)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            row,
            commit=True,
        )

    type_label = QUESTION_TYPES[question_type]["short_label"]
    return True, f"Generated {len(cleaned_rows)} {type_label} successfully!", len(cleaned_rows)


def get_user_quiz_questions(user_id, document_id, question_type="mcq"):
    """Fetch quiz questions strictly owned by user_id for a document and type."""
    return execute_query(
        """
        SELECT q.question_id, q.document_id, q.question_type, q.question,
               q.option_a, q.option_b, q.option_c, q.option_d,
               q.correct_answer, q.explanation, q.created_at
        FROM quiz_questions q
        INNER JOIN documents d ON q.document_id = d.document_id
        WHERE d.user_id = %s AND q.document_id = %s AND q.question_type = %s
        ORDER BY q.question_id ASC
        """,
        (user_id, int(document_id), question_type),
        fetch_all=True,
    )


def get_quiz_counts_by_type(user_id, document_id):
    """Return dict of saved question counts per type for a document."""
    rows = execute_query(
        """
        SELECT q.question_type, COUNT(*) AS cnt
        FROM quiz_questions q
        INNER JOIN documents d ON q.document_id = d.document_id
        WHERE d.user_id = %s AND q.document_id = %s
        GROUP BY q.question_type
        """,
        (user_id, int(document_id)),
        fetch_all=True,
    )
    counts = {"mcq": 0, "true_false": 0, "short_answer": 0}
    for r in rows:
        counts[r["question_type"]] = int(r["cnt"])
    return counts


def grade_quiz_attempt(questions, form_data):
    """
    Grade a submitted quiz attempt server-side.

    Returns:
        dict: {score, total, percentage, results: [...]}
    """
    results = []
    score = 0

    for q in questions:
        qid = str(q["question_id"])
        user_answer = (form_data.get(f"q_{qid}") or "").strip()
        correct_raw = (q["correct_answer"] or "").strip()
        qtype = q["question_type"]

        if qtype in ("mcq", "true_false"):
            is_correct = user_answer.lower() == correct_raw.lower()
            correct_display = correct_raw
            if qtype == "mcq":
                opt_map = {
                    "A": q.get("option_a"),
                    "B": q.get("option_b"),
                    "C": q.get("option_c"),
                    "D": q.get("option_d"),
                }
                opt_text = opt_map.get(correct_raw.upper(), "")
                correct_display = f"{correct_raw.upper()}. {opt_text}" if opt_text else correct_raw
        else:
            # Keyword-overlap auto-check for short answers (still displays full model answer)
            ref_tokens = set(_tokenize(correct_raw))
            ans_tokens = set(_tokenize(user_answer))
            if ref_tokens and ans_tokens:
                overlap = len(ref_tokens & ans_tokens) / len(ref_tokens)
                is_correct = overlap >= 0.4
            else:
                is_correct = False
            correct_display = correct_raw

        if is_correct:
            score += 1

        results.append(
            {
                "question_id": q["question_id"],
                "question": q["question"],
                "question_type": qtype,
                "user_answer": user_answer or "(No answer)",
                "correct_answer": correct_display,
                "is_correct": is_correct,
                "explanation": q.get("explanation") or "",
            }
        )

    total = len(questions)
    percentage = round((score / total) * 100) if total else 0
    return {
        "score": score,
        "total": total,
        "percentage": percentage,
        "results": results,
    }


def clear_document_quiz(user_id, document_id, question_type=None):
    """Delete saved quiz questions strictly owned by user_id."""
    doc = get_user_document_by_id(document_id, user_id, include_text=False)
    if not doc:
        return False, "Document not found or access denied."

    if question_type and question_type in QUESTION_TYPES:
        execute_query(
            "DELETE FROM quiz_questions WHERE document_id = %s AND question_type = %s",
            (document_id, question_type),
            commit=True,
        )
        return True, f"Cleared {QUESTION_TYPES[question_type]['short_label']} for '{doc['document_name']}'."

    execute_query(
        "DELETE FROM quiz_questions WHERE document_id = %s",
        (document_id,),
        commit=True,
    )
    return True, f"Cleared all quiz questions for '{doc['document_name']}'."
