import json

from flask import (
    Blueprint, render_template, request, redirect,
    url_for, flash, g, session, current_app
)
from models import db, QuizAttempt, QuizResult, Resource
from auth_utils import role_required
from services.ai_service import AIError, generate_quiz
from services.rag import retrieve_resource_chunks
from services.stats import compute_streak
from blueprints.ai import _rate_limited

bp = Blueprint("student", __name__)

SUBJECTS = ["Science", "Mathematics", "Social Science", "English"]


def _demo_quiz(chapter, language):
    """Sample questions, marked demo=True so they never touch scores, stars or analytics."""
    if language == "kn":
        return [{"question": f"ಮಾದರಿ ಪ್ರಶ್ನೆ {i}: '{chapter}' ಬಗ್ಗೆ ಸರಿಯಾದ ಉತ್ತರ ಯಾವುದು?",
                 "options": ["ಆಯ್ಕೆ ಎ", "ಆಯ್ಕೆ ಬಿ", "ಆಯ್ಕೆ ಸಿ", "ಆಯ್ಕೆ ಡಿ"],
                 "answer_index": i % 4,
                 "explanation": "ಇದು ಮಾದರಿ ವಿವರಣೆ (ಡೆಮೋ ಮೋಡ್).",
                 "demo": True} for i in range(1, 6)]
    return [{"question": f"Sample question {i} about {chapter}?",
             "options": ["Option A", "Option B", "Option C", "Option D"],
             "answer_index": i % 4,
             "explanation": "Sample explanation (demo mode).",
             "demo": True} for i in range(1, 6)]


def _demo_notice(language):
    return ("ಡೆಮೋ ಮೋಡ್: ಇವು ಮಾದರಿ ಪ್ರಶ್ನೆಗಳು, ಲೈವ್ AI ಅಲ್ಲ. ಅಂಕಗಳನ್ನು ಉಳಿಸಲಾಗುವುದಿಲ್ಲ."
            if language == "kn"
            else "DEMO MODE: sample questions, not live AI. Scores are not saved.")


@bp.route("/student/quiz", methods=["GET", "POST"])
@role_required("student")
def quiz():
    textbooks = (
        Resource.query
        .filter_by(class_name=g.user.class_name, category="Textbook")
        .filter(Resource.subject.isnot(None), Resource.subject != "")
        .order_by(Resource.subject, Resource.title, Resource.id)
        .all()
    )
    selected = {
        "resource_id": request.args.get("resource_id", ""),
        "subject": "",
        "chapter": "",
        "n_questions": 5,
        "language": "en"
    }

    if request.method == "POST":
        raw_resource_id = request.form.get("resource_id", "").strip()
        try:
            resource_id = int(raw_resource_id)
        except (TypeError, ValueError):
            resource_id = None
        chapter = request.form.get("chapter", "").strip()
        language = request.form.get("language", "en")
        if language not in {"en", "kn"}:
            language = "en"
        try:
            n_questions = int(request.form.get("n_questions", "5"))
        except (TypeError, ValueError):
            n_questions = 0
        selected = {
            "resource_id": raw_resource_id,
            "chapter": chapter,
            "n_questions": n_questions,
            "language": language
        }

        if resource_id is None:
            flash("Please select a textbook.", "error")
            return redirect(url_for("student.quiz"))
        resource = Resource.query.filter_by(
            id=resource_id,
            class_name=g.user.class_name,
            category="Textbook",
        ).first_or_404()
        if not resource.subject or len(resource.subject) > 50:
            flash("This textbook does not have a valid subject.", "error")
            return redirect(url_for("student.quiz"))
        if (
            len(chapter) > 150
            or (resource.chapter and chapter != resource.chapter)
        ):
            flash("Choose the chapter listed for this textbook.", "error")
            return redirect(url_for("student.quiz"))
        if not 1 <= n_questions <= 15:
            flash("Choose between 1 and 15 questions.", "error")
            return redirect(url_for("student.quiz"))
        if _rate_limited(g.user.id):
            flash("Too many AI requests. Please try again later.", "error")
            return redirect(url_for("student.quiz"))

        chapter = resource.chapter or chapter or "General"
        try:
            sources = retrieve_resource_chunks(
                resource.id,
                g.user.class_name,
                resource.subject,
                chapter=resource.chapter,
                query=chapter or resource.title,
                k=8
            )
            context = "\n\n".join(
                "[Page {}]\n{}".format(source["page"], source["text"])
                for source in sources
            )[:10000]
            if len(context.strip()) < 80:
                flash(
                    "This textbook has insufficient indexed text. Ask a teacher to "
                    "re-index it or upload a text-based PDF.",
                    "warning"
                )
                return redirect(url_for("student.quiz"))

            questions = generate_quiz(
                g.user.class_name,
                resource.subject,
                chapter,
                language,
                context,
                n_questions=n_questions
            )
            allowed_pages = {source["page"] for source in sources}
            if any(question["source_page"] not in allowed_pages for question in questions):
                raise AIError("AI returned an invalid textbook page reference.")
        except AIError as exc:
            current_app.logger.warning("AI quiz generation rejected: %s", exc)
            if current_app.config.get("AI_DEMO_MODE", False):
                flash(
                    "Live AI is disabled in demo mode. No sample quiz was returned.",
                    "warning"
                )
            else:
                flash(
                    "A textbook-based quiz could not be generated. Please try again later.",
                    "error"
                )
            return redirect(url_for("student.quiz"))
        except Exception:
            db.session.rollback()
            current_app.logger.exception("AI quiz generation error")
            flash("The quiz could not be generated. Please try again.", "error")
            return redirect(url_for("student.quiz"))

        for question in questions:
            question.update({
                "subject": resource.subject,
                "chapter": chapter,
                "source_title": resource.title
            })
        attempt = QuizAttempt(
            student_id=g.user.id,
            resource_id=resource.id,
            subject=resource.subject,
            chapter=chapter,
            questions_json=json.dumps(questions, ensure_ascii=False),
        )
        db.session.add(attempt)
        db.session.commit()
        session["active_quiz_id"] = attempt.id

        display_questions = [
            {
                "question": q["question"],
                "options": q["options"],
                "source_title": q["source_title"],
                "source_page": q["source_page"]
            }
            for q in questions
        ]

        return render_template(
            "quiz_questions.html",
            questions=display_questions,
            subject=resource.subject,
            chapter=chapter,
            source_title=resource.title
        )

    if selected["resource_id"]:
        try:
            resource_id = int(selected["resource_id"])
        except (TypeError, ValueError):
            selected["resource_id"] = ""
        else:
            resource = Resource.query.filter_by(
                id=resource_id,
                class_name=g.user.class_name,
                category="Textbook",
            ).first()
            if resource:
                selected["resource_id"] = str(resource.id)
                selected["subject"] = resource.subject or ""
                selected["chapter"] = resource.chapter or ""
    return render_template(
        "quiz.html",
        textbooks=textbooks,
        subjects=sorted({resource.subject for resource in textbooks if resource.subject}),
        selected=selected
    )


@bp.route("/student/quiz/submit", methods=["POST"])
@role_required("student")
def submit_quiz():
    attempt_id = session.get("active_quiz_id")
    attempt = QuizAttempt.query.filter_by(
        id=attempt_id,
        student_id=g.user.id,
        submitted=False,
    ).first()
    if not attempt:
        session.pop("active_quiz_id", None)
        flash("Your quiz session has expired. Please start again.", "error")
        return redirect(url_for("student.quiz"))

    try:
        questions = json.loads(attempt.questions_json)
    except (TypeError, ValueError):
        questions = None
    if not isinstance(questions, list) or not questions:
        attempt.submitted = True
        db.session.commit()
        session.pop("active_quiz_id", None)
        flash("Your quiz data is invalid. Please start a new quiz.", "error")
        return redirect(url_for("student.quiz"))

    score = 0
    reviewed = []

    for i, question in enumerate(questions):
        selected_answer = request.form.get(f"q{i + 1}")
        try:
            selected_index = int(selected_answer)
        except (ValueError, TypeError):
            selected_index = None
        if selected_index is not None and not 0 <= selected_index < len(question["options"]):
            selected_index = None
        correct_index = question["answer_index"]
        is_correct = selected_index == correct_index
        if is_correct:
            score += 1
        reviewed.append({
            "question": question["question"],
            "options": question["options"],
            "selected_index": selected_index,
            "answer_index": correct_index,
            "explanation": question["explanation"],
            "source_title": question["source_title"],
            "source_page": question["source_page"],
            "correct": is_correct
        })

    total = len(questions)

    result = QuizResult(
        student_id=g.user.id,
        subject=attempt.subject,
        chapter=attempt.chapter,
        score=score,
        total=total
    )

    g.user.total_stars = (g.user.total_stars or 0) + score

    attempt.submitted = True
    db.session.add(result)
    db.session.commit()

    session.pop("active_quiz_id", None)

    return render_template(
        "quiz_result.html",
        score=score,
        total=total,
        stars_earned=score,
        questions=reviewed,
        subject=attempt.subject,
        chapter=attempt.chapter
    )


@bp.route("/student/progress")
@role_required("student")
def progress():
    history = (QuizResult.query.filter_by(student_id=g.user.id)
               .order_by(QuizResult.taken_at.desc()).all())
    total_score = sum(r.score for r in history)
    total_questions = sum(r.total for r in history)
    average = round(total_score / total_questions * 100) if total_questions else 0

    badges = []
    if any(r.subject and r.subject.lower() == "science" for r in history):
        badges.append("Science Explorer")
    if any(r.total > 0 and r.score == r.total for r in history):
        badges.append("Quiz Master")

    return render_template("student/progress.html", quiz_count=len(history),
                           average_score=average, streak=compute_streak(g.user.id),
                           badges=badges, quiz_history=history)


@bp.route("/student/flashcards")
@role_required("student")
def flashcards():
    return render_template("student/flashcards.html")