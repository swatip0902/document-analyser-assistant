# Document Intelligence Assistant

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-2563eb?style=for-the-badge)](https://document-analyser-assistant.onrender.com)

> **Live App:** https://document-analyser-assistant.onrender.com  
> *(Hosted on **Render** with **TiDB Cloud Serverless** MySQL & **Google Gemini**.)*

An AI-powered, SaaS-style web application built with **Python, Flask, MySQL, PyMuPDF, Bootstrap 5, and Google Gemini API** that lets users upload PDF documents and interact with them using Retrieval-Augmented Generation (RAG), smart summarization, interactive quizzes, and keyword/topic search.

---

## Key Features

- **User Authentication & Security**: Registration, login, logout, duplicate-email prevention, salted password hashing (`Werkzeug`), HTTP-only session cookies, and strict per-user document isolation.
- **Dashboard**: Real-time KPI cards (uploaded PDFs, ready PDFs, questions asked, summaries saved), recent documents list, recent AI activity feed, and latest summary preview.
- **PDF Upload & Management**: Drag-and-drop upload, `.pdf` extension + `%PDF-` magic-byte validation, 16 MB size limit, **PyMuPDF** page-by-page extraction (`[[PAGE N]]`), encrypted/corrupt/scanned PDF error handling, inline PDF preview, and secure file + DB deletion.
- **AI Document Chat (RAG)**: Ask questions about any uploaded PDF, retrieve the most relevant chunks via TF-IDF scoring + phrase matching, send grounded context to **Google Gemini**, display **page citations**, save conversation history in MySQL, and decline off-topic questions without hallucinating.
- **AI Summarizer**: 5 summary modes (*Short, Detailed, Chapter-wise, Important Points, Key Definitions*), saved history in MySQL, copy-to-clipboard, and downloadable **TXT** and **PDF** (ReportLab) exports.
- **AI Quiz Generator**: Generate **MCQs**, **True/False**, and **Short-Answer** questions directly from your PDF, attempt them interactively, and get server-side grading with scores, correct/model answers, and explanations.
- **Intelligent Document Search**: Keyword and topic search across your own uploaded PDFs (or filtered to a single PDF) with relevance ranking, XSS-safe highlighted snippets, and direct `#page=N` links.
- **Profile & Settings**: Update name/email, change password securely, customize default AI preferences (summary type, quiz count, page citation toggle), and inspect live DB/API system health without exposing secrets.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, JavaScript, Bootstrap 5.3, Bootstrap Icons |
| Backend | Python 3.13, Flask 3.1 |
| Database | MySQL 8.4 (WAMP64) via `PyMySQL` + `cryptography` |
| PDF Processing | PyMuPDF (`pymupdf`) |
| AI / LLM | Google Gemini API (`google-genai`, model `gemini-3.5-flash-lite`) |
| PDF Export | ReportLab |

---

## Architecture

```mermaid
flowchart LR
    U["Browser (HTML5 / Bootstrap 5 / JS)"] <-->|"HTTP / JSON"| F["Flask Server (app.py + modules/)"]
    F <-->|"Parameterized SQL"| DB[("MySQL (6 Tables)")]
    F <-->|"Page-by-page Text"| P["PyMuPDF"]
    F <-->|"UUID PDFs"| FS["uploads/"]
    F <-->|"Retrieved Chunks + Prompt"| AI["Google Gemini API"]
```

---

## Project Structure

```text
document_intelligence_assistant/
├── app.py                   # Flask app, routes, error handlers, security headers
├── config.py                # Loads .env settings (DB, uploads, Gemini, session)
├── requirements.txt         # Python dependencies
├── .env.example             # Template for environment variables
├── .env                     # Private secrets (ignored by Git)
├── .gitignore
├── database/
│   └── schema.sql           # Creates DB & all 6 relational tables
├── modules/
│   ├── auth.py              # Registration, login, profile, password, settings
│   ├── document_processor.py# PDF validation, storage, PyMuPDF extraction, dashboard stats
│   ├── ai_assistant.py      # Gemini wrapper, chunking, TF-IDF RAG retrieval, chat history
│   ├── summarizer.py        # 5 summary modes + TXT/ReportLab PDF exports
│   ├── quiz_generator.py    # MCQ/True-False/Short-Answer generation & grading
│   └── search_engine.py     # User-scoped keyword/topic search with safe highlights
├── utils/
│   ├── database.py          # PyMySQL DictCursor + parameterized query helper
│   └── helpers.py           # login_required guard, validators, page-marker parser
├── templates/               # base.html + 11 responsive SaaS HTML templates
├── static/
│   ├── css/style.css        # White & soft-blue SaaS theme
│   ├── js/main.js           # Loaders, password toggles, XSS helper, alert handling
│   └── images/
└── uploads/                 # Stored user PDFs (ignored by Git)
```

---

## Windows + WAMP Installation Guide (Team Setup)

### 1. Prerequisites
- **Python 3.10+** (tested on Python `3.13.0`)
- **WampServer64** (provides MySQL 8.x on port `3306` + phpMyAdmin)
- **VS Code** with Python & Pylance extensions
- A free **Google Gemini API Key** from [Google AI Studio](https://aistudio.google.com/app/apikey)

### 2. Start WAMP MySQL
1. Launch **WampServer64** from the Start Menu and wait until the tray icon turns **green**.
2. Verify MySQL is running on port `3306` (default WAMP credentials: user `root`, blank password `""`).

### 3. Import the Database Schema
**Option A — phpMyAdmin (Easy):**
1. Open `http://localhost/phpmyadmin`.
2. Click **Import** → choose `database/schema.sql` → click **Go**.

**Option B — PowerShell CLI:**
```powershell
Get-Content ".\database\schema.sql" -Raw | & "C:\wamp64\bin\mysql\mysql8.4.7\bin\mysql.exe" -u root -h 127.0.0.1 -P 3306
```
This creates `document_intelligence_db` with tables: `users`, `documents`, `chat_history`, `summaries`, `quiz_questions`, and `user_settings`.

### 4. Set Up Python Virtual Environment & Packages
```powershell
cd path\to\document_intelligence_assistant
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.)*

### 5. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` (if not already present) and fill in:
```env
SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_hex(32))">
FLASK_DEBUG=True

DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=
DB_NAME=document_intelligence_db

MAX_UPLOAD_MB=16
GEMINI_API_KEY=your_real_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```
> **Never share or commit `.env` to GitHub.**

### 6. Run the Application
```powershell
.\venv\Scripts\python.exe app.py
```
Open **`http://127.0.0.1:5000`** in your browser!

---

## Database Tables Summary

1. **`users`** — `user_id` (PK), `name`, `email` (UNIQUE), `password_hash`, `created_at`
2. **`documents`** — `document_id` (PK), `user_id` (FK), `document_name`, `stored_filename`, `file_path`, `file_size_bytes`, `page_count`, `extracted_text` (`LONGTEXT`), `upload_date`, `processing_status` (`ENUM`), `error_message`
3. **`chat_history`** — `chat_id` (PK), `user_id` (FK), `document_id` (FK), `question`, `answer`, `page_references`, `created_at`
4. **`summaries`** — `summary_id` (PK), `document_id` (FK), `summary_type` (`ENUM`), `summary_content`, `created_at`
5. **`quiz_questions`** — `question_id` (PK), `document_id` (FK), `question_type` (`ENUM`), `question`, `option_a..d`, `correct_answer`, `explanation`, `created_at`
6. **`user_settings`** — `setting_id` (PK), `user_id` (FK, UNIQUE), `default_summary_type`, `default_quiz_count`, `show_page_references`, `updated_at`

All foreign keys use **`ON DELETE CASCADE`** so deleting a user or document automatically cleans up dependent records with zero orphan rows.

---

## Live Project Demonstration Script (5–7 Minutes)

1. **Landing Page (`/`)**: Introduce the problem (students/professionals struggle with long PDFs) and showcase the modern SaaS UI.
2. **Authentication (`/register` → `/login`)**: Register a live demo account; show `users` table in phpMyAdmin to prove passwords are **hashed**, never plain text.
3. **Upload PDF (`/documents`)**: Upload a 3–10 page academic PDF (e.g., DBMS or OS notes). Point out instant PyMuPDF extraction, page count, and `Completed` badge. *(Bonus: try uploading a renamed `.txt` file to show `%PDF-` magic-byte rejection!)*
4. **AI Document Chat (`/chat`)**:
   - Ask a specific question from the PDF → show grounded answer + **Page citation badge**.
   - Ask an unrelated question (e.g., *"Who won the 2011 Cricket World Cup?"*) → show it refuses to hallucinate!
5. **AI Summarizer (`/summarizer`)**: Generate *Key Definitions* or *Important Points* → click **PDF** to download the ReportLab-formatted summary.
6. **Quiz Generator (`/quiz`)**: Generate 5 MCQs → attempt them → submit to show **server-side grading**, score %, and explanations.
7. **Intelligent Search (`/search`)**: Search a keyword → show highlighted snippets + exact page number link.
8. **Dashboard & Settings (`/dashboard`, `/settings`)**: Return to Dashboard to show live KPIs and activity feed updated automatically; show Settings system health badges.

---

## BCA Viva Q&A Cheat Sheet

- **What is RAG (Retrieval-Augmented Generation)?**
  Instead of asking an LLM to answer from memory (which causes hallucinations), we split the uploaded PDF into page-tagged chunks, retrieve only the most relevant chunks for the user's question, and pass them as context to Gemini so answers stay grounded and cite page numbers.
- **How did you implement similarity search without a heavy ML model?**
  Using a clean **TF-IDF-weighted keyword & phrase overlap scorer** in Python (`modules/ai_assistant.py`), which weights rare terms higher than common words and prioritizes exact phrase matches.
- **How do you prevent SQL injection?**
  Every query in `utils/database.py` uses **parameterized `%s` placeholders** via `PyMySQL`—never string concatenation.
- **How do you ensure one user cannot read another user's PDFs?**
  Every document, chat, summary, quiz, and search query filters by `user_id = session['user_id']` on the server side, and files are stored with random UUID filenames inside `uploads/`.
- **How do you validate that an uploaded file is really a PDF?**
  We check the `.pdf` extension, enforce the 16 MB limit, **and** verify the first 5 bytes equal the PDF magic header `%PDF-`.
- **How can this project be extended further?**
  1. Swap TF-IDF retrieval for **Sentence Transformers + FAISS** vector similarity search for semantic matching.
  2. Add **Tesseract OCR** (`pytesseract`) to support scanned/image-only PDFs.
  3. Add multi-document chat across several selected PDFs at once.
  4. Export quiz papers and answer keys as printable PDFs.

---

## Verification Status

All 9 development milestones were tested end-to-end against **WAMP MySQL 8.4.7** and live **Google Gemini (`gemini-3.5-flash-lite`)**:
- Auth, duplicate email check, password hashing, logout, security headers
- PDF magic-byte validation, PyMuPDF extraction, scanned PDF detection, secure delete
- Live RAG chat with page citations, off-topic decline, MySQL persistence
- Live Gemini summarizer across modes + TXT & ReportLab PDF export
- Live Gemini MCQ & True/False quiz generation + server-side grading
- Cross-document search with XSS-safe highlights & single-doc filtering
- Profile updates, password change, settings persistence, zero API key leaks
