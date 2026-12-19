"""Intelligent keyword and topic search across a user's private PDFs."""

import re
from markupsafe import Markup, escape
from modules.ai_assistant import _tokenize
from utils.database import execute_query
from utils.helpers import extract_pages_from_stored_text


def _build_snippet(page_text, query_lower, tokens, window=280):
    """Extract a readable text excerpt centered around the best keyword match."""
    clean = re.sub(r"\s+", " ", (page_text or "")).strip()
    if not clean:
        return ""
    if len(clean) <= window:
        return clean

    lower = clean.lower()
    # Prefer exact phrase position, otherwise first matching token
    hit_pos = lower.find(query_lower) if len(query_lower) >= 2 else -1
    if hit_pos == -1:
        for tok in tokens:
            pos = lower.find(tok)
            if pos != -1:
                hit_pos = pos
                break
    if hit_pos == -1:
        hit_pos = 0

    start = max(0, hit_pos - window // 3)
    end = min(len(clean), start + window)
    if end == len(clean):
        start = max(0, end - window)

    snippet = clean[start:end].strip()
    if start > 0:
        snippet = "..." + snippet
    if end < len(clean):
        snippet = snippet + "..."
    return snippet


def _highlight_snippet(snippet, query, tokens):
    """Escape HTML first (prevents XSS), then highlight matching words with <mark>."""
    safe_text = str(escape(snippet))
    terms = []
    q_clean = (query or "").strip()
    if len(q_clean) >= 2:
        terms.append(q_clean)
    for tok in sorted(set(tokens), key=len, reverse=True):
        if tok.lower() != q_clean.lower():
            terms.append(tok)

    if not terms:
        return Markup(safe_text)

    pattern = re.compile(
        "(" + "|".join(re.escape(str(escape(t))) for t in terms) + ")",
        flags=re.IGNORECASE,
    )
    highlighted = pattern.sub(r'<mark class="search-hit">\1</mark>', safe_text)
    return Markup(highlighted)


def search_user_documents(user_id, query, document_id=None, max_results=30):
    """
    Search strictly inside completed PDFs belonging to user_id.

    Returns:
        list[dict]: Ranked matches with document_name, page_number, snippet_html, score.
    """
    query = (query or "").strip()
    if not query:
        return []

    params = [user_id]
    doc_filter = ""
    if document_id:
        doc_filter = "AND document_id = %s"
        params.append(int(document_id))

    docs = execute_query(
        f"""
        SELECT document_id, document_name, page_count, extracted_text
        FROM documents
        WHERE user_id = %s AND processing_status = 'completed' {doc_filter}
        ORDER BY upload_date DESC
        """,
        tuple(params),
        fetch_all=True,
    )

    tokens = _tokenize(query)
    if not tokens:
        # Handle very short or stopword-only exact queries cleanly
        tokens = [query.lower()]

    query_lower = query.lower()
    results = []

    for doc in docs:
        pages = extract_pages_from_stored_text(doc.get("extracted_text") or "")
        for page_num, page_text in pages:
            page_lower = page_text.lower()
            exact_hits = page_lower.count(query_lower) if len(query_lower) >= 2 else 0

            matched_terms = []
            term_score = 0.0
            for tok in set(tokens):
                occurrences = len(re.findall(r"\b" + re.escape(tok), page_lower))
                if occurrences > 0:
                    matched_terms.append(tok)
                    term_score += 1.5 + min(occurrences, 5) * 0.6

            if exact_hits == 0 and not matched_terms:
                continue

            coverage_bonus = (len(matched_terms) / len(set(tokens))) * 2.5
            total_score = round(term_score + exact_hits * 4.0 + coverage_bonus, 2)

            snippet = _build_snippet(page_text, query_lower, tokens)
            snippet_html = _highlight_snippet(snippet, query, matched_terms)

            results.append(
                {
                    "document_id": doc["document_id"],
                    "document_name": doc["document_name"],
                    "page_number": page_num,
                    "page_count": doc["page_count"],
                    "score": total_score,
                    "matched_terms": sorted(matched_terms),
                    "exact_phrase": exact_hits > 0,
                    "snippet_html": snippet_html,
                }
            )

    results.sort(key=lambda r: r["score"], reverse=True)
    return results[:max_results]
