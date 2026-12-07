import time
<<<<<<< HEAD
=======
import re
from io import BytesIO
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
from collections import defaultdict, deque
from io import BytesIO

from PIL import Image, UnidentifiedImageError
from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, g, session, current_app, send_file, abort)

<<<<<<< HEAD
from auth_utils import role_required
from models import db, DoubtLog
from services.ai_service import AIError, chat_reply, demo_chat_reply, explain_image
from services.store import add_chat, get_chat, clear_chat
=======
from auth_utils import role_required, teacher_required
from models import db, DoubtLog, Resource
from services.ai_service import (
    AIError, chat_reply, demo_chat_reply, explain_image,
    generate_summary, generate_worksheet, generate_flashcards
)
from services.rag import retrieve, retrieve_resource_chunks
from services.store import get_chat, add_chat, clear_chat
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711

bp = Blueprint("ai", __name__)

SUBJECTS = ["Science", "Mathematics", "Social Science", "English"]
MAX_CALLS_PER_HOUR = 20
_calls = defaultdict(deque)

DEMO_IMAGE_RESULT = {
    "summary": ["This is a sample explanation (demo mode).",
                "Live AI will read your picture and explain it simply.",
                "Turn off AI_DEMO_MODE in .env to use live AI."],
    "definitions": ["Demo: a sample meaning appears here."],
    "analogy": "Like a teacher explaining one page of your book in easy words.",
}


def _rate_limited(user_id):
    now = time.time()
    calls = _calls[user_id]
    while calls and now - calls[0] >= 3600:
        calls.popleft()
    if len(calls) >= MAX_CALLS_PER_HOUR:
        return True
    calls.append(now)
    return False


def _lang(value):
    return "kn" if value == "kn" else "en"


<<<<<<< HEAD
def _demo_notice(language):
    return ("DEMO MODE ಸಕ್ರಿಯವಾಗಿದೆ. ಇದು ಮಾದರಿ ಉತ್ತರ, ಲೈವ್ AI ಉತ್ತರ ಅಲ್ಲ."
            if language == "kn"
            else "DEMO MODE is enabled. This is a sample response, not live AI.")
=======
def _student_textbooks():
    return (
        Resource.query
        .filter_by(class_name=g.user.class_name, category="Textbook")
        .filter(Resource.subject.isnot(None), Resource.subject != "")
        .order_by(Resource.subject, Resource.title, Resource.id)
        .all()
    )


def _textbook_context(resource, class_name, query):
    chunks = retrieve_resource_chunks(
        resource.id,
        class_name,
        resource.subject,
        chapter=resource.chapter,
        query=query,
        k=8
    )
    if not chunks:
        return "", []
    context = "\n\n".join(
        "[Page {}]\n{}".format(chunk["page"], chunk["text"])
        for chunk in chunks
    )
    context = context[:10000]
    if len(re.sub(r"^\[Page\s+\d+\]\s*$", "", context, flags=re.MULTILINE).strip()) < 80:
        return "", []
    return context, chunks


def _student_textbook(resource_id):
    if resource_id is None:
        return None
    return Resource.query.filter_by(
        id=resource_id,
        class_name=g.user.class_name,
        category="Textbook",
    ).first_or_404()
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711


def _chat_answer(history, message, language, subject=None, context=None):
    if current_app.config.get("AI_DEMO_MODE", False):
        return demo_chat_reply(message, language), True
    return chat_reply(history, message, language=language,
                      subject=subject, context=context), False


def _detect_image_mime(data):
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
            return {"JPEG": "image/jpeg", "PNG": "image/png",
                    "WEBP": "image/webp"}.get((image.format or "").upper())
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
        return None


def _looks_like_image(data, mimetype=None):
    detected = _detect_image_mime(data)
    return detected is not None and (mimetype is None or detected == mimetype)


@bp.route("/student/doubt", methods=["GET", "POST"])
@role_required("student")
def doubt():
<<<<<<< HEAD
=======
    history = get_chat(g.user.id)
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
    selected_language = _lang(session.get("doubt_language", "en"))
    selected_subject = session.get("doubt_subject", "")

    if request.method == "POST":
        message = request.form.get("message", "").strip()
        raw_subject = request.form.get("subject", "").strip()
        subject = raw_subject if raw_subject in SUBJECTS else ""
        language = _lang(request.form.get("language", "en"))
        session["doubt_language"] = language
        session["doubt_subject"] = subject

        if not message:
            flash("Please enter your question.", "error")
        elif len(message) > 1000:
            flash("Please keep your question under 1000 characters.", "error")
        elif raw_subject and not subject:
            flash("Please select a supported subject.", "error")
        elif _rate_limited(g.user.id):
            flash("You have asked many questions. Please try again later.", "error")
        else:
            try:
<<<<<<< HEAD
                history = get_chat(g.user.id, limit=10)
                context = f"Student class: {g.user.class_name}"
                try:
                    answer, demo_mode = _chat_answer(history, message, language,
                                                     subject=subject or None, context=context)
                except AIError as exc:
                    current_app.logger.warning("AI doubt chat failed, using demo: %s", exc)
                    answer, demo_mode = demo_chat_reply(message, language), True
                    flash("The AI service is busy. Showing a sample answer instead.", "warning")
=======
                context = retrieve(g.user.class_name, subject, message, k=3)
                answer, demo_mode = _chat_answer(
                    history,
                    message,
                    language,
                    subject=subject or None,
                    context=context
                )
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
                if demo_mode:
                    flash(_demo_notice(language), "warning")

                if not demo_mode:                      # demo answers never reach analytics
                    db.session.add(DoubtLog(student_id=g.user.id, subject=subject or None,
                                            topic=message[:60], question=message))
                    db.session.commit()
<<<<<<< HEAD
                add_chat(g.user.id, "user", message)
                add_chat(g.user.id, "assistant", answer)
=======
                else:
                    db.session.rollback()

                add_chat(g.user.id, "user", message)
                add_chat(g.user.id, "assistant", answer)
                history = get_chat(g.user.id)

            except AIError as exc:
                db.session.rollback()
                current_app.logger.warning("AI doubt chat rejected: %s", exc)
                flash(
                    "The external AI service is unavailable right now. Please try again later.",
                    "error"
                )
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
            except Exception:
                db.session.rollback()
                current_app.logger.exception("AI doubt chat error")
                flash("Sorry, something went wrong. Please try again.", "error")
        return redirect(url_for("ai.doubt"))

    return render_template("student/doubt.html", history=get_chat(g.user.id, limit=20),
                           selected_language=selected_language,
                           selected_subject=selected_subject, subjects=SUBJECTS)


@bp.route("/student/doubt/clear", methods=["POST"])
@role_required("student")
def clear_doubt():
    clear_chat(g.user.id)
    return redirect(url_for("ai.doubt"))


@bp.route("/student/snap", methods=["GET", "POST"])
@role_required("student")
def snap():
    result = None
    selected_language = _lang(session.get("doubt_language", "en"))

    if request.method == "POST":
        image = request.files.get("image")
        language = _lang(request.form.get("language", "en"))
        selected_language = language
        session["doubt_language"] = language

        if not image or not image.filename:
            flash("Please select an image.", "error")
            return redirect(url_for("ai.snap"))

        data = image.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            flash("Image size must be under 5 MB.", "error")
        else:
            mime = _detect_image_mime(data)
            if mime is None:
                flash("Please upload a valid JPG, PNG, or WEBP image.", "error")
            elif _rate_limited(g.user.id):
                flash("Too many requests. Please try again later.", "error")
            elif current_app.config.get("AI_DEMO_MODE", False):
                result = DEMO_IMAGE_RESULT
                flash(_demo_notice(language), "warning")
            else:
                try:
                    result = explain_image(data, mime, language=language)
                except AIError as exc:
                    current_app.logger.warning("AI image rejected: %s", exc)
                    flash("The AI service is busy right now. Please try again in a minute.", "error")
                except Exception:
                    current_app.logger.exception("AI image error")
                    flash("Unable to process the image. Please try again.", "error")

<<<<<<< HEAD
    return render_template("student/snap.html", result=result,
                           selected_language=selected_language)


@bp.route("/student/tts")
@role_required("student")
def tts():
    """Reads text aloud (used for Kannada). Returns an mp3."""
    text = request.args.get("text", "").strip()[:400]
    if not text:
        abort(400)
    lang = "kn" if any("\u0c80" <= ch <= "\u0cff" for ch in text) else "en"
    try:
        from gtts import gTTS
        buf = BytesIO()
        gTTS(text=text, lang=lang).write_to_fp(buf)
        buf.seek(0)
        return send_file(buf, mimetype="audio/mpeg")
    except Exception:
        current_app.logger.exception("TTS failed")
        abort(502)
=======
    return render_template(
        "student/snap.html",
        result=result,
        selected_language=selected_language
    )


@bp.route("/student/summary", methods=["GET", "POST"])
@role_required("student")
def summary():
    generated = None
    selected = {"subject": "", "chapter": "", "language": "en"}

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        chapter = request.form.get("chapter", "").strip()
        language = _lang(request.form.get("language", "en"))
        selected = {"subject": subject, "chapter": chapter, "language": language}

        if not subject or subject not in SUBJECTS:
            flash("Please select a supported subject.", "error")
        elif not chapter or len(chapter) > 150:
            flash("Please enter a valid chapter name.", "error")
        elif _rate_limited(g.user.id):
            flash("Too many AI requests. Please try again later.", "error")
        else:
            try:
                context = retrieve(g.user.class_name, subject, chapter, k=3)
                generated = generate_summary(
                    g.user.class_name, subject, chapter, language, context
                )
                if not generated:
                    flash("No summary could be generated.", "error")
            except AIError as exc:
                current_app.logger.warning("AI summary rejected: %s", exc)
                flash("The summary service is unavailable. Please try again later.", "error")
            except Exception:
                current_app.logger.exception("AI summary generation error")
                flash("The summary could not be generated. Please try again.", "error")

    return render_template(
        "student/summary.html",
        generated=generated,
        selected=selected,
        subjects=SUBJECTS
    )


@bp.route("/teacher/worksheet", methods=["GET", "POST"])
@teacher_required
def worksheet():
    result = None
    selected = {"class_name": "", "subject": "", "chapter": "", "n_questions": 5, "language": "en"}

    if request.method == "POST":
        class_name = request.form.get("class_name", "").strip()
        subject = request.form.get("subject", "").strip()
        chapter = request.form.get("chapter", "").strip()
        language = _lang(request.form.get("language", "en"))
        try:
            n_questions = int(request.form.get("n_questions", "5"))
        except (TypeError, ValueError):
            n_questions = 0
        selected = {
            "class_name": class_name,
            "subject": subject,
            "chapter": chapter,
            "n_questions": n_questions,
            "language": language
        }

        if class_name not in {"5", "6", "7"}:
            flash("Please select a valid class.", "error")
        elif not subject or len(subject) > 50:
            flash("Please enter a valid subject.", "error")
        elif not chapter or len(chapter) > 150:
            flash("Please enter a valid chapter.", "error")
        elif not 5 <= n_questions <= 15:
            flash("Number of questions must be between 5 and 15.", "error")
        elif _rate_limited(g.user.id):
            flash("Too many AI requests. Please try again later.", "error")
        else:
            try:
                context = retrieve(class_name, subject, chapter, k=3)
                result = generate_worksheet(
                    class_name, subject, chapter, n_questions, language, context
                )
            except AIError as exc:
                current_app.logger.warning("AI worksheet rejected: %s", exc)
                flash("The worksheet service is unavailable. Please try again later.", "error")
            except Exception:
                current_app.logger.exception("AI worksheet generation error")
                flash("The worksheet could not be generated. Please try again.", "error")

    return render_template(
        "teacher/worksheet.html",
        result=result,
        selected=selected,
        subjects=SUBJECTS
    )


@bp.route("/student/flashcards/ai", methods=["GET", "POST"])
@role_required("student")
def flashcards_ai():
    cards = None
    textbooks = _student_textbooks()
    selected = {
        "resource_id": request.args.get("resource_id", ""),
        "subject": "",
        "chapter": "",
        "language": "en"
    }
    if request.method == "GET" and selected["resource_id"]:
        try:
            selected_resource = _student_textbook(int(selected["resource_id"]))
            selected["resource_id"] = str(selected_resource.id)
            selected["subject"] = selected_resource.subject or ""
            selected["chapter"] = selected_resource.chapter or ""
        except (TypeError, ValueError):
            selected["resource_id"] = ""

    if request.method == "POST":
        raw_resource_id = request.form.get("resource_id", "").strip()
        try:
            resource_id = int(raw_resource_id)
        except (TypeError, ValueError):
            resource_id = None
        chapter = request.form.get("chapter", "").strip()
        language = _lang(request.form.get("language", "en"))
        selected = {
            "resource_id": raw_resource_id,
            "subject": "",
            "chapter": chapter,
            "language": language
        }

        if resource_id is None:
            flash("Please select a textbook.", "error")
        else:
            resource = _student_textbook(resource_id)
            if not resource.subject or len(resource.subject) > 50:
                flash("This textbook does not have a valid subject.", "error")
            elif len(chapter) > 150 or (
                resource.chapter and chapter != resource.chapter
            ):
                flash("Choose the chapter listed for this textbook.", "error")
            elif _rate_limited(g.user.id):
                flash("Too many AI requests. Please try again later.", "error")
            else:
                selected["resource_id"] = str(resource.id)
                selected["subject"] = resource.subject
                selected["chapter"] = resource.chapter or chapter
                try:
                    context, sources = _textbook_context(
                        resource,
                        g.user.class_name,
                        resource.chapter or resource.title
                    )
                    if not context:
                        flash(
                            "This textbook has insufficient indexed text. Ask a teacher "
                            "to re-index it or upload a text-based PDF.",
                            "warning"
                        )
                    else:
                        cards = generate_flashcards(
                            g.user.class_name,
                            resource.subject,
                            resource.chapter or "General",
                            language,
                            context
                        )
                        allowed_pages = {source["page"] for source in sources}
                        if any(card["source_page"] not in allowed_pages for card in cards):
                            raise AIError(
                                "Gemini returned a flashcard without a valid textbook page reference."
                            )
                        for card in cards:
                            page = card.pop("source_page")
                            card.update({
                                "subject": resource.subject,
                                "chapter": resource.chapter or "General",
                                "source_title": resource.title,
                                "source_page": page
                            })
                except AIError as exc:
                    cards = None
                    current_app.logger.warning("AI flashcards rejected: %s", exc)
                    if current_app.config.get("AI_DEMO_MODE", False):
                        flash(
                            "Live Gemini is disabled in demo mode. No sample flashcards "
                            "were returned.",
                            "warning"
                        )
                    else:
                        flash(
                            "Flashcards could not be generated from this textbook. "
                            "Please try again later.",
                            "error"
                        )
                except Exception:
                    cards = None
                    current_app.logger.exception("AI flashcard generation error")
                    flash("The flashcards could not be generated. Please try again.", "error")

    return render_template(
        "student/flashcards_ai.html",
        cards=cards,
        selected=selected,
        textbooks=textbooks,
        subjects=sorted({resource.subject for resource in textbooks if resource.subject})
    )
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
