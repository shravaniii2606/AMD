from itertools import count
from random import sample
from datetime import date
from io import BytesIO
import os
import re
import textwrap
import time
import threading

from flask import Flask, abort, redirect, render_template, request, send_file, session, url_for
from markupsafe import Markup, escape
from dotenv import load_dotenv
try:
    from supabase import create_client
except Exception:  # pragma: no cover
    create_client = None

from utils.gemini_ai import (
    generate_quiz_from_file,
    generate_math_reply,
    generate_math_reply_from_file,
    generate_reply,
    generate_reply_from_file,
)

load_dotenv()

app = Flask(__name__)
app.secret_key = (os.getenv("FLASK_SECRET_KEY") or os.getenv("SECRET_KEY") or "dev-secret-key-change-me")

HOME_CHAT_SESSION_KEY = "home_chat_history"
SUBJECT_CHAT_SESSION_KEY = "subject_chat_histories"
CHAT_HISTORY_LIMIT = 60
CHAT_HISTORY_SCHEMA_VERSION = 2

_subject_id_counter = count(1)
_task_id_counter = count(1)
_deadline_id_counter = count(1)
_quiz_id_counter = count(1)
SUBJECTS = [
    {
        "id": next(_subject_id_counter),
        "name": "Mathematics",
    },
    {
        "id": next(_subject_id_counter),
        "name": "Physics",
    },
]

TIMETABLES = []

_saved_pdf_id_counter = count(1)
SAVED_NOTE_PDFS = []
_timetable_id_counter = count(1)
_supabase_client = None
_timetables_cache_data = None
_timetables_cache_at = 0.0
_timetables_db_retry_after = 0.0
_quiz_attempt_states = {}

SUPABASE_TIMETABLES_TABLE = "timetables"
TIMETABLES_CACHE_TTL_SECONDS = 30
DB_RETRY_COOLDOWN_SECONDS = 45

UPLOAD_POOL = [
    {"name": "Calculus_Chapter_4_Notes.pdf", "size": "2.1 MB", "uploaded_on": "Feb 05"},
    {"name": "Physics_Motion_Worksheet.pdf", "size": "1.7 MB", "uploaded_on": "Feb 07"},
    {"name": "Organic_Chemistry_Reactions.pdf", "size": "3.0 MB", "uploaded_on": "Feb 10"},
    {"name": "History_Industrial_Revolution.pdf", "size": "1.9 MB", "uploaded_on": "Feb 12"},
    {"name": "English_Essay_Frameworks.pdf", "size": "1.1 MB", "uploaded_on": "Feb 14"},
    {"name": "Statistics_Formula_Sheet.pdf", "size": "1.4 MB", "uploaded_on": "Feb 15"},
    {"name": "Trigonometry_Practice_Set.pdf", "size": "2.6 MB", "uploaded_on": "Feb 16"},
    {"name": "Biology_Cell_Division_Notes.pdf", "size": "2.3 MB", "uploaded_on": "Feb 18"},
    {"name": "Economics_Macro_Quick_Revision.pdf", "size": "1.8 MB", "uploaded_on": "Feb 20"},
]

NOTES_BY_SUBJECT = {
    "Mathematics": {
        "notes": [
            "Limits and Continuity Notes",
            "Differentiation Rules Notes",
            "Matrices Short Notes",
        ],
        "flash_cards": [
            "Trig Identities Flash Cards",
            "Derivative Formulas Flash Cards",
            "Integration Patterns Flash Cards",
        ],
        "formula_sheets": [
            "Trigonometry Formula Sheet",
            "Coordinate Geometry Formula Sheet",
            "Probability Formula Sheet",
        ],
    },
    "Physics": {
        "notes": [
            "Laws of Motion Notes",
            "Work, Power, Energy Notes",
            "Current Electricity Notes",
        ],
        "flash_cards": [
            "SI Units Flash Cards",
            "Important Constants Flash Cards",
            "Wave Optics Terms Flash Cards",
        ],
        "formula_sheets": [
            "Kinematics Formula Sheet",
            "Electrostatics Formula Sheet",
            "Modern Physics Formula Sheet",
        ],
    },
    "Chemistry": {
        "notes": [
            "Organic Reactions Notes",
            "Chemical Bonding Notes",
            "Thermodynamics Notes",
        ],
        "flash_cards": [
            "Periodic Trends Flash Cards",
            "Named Reagents Flash Cards",
            "Functional Groups Flash Cards",
        ],
        "formula_sheets": [
            "Mole Concept Formula Sheet",
            "pH and Buffer Formula Sheet",
            "Electrochemistry Formula Sheet",
        ],
    },
}

SEMESTERS = [
    {
        "id": 1,
        "name": "Semester 1",
        "status": "Completed",
        "subjects_count": 5,
        "time_period": "6 months",
        "grade": "A",
        "overall": "Great",
        "subjects": [
            {"id": 1, "name": "Mathematics", "grade": "A", "notes": "Strong in algebra and calculus basics.", "quiz_scores": ["82%", "88%", "91%"]},
            {"id": 2, "name": "Physics", "grade": "A-", "notes": "Good mechanics concepts, improve numericals speed.", "quiz_scores": ["78%", "84%", "87%"]},
            {"id": 3, "name": "Chemistry", "grade": "B+", "notes": "Organic reactions need more revision.", "quiz_scores": ["71%", "76%", "80%"]},
            {"id": 4, "name": "English", "grade": "A", "notes": "Essay structure and grammar are consistent.", "quiz_scores": ["85%", "89%", "90%"]},
            {"id": 5, "name": "Computer Science", "grade": "A", "notes": "Good problem solving and syntax clarity.", "quiz_scores": ["86%", "90%", "92%"]},
        ],
    },
    {
        "id": 2,
        "name": "Semester 2",
        "status": "Completed",
        "subjects_count": 5,
        "time_period": "6 months",
        "grade": "A-",
        "overall": "Great",
        "subjects": [
            {"id": 1, "name": "Mathematics", "grade": "A-", "notes": "Improved coordinate geometry and probability.", "quiz_scores": ["79%", "83%", "88%"]},
            {"id": 2, "name": "Physics", "grade": "B+", "notes": "Needs stronger accuracy in derivations.", "quiz_scores": ["74%", "77%", "81%"]},
            {"id": 3, "name": "Chemistry", "grade": "A-", "notes": "Better retention in inorganic chapters.", "quiz_scores": ["80%", "84%", "86%"]},
            {"id": 4, "name": "English", "grade": "A", "notes": "Excellent comprehension and writing.", "quiz_scores": ["87%", "90%", "92%"]},
            {"id": 5, "name": "Biology", "grade": "B+", "notes": "Diagrams and terms need quick recap practice.", "quiz_scores": ["73%", "79%", "82%"]},
        ],
    },
    {
        "id": 3,
        "name": "Semester 3",
        "status": "In Progress",
        "subjects_count": 5,
        "time_period": "6 months",
        "grade": "B+",
        "overall": "Average",
        "subjects": [
            {"id": 1, "name": "Mathematics", "grade": "B+", "notes": "Focus on advanced calculus question patterns.", "quiz_scores": ["68%", "74%"]},
            {"id": 2, "name": "Physics", "grade": "B", "notes": "Electromagnetism needs more daily practice.", "quiz_scores": ["64%", "70%"]},
            {"id": 3, "name": "Chemistry", "grade": "B+", "notes": "Organic mechanisms are improving.", "quiz_scores": ["69%", "75%"]},
            {"id": 4, "name": "English", "grade": "A-", "notes": "Strong writing style, maintain revision.", "quiz_scores": ["84%", "86%"]},
            {"id": 5, "name": "Economics", "grade": "B", "notes": "Numerical topics need timed revision.", "quiz_scores": ["66%", "72%"]},
        ],
    },
]


def _build_varied_chapter_scores(semester_id: int, subject_id: int, chapter_count: int) -> list[str]:
    scores = []
    for chapter in range(1, chapter_count + 1):
        value = 68 + ((semester_id * 17 + subject_id * 11 + chapter * 7) % 28)
        scores.append(f"Quiz for Chapter {chapter}: {value}%")
    return scores


def _apply_semester_subject_assets() -> None:
    for semester in SEMESTERS:
        semester_id = int(semester.get("id", 0) or 0)
        for subject in semester.get("subjects", []):
            subject_id = int(subject.get("id", 0) or 0)
            existing_scores = subject.get("quiz_scores") or []
            chapter_count = max(1, len(existing_scores))
            subject["chapter_pdfs"] = [
                {
                    "chapter": chapter,
                    "label": f"Chapter {chapter} PDF",
                    "filename": f"{subject.get('name', 'subject').replace(' ', '_')}_Chapter_{chapter}.pdf",
                }
                for chapter in range(1, chapter_count + 1)
            ]
            subject["quiz_scores"] = _build_varied_chapter_scores(semester_id, subject_id, chapter_count)


_apply_semester_subject_assets()

MATH_STUDY_LAST_3_DAYS = [
    {"day": "Day 1", "hours": 2.0},
    {"day": "Day 2", "hours": 2.8},
    {"day": "Day 3", "hours": 3.4},
]

SUBJECT_MAX_STUDY_TIME = [
    {"subject": "Mathematics", "hours": 12.5},
    {"subject": "Physics", "hours": 9.0},
    {"subject": "English", "hours": 7.5},
    {"subject": "Hindi", "hours": 4.0},
]

SUBJECT_STRENGTH = [
    {"subject": "Mathematics", "label": "Strongest"},
    {"subject": "English", "label": "Good"},
    {"subject": "Hindi", "label": "Weakest"},
]

TASKS_BY_DATE = {
    "2026-02-22": [
        {"id": next(_task_id_counter), "text": "Revise Mathematics chapter test questions", "done": False},
        {"id": next(_task_id_counter), "text": "Complete Physics numericals set", "done": False},
        {"id": next(_task_id_counter), "text": "Read English grammar notes for 30 minutes", "done": False},
    ],
    "2026-02-23": [
        {"id": next(_task_id_counter), "text": "Solve 20 Algebra practice questions", "done": False},
        {"id": next(_task_id_counter), "text": "Prepare Hindi essay outline", "done": False},
        {"id": next(_task_id_counter), "text": "Review Chemistry flash cards", "done": False},
    ],
    "2026-02-24": [
        {"id": next(_task_id_counter), "text": "Mock quiz: Mathematics and Physics", "done": False},
        {"id": next(_task_id_counter), "text": "Update notes for History chapter", "done": False},
        {"id": next(_task_id_counter), "text": "Plan timetable for next 3 days", "done": False},
    ],
}

DEADLINES = []

# Keep these sections empty on startup; user-added items can still be saved afterward.
TIMETABLES.clear()
DEADLINES.clear()

QUIZZES = [
    {
        "id": next(_quiz_id_counter),
        "subject": "Mathematics",
        "chapter": "Algebra",
        "topic": "Quadratic Equations",
        "scheduled_date": "2026-02-24",
        "attempted": False,
        "attempted_on": "",
        "score_percent": None,
        "score_text": "",
    },
    {
        "id": next(_quiz_id_counter),
        "subject": "Physics",
        "chapter": "Motion",
        "topic": "Laws of Motion",
        "scheduled_date": "2026-02-26",
        "attempted": False,
        "attempted_on": "",
        "score_percent": None,
        "score_text": "",
    },
]


def _make_favorite_title(text: str) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= 72:
        return clean
    return f"{clean[:69]}..."


_DATE_TOKEN_PATTERN = re.compile(
    r"\b(?:\d{4}[/-]\d{1,2}[/-]\d{1,2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:\s+\d{4})?)\b",
    re.IGNORECASE,
)
_DEADLINE_KEYWORD_PATTERN = re.compile(
    r"\b(?:submit by|due date|deadline|last date(?: of submission)?|submission date|last date to submit)\b",
    re.IGNORECASE,
)


def _extract_deadline_from_reply(reply_text: str) -> str | None:
    text = (reply_text or "").strip()
    if not text:
        return None

    explicit = re.search(r"^\s*deadline\s*:\s*(.+)$", text, flags=re.IGNORECASE | re.MULTILINE)
    if explicit:
        return explicit.group(1).strip(" .,:;-")

    for line in text.splitlines():
        line_clean = line.strip()
        if not line_clean or not _DEADLINE_KEYWORD_PATTERN.search(line_clean):
            continue
        match = _DATE_TOKEN_PATTERN.search(line_clean)
        if match:
            return match.group(0).strip(" .,:;-")

    for keyword_match in _DEADLINE_KEYWORD_PATTERN.finditer(text):
        window = text[keyword_match.start() : keyword_match.start() + 160]
        match = _DATE_TOKEN_PATTERN.search(window)
        if match:
            return match.group(0).strip(" .,:;-")
    return None


def _safe_redirect_path(path: str, fallback: str) -> str:
    candidate = (path or "").strip()
    if candidate.startswith("/"):
        return candidate
    return fallback


def _trim_chat_history(history: list[dict]) -> list[dict]:
    if len(history) <= CHAT_HISTORY_LIMIT:
        return history
    first = history[:1]
    tail = history[-(CHAT_HISTORY_LIMIT - 1) :]
    return first + tail


def _load_home_chat_history() -> list[dict]:
    greeting = {
        "role": "ai",
        "text": "Hi, I am your study assistant. What do you want to learn today?",
    }
    history = session.get(HOME_CHAT_SESSION_KEY)
    if isinstance(history, list) and history:
        return history
    return [greeting]


def _save_home_chat_history(history: list[dict]) -> None:
    session[HOME_CHAT_SESSION_KEY] = _trim_chat_history(history)


def _load_subject_chat_history(subject_id: int, greeting: str) -> list[dict]:
    all_subject_histories = session.get(SUBJECT_CHAT_SESSION_KEY) or {}
    history = all_subject_histories.get(str(subject_id))
    if isinstance(history, list) and history:
        return history
    return [{"role": "ai", "text": greeting}]


def _save_subject_chat_history(subject_id: int, history: list[dict]) -> None:
    all_subject_histories = session.get(SUBJECT_CHAT_SESSION_KEY) or {}
    all_subject_histories[str(subject_id)] = _trim_chat_history(history)
    session[SUBJECT_CHAT_SESSION_KEY] = all_subject_histories


def _ensure_chat_history_schema() -> None:
    if session.get("chat_history_schema_version") == CHAT_HISTORY_SCHEMA_VERSION:
        return
    session.pop(HOME_CHAT_SESSION_KEY, None)
    session.pop(SUBJECT_CHAT_SESSION_KEY, None)
    session["chat_history_schema_version"] = CHAT_HISTORY_SCHEMA_VERSION


_BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")


def _format_ai_message_html(text: str) -> Markup:
    source = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    safe_html = str(escape(source))
    safe_html = _BOLD_PATTERN.sub(r"<strong>\1</strong>", safe_html)
    safe_html = safe_html.replace("\n", "<br>")
    return Markup(safe_html or "&nbsp;")


def _prepare_chat_history_for_view(chat_history: list[dict]) -> list[dict]:
    prepared = []
    for msg in chat_history:
        item = dict(msg)
        item["show_actions"] = bool(item.get("show_actions"))
        item["is_timetable"] = bool(item.get("is_timetable"))
        item["show_save_notes"] = bool(item.get("show_save_notes"))
        if item.get("role") == "ai":
            item["formatted_text"] = _format_ai_message_html(item.get("text", ""))
        prepared.append(item)
    return prepared


def _escape_pdf_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_reply_pdf(reply_text: str) -> bytes:
    normalized = (reply_text or "").replace("\r\n", "\n").replace("\r", "\n")
    safe_text = normalized.encode("latin-1", "replace").decode("latin-1")
    wrapped_lines = []
    for paragraph in safe_text.split("\n"):
        if not paragraph.strip():
            wrapped_lines.append("")
            continue
        wrapped_lines.extend(
            textwrap.wrap(
                paragraph,
                width=88,
                break_long_words=True,
                break_on_hyphens=False,
            )
        )

    if not wrapped_lines:
        wrapped_lines = ["No content available."]

    max_lines = 54
    if len(wrapped_lines) > max_lines:
        wrapped_lines = wrapped_lines[: max_lines - 1] + ["[Text truncated to fit one page]"]

    text_commands = ["BT", "/F1 12 Tf", "50 796 Td", "14 TL"]
    for idx, line in enumerate(wrapped_lines):
        escaped_line = _escape_pdf_text(line)
        if idx == 0:
            text_commands.append(f"({escaped_line}) Tj")
        else:
            text_commands.append("T*")
            text_commands.append(f"({escaped_line}) Tj")
    text_commands.append("ET")
    content_stream = "\n".join(text_commands).encode("latin-1", "replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(content_stream)).encode("ascii")
        + b" >>\nstream\n"
        + content_stream
        + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_start = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF"
        ).encode("ascii")
    )
    return bytes(pdf)


def _pdf_filename(source_page: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (source_page or "ai-chat").strip()).strip("-").lower()
    if not slug:
        slug = "ai-chat"
    return f"{slug}-response.pdf"


def _get_supabase_client():
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client
    if create_client is None:
        return None

    supabase_url = (os.getenv("SUPABASE_URL") or "").strip()
    supabase_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not supabase_url or not supabase_key:
        return None

    try:
        _supabase_client = create_client(supabase_url, supabase_key)
    except Exception:
        _supabase_client = None
    return _supabase_client


def _db_list_timetables():
    global _timetables_cache_data, _timetables_cache_at, _timetables_db_retry_after
    now = time.monotonic()
    if _timetables_cache_data is not None and (now - _timetables_cache_at) < TIMETABLES_CACHE_TTL_SECONDS:
        return _timetables_cache_data
    if now < _timetables_db_retry_after:
        return None

    client = _get_supabase_client()
    if client is None:
        return None
    try:
        response = client.table(SUPABASE_TIMETABLES_TABLE).select("id,title,topic,items").order("id").execute()
        rows = response.data or []
        timetables = [
            {
                "id": int(row["id"]),
                "title": row.get("title") or "Untitled Timetable",
                "topic": row.get("topic") or "",
                "items": row.get("items") or [],
            }
            for row in rows
        ]
        _timetables_cache_data = timetables
        _timetables_cache_at = now
        _timetables_db_retry_after = 0.0
        return timetables
    except Exception:
        _timetables_db_retry_after = now + DB_RETRY_COOLDOWN_SECONDS
        return None


def _db_get_timetable(timetable_id: int):
    global _timetables_db_retry_after
    now = time.monotonic()
    if _timetables_cache_data is not None and (now - _timetables_cache_at) < TIMETABLES_CACHE_TTL_SECONDS:
        cached = next((item for item in _timetables_cache_data if item["id"] == timetable_id), None)
        if cached is not None:
            return cached
    if now < _timetables_db_retry_after:
        return None

    client = _get_supabase_client()
    if client is None:
        return None
    try:
        response = (
            client.table(SUPABASE_TIMETABLES_TABLE)
            .select("id,title,topic,items")
            .eq("id", timetable_id)
            .limit(1)
            .execute()
        )
        rows = response.data or []
        if not rows:
            return None
        row = rows[0]
        return {
            "id": int(row["id"]),
            "title": row.get("title") or "Untitled Timetable",
            "topic": row.get("topic") or "",
            "items": row.get("items") or [],
        }
    except Exception:
        _timetables_db_retry_after = now + DB_RETRY_COOLDOWN_SECONDS
        return None


def _db_insert_timetable(title: str, topic: str, items: list[str]) -> bool:
    global _timetables_cache_data, _timetables_cache_at, _timetables_db_retry_after
    client = _get_supabase_client()
    if client is None:
        return False
    try:
        client.table(SUPABASE_TIMETABLES_TABLE).insert(
            {
                "title": title,
                "topic": topic,
                "items": items,
            }
        ).execute()
        _timetables_cache_data = None
        _timetables_cache_at = 0.0
        _timetables_db_retry_after = 0.0
        return True
    except Exception:
        _timetables_db_retry_after = time.monotonic() + DB_RETRY_COOLDOWN_SECONDS
        return False


def _extract_timetable_items(reply_text: str) -> list[str]:
    lines = [(line or "").strip() for line in (reply_text or "").splitlines()]
    candidate_lines = []
    for line in lines:
        if not line:
            continue
        cleaned = re.sub(r"^[-*•\s]+", "", line).strip()
        cleaned = re.sub(r"^\d+[\).\s-]+", "", cleaned).strip()
        if not cleaned:
            continue
        if re.search(r"\b(am|pm)\b", cleaned.lower()) or re.search(r"\d{1,2}[:.]\d{2}", cleaned):
            candidate_lines.append(cleaned)
            continue
        if "-" in cleaned and ":" in cleaned:
            candidate_lines.append(cleaned)
            continue

    if candidate_lines:
        return candidate_lines[:12]

    sentence_parts = [part.strip() for part in re.split(r"[.\n]+", reply_text or "") if part.strip()]
    if sentence_parts:
        return sentence_parts[:8]

    return ["Timetable details from AI response."]


def _find_quiz(quiz_id: int):
    return next((item for item in QUIZZES if item["id"] == quiz_id), None)


def _parse_quiz_questions(quiz_text: str) -> list[dict]:
    text = (quiz_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    question_pattern = re.compile(r"^\s*(\d+)[\)\].:\-]\s*(.+)$")
    option_pattern = re.compile(r"^\s*([A-Da-d])[\)\].:\-]\s*(.+)$")
    answer_pattern = re.compile(r"^\s*Answer\s*:\s*([A-Da-d])\b")
    inline_answer_pattern = re.compile(r"\bAnswer\s*:\s*([A-Da-d])\b", re.IGNORECASE)

    questions = []
    current = None
    last_option_key = None

    def push_current():
        nonlocal current
        if not current:
            return
        if not current.get("question"):
            current = None
            return
        options = current.get("options", {})
        if len(options) < 2:
            current = None
            return
        cleaned_options = {}
        for key, value in options.items():
            text_value = (value or "").strip()
            inline_match = inline_answer_pattern.search(text_value)
            if inline_match and current.get("answer") is None:
                current["answer"] = inline_match.group(1).upper()
            text_value = inline_answer_pattern.sub("", text_value).strip(" -:;,.")
            cleaned_options[key] = text_value
        options = cleaned_options
        normalized = {key: options[key] for key in ("A", "B", "C", "D") if key in options}
        current["options"] = normalized
        if current.get("answer") not in normalized:
            current["answer"] = None
        questions.append(current)
        current = None

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        q_match = question_pattern.match(line)
        if q_match:
            push_current()
            current = {"question": q_match.group(2).strip(), "options": {}, "answer": None}
            last_option_key = None
            continue

        if current is None:
            continue

        opt_match = option_pattern.match(line)
        if opt_match:
            key = opt_match.group(1).upper()
            option_text = opt_match.group(2).strip()
            inline_match = inline_answer_pattern.search(option_text)
            if inline_match and current.get("answer") is None:
                current["answer"] = inline_match.group(1).upper()
            option_text = inline_answer_pattern.sub("", option_text).strip(" -:;,.")
            current["options"][key] = option_text
            last_option_key = key
            continue

        ans_match = answer_pattern.match(line)
        if ans_match:
            current["answer"] = ans_match.group(1).upper()
            continue

        inline_answer_match = inline_answer_pattern.search(line)
        if inline_answer_match:
            current["answer"] = inline_answer_match.group(1).upper()
            line = inline_answer_pattern.sub("", line).strip(" -:;,.")
            if not line:
                continue

        if last_option_key:
            current["options"][last_option_key] = (
                f"{current['options'][last_option_key]} {line}"
            ).strip()
        else:
            current["question"] = f"{current['question']} {line}".strip()

    push_current()
    return questions[:10]


def _fallback_quiz_questions(quiz: dict) -> list[dict]:
    subject = (quiz.get("subject") or "Subject").strip()
    topic = (quiz.get("topic") or "Topic").strip()
    questions = []
    for index in range(1, 11):
        questions.append(
            {
                "question": f"{subject}: {topic} practice question {index}. Choose the best answer.",
                "options": {
                    "A": "Definition-focused answer",
                    "B": "Formula-focused answer",
                    "C": "Concept application answer",
                    "D": "All of the above",
                },
                "answer": "D",
            }
        )
    return questions


def _build_quiz_questions_for_attempt(quiz: dict) -> list[dict]:
    parsed = _parse_quiz_questions(quiz.get("quiz_text", ""))
    if parsed:
        return parsed
    return _fallback_quiz_questions(quiz)


def _compute_quiz_result(questions: list[dict], answers: dict[int, str]) -> dict:
    total = len(questions)
    answered = len(answers)
    skipped = max(total - answered, 0)
    gradable = 0
    correct = 0
    for index, question in enumerate(questions):
        expected = (question.get("answer") or "").strip().upper()
        if expected in {"A", "B", "C", "D"}:
            gradable += 1
            if (answers.get(index) or "").upper() == expected:
                correct += 1
    score_percent = int(round((correct / gradable) * 100)) if gradable else 0
    return {
        "total": total,
        "answered": answered,
        "skipped": skipped,
        "gradable": gradable,
        "correct": correct,
        "score_percent": score_percent,
    }


def _is_timetable_intent(user_message: str, ai_text: str) -> bool:
    combined = f"{user_message or ''}\n{ai_text or ''}".lower()
    if any(token in combined for token in ("timetable", "schedule", "study plan", "routine", "study routine")):
        return True
    has_time_pattern = bool(re.search(r"\b\d{1,2}[:.]\d{2}\b", combined))
    has_ampm_pattern = bool(re.search(r"\b\d{1,2}\s*(am|pm)\b", combined))
    return has_time_pattern or has_ampm_pattern


def _is_question_text(user_message: str) -> bool:
    text = (user_message or "").strip().lower()
    if not text:
        return False
    if "?" in text:
        return True
    return bool(
        re.search(
            r"\b(what|why|how|when|where|which|who|solve|explain|prove|derive|find|calculate|can you)\b",
            text,
        )
    )


def _should_offer_save_to_notes(user_message: str, ai_text: str, is_timetable: bool) -> bool:
    if is_timetable:
        return False

    text = (user_message or "").strip().lower()
    if not text:
        return False

    solve_or_generate_pattern = re.compile(
        r"\b(solve|solution|generate|create|explain|derive|prove|calculate|quiz|assignment|numerical|formula|revision|summary|notes?)\b"
    )
    return bool(solve_or_generate_pattern.search(text))


def _auto_save_timetable_from_ai(source_page: str, user_message: str, ai_text: str) -> None:
    if not ai_text or not _is_timetable_intent(user_message, ai_text):
        return

    title_base = re.sub(r"\s+", " ", source_page).strip() or "AI"
    title = f"{title_base} Timetable"
    topic = "Saved from AI timetable response"
    items = _extract_timetable_items(ai_text)
    if not items:
        return

    normalized_items = [item.strip().lower() for item in items if item and item.strip()]
    existing_timetables = _db_list_timetables() or TIMETABLES
    already_exists = any(
        (item.get("title") or "").strip().lower() == title.lower()
        and [x.strip().lower() for x in (item.get("items") or []) if x and x.strip()] == normalized_items
        for item in existing_timetables
    )
    if already_exists:
        return

    saved_in_db = _db_insert_timetable(title, topic, items)
    if not saved_in_db:
        TIMETABLES.append(
            {
                "id": next(_timetable_id_counter),
                "title": title,
                "topic": topic,
                "items": items,
            }
        )


def _is_timetable_response(ai_text: str) -> bool:
    text = (ai_text or "").strip().lower()
    if not text:
        return False

    # Require explicit timetable/schedule intent or multiple time-slot lines.
    timetable_keywords = ("timetable", "schedule", "study plan", "daily routine", "day 1", "day 2")
    has_keyword = any(token in text for token in timetable_keywords)

    timeslot_matches = re.findall(
        r"\b\d{1,2}(:\d{2})?\s*(am|pm)\s*-\s*\d{1,2}(:\d{2})?\s*(am|pm)\b",
        text,
        flags=re.IGNORECASE,
    )
    has_multiple_timeslots = len(timeslot_matches) >= 2

    return has_keyword or has_multiple_timeslots


@app.route("/", methods=["GET", "POST"])
def dashboard():
    if request.args.get("clear_chat") == "1":
        session.pop(HOME_CHAT_SESSION_KEY, None)
        session.pop(SUBJECT_CHAT_SESSION_KEY, None)
        return redirect(url_for("dashboard"))
    _ensure_chat_history_schema()
    chat_history = _load_home_chat_history()

    if request.method == "POST":
        user_message = (request.form.get("message") or "").strip()
        if user_message:
            chat_history.append({"role": "user", "text": user_message})
            ai_text = generate_reply(user_message)
            is_timetable = _is_timetable_response(ai_text)
            chat_history.append(
                {
                    "role": "ai",
                    "text": ai_text,
                    "show_actions": True,
                    "is_timetable": is_timetable,
                    "show_save_notes": _should_offer_save_to_notes(user_message, ai_text, is_timetable),
                }
            )
            _save_home_chat_history(chat_history)

    return render_template("dashboard.html", chat_history=_prepare_chat_history_for_view(chat_history))


@app.route("/subjects", methods=["GET", "POST"])
def subjects():
    if request.method == "POST":
        action = (request.form.get("action") or "").strip()

        if action == "add":
            name = (request.form.get("name") or "").strip()
            if name:
                SUBJECTS.append(
                    {
                        "id": next(_subject_id_counter),
                        "name": name,
                    }
                )

        if action == "edit":
            subject_id = request.form.get("subject_id", type=int)
            name = (request.form.get("name") or "").strip()
            for subject in SUBJECTS:
                if subject["id"] == subject_id and name:
                    subject["name"] = name
                    break

        if action == "delete":
            subject_id = request.form.get("subject_id", type=int)
            SUBJECTS[:] = [subject for subject in SUBJECTS if subject["id"] != subject_id]

        return redirect(url_for("subjects"))

    return render_template("subjects.html", subjects=SUBJECTS)


@app.route("/subjects/<int:subject_id>", methods=["GET", "POST"])
def subject_detail(subject_id: int):
    if request.args.get("clear_chat") == "1":
        all_subject_histories = session.get(SUBJECT_CHAT_SESSION_KEY) or {}
        all_subject_histories.pop(str(subject_id), None)
        session[SUBJECT_CHAT_SESSION_KEY] = all_subject_histories
        return redirect(url_for("subject_detail", subject_id=subject_id))
    _ensure_chat_history_schema()
    subject = next((item for item in SUBJECTS if item["id"] == subject_id), None)
    if not subject:
        abort(404)

    subject_name = (subject.get("name") or "").strip().lower()
    is_math_subject = any(token in subject_name for token in ("math", "maths", "mathematics"))

    greeting = (
        f"{subject['name']} Tutor is ready. Share your details and I can build a study timetable."
        if not is_math_subject
        else "Maths Tutor is ready. Ask any mathematics question or request a timetable."
    )
    chat_history = _load_subject_chat_history(subject_id, greeting)

    if request.method == "POST":
        user_message = (request.form.get("message") or "").strip()
        uploaded_file = request.files.get("attachment")
        has_uploaded_file = bool(uploaded_file and uploaded_file.filename)

        if has_uploaded_file:
            chat_history.append(
                {
                    "role": "user",
                    "text": f"[File attached: {uploaded_file.filename}]",
                }
            )

        if user_message:
            chat_history.append({"role": "user", "text": user_message})
        if has_uploaded_file:
            file_bytes = uploaded_file.read()
            if is_math_subject:
                ai_text = generate_math_reply_from_file(uploaded_file.filename, file_bytes, user_message)
            else:
                ai_text = generate_reply_from_file(
                    uploaded_file.filename,
                    file_bytes,
                    user_message,
                    subject_name=subject["name"],
                )
            is_timetable = _is_timetable_response(ai_text)
            chat_history.append(
                {
                    "role": "ai",
                    "text": ai_text,
                    "show_actions": True,
                    "is_timetable": is_timetable,
                    "show_save_notes": _should_offer_save_to_notes(user_message, ai_text, is_timetable),
                }
            )
            _save_subject_chat_history(subject_id, chat_history)
        elif user_message:
            ai_text = generate_math_reply(user_message) if is_math_subject else generate_reply(
                f"Subject: {subject['name']}\nUser request: {user_message}"
            )
            is_timetable = _is_timetable_response(ai_text)
            chat_history.append(
                {
                    "role": "ai",
                    "text": ai_text,
                    "show_actions": True,
                    "is_timetable": is_timetable,
                    "show_save_notes": _should_offer_save_to_notes(user_message, ai_text, is_timetable),
                }
            )
            _save_subject_chat_history(subject_id, chat_history)

    return render_template(
        "subject_chat.html",
        subject=subject,
        is_math_subject=is_math_subject,
        chat_history=_prepare_chat_history_for_view(chat_history),
    )


@app.route("/timetables")
def timetables():
    return render_template("timetable.html", timetables=TIMETABLES)


@app.route("/timetables/<int:timetable_id>")
def timetable_detail(timetable_id: int):
    timetable = next((item for item in TIMETABLES if item["id"] == timetable_id), None)
    if not timetable:
        abort(404)
    return render_template("timetable_detail.html", timetable=timetable)


@app.route("/chat/export-pdf", methods=["POST"])
def export_ai_reply_pdf():
    reply_text = (request.form.get("reply_text") or "").strip()
    source_page = (request.form.get("source_page") or "AI Chat").strip()

    if not reply_text:
        return redirect(request.referrer or url_for("dashboard"))

    pdf_bytes = _build_reply_pdf(reply_text)
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=_pdf_filename(source_page),
    )


@app.route("/notes/save-pdf", methods=["POST"])
def save_ai_reply_pdf_to_notes():
    reply_text = (request.form.get("reply_text") or "").strip()
    source_page = (request.form.get("source_page") or "AI Chat").strip()
    redirect_to = (request.form.get("redirect_to") or request.referrer or url_for("notes")).strip()

    if reply_text:
        title = _make_favorite_title(reply_text)
        if not title.lower().endswith(".pdf"):
            title = f"{title}.pdf"
        saved_on = date.today().isoformat()
        already_exists = any(
            item.get("source") == source_page and item.get("reply_text") == reply_text
            for item in SAVED_NOTE_PDFS
        )
        if not already_exists:
            SAVED_NOTE_PDFS.insert(
                0,
                {
                    "id": next(_saved_pdf_id_counter),
                    "title": title,
                    "source": source_page,
                    "saved_on": saved_on,
                    "reply_text": reply_text,
                    "pdf_bytes": _build_reply_pdf(reply_text),
                },
            )

    return redirect(redirect_to)


@app.route("/notes/saved-pdfs/<int:pdf_id>/download")
def download_saved_note_pdf(pdf_id: int):
    saved_pdf = next((item for item in SAVED_NOTE_PDFS if item["id"] == pdf_id), None)
    if saved_pdf is None:
        abort(404)

    return send_file(
        BytesIO(saved_pdf["pdf_bytes"]),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=saved_pdf["title"],
    )


@app.route("/timetables/save", methods=["POST"])
def save_ai_reply_to_timetable():
    reply_text = (request.form.get("reply_text") or "").strip()
    source_page = (request.form.get("source_page") or "AI Chat").strip()
    redirect_to = (request.form.get("redirect_to") or request.referrer or url_for("timetables")).strip()

    if reply_text:
        title_base = re.sub(r"\s+", " ", source_page).strip() or "AI"
        title = f"{title_base} Timetable"
        topic = "Saved from AI timetable response"
        items = _extract_timetable_items(reply_text)
        TIMETABLES.append(
            {
                "id": next(_timetable_id_counter),
                "title": title,
                "topic": topic,
                "items": items,
            }
        )

    return redirect(redirect_to)


@app.route("/deadlines/add-reminder", methods=["POST"])
def add_deadline_reminder():
    reply_text = (request.form.get("reply_text") or "").strip()
    source_page = (request.form.get("source_page") or "AI Chat").strip()
    subject_name = (request.form.get("subject_name") or source_page or "General").strip()
    redirect_to = _safe_redirect_path(
        request.form.get("redirect_to") or request.referrer or url_for("deadlines"),
        url_for("deadlines"),
    )

    deadline_date = _extract_deadline_from_reply(reply_text)
    if deadline_date:
        reminder_title = f"{subject_name} Assignment Submission"
        already_exists = any(
            item.get("subject", "").strip().lower() == subject_name.lower()
            and item.get("due_date", "").strip().lower() == deadline_date.lower()
            and item.get("title", "").strip().lower() == reminder_title.lower()
            for item in DEADLINES
        )
        if not already_exists:
            DEADLINES.append(
                {
                    "id": next(_deadline_id_counter),
                    "title": reminder_title,
                    "subject": subject_name,
                    "due_date": deadline_date,
                    "priority": "High",
                    "completed": False,
                }
            )

    return redirect(redirect_to)


@app.route("/uploads")
def uploads():
    random_pdfs = sample(UPLOAD_POOL, 6)
    return render_template("uploads.html", uploads=random_pdfs)


@app.route("/notes")
def notes():
    return render_template(
        "notes.html",
        notes_by_subject=NOTES_BY_SUBJECT,
        saved_note_pdfs=SAVED_NOTE_PDFS,
    )


@app.route("/semester")
def semester():
    return render_template("semester.html", semesters=SEMESTERS)


@app.route("/semester/<int:semester_id>")
def semester_detail(semester_id: int):
    selected_semester = next((item for item in SEMESTERS if item["id"] == semester_id), None)
    if not selected_semester:
        abort(404)
    return render_template("semester_detail.html", semester=selected_semester)


@app.route("/semester/<int:semester_id>/subjects/<int:subject_id>")
def semester_subject_detail(semester_id: int, subject_id: int):
    selected_semester = next((item for item in SEMESTERS if item["id"] == semester_id), None)
    if not selected_semester:
        abort(404)
    subjects = selected_semester.get("subjects") or []
    selected_subject = next((item for item in subjects if item.get("id") == subject_id), None)
    if not selected_subject:
        abort(404)
    return render_template(
        "semester_subject_detail.html",
        semester=selected_semester,
        subject=selected_subject,
    )


@app.route("/statistics")
def statistics():
    max_hours = max(item["hours"] for item in SUBJECT_MAX_STUDY_TIME) if SUBJECT_MAX_STUDY_TIME else 1
    max_math_hours = max(item["hours"] for item in MATH_STUDY_LAST_3_DAYS) if MATH_STUDY_LAST_3_DAYS else 1
    return render_template(
        "statistics.html",
        math_study_last_3_days=MATH_STUDY_LAST_3_DAYS,
        subject_max_study_time=SUBJECT_MAX_STUDY_TIME,
        subject_strength=SUBJECT_STRENGTH,
        max_hours=max_hours,
        max_math_hours=max_math_hours,
    )


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    today_iso = date.today().isoformat()
    selected_date = (request.args.get("date") or request.form.get("date") or today_iso).strip()
    if selected_date < today_iso:
        selected_date = today_iso

    if request.method == "POST":
        action = (request.form.get("action") or "").strip()
        task_id = request.form.get("task_id", type=int)
        task_text = (request.form.get("task_text") or "").strip()
        TASKS_BY_DATE.setdefault(selected_date, [])

        if action == "add" and task_text:
            TASKS_BY_DATE[selected_date].append(
                {"id": next(_task_id_counter), "text": task_text, "done": False}
            )

        if action in {"toggle", "edit", "delete"} and task_id is not None:
            for task in TASKS_BY_DATE[selected_date]:
                if task["id"] == task_id:
                    if action == "toggle":
                        task["done"] = not task["done"]
                    elif action == "edit" and task_text:
                        task["text"] = task_text
                    elif action == "delete":
                        TASKS_BY_DATE[selected_date] = [item for item in TASKS_BY_DATE[selected_date] if item["id"] != task_id]
                    break

        return redirect(url_for("tasks", date=selected_date))

    tasks_for_day = TASKS_BY_DATE.get(selected_date, [])
    return render_template(
        "tasks.html",
        selected_date=selected_date,
        tasks_for_day=tasks_for_day,
        today_iso=today_iso,
    )


@app.route("/deadlines", methods=["GET", "POST"])
def deadlines():
    if request.method == "POST":
        action = (request.form.get("action") or "").strip()
        deadline_id = request.form.get("deadline_id", type=int)
        if action == "toggle" and deadline_id is not None:
            for item in DEADLINES:
                if item["id"] == deadline_id:
                    item["completed"] = not item["completed"]
                    break
        return redirect(url_for("deadlines"))

    return render_template("deadlines.html", deadlines=DEADLINES)


@app.route("/quizzes", methods=["GET", "POST"])
def quizzes():
    if request.method == "POST":
        action = (request.form.get("action") or "").strip()
        quiz_id = request.form.get("quiz_id", type=int)

        if action == "generate_pdf":
            subject = (request.form.get("subject") or "").strip() or "General"
            chapter = (request.form.get("chapter") or "").strip() or "PDF Quiz"
            topic = (request.form.get("topic") or "").strip() or "Document-based"
            uploaded_file = request.files.get("quiz_pdf")
            if uploaded_file and uploaded_file.filename:
                file_bytes = uploaded_file.read()
                quiz_text = generate_quiz_from_file(
                    uploaded_file.filename,
                    file_bytes,
                    subject_name=subject,
                    topic=topic,
                    question_count=10,
                )
                QUIZZES.append(
                    {
                        "id": next(_quiz_id_counter),
                        "subject": subject,
                        "chapter": chapter,
                        "topic": topic,
                        "scheduled_date": date.today().isoformat(),
                        "attempted": False,
                        "attempted_on": "",
                        "score_percent": None,
                        "score_text": "",
                        "quiz_text": quiz_text,
                        "source_file": uploaded_file.filename,
                    }
                )

        return redirect(url_for("quizzes"))

    return render_template("quiz.html", quizzes=QUIZZES)


@app.route("/quizzes/<int:quiz_id>/attempt", methods=["GET", "POST"])
def attempt_quiz(quiz_id: int):
    quiz = _find_quiz(quiz_id)
    if not quiz:
        abort(404)

    if request.method == "GET":
        questions = _build_quiz_questions_for_attempt(quiz)
        _quiz_attempt_states[quiz_id] = {
            "questions": questions,
            "current_index": 0,
            "answers": {},
        }
    else:
        state = _quiz_attempt_states.get(quiz_id)
        if state is None:
            return redirect(url_for("attempt_quiz", quiz_id=quiz_id))

        questions = state["questions"]
        current_index = state["current_index"]
        action = (request.form.get("action") or "next").strip().lower()
        selected_choice = (request.form.get("choice") or "").strip().upper()

        if selected_choice in {"A", "B", "C", "D"}:
            state["answers"][current_index] = selected_choice

        last_index = len(questions) - 1
        if action == "skip":
            if current_index >= last_index:
                action = "submit"
            else:
                state["current_index"] = current_index + 1
        elif action == "next":
            if current_index >= last_index:
                action = "submit"
            else:
                state["current_index"] = current_index + 1

        if action == "submit":
            result = _compute_quiz_result(questions, state["answers"])
            quiz["attempted"] = True
            quiz["attempted_on"] = date.today().isoformat()
            quiz["score_percent"] = result["score_percent"]
            quiz["score_text"] = f"{result['correct']}/{result['gradable']}"
            _quiz_attempt_states.pop(quiz_id, None)
            return render_template("quiz_attempt.html", quiz=quiz, result=result)

    state = _quiz_attempt_states.get(quiz_id)
    if state is None:
        return redirect(url_for("attempt_quiz", quiz_id=quiz_id))

    questions = state["questions"]
    current_index = state["current_index"]
    question = questions[current_index]
    selected_choice = state["answers"].get(current_index, "")
    options = [{"key": key, "text": value} for key, value in question.get("options", {}).items()]

    return render_template(
        "quiz_attempt.html",
        quiz=quiz,
        question=question,
        options=options,
        question_number=current_index + 1,
        total_questions=len(questions),
        selected_choice=selected_choice,
        answered_count=len(state["answers"]),
        is_last_question=(current_index == len(questions) - 1),
    )


if __name__ == "__main__":
    app.run(debug=True)
