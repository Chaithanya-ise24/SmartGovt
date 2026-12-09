import base64
import json
import logging
import re
import time
from io import BytesIO

import requests
from flask import current_app
from PIL import Image

logger = logging.getLogger(__name__)
URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_CONTEXT_CHARS = 8000


def _ai():
    from services import ai_service
    return ai_service


def _lang_rule(language):
    if language == "kn":
        return ("IMPORTANT: Write the ENTIRE response in Kannada script (ಕನ್ನಡ). "
                "Do not write English sentences. Keep only unavoidable technical terms in English letters.")
    return "IMPORTANT: Write the entire response in simple English."


def _clean(text):
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text or "")
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*\*\s+", "- ", text)
    return text.strip()


def _call(messages, model, json_mode=False, timeout=60):
    key = (current_app.config.get("GROQ_API_KEY") or "").strip()
    if not key:
        raise _ai().AIError("Groq API key is not configured.")
    if not model:
        raise _ai().AIError("Groq model name is not configured.")
    body = {"model": model, "messages": messages, "temperature": 0.3}
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    last = None
    for attempt in range(3):
        try:
            r = requests.post(URL, headers={"Authorization": "Bearer " + key},
                              json=body, timeout=timeout)
        except requests.RequestException as exc:
            last = exc
            logger.warning("Groq network error: %s", type(exc).__name__)
            time.sleep(1 + attempt)
            continue

        if r.status_code == 200:
            try:
                return r.json()["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError, ValueError, AttributeError) as exc:
                raise _ai().AIError("Groq returned an unexpected response.") from exc

        try:
            detail = r.json().get("error", {}).get("message", "")[:150]
        except ValueError:
            detail = r.text[:150]
        logger.error("Groq request failed status=%s model=%s detail=%s", r.status_code, model, detail)

        if r.status_code in (429, 500, 502, 503, 504):
            last = RuntimeError("status %s" % r.status_code)
            time.sleep(1 + attempt * 2)
            continue
        raise _ai().AIError("Groq error %s: %s" % (r.status_code, detail))

    raise _ai().AIError("Groq is temporarily unavailable.") from last


def _text_model():
    return current_app.config.get("GROQ_MODEL")


def _json(text):
    text = (text or "").strip()
    if text.startswith("```"):
        m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
        if m:
            text = m.group(1).strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e > s:
            try:
                return json.loads(text[s:e + 1])
            except json.JSONDecodeError:
                pass
    raise _ai().AIError("Groq returned malformed structured data.")


def _shrink(image_bytes):
    try:
        img = Image.open(BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((1280, 1280))
        buf = BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"
    except Exception as exc:
        raise _ai().AIError("The image could not be read.") from exc


def _context_block(context):
    context = (context or "").strip()[:MAX_CONTEXT_CHARS]
    if not context:
        return ""
    return ("Use ONLY this textbook extract. If the answer is not there, say so and give a short "
            "general answer.\nTEXTBOOK EXTRACT:\n" + context + "\n")


def chat_reply(history, message, language="en", subject=None, context=None):
    A = _ai()
    system = (
        _lang_rule(language) + "\n"
        "You explain school topics to a 12-year-old student (Class 5 to 7) in Karnataka, India. "
        "Subject: %s.\n%s"
        "Rules: use very simple everyday words; answer in 3 or 4 short sentences; give 1 simple "
        "real-life example; plain text only, no Markdown symbols; answer only school-related questions, "
        "politely refuse anything unsafe or off-topic; never ask for personal information."
    ) % (subject or "General", _context_block(context))
    msgs = [{"role": "system", "content": system}]
    for item in (history or [])[-10:]:
        if not isinstance(item, dict):
            continue
        text = item.get("content") or item.get("text")
        if text:
            role = "assistant" if item.get("role") in ("assistant", "model") else "user"
            msgs.append({"role": role, "content": str(text)})
    msgs.append({"role": "user", "content": message})
    answer = _clean(_call(msgs, _text_model()))
    if not answer:
        raise A.AIError("Groq returned an empty response.")
    return answer


def explain_image(image_bytes, mime_type, language="en"):
    A = _ai()
    small, small_mime = _shrink(image_bytes)
    prompt = (
        _lang_rule(language) + "\n"
        "Explain this school study image to a 12-year-old student in very simple words. "
        "Reply with ONLY a JSON object with exactly these keys: summary (array of 3 short sentences), "
        "definitions (array of key words explained simply), analogy (one everyday comparison, a string). "
        "Do not use ** or # formatting."
    )
    b64 = base64.b64encode(small).decode("ascii")
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (small_mime, b64)}},
    ]}]
    result = _json(_call(msgs, current_app.config.get("GROQ_VISION_MODEL"), timeout=90))
    if not isinstance(result, dict):
        raise A.AIError("Invalid image explanation data.")
    summary, defs, analogy = result.get("summary"), result.get("definitions"), result.get("analogy")
    if isinstance(summary, str):
        summary = [summary]
    if isinstance(defs, str):
        defs = [defs]
    if not (isinstance(summary, list) and all(isinstance(x, str) for x in summary)
            and isinstance(defs, list) and all(isinstance(x, str) for x in defs)
            and isinstance(analogy, str)):
        raise A.AIError("Invalid image explanation data.")
    return {"summary": [_clean(x) for x in summary],
            "definitions": [_clean(x) for x in defs],
            "analogy": _clean(analogy)}


def _page(value, pages):
    try:
        page = int(value)
    except (TypeError, ValueError):
        page = None
    if page in pages:
        return page
    if len(pages) == 1:
        return next(iter(pages))
    raise _ai().AIError("Groq returned an invalid source page.")


def generate_quiz(class_name, subject, chapter, language="en", context=None, n_questions=5):
    A = _ai()
    if not isinstance(n_questions, int) or isinstance(n_questions, bool) or not 1 <= n_questions <= 15:
        raise A.AIError("Question count must be between 1 and 15.")
    ctx = (context or "")[:MAX_CONTEXT_CHARS]
    pages = A._context_source_pages(ctx)
    if not pages:
        raise A.AIError("There is not enough indexed textbook content to generate a quiz.")
    prompt = (
        _lang_rule(language) + "\n"
        "Create exactly %d multiple-choice questions for a Class %s student (age 11-13). "
        "Subject: %s. Chapter: %s.\n"
        "Use ONLY the textbook extracts below. Use the number in each [Page N] heading as source_page.\n%s\n"
        'Return a JSON object {"questions": [...]}. Each item has exactly: question (string), '
        "options (array of exactly 4 different strings), answer_index (integer 0 to 3), "
        "explanation (one short sentence), source_page (integer from a [Page N] heading)."
    ) % (n_questions, class_name, subject, chapter, ctx)
    data = _json(_call([{"role": "user", "content": prompt}], _text_model(), json_mode=True))
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list) or len(items) != n_questions:
        raise A.AIError("Groq did not return the requested number of quiz questions.")
    quiz = []
    for it in items:
        if not isinstance(it, dict):
            raise A.AIError("Invalid quiz data.")
        q, opts, idx, exp = it.get("question"), it.get("options"), it.get("answer_index"), it.get("explanation")
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            idx = -1
        if not (isinstance(q, str) and q.strip() and isinstance(opts, list) and len(opts) == 4
                and all(isinstance(o, str) and o.strip() for o in opts)
                and len({o.strip().casefold() for o in opts}) == 4 and 0 <= idx <= 3):
            raise A.AIError("Invalid quiz data.")
        quiz.append({"question": _clean(q), "options": [_clean(o) for o in opts],
                     "answer_index": idx,
                     "explanation": _clean(exp if isinstance(exp, str) and exp.strip() else "See the textbook page."),
                     "source_page": _page(it.get("source_page"), pages)})
    return quiz


def generate_flashcards(class_name, subject, chapter, language="en", context=None):
    A = _ai()
    ctx = (context or "")[:MAX_CONTEXT_CHARS]
    pages = A._context_source_pages(ctx)
    if not pages:
        raise A.AIError("There is not enough indexed textbook content to generate flashcards.")
    prompt = (
        _lang_rule(language) + "\n"
        "Create exactly 8 question-and-answer flashcards for a Class %s student. Subject: %s. Chapter: %s.\n"
        "Use ONLY the textbook extracts below; do not add outside facts. source_page must come from a [Page N] heading.\n%s\n"
        'Return a JSON object {"cards": [...]}. Each card has exactly: question (string), answer (string), '
        "source_page (integer)."
    ) % (class_name, subject, chapter, ctx)
    data = _json(_call([{"role": "user", "content": prompt}], _text_model(), json_mode=True))
    items = data.get("cards") if isinstance(data, dict) else data
    if not isinstance(items, list) or len(items) != 8:
        raise A.AIError("Groq did not return exactly 8 flashcards.")
    cards = []
    for it in items:
        if not isinstance(it, dict):
            raise A.AIError("Invalid flashcard data.")
        q, a = it.get("question"), it.get("answer")
        if not (isinstance(q, str) and q.strip() and isinstance(a, str) and a.strip()):
            raise A.AIError("Invalid flashcard data.")
        cards.append({"question": _clean(q), "answer": _clean(a),
                      "source_page": _page(it.get("source_page"), pages)})
    return cards


def generate_summary(class_name, subject, chapter, language="en", context=None):
    A = _ai()
    prompt = (
        _lang_rule(language) + "\n"
        "Write a short revision summary for a Class %s student (age 11-13). Subject: %s. Chapter: %s.\n%s"
        "Use simple everyday words, 4 to 6 short bullet points starting with '-', and 1 relatable example. "
        "No Markdown symbols like ** or #."
    ) % (class_name, subject, chapter, _context_block(context))
    out = _clean(_call([{"role": "user", "content": prompt}], _text_model()))
    if not out:
        raise A.AIError("Groq returned an empty summary.")
    return out


def generate_worksheet(class_name, subject, chapter, n_questions, language="en", context=None):
    A = _ai()
    if not isinstance(n_questions, int) or isinstance(n_questions, bool) or not 1 <= n_questions <= 15:
        raise A.AIError("Question count must be between 1 and 15.")
    prompt = (
        _lang_rule(language) + "\n"
        "Create a simple practice worksheet for a Class %s student. Subject: %s. Chapter: %s.\n%s"
        "Generate exactly %d short questions. Return a JSON object with: title (string), "
        "instructions (string), questions (array of objects with number, question, answer), "
        "answer_key (array of strings)."
    ) % (class_name, subject, chapter, _context_block(context), n_questions)
    r = _json(_call([{"role": "user", "content": prompt}], _text_model(), json_mode=True))
    if not (isinstance(r, dict) and isinstance(r.get("title"), str)
            and isinstance(r.get("instructions"), str)
            and isinstance(r.get("questions"), list) and len(r["questions"]) >= n_questions
            and isinstance(r.get("answer_key"), list) and len(r["answer_key"]) >= n_questions):
        raise A.AIError("Invalid worksheet data.")
    r["questions"] = r["questions"][:n_questions]
    r["answer_key"] = [str(x) for x in r["answer_key"][:n_questions]]
    return r