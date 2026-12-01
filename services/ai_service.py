import json
import logging
import math
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from flask import current_app

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 45
IMAGE_REQUEST_TIMEOUT_SECONDS = 90
MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1
RETRYABLE_STATUS_CODES = frozenset({429, 503, 504})

DEMO_TOPIC_RESPONSES = (
    (
        re.compile(r"\bjava\b|ಜಾವಾ"),
        "Java is a computer language used to build apps and games. "
        "It runs on a special tool called JVM so the same app works on different computers.",
        "Java ಎಂಬುದು ಆ್ಯಪ್‌ಗಳು ಮತ್ತು ಗೇಮ್‌ಗಳನ್ನು ತಯಾರಿಸಲು ಬಳಸುವ ಕಂಪ್ಯೂಟರ್ ಭಾಷೆ. "
        "ಇದು JVM ಎಂಬ ಸಾಧನದ ಮೇಲೆ ನಡೆಯುವುದರಿಂದ ಬೇರೆ ಬೇರೆ ಕಂಪ್ಯೂಟರ್‌ಗಳಲ್ಲಿ ಕೆಲಸ ಮಾಡುತ್ತದೆ.",
    ),
    (
        re.compile(r"\bpython\b|ಪೈಥಾನ್|ಪೈಥನ್"),
        "Python is an easy-to-read computer language used to make websites, games, and smart tools. "
        "Its commands look almost like simple English sentences.",
        "Python ಓದಲು ಸುಲಭವಾದ ಕಂಪ್ಯೂಟರ್ ಭಾಷೆಯಾಗಿದ್ದು ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಗೇಮ್‌ಗಳನ್ನು ತಯಾರಿಸಲು ಬಳಸುತ್ತಾರೆ. "
        "ಇದರ ಆಜ್ಞೆಗಳು ಸರಳ ಇಂಗ್ಲಿಷ್ ವಾಕ್ಯಗಳಂತೆಯೇ ಇರುತ್ತವೆ.",
    ),
    (
        re.compile(r"\bevaporation\b|\bevaporate\b|ಆವಿಯಾಗುವಿಕೆ|ಆವೀಕರಣ"),
        "Evaporation happens when liquid water warms up and turns into invisible gas in the air. "
        "That is why wet clothes dry on a sunny afternoon.",
        "ನೀರು ಬಿಸಿಯಾಗಿ ಗಾಳಿಯಲ್ಲಿ ಕಾಣದ ಆವಿಯಾಗಿ ಬದಲಾಗುವುದೇ ಆವೀಕರಣ. "
        "ಬಿಸಿಲಿನಲ್ಲಿ ಒದ್ದೆ ಬಟ್ಟೆಗಳು ಒಣಗಲು ಇದೇ ಕಾರಣ.",
    ),
    (
        re.compile(r"\bphotosynthesis\b|ಪ್ರಕಾಶಸಂಶ್ಲೇಷಣೆ|ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ"),
        "Photosynthesis is how green plants make their own food using sunlight, water, and air. "
        "While making food, plants also release fresh oxygen for us to breathe.",
        "ಹಸಿರು ಸಸ್ಯಗಳು ಸೂರ್ಯನ ಬೆಳಕು, ನೀರು ಮತ್ತು ಗಾಳಿಯನ್ನು ಬಳಸಿ ತಮ್ಮ ಆಹಾರವನ್ನು ತಯಾರಿಸುವುದೇ ಪ್ರಕಾಶಸಂಶ್ಲೇಷಣೆ. "
        "ಈ ಸಮಯದಲ್ಲಿ ಸಸ್ಯಗಳು ನಾವು ಉಸಿರಾಡಲು ಆಮ್ಲಜನಕವನ್ನು ನೀಡುತ್ತವೆ.",
    ),
    (
        re.compile(r"\bdatabases?\b|ಡೇಟಾಬೇಸ್|ದತ್ತಸಂಚಯ"),
        "A database is like a neat digital register that stores information so you can find it fast. "
        "A school database keeps student names, roll numbers, and marks safe.",
        "ಡೇಟಾಬೇಸ್ ಎಂದರೆ ಮಾಹಿತಿಯನ್ನು ಅಚ್ಚುಕಟ್ಟಾಗಿ ಸಂಗ್ರಹಿಸಿಡುವ ಡಿಜಿಟಲ್ ರಿಜಿಸ್ಟರ್ ಇದ್ದಂತೆ. "
        "ಶಾಲೆಯ ಡೇಟಾಬೇಸ್‌ನಲ್ಲಿ ವಿದ್ಯಾರ್ಥಿಗಳ ಹೆಸರು ಮತ್ತು ಅಂಕಗಳನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ಇಡಲಾಗುತ್ತದೆ.",
    ),
)

DEMO_UNMATCHED_RESPONSE = (
    "DEMO MODE\n"
    "Demo mode: This question is not included in the sample answers. "
    "Enable live AI for a generated answer."
)
DEMO_UNMATCHED_RESPONSE_KN = (
    DEMO_UNMATCHED_RESPONSE
    + "\nಡೆಮೋ ಮೋಡ್: ಈ ಪ್ರಶ್ನೆ ಮಾದರಿ ಉತ್ತರಗಳಲ್ಲಿ ಸೇರಿಲ್ಲ. "
    "ಉತ್ಪಾದಿತ ಉತ್ತರಕ್ಕಾಗಿ ಲೈವ್ AI ಅನ್ನು ಸಕ್ರಿಯಗೊಳಿಸಿ."
)

DEMO_QUIZ_EN = [
    {
        "question": "Which part of a green plant makes food using sunlight?",
        "options": ["Root", "Leaf", "Stem", "Flower"],
        "answer_index": 1,
        "explanation": "Green leaves use sunlight, water, and air to make food.",
    },
    {
        "question": "What happens when liquid water is heated on a stove?",
        "options": ["It freezes into ice", "It turns into water vapour", "It becomes salt", "It turns into soil"],
        "answer_index": 1,
        "explanation": "Heating liquid water changes it into gas called water vapour.",
    },
    {
        "question": "Which organ pumps blood to all parts of our body?",
        "options": ["Lungs", "Stomach", "Heart", "Brain"],
        "answer_index": 2,
        "explanation": "The heart beats continuously to pump blood throughout the body.",
    },
    {
        "question": "How many straight sides does a triangle have?",
        "options": ["2", "3", "4", "5"],
        "answer_index": 1,
        "explanation": "A triangle is a closed shape with 3 straight sides.",
    },
    {
        "question": "Which gas in the air do humans breathe in to live?",
        "options": ["Oxygen", "Helium", "Carbon dioxide", "Argon"],
        "answer_index": 0,
        "explanation": "We breathe in oxygen so our body can produce energy.",
    },
]

DEMO_QUIZ_KN = [
    {
        "question": "ಸೂರ್ಯನ ಬೆಳಕನ್ನು ಬಳಸಿ ಆಹಾರ ತಯಾರಿಸುವ ಸಸ್ಯದ ಭಾಗ ಯಾವುದು?",
        "options": ["ಬೇರು", "ಎಲೆ", "ಕಾಂಡ", "ಹೂವು"],
        "answer_index": 1,
        "explanation": "ಹಸಿರು ಎಲೆಗಳು ಸೂರ್ಯನ ಬೆಳಕು, ನೀರು ಮತ್ತು ಗಾಳಿಯಿಂದ ಆಹಾರ ತಯಾರಿಸುತ್ತವೆ.",
    },
    {
        "question": "ನೀರನ್ನು ಬಿಸಿ ಮಾಡಿದಾಗ ಏನಾಗುತ್ತದೆ?",
        "options": ["ಮಂಜುಗಡ್ಡೆಯಾಗುತ್ತದೆ", "ನೀರಾವಿಯಾಗುತ್ತದೆ", "ಉಪ್ಪಾಗುತ್ತದೆ", "ಮಣ್ಣಾಗುತ್ತದೆ"],
        "answer_index": 1,
        "explanation": "ನೀರನ್ನು ಬಿಸಿ ಮಾಡಿದಾಗ ಅದು ಆವಿಯಾಗಿ ಗಾಳಿಯಲ್ಲಿ ಸೇರುತ್ತದೆ.",
    },
    {
        "question": "ದೇಹದ ಎಲ್ಲಾ ಭಾಗಗಳಿಗೆ ರಕ್ತವನ್ನು ಪಂಪ್ ಮಾಡುವ ಅಂಗ ಯಾವುದು?",
        "options": ["ಶ್ವಾಸಕೋಶ", "ಹೊಟ್ಟೆ", "ಹೃದಯ", "ಮೆದುಳು"],
        "answer_index": 2,
        "explanation": "ಹೃದಯವು ನಿರಂತರವಾಗಿ ಬಡಿದು ದೇಹಕ್ಕೆ ರಕ್ತವನ್ನು ಪಂಪ್ ಮಾಡುತ್ತದೆ.",
    },
    {
        "question": "ತ್ರಿಭುಜಕ್ಕೆ ಎಷ್ಟು ಬದಿಗಳಿರುತ್ತವೆ?",
        "options": ["2", "3", "4", "5"],
        "answer_index": 1,
        "explanation": "ತ್ರಿಭುಜವು 3 ನೇರ ಬದಿಗಳನ್ನು ಹೊಂದಿರುವ ಆಕೃತಿಯಾಗಿದೆ.",
    },
    {
        "question": "ಮನುಷ್ಯರು ಉಸಿರಾಡಲು ಬಳಸುವ ಅನಿಲ ಯಾವುದು?",
        "options": ["ಆಮ್ಲಜನಕ", "ಹೀಲಿಯಂ", "ಇಂಗಾಲದ ಡೈಆಕ್ಸೈಡ್", "ಆರ್ಗಾನ್"],
        "answer_index": 0,
        "explanation": "ನಾವು ಉಸಿರಾಡಲು ಗಾಳಿಯಿಂದ ಆಮ್ಲಜನಕವನ್ನು ತೆಗೆದುಕೊಳ್ಳುತ್ತೇವೆ.",
    },
]


class AIError(Exception):
    """Safe, user-facing-independent exception for AI service failures."""


def _strip_thinking(text):
    """Remove Qwen <think>...</think> reasoning blocks if present."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def _clean_plain_text(text):
    """Strip reasoning tags and Markdown symbols (**bold**, *italic*, # headings, bullet *) for plain-text chat UI."""
    text = _strip_thinking(text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*\*\s+", "- ", text)
    return text.strip()


def _devanagari_to_kannada(text):
    """Automatically convert any stray Devanagari Unicode chars (U+0900-U+097F) to Kannada (U+0C80-U+0CFF)."""
    out = []
    for ch in text:
        code = ord(ch)
        if 0x0900 <= code <= 0x097F:
            out.append(chr(code + 0x0380))
        else:
            out.append(ch)
    return "".join(out)


def _http_status(exc):
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status

    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status
    return None


def _provider_error_code(exc):
    code = getattr(exc, "code", None)
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", code):
        return code
    return "unavailable"


def _safe_model_name(model_name):
    if isinstance(model_name, str) and re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", model_name):
        return model_name
    return "configured"


def _fallback_model_name(primary_model):
    try:
        fallback_model = current_app.config.get("GROQ_FALLBACK_MODEL", "")
    except RuntimeError:
        fallback_model = os.getenv("GROQ_FALLBACK_MODEL", "")

    if not isinstance(fallback_model, str):
        return None
    fallback_model = fallback_model.strip()
    if not fallback_model or not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", fallback_model):
        return None
    if fallback_model.rsplit("/", 1)[-1].casefold() == primary_model.rsplit("/", 1)[-1].casefold():
        return None
    return fallback_model


def _log_ai_error(operation, model_name, exc, duration_ms=None, attempts=None, level=logging.ERROR):
    http_status = _http_status(exc)
    if http_status is None:
        http_status = "unavailable"

    logger.log(
        level,
        "AI request failed operation=%s model=%s exception_class=%s "
        "http_status=%s error_code=%s duration_ms=%s attempts=%s",
        operation,
        _safe_model_name(model_name),
        type(exc).__name__,
        http_status,
        _provider_error_code(exc),
        duration_ms if duration_ms is not None else "unavailable",
        attempts if attempts is not None else "unavailable"
    )


def _retry_after_seconds(exc):
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None

    retry_after = headers.get("Retry-After")
    if retry_after is None:
        return None

    try:
        seconds = float(retry_after)
        return max(0.0, seconds) if math.isfinite(seconds) else None
    except (TypeError, ValueError):
        pass

    try:
        retry_at = parsedate_to_datetime(retry_after)
    except (TypeError, ValueError, OverflowError):
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def _run_ai_request(operation, model_name, request):
    started_at = time.monotonic()
    total_attempts = 0
    fallback_model = _fallback_model_name(model_name)
    models = [model_name]
    if fallback_model:
        models.append(fallback_model)

    for model_index, active_model in enumerate(models):
        attempt_limit = MAX_RETRIES + 1 if model_index == 0 else 1
        for attempt in range(1, attempt_limit + 1):
            total_attempts += 1
            try:
                response = request(active_model)
            except Exception as exc:
                status = _http_status(exc)
                is_retryable = status in RETRYABLE_STATUS_CODES
                can_retry = is_retryable and model_index == 0 and attempt < attempt_limit
                can_fallback = (
                    is_retryable
                    and model_index == 0
                    and attempt == attempt_limit
                    and fallback_model is not None
                )

                if can_retry:
                    backoff = RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1))
                    retry_after = _retry_after_seconds(exc)
                    delay = max(backoff, retry_after or 0)
                    _log_ai_error(
                        operation,
                        active_model,
                        exc,
                        duration_ms=int((time.monotonic() - started_at) * 1000),
                        attempts=total_attempts,
                        level=logging.WARNING
                    )
                    time.sleep(delay)
                    continue

                if can_fallback:
                    _log_ai_error(
                        operation,
                        active_model,
                        exc,
                        duration_ms=int((time.monotonic() - started_at) * 1000),
                        attempts=total_attempts,
                        level=logging.WARNING
                    )
                    break

                _log_ai_error(
                    operation,
                    active_model,
                    exc,
                    duration_ms=int((time.monotonic() - started_at) * 1000),
                    attempts=total_attempts
                )
                raise AIError("AI service is temporarily unavailable.") from exc

            logger.info(
                "AI request completed operation=%s model=%s duration_ms=%d "
                "attempts=%d fallback_used=%s",
                operation,
                _safe_model_name(active_model),
                int((time.monotonic() - started_at) * 1000),
                total_attempts,
                model_index > 0
            )
            return response

    raise AIError("AI service is temporarily unavailable.")


def _is_demo_mode():
    try:
        return bool(current_app.config.get("AI_DEMO_MODE", False))
    except RuntimeError:
        return os.getenv("AI_DEMO_MODE", "").strip().lower() in ("1", "true", "yes")


def demo_chat_reply(message, language="en"):
    normalized_message = message.casefold() if isinstance(message, str) else ""
    use_kannada = language == "kn"

    for pattern, english_response, kannada_response in DEMO_TOPIC_RESPONSES:
        if pattern.search(normalized_message):
            sample = kannada_response if use_kannada else english_response
            if use_kannada:
                return "DEMO MODE — ಮಾದರಿ ಉತ್ತರ (ಲೈವ್ AI ರಚಿಸಿದುದಲ್ಲ): " + sample
            return "DEMO MODE — Sample answer (not live AI-generated): " + sample

    return DEMO_UNMATCHED_RESPONSE_KN if use_kannada else DEMO_UNMATCHED_RESPONSE


def demo_quiz(language="en"):
    source = DEMO_QUIZ_KN if language == "kn" else DEMO_QUIZ_EN
    return [dict(q, options=list(q["options"])) for q in source]


def _language_name(language):
    return "Kannada" if language == "kn" else "English"


def _api_settings():
    api_key = None
    base_url = "https://api.groq.com/openai/v1"
    model_name = "qwen/qwen3.8-27b"
    try:
        api_key = current_app.config.get("GROQ_API_KEY")
        base_url = current_app.config.get("GROQ_BASE_URL", base_url)
        model_name = current_app.config.get("GROQ_MODEL", model_name)
    except RuntimeError:
        api_key = os.getenv("GROQ_API_KEY")
        base_url = os.getenv("GROQ_BASE_URL", base_url)
        model_name = os.getenv("GROQ_MODEL", model_name)

    if not isinstance(api_key, str) or not api_key.strip():
        raise AIError("GROQ API key is not configured.")
    if OpenAI is None:
        raise AIError("The OpenAI SDK is not installed. Run: pip install openai")
    return api_key.strip(), base_url, model_name


def _client(timeout=REQUEST_TIMEOUT_SECONDS):
    api_key, base_url, model_name = _api_settings()
    started_at = time.monotonic()
    try:
        client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
        )
        return client, model_name
    except Exception as exc:
        _log_ai_error("client_init", model_name, exc,
                      duration_ms=int((time.monotonic() - started_at) * 1000),
                      attempts=1)
        raise AIError("AI service is temporarily unavailable.") from exc


def _extract_text(response):
    choices = getattr(response, "choices", None) or []
    if choices:
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if isinstance(content, str) and content.strip():
            return content.strip()
    raise AIError("AI returned an empty response.")


def _parse_json(text):
    text = _strip_thinking(text)
    if text.startswith("```"):
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
        if match:
            text = match.group(1).strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AIError("AI returned malformed structured data.") from exc


def _generate(client, model_name, prompt, operation, json_mode=False):
    kwargs = {}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = _run_ai_request(
        operation,
        model_name,
        lambda selected_model: client.chat.completions.create(
            model=selected_model,
            messages=[{"role": "user", "content": prompt}],
            **kwargs
        )
    )
    return _extract_text(response)


def _language_rule(language):
    if language == "kn":
        return ("IMPORTANT: Write the ENTIRE response in Kannada script (ಕನ್ನಡ). "
                "Do not write English sentences. Keep only unavoidable technical terms in English letters.")
    return "IMPORTANT: Write the entire response in simple English."


def chat_reply(history, message, language="en", subject=None, context=None):
    client, model_name = _client()
    language_name = _language_name(language)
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
        _language_rule(language) + "\n" +
        f"Reply in {language_name}. You are explaining a school topic to a 12-year-old middle school student (Class 5 to 7) in Karnataka, India. "
        f"Subject: {subject or 'General'}. {context or ''}\n"
        "Rules:\n"
        "1. Use very simple, everyday words—no heavy textbook or college jargon.\n"
        "2. Keep the entire answer to 3 or 4 short sentences maximum.\n"
        "3. Give 1 simple real-life example a kid knows (like food, plants, cricket, or kitchen items).\n"
        "4. Do NOT use Markdown symbols like **, *, or #—use plain text only.\n\n"
        f"Student question: {message}"
    )
    messages.append({"role": "user", "content": prompt})

    try:
        response = _run_ai_request(
            "chat",
            model_name,
            lambda selected_model: client.chat.completions.create(
                model=selected_model,
                messages=messages
            )
        )
        answer = _clean_plain_text(_extract_text(response))
    finally:
        client.close()

    if not answer:
        raise AIError("AI returned an empty response.")
    return _devanagari_to_kannada(answer) if language == "kn" else answer


def explain_image(image_bytes, mime_type, language="en"):
    raise AIError("Image explanation is not supported on Groq yet. Please enable demo mode for Snap.")


def generate_quiz(class_name, subject, chapter, language="en", context=None):
    if _is_demo_mode():
        return demo_quiz(language)

    client, model_name = _client()
    language_name = _language_name(language)
    prompt = (
        _language_rule(language) + "\n" +
        f"Create exactly 5 simple multiple-choice questions for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        "Use clear, simple language suitable for middle school kids. "
        'Return only valid JSON as an object with a single key "questions" containing an array of 5 items. '
        "Each item must contain exactly: "
        'question (string), options (array of exactly 4 strings), answer_index '
        "(integer from 0 to 3), and explanation (1 short, easy-to-understand sentence)."
    )
    try:
        text = _generate(client, model_name, prompt, "quiz", json_mode=True)
    finally:
        client.close()
    parsed = _parse_json(text)
    result = parsed.get("questions") if isinstance(parsed, dict) else parsed
    if not isinstance(result, list) or len(result) != 5:
        raise AIError("AI did not return exactly 5 quiz questions.")

    quiz = []
    for item in result:
        if not isinstance(item, dict):
            raise AIError("AI returned invalid quiz data.")
        question = item.get("question")
        options = item.get("options")
        answer_index = item.get("answer_index")
        explanation = item.get("explanation")
        if not isinstance(question, str) or not question.strip():
            raise AIError("AI returned an invalid quiz question.")
        if not isinstance(options, list) or len(options) != 4 or not all(isinstance(x, str) and x.strip() for x in options):
            raise AIError("AI returned invalid quiz options.")
        if not isinstance(answer_index, int) or isinstance(answer_index, bool) or not 0 <= answer_index <= 3:
            raise AIError("AI returned an invalid quiz answer index.")
        if not isinstance(explanation, str):
            raise AIError("AI returned an invalid quiz explanation.")
        q_clean = _clean_plain_text(question)
        opts_clean = [_clean_plain_text(option) for option in options]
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
    language_name = _language_name(language)
    prompt = (
        _language_rule(language) + "\n" +
        f"Write a short, easy-to-read revision summary for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        "Use simple everyday words, 4 to 6 short bullet points with '-', and 1 relatable real-life example. "
        "Do NOT use Markdown symbols like **, *, or #."
    )
    try:
        summary = _clean_plain_text(_generate(client, model_name, prompt, "summary"))
    finally:
        client.close()
    if not summary:
        raise AIError("AI returned an empty summary.")
    return _devanagari_to_kannada(summary) if language == "kn" else summary


def generate_worksheet(class_name, subject, chapter, n_questions, language="en", context=None):
    language_name = _language_name(language)
    if not isinstance(n_questions, int) or isinstance(n_questions, bool) or n_questions < 1:
        raise AIError("Question count must be a positive integer.")
    client, model_name = _client()
    prompt = (
        _language_rule(language) + "\n" +
        f"Create a simple practice worksheet for a Class {class_name} middle school student (age 11-13) in {language_name}. "
        f"Subject: {subject}. Chapter: {chapter}. {context or ''}\n"
        f"Generate exactly {n_questions} short, clear questions using simple words. "
        "Return only valid JSON with title (string), instructions (string), "
        "questions (array of objects containing number, question, answer), "
        "and answer_key (array of strings)."
    )
    try:
        text = _generate(client, model_name, prompt, "worksheet", json_mode=True)
    finally:
        client.close()
    result = _parse_json(text)
    if not isinstance(result, dict):
        raise AIError("AI returned invalid worksheet data.")
    if not isinstance(result.get("title"), str) or not isinstance(result.get("instructions"), str):
        raise AIError("AI returned invalid worksheet metadata.")
    questions = result.get("questions")
    answer_key = result.get("answer_key")
    if not isinstance(questions, list) or len(questions) != n_questions:
        raise AIError("AI did not create the requested worksheet questions.")
    if not isinstance(answer_key, list) or len(answer_key) != n_questions:
        raise AIError("AI returned an invalid worksheet answer key.")
    return result


def translate_texts(texts, target_lang="kn"):
    """Automatically batch-translate UI strings into pure, natural Kannada using Groq."""
    if target_lang != "kn" or not texts:
        return list(texts)
    if _is_demo_mode():
        return list(texts)

    client, model_name = _client()

    def _call_batch(batch, extra_warning=""):
        prompt = (
            "Translate each English UI label in the input JSON array into pure, natural Kannada script (ಕನ್ನಡ) "
            "used in Karnataka government school portals.\n"
            "Strict Rules:\n"
            "1. Use ONLY Kannada Unicode script (ಕನ್ನಡ) and standard punctuation/numbers/emojis.\n"
            "2. NEVER output Hindi or Devanagari characters (अ-ह) inside any word.\n"
            "3. Use natural Kannada phrasing rather than literal word-for-word translations.\n"
            "4. Keep proper names like SmartGov, GHPS Varthur, and Snap & Learn intact.\n"
            '5. Return ONLY a valid JSON object with a single key "translations" containing an array of strings '
            "in the EXACT same order and length as the input array.\n"
            f"{extra_warning}\n"
            f"Input JSON array: {json.dumps(batch, ensure_ascii=False)}"
        )
        raw = _generate(client, model_name, prompt, "translate", json_mode=True)
        parsed = _parse_json(raw)
        items = parsed.get("translations") if isinstance(parsed, dict) else parsed
        if not isinstance(items, list) or len(items) != len(batch):
            raise AIError("AI returned mismatched translation count.")
        return [_clean_plain_text(str(x)) if isinstance(x, str) else "" for x in items]

    try:
        items = _call_batch(texts)
        results = []
        retry_indices = []
        retry_texts = []

        for idx, (translated, orig) in enumerate(zip(items, texts)):
            if not translated or re.search(r"[\u0900-\u097F]", translated):
                retry_indices.append(idx)
                retry_texts.append(orig)
                results.append(translated or orig)
            else:
                results.append(translated)

        if retry_texts:
            retried = _call_batch(
                retry_texts,
                extra_warning="CRITICAL: Previous output leaked Hindi/Devanagari characters. Output 100% Kannada script (ಕನ್ನಡ) only."
            )
            for idx, fixed in zip(retry_indices, retried):
                if fixed:
                    results[idx] = fixed

        return [_devanagari_to_kannada(r) for r in results]
    finally:
        client.close()