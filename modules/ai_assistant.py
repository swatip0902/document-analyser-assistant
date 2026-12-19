"""RAG-based AI Document Question-Answering module powered by Google Gemini."""

import math
import re
from collections import Counter
from google import genai
from google.genai import types
from config import Config
from modules.auth import get_user_settings
from modules.document_processor import get_user_document_by_id
from utils.database import execute_query
from utils.helpers import extract_pages_from_stored_text

# Common English stopwords ignored during similarity scoring
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "did",
    "do", "does", "for", "from", "had", "has", "have", "how", "i", "in", "is",
    "it", "its", "may", "me", "more", "most", "my", "no", "not", "of", "on",
    "or", "our", "should", "so", "some", "such", "than", "that", "the",
    "their", "them", "then", "there", "these", "they", "this", "to", "us",
    "was", "we", "were", "what", "when", "where", "which", "who", "whom",
    "why", "will", "with", "would", "you", "your", "about", "explain", "tell",
    "give", "please", "briefly", "define", "list",
}

OVERVIEW_HINTS = {
    "summary", "summarize", "overview", "topic", "topics", "chapter",
    "chapters", "contents", "outline", "document", "main", "purpose",
}

TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9]+")


def _tokenize(text):
    """Lowercase alphanumeric tokenization with stopword removal."""
    tokens = [t.lower() for t in TOKEN_PATTERN.findall(text or "")]
    return [t for t in tokens if len(t) > 1 and t not in STOP_WORDS]


def call_gemini(prompt, system_instruction=None, temperature=0.3):
    """
    Send a prompt to Google Gemini and return (success, text_or_error).
    Shared by AI Chat, Summarizer, and Quiz Generator modules.
    """
    api_key = Config.GEMINI_API_KEY
    if not api_key or api_key == "your_gemini_api_key_here":
        return (
            False,
            "Gemini API key is not configured yet. Please add your key to the .env file and restart the server.",
        )

    try:
        client = genai.Client(api_key=api_key)
        gen_config = types.GenerateContentConfig(
            temperature=temperature,
            system_instruction=system_instruction,
        )
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=prompt,
            config=gen_config,
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            return False, "The AI returned an empty response. Please try rephrasing your request."
        return True, text
    except Exception as exc:
        err_lower = str(exc).lower()
        if "api_key" in err_lower or "api key" in err_lower or "unauthenticated" in err_lower or "401" in err_lower:
            return False, "Your Gemini API key appears invalid. Please check GEMINI_API_KEY in .env."
        if "quota" in err_lower or "rate" in err_lower or "429" in err_lower or "resource_exhausted" in err_lower:
            return False, "AI rate limit or quota reached. Please wait a moment and try again."
        if "not found" in err_lower or "404" in err_lower:
            return False, f"Configured AI model '{Config.GEMINI_MODEL}' was not found. Check GEMINI_MODEL in .env."
        return False, "AI service is currently unavailable. Please check your internet connection and try again."


def chunk_document_pages(extracted_text, chunk_size=900, overlap=150):
    """
    Split page-marked document text into overlapping chunks tagged with page numbers.

    Returns:
        list[dict]: [{"page": int, "text": str}, ...]
    """
    pages = extract_pages_from_stored_text(extracted_text)
    chunks = []

    for page_num, page_text in pages:
        clean_text = page_text.strip()
        if not clean_text:
            continue

        if len(clean_text) <= chunk_size:
            chunks.append({"page": page_num, "text": clean_text})
            continue

        start = 0
        while start < len(clean_text):
            end = start + chunk_size
            piece = clean_text[start:end]

            # Try to break cleanly at a sentence or whitespace boundary
            if end < len(clean_text):
                last_break = max(piece.rfind("\n"), piece.rfind(". "), piece.rfind(" "))
                if last_break > chunk_size // 2:
                    end = start + last_break + 1
                    piece = clean_text[start:end]

            piece = piece.strip()
            if piece:
                chunks.append({"page": page_num, "text": piece})

            if end >= len(clean_text):
                break
            start = max(end - overlap, start + 1)

    return chunks


def retrieve_relevant_chunks(question, chunks, top_k=5):
    """
    Retrieve the most relevant chunks using beginner-friendly TF-IDF keyword scoring
    plus exact phrase bonus.

    Returns:
        tuple[list[dict], list[int]]: (selected_chunks, sorted_unique_page_numbers)
    """
    if not chunks:
        return [], []

    q_tokens = _tokenize(question)
    raw_q_words = [t.lower() for t in TOKEN_PATTERN.findall(question or "")]
    is_overview_query = any(w in OVERVIEW_HINTS for w in raw_q_words)

    # Pre-tokenize chunks and calculate document frequencies (for IDF weights)
    chunk_tokens_list = [_tokenize(c["text"]) for c in chunks]
    num_docs = len(chunks)
    doc_freq = Counter()
    for tokens in chunk_tokens_list:
        for unique_token in set(tokens):
            doc_freq[unique_token] += 1

    q_lower = (question or "").strip().lower()
    scored = []

    for idx, (chunk, tokens) in enumerate(zip(chunks, chunk_tokens_list)):
        if not tokens:
            continue
        tf_counts = Counter(tokens)
        score = 0.0
        chunk_lower = chunk["text"].lower()

        for qt in set(q_tokens):
            # Exact word match weighted by IDF
            if qt in tf_counts:
                idf = math.log((num_docs + 1) / (doc_freq[qt] + 1)) + 1.0
                score += (1.0 + math.log(1 + tf_counts[qt])) * idf
            # Small partial-prefix bonus (helps e.g. 'normalize' match 'normalization')
            elif len(qt) >= 4:
                prefix = qt[:4]
                if any(tok.startswith(prefix) for tok in tf_counts):
                    score += 0.45

        # Boost if exact multi-word phrase appears verbatim
        if len(q_tokens) >= 2 and q_lower in chunk_lower:
            score += 3.0

        if score > 0:
            scored.append((score, idx, chunk))

    scored.sort(key=lambda item: item[0], reverse=True)

    if scored:
        selected = [item[2] for item in scored[:top_k]]
        # Sort selected chunks in natural reading order by page
        selected.sort(key=lambda c: c["page"])
        pages = sorted({c["page"] for c in selected})
        return selected, pages

    # For general overview queries ("what is this document about?"), give first chunks
    if is_overview_query:
        selected = chunks[:top_k]
        pages = sorted({c["page"] for c in selected})
        return selected, pages

    # No matching terms found — still provide empty context so AI politely declines
    return [], []


def get_chat_history(user_id, document_id):
    """Fetch saved conversation history for a user and document."""
    return execute_query(
        """
        SELECT chat_id, question, answer, page_references, created_at
        FROM chat_history
        WHERE user_id = %s AND document_id = %s
        ORDER BY created_at ASC, chat_id ASC
        """,
        (user_id, document_id),
        fetch_all=True,
    )


def clear_chat_history(user_id, document_id):
    """Delete chat history strictly belonging to the logged-in user and document."""
    doc = get_user_document_by_id(document_id, user_id, include_text=False)
    if not doc:
        return False, "Document not found or access denied."
    execute_query(
        "DELETE FROM chat_history WHERE user_id = %s AND document_id = %s",
        (user_id, document_id),
        commit=True,
    )
    return True, f"Chat history cleared for '{doc['document_name']}'."


def ask_document_question(user_id, document_id, question):
    """
    Execute the full RAG workflow for a user question against a specific PDF.

    Returns:
        tuple[bool, dict]: (success, response_payload)
    """
    question = (question or "").strip()
    if not question:
        return False, {"error": "Please enter a question before sending."}
    if len(question) > 1500:
        return False, {"error": "Question is too long (maximum 1500 characters)."}

    doc = get_user_document_by_id(document_id, user_id, include_text=True)
    if not doc:
        return False, {"error": "Document not found or you do not have access to it."}
    if doc["processing_status"] != "completed" or not doc.get("extracted_text"):
        return False, {"error": "This document has no extracted text ready for chat."}

    settings = get_user_settings(user_id)
    show_refs = bool(settings.get("show_page_references", True))

    chunks = chunk_document_pages(doc["extracted_text"])
    relevant_chunks, page_numbers = retrieve_relevant_chunks(question, chunks, top_k=5)

    # Format page reference label
    page_ref_str = (
        ", ".join(f"Page {p}" for p in page_numbers)
        if (show_refs and page_numbers)
        else ""
    )

    if not relevant_chunks:
        answer = (
            "I could not find relevant information for that question in the uploaded document. "
            "Try rephrasing your question with keywords used in the PDF."
        )
        chat_id = execute_query(
            """
            INSERT INTO chat_history (user_id, document_id, question, answer, page_references)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, document_id, question, answer, None),
            commit=True,
        )
        return True, {
            "chat_id": chat_id,
            "question": question,
            "answer": answer,
            "page_references": "",
        }

    # Include last 3 turns for natural follow-up questions
    history_rows = get_chat_history(user_id, document_id)[-3:]
    history_text = ""
    if history_rows:
        lines = []
        for h in history_rows:
            lines.append(f"User: {h['question']}\nAssistant: {h['answer'][:350]}")
        history_text = "\n\n".join(lines)

    context_blocks = "\n\n".join(
        f"[Page {c['page']}]\n{c['text']}" for c in relevant_chunks
    )

    system_instruction = (
        "You are DocIntel AI, a precise academic and document assistant. "
        "Answer questions STRICTLY using the provided document excerpts. "
        "Do NOT invent facts or bring in outside knowledge that is not supported by the excerpts. "
        "If the excerpts do not contain the answer, respond clearly: "
        "'I could not find this information in the uploaded document.' "
        "Keep answers clear, well-structured, and easy to study from. "
        "When mentioning facts from the excerpts, cite page numbers like (Page 3)."
    )

    prompt = (
        f"DOCUMENT NAME: {doc['document_name']}\n\n"
        f"RELEVANT EXCERPTS:\n{context_blocks}\n\n"
    )
    if history_text:
        prompt += f"RECENT CONVERSATION:\n{history_text}\n\n"
    prompt += f"USER QUESTION:\n{question}"

    ok, result_text = call_gemini(
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=0.2,
    )
    if not ok:
        return False, {"error": result_text}

    # If the model explicitly couldn't find it, avoid showing misleading page citations
    not_found_marker = "could not find this information in the uploaded document"
    if not_found_marker in result_text.lower():
        page_ref_str = ""

    chat_id = execute_query(
        """
        INSERT INTO chat_history (user_id, document_id, question, answer, page_references)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (user_id, document_id, question, result_text, page_ref_str or None),
        commit=True,
    )

    return True, {
        "chat_id": chat_id,
        "question": question,
        "answer": result_text,
        "page_references": page_ref_str,
    }
