import json
import logging
import os
import re

from flask import current_app

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

from services.ai_service import AIError, _clean_plain_text, _language_rule

logger = logging.getLogger(__name__)
REQUEST_TIMEOUT_SECONDS = 45


def _strip_thinking(text):
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def _devanagari_to_kannada(text):
    """Convert any stray Devanagari Unicode chars (U+0900-U+097F) to Kannada (U+0C80-U+0CFF)."""
    out = []
    for ch in text:
        code = ord(ch)
        if 0x0900 <= code <= 0x097F:
            out.append(chr(code + 0x0380))
        else:
            out.append(ch)
    return "".join(out)


def _groq_settings():
    try:
        api_key = current_app.config.get("GROQ_API_KEY")
        base_url = current_app.config.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
        model_name = current_app.config.get("GROQ_MODEL", "llama-3.3-70b-versatile")
    except RuntimeError:
        api_key = os.getenv("GROQ_API_KEY")
        base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
        model_name = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

    if not isinstance(api_key, str) or not api_key.strip():
        raise AIError("Groq API key is not configured.")
    if OpenAI is None:
        raise AIError("The OpenAI SDK is not installed. Run: pip install openai")
    return api_key.strip(), base_url, model_name


def _client(timeout=REQUEST_TIMEOUT_SECONDS):
    api_key, base_url, model_name = _groq_settings()
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        max_retries=1,
    )
    return client, model_name


def _parse_json(text):
    text = _strip_thinking(text).strip()
    if text.startswith("```"):
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
        if match:
            text = match.group(1).strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AIError("Groq returned malformed structured data.") from exc


def _generate(client, model_name, prompt, json_mode=False):
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    try:
        resp = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
    except Exception as exc:
        logger.exception("Groq API request failed")
        raise AIError("Groq AI is temporarily unavailable.") from exc

    choices = getattr(resp, "choices", None) or []
    content = getattr(getattr(choices[0], "message", None), "content", None) if choices else None
    if not isinstance(content, str) or not content.strip():
        raise AIError("Groq returned an empty response.")
    return _strip_thinking(content)


def chat_reply(history, message, language="en", subject=None, context=None):
    client, model_name = _client()
    language_name = "Kannada" if language == "kn" else "English"
    history = history[-20:] if isinstance(history, (list, tuple)) else []

    messages = []
    for item in history:
        if not isinstance(item, dict):
            continue
        raw_role = item.get("role")
        role = "assistant" if raw_role in ("assistant", "model") else "user"
        text = item.get("text") or item.get("content")
        if text:
            messages.append({"role": role, "content": str(text)})

    prompt = (
        _language_rule(language) + "\n"
        f"Reply in {language_name}. You are explaining a school topic to a 12-year-old middle school student (Class 5 to 7) in Karnataka, India. "
        f"Subject: {subject or 'General'}. {context or ''}\n"
        "Rules:\n"
        "1. Use very simple, everyday words, no heavy textbook or college jargon.\n"
        "2. Keep the entire answer to 3 or 4 short sentences maximum.\n"
        "3. Give 1 simple real-life example a kid knows (like food, plants, cricket, or kitchen items).\n"
        "4. Do NOT use Markdown symbols like **, *, or #. Use plain text only.\n"
        "5. Only answer school-related questions. Politely refuse anything unsafe or off-topic, "
        "and never ask for personal information.\n\n"
        f"Student question: {message}"
    )
    messages.append({"role": "user", "content": prompt})

    try:
        resp = client.chat.completions.create(model=model_name, messages=messages)
        choices = getattr(resp, "choices", None) or []
        content = getattr(getattr(choices[0], "message", None), "content", None) if choices else None
        if not isinstance(content, str) or not content.strip():
            raise AIError("Groq returned an empty response.")
        answer = _clean_plain_text(_strip_thinking(content))
    except AIError:
        raise
    except Exception as exc:
        logger.exception("Groq chat request failed")
        raise AIError("Groq AI is temporarily unavailable.") from exc
    finally:
        client.close()

    if not answer:
        raise AIError("Groq returned an empty response.")
    return _devanagari_to_kannada(answer) if language == "kn" else answer


def explain_image(image_bytes, mime_type, language="en"):
    raise AIError("Image explanation requires Gemini or Demo Mode.")


def generate_quiz(class_name, subject, chapter, language="en", context=None):
    client, model_name = _client()
    language_name = "Kannada" if language == "kn" else "English"
    prompt = (
        _language_rule(language) + "\n"
        f"Create exactly 5 simple multiple-choice questions for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        "Use clear, simple language suitable for middle school kids. "
        'Return only valid JSON as an object with a single key "questions" containing an array of 5 items. '
        "Each item must contain exactly: "
        'question (string), options (array of exactly 4 strings), answer_index '
        "(integer from 0 to 3), and explanation (1 short, easy-to-understand sentence)."
    )
    try:
        text = _generate(client, model_name, prompt, json_mode=True)
    finally:
        client.close()

    parsed = _parse_json(text)
    result = parsed.get("questions") if isinstance(parsed, dict) else parsed
    if not isinstance(result, list) or len(result) != 5:
        raise AIError("Groq did not return exactly 5 quiz questions.")

    quiz = []
    for item in result:
        if not isinstance(item, dict):
            raise AIError("Groq returned invalid quiz data.")
        question = item.get("question")
        options = item.get("options")
        answer_index = item.get("answer_index")
        explanation = item.get("explanation")
        if not isinstance(question, str) or not question.strip():
            raise AIError("Groq returned an invalid quiz question.")
        if not isinstance(options, list) or len(options) != 4 or not all(isinstance(x, str) and x.strip() for x in options):
            raise AIError("Groq returned invalid quiz options.")
        if not isinstance(answer_index, int) or isinstance(answer_index, bool) or not 0 <= answer_index <= 3:
            raise AIError("Groq returned an invalid quiz answer index.")
        if not isinstance(explanation, str):
            raise AIError("Groq returned an invalid quiz explanation.")

        q_clean = _clean_plain_text(question)
        opts_clean = [_clean_plain_text(opt) for opt in options]
        exp_clean = _clean_plain_text(explanation)
        if language == "kn":
            q_clean = _devanagari_to_kannada(q_clean)
            opts_clean = [_devanagari_to_kannada(o) for o in opts_clean]
            exp_clean = _devanagari_to_kannada(exp_clean)

        quiz.append({
            "question": q_clean,
            "options": opts_clean,
            "answer_index": answer_index,
            "explanation": exp_clean,
        })
    return quiz


def generate_summary(class_name, subject, chapter, language="en", context=None):
    client, model_name = _client()
    language_name = "Kannada" if language == "kn" else "English"
    prompt = (
        _language_rule(language) + "\n"
        f"Write a short, easy-to-read revision summary for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        "Use simple everyday words, 4 to 6 short bullet points with '-', and 1 relatable real-life example. "
        "Do NOT use Markdown symbols like **, *, or #."
    )
    try:
        summary = _clean_plain_text(_generate(client, model_name, prompt))
    finally:
        client.close()
    if not summary:
        raise AIError("Groq returned an empty summary.")
    return _devanagari_to_kannada(summary) if language == "kn" else summary


def generate_worksheet(class_name, subject, chapter, n_questions, language="en", context=None):
    if not isinstance(n_questions, int) or isinstance(n_questions, bool) or n_questions < 1:
        raise AIError("Question count must be a positive integer.")
    client, model_name = _client()
    language_name = "Kannada" if language == "kn" else "English"
    prompt = (
        _language_rule(language) + "\n"
        f"Create a simple practice worksheet for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        f"Generate exactly {n_questions} short, clear questions using simple words. "
        "Return only valid JSON with title (string), instructions (string), "
        "questions (array of objects containing number, question, answer), "
        "and answer_key (array of strings)."
    )
    try:
        text = _generate(client, model_name, prompt, json_mode=True)
    finally:
        client.close()
    result = _parse_json(text)
    if not isinstance(result, dict):
        raise AIError("Groq returned invalid worksheet data.")
    if not isinstance(result.get("title"), str) or not isinstance(result.get("instructions"), str):
        raise AIError("Groq returned invalid worksheet metadata.")
    questions = result.get("questions")
    answer_key = result.get("answer_key")
    if not isinstance(questions, list) or len(questions) != n_questions:
        raise AIError("Groq did not create the requested worksheet questions.")
    if not isinstance(answer_key, list) or len(answer_key) != n_questions:
        raise AIError("Groq returned an invalid worksheet answer key.")
    return result