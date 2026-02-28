from __future__ import annotations

import json
import os
import re
from io import BytesIO
from urllib import error, request
from pathlib import Path

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover
    PdfReader = None

try:
    import pytesseract
except Exception:  # pragma: no cover
    pytesseract = None

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

try:
    import pypdfium2
except Exception:  # pragma: no cover
    pypdfium2 = None


_DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful and precise assistant for students."
    "Always format responses using clear step-by-step explanations,Markdown with headings, bullet points, spacing, and bold text where appropriate."
)

_MATH_TUTOR_SYSTEM_PROMPT = (
    "You are a Mathematics tutor. "
    "Answer only mathematics questions clearly and step-by-step. "
    "Keep explanations concise and exam-focused."
    "Always format responses using clear step-by-step explanations,Markdown with headings, bullet points, spacing, and bold text where appropriate."
)

_TIMETABLE_SYSTEM_PROMPT = (
    "You are a study planner assistant. "
    "When asked for a timetable/schedule, return a complete and practical daily plan. "
    "Use concise markdown with short headings and bullet points. "
    "Do not cut off the plan; always complete all requested days/blocks."
)

_CONCISE_REPLY_INSTRUCTION = (
    "Reply in under 90 words. Use 3-5 bullet points with short lines. "
    "Bold only key terms."
)

_TIMETABLE_REPLY_INSTRUCTION = (
    "Create a compact timetable with at most 10 bullet lines total. "
    "Each line must be: - **HH:MM AM - HH:MM PM**: task. "
    "Include short breaks. Keep under 170 words. End with: End of timetable."
)

_TIMETABLE_RETRY_INSTRUCTION = (
    "Your previous timetable was too long or cut off. "
    "Regenerate ONLY a compact, complete timetable with exactly 8 bullet lines. "
    "Each line format: - **HH:MM AM - HH:MM PM**: task. "
    "Keep under 130 words. End with: End of timetable."
)


_MATH_KEYWORDS = {
    "math",
    "maths",
    "mathematics",
    "algebra",
    "geometry",
    "trigonometry",
    "calculus",
    "derivative",
    "differentiate",
    "integration",
    "integral",
    "limit",
    "equation",
    "inequality",
    "factor",
    "simplify",
    "probability",
    "permutation",
    "combination",
    "matrix",
    "vector",
    "statistics",
    "mean",
    "median",
    "mode",
    "variance",
}

_TIMETABLE_KEYWORDS = {
    "timetable",
    "schedule",
    "study plan",
    "routine",
    "plan my day",
    "daily plan",
    "weekly plan",
}

_DEADLINE_KEYWORDS_PATTERN = re.compile(
    r"\b(?:submit by|due date|deadline|last date(?: of submission)?|submission date|last date to submit)\b",
    re.IGNORECASE,
)
_DATE_PATTERNS = (
    re.compile(r"\b\d{4}[/-]\d{1,2}[/-]\d{1,2}\b"),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"),
    re.compile(
        r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+"
        r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"(?:\s+\d{4})?\b",
        re.IGNORECASE,
    ),
)


def _openrouter_request(
    user_message: str,
    api_key: str,
    model_name: str,
    system_prompt: str = _DEFAULT_SYSTEM_PROMPT,
    max_tokens: int = 420,
) -> tuple[str | None, str | None]:
    endpoint = "https://openrouter.ai/api/v1/chat/completions"
    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": system_prompt,
            },
            {"role": "user", "content": user_message},
        ],
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }

    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8")
    except error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        if body:
            try:
                parsed = json.loads(body)
                message = parsed.get("error", {}).get("message")
                if message:
                    return None, f"HTTP {exc.code}: {message}"
            except Exception:
                pass
        return None, f"HTTP {exc.code}: OpenRouter API request failed."
    except error.URLError as exc:
        return None, f"Network error: {exc.reason}"
    except (TimeoutError, OSError):
        return None, "Network timeout while contacting OpenRouter."

    try:
        parsed = json.loads(raw)
        choices = parsed.get("choices") or []
        if not choices:
            return None, "OpenRouter returned no choices."
        content = choices[0].get("message", {}).get("content", "")
        answer = (content or "").strip()
        if answer:
            return answer, None
        return None, "OpenRouter returned an empty response."
    except (json.JSONDecodeError, KeyError, TypeError, IndexError):
        return None, "Invalid response format from OpenRouter."


def _looks_like_math_question(text: str) -> bool:
    text_lower = text.lower()
    if any(keyword in text_lower for keyword in _MATH_KEYWORDS):
        return True

    has_digit = bool(re.search(r"\d", text_lower))
    has_math_operator = bool(re.search(r"[=+\-*/^%()]", text_lower))
    has_variable_pattern = bool(re.search(r"\b[a-z]\s*[\^=+\-*/)]", text_lower))
    return (has_digit and has_math_operator) or has_variable_pattern


def _looks_like_timetable_request(text: str) -> bool:
    value = (text or "").strip().lower()
    if not value:
        return False
    return any(token in value for token in _TIMETABLE_KEYWORDS)


def _response_looks_truncated(text: str) -> bool:
    value = (text or "").strip()
    if not value:
        return True
    if value.count("**") % 2 != 0:
        return True
    if re.search(r"(?:[:\-\(/]|to|and|or)\s*$", value, re.IGNORECASE):
        return True
    if re.search(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)\s*-\s*\d{1,2}:?\s*$", value, re.IGNORECASE):
        return True
    return False


def _request_timetable_response(base_prompt: str, api_key: str, model_name: str) -> tuple[str | None, str | None]:
    primary_prompt = f"{base_prompt}\n\n{_TIMETABLE_REPLY_INSTRUCTION}"
    model_answer, model_error = _openrouter_request(
        primary_prompt,
        api_key,
        model_name,
        system_prompt=_TIMETABLE_SYSTEM_PROMPT,
        max_tokens=420,
    )
    if model_answer and not _response_looks_truncated(model_answer):
        return model_answer, None

    retry_prompt = f"{base_prompt}\n\n{_TIMETABLE_RETRY_INSTRUCTION}"
    retry_answer, retry_error = _openrouter_request(
        retry_prompt,
        api_key,
        model_name,
        system_prompt=_TIMETABLE_SYSTEM_PROMPT,
        max_tokens=520,
    )
    if retry_answer:
        return retry_answer, None

    return model_answer, (model_error or retry_error)


def generate_reply(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return "Please type a question so I can help you study."

    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    model_name = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()

    if not api_key:
        return "OpenRouter API key is missing. Set OPENROUTER_API_KEY to get real AI answers."

    is_timetable = _looks_like_timetable_request(text)
    if is_timetable:
        model_answer, model_error = _request_timetable_response(text, api_key, model_name)
    else:
        prompt = f"{text}\n\n{_CONCISE_REPLY_INSTRUCTION}"
        model_answer, model_error = _openrouter_request(
            prompt,
            api_key,
            model_name,
            max_tokens=220,
        )
    if model_answer:
        return model_answer

    return f"OpenRouter error: {model_error or 'Unknown error'}"


def generate_math_reply(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return "Ask a maths question and I will help you solve it step by step."

    if not _looks_like_math_question(text):
        return generate_reply(text)

    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    model_name = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()

    if not api_key:
        return "OpenRouter API key is missing. Set OPENROUTER_API_KEY to get real AI answers."

    is_timetable = _looks_like_timetable_request(text)
    if is_timetable:
        model_answer, model_error = _request_timetable_response(text, api_key, model_name)
    else:
        prompt = f"{text}\n\n{_CONCISE_REPLY_INSTRUCTION}"
        model_answer, model_error = _openrouter_request(
            prompt,
            api_key,
            model_name,
            system_prompt=_MATH_TUTOR_SYSTEM_PROMPT,
            max_tokens=240,
        )
    if model_answer:
        return model_answer

    return f"OpenRouter error: {model_error or 'Unknown error'}"


def _decode_text_bytes(raw_bytes: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except Exception:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


def _ocr_image_bytes(raw_bytes: bytes) -> tuple[str | None, str | None]:
    if Image is None or pytesseract is None:
        return None, "OCR is unavailable. Install Pillow and pytesseract, and ensure Tesseract OCR is installed."

    try:
        image = Image.open(BytesIO(raw_bytes))
        text = (pytesseract.image_to_string(image) or "").strip()
        if not text:
            return None, "OCR could not detect readable text in this image."
        return text, None
    except Exception:
        return None, "Unable to process this image for OCR."


def _ocr_pdf_bytes(raw_bytes: bytes) -> tuple[str | None, str | None]:
    if pypdfium2 is None:
        return None, "Scanned PDF OCR requires pypdfium2."
    if pytesseract is None:
        return None, "Scanned PDF OCR requires pytesseract and Tesseract OCR."

    try:
        pdf = pypdfium2.PdfDocument(raw_bytes)
    except Exception:
        return None, "Unable to open PDF for OCR."

    try:
        page_texts = []
        page_count = min(len(pdf), 10)
        for page_index in range(page_count):
            page = pdf[page_index]
            rendered = page.render(scale=2.0)
            image = rendered.to_pil()
            text = (pytesseract.image_to_string(image) or "").strip()
            if text:
                page_texts.append(text)
            page.close()
        combined = "\n\n".join(page_texts).strip()
        if not combined:
            return None, "OCR could not detect readable text in this PDF."
        return combined, None
    except Exception:
        return None, "Unable to run OCR on this PDF."
    finally:
        try:
            pdf.close()
        except Exception:
            pass


def _extract_document_text(filename: str, raw_bytes: bytes) -> tuple[str | None, str | None]:
    extension = Path(filename or "").suffix.lower()

    if extension in {".txt", ".md", ".csv", ".json"}:
        text = _decode_text_bytes(raw_bytes).strip()
        if not text:
            return None, "The uploaded text file is empty."
        return text, None

    if extension == ".pdf":
        if PdfReader is None:
            return None, "PDF support is unavailable. Install pypdf and try again."
        try:
            reader = PdfReader(BytesIO(raw_bytes))
            pages = []
            for page in reader.pages[:20]:
                extracted = (page.extract_text() or "").strip()
                if extracted:
                    pages.append(extracted)
            text = "\n\n".join(pages).strip()
            if text:
                return text, None
            ocr_text, ocr_error = _ocr_pdf_bytes(raw_bytes)
            if ocr_text:
                return ocr_text, None
            return None, ocr_error or "No readable text found in the PDF."
        except Exception:
            return None, "Unable to read this PDF file."

    if extension in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        return _ocr_image_bytes(raw_bytes)

    return None, "Unsupported file type. Upload .txt, .md, .csv, .json, .pdf, or image files."


def _extract_deadline_date(text: str) -> str | None:
    doc = (text or "").strip()
    if not doc:
        return None

    lines = [line.strip() for line in doc.splitlines() if line.strip()]
    for line in lines:
        if not _DEADLINE_KEYWORDS_PATTERN.search(line):
            continue
        for pattern in _DATE_PATTERNS:
            match = pattern.search(line)
            if match:
                return match.group(0).strip(" .,:;-")

    for keyword_match in _DEADLINE_KEYWORDS_PATTERN.finditer(doc):
        window = doc[keyword_match.start() : keyword_match.start() + 140]
        for pattern in _DATE_PATTERNS:
            match = pattern.search(window)
            if match:
                return match.group(0).strip(" .,:;-")

    return None


def generate_math_reply_from_file(filename: str, raw_bytes: bytes, message: str = "") -> str:
    text, extract_error = _extract_document_text(filename, raw_bytes)
    if extract_error:
        return extract_error

    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    model_name = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()

    if not api_key:
        return "OpenRouter API key is missing. Set OPENROUTER_API_KEY to get real AI answers."

    truncated = text[:12000]
    extra_instruction = (message or "").strip()
    prompt = (
        f"File name: {filename}\n"
        "Task: Extract all mathematics questions from this file and solve them step-by-step.\n"
        "If there are no mathematics questions, still provide a useful study response for the user's instruction.\n"
        "Keep solutions concise and clearly numbered.\n"
    )
    if extra_instruction:
        prompt += f"User instruction: {extra_instruction}\n"
    prompt += f"\nDocument content:\n{truncated}"

    is_timetable = _looks_like_timetable_request(extra_instruction)
    if is_timetable:
        model_answer, model_error = _request_timetable_response(prompt, api_key, model_name)
    else:
        prompt = f"{prompt}\n\n{_CONCISE_REPLY_INSTRUCTION}"
        model_answer, model_error = _openrouter_request(
            prompt,
            api_key,
            model_name,
            system_prompt=_MATH_TUTOR_SYSTEM_PROMPT,
            max_tokens=260,
        )
    if model_answer:
        deadline_date = _extract_deadline_date(text)
        if deadline_date:
            return f"{model_answer.rstrip()}\n\nDeadline: {deadline_date}"
        return model_answer

    return f"OpenRouter error: {model_error or 'Unknown error'}"


def generate_reply_from_file(
    filename: str,
    raw_bytes: bytes,
    message: str = "",
    subject_name: str = "",
) -> str:
    text, extract_error = _extract_document_text(filename, raw_bytes)
    if extract_error:
        return extract_error

    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    model_name = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()

    if not api_key:
        return "OpenRouter API key is missing. Set OPENROUTER_API_KEY to get real AI answers."

    truncated = text[:12000]
    extra_instruction = (message or "").strip()
    subject_line = (subject_name or "").strip() or "General"
    prompt = (
        f"File name: {filename}\n"
        f"Subject: {subject_line}\n"
        "Task: Solve the assignment/questions found in this uploaded file clearly and step-by-step.\n"
        "If full solving is not possible, still provide the best practical solution outline based on the file content.\n"
        "Keep the response concise and clearly numbered.\n"
    )
    if extra_instruction:
        prompt += f"User instruction: {extra_instruction}\n"
    prompt += f"\nDocument content:\n{truncated}"

    is_timetable = _looks_like_timetable_request(extra_instruction)
    if is_timetable:
        model_answer, model_error = _request_timetable_response(prompt, api_key, model_name)
    else:
        prompt = f"{prompt}\n\n{_CONCISE_REPLY_INSTRUCTION}"
        model_answer, model_error = _openrouter_request(
            prompt,
            api_key,
            model_name,
            system_prompt=_DEFAULT_SYSTEM_PROMPT,
            max_tokens=260,
        )
    if model_answer:
        deadline_date = _extract_deadline_date(text)
        if deadline_date:
            return f"{model_answer.rstrip()}\n\nDeadline: {deadline_date}"
        return model_answer

    return f"OpenRouter error: {model_error or 'Unknown error'}"


def generate_quiz_from_file(
    filename: str,
    raw_bytes: bytes,
    subject_name: str = "",
    topic: str = "",
    question_count: int = 10,
) -> str:
    text, extract_error = _extract_document_text(filename, raw_bytes)
    if extract_error:
        return extract_error

    api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    model_name = (os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini").strip()
    if not api_key:
        return "OpenRouter API key is missing. Set OPENROUTER_API_KEY to get real AI answers."

    safe_count = max(1, min(question_count, 20))
    subject_line = (subject_name or "").strip() or "General"
    topic_line = (topic or "").strip() or "Document-based quiz"
    truncated = text[:14000]

    prompt = (
        f"File name: {filename}\n"
        f"Subject: {subject_line}\n"
        f"Topic focus: {topic_line}\n"
        f"Task: Create exactly {safe_count} quiz questions from the uploaded document.\n"
        "Format strictly:\n"
        "1) Question text\n"
        "A) option\nB) option\nC) option\nD) option\n"
        "Answer: <A/B/C/D>\n"
        "Repeat until all questions are complete.\n"
        "Use only content grounded in the document.\n"
        "Keep language student-friendly and concise.\n\n"
        f"Document content:\n{truncated}"
    )

    model_answer, model_error = _openrouter_request(
        prompt,
        api_key,
        model_name,
        system_prompt=_DEFAULT_SYSTEM_PROMPT,
    )
    if model_answer:
        return model_answer

    return f"OpenRouter error: {model_error or 'Unknown error'}"
