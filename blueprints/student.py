from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, g, current_app)

from models import db, QuizResult
from auth_utils import role_required
from services.ai_service import AIError, generate_quiz
from services.stats import compute_streak
from services.store import save_quiz, pop_quiz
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
    if request.method == "POST":
        subject = request.form.get("subject", "")
        chapter = request.form.get("chapter", "").strip()[:150]
        language = "kn" if request.form.get("language") == "kn" else "en"

        if subject not in SUBJECTS or not chapter:
            flash("Please select a subject and enter a chapter.", "error")
            return redirect(url_for("student.quiz"))
        if _rate_limited(g.user.id):
            flash("Too many AI requests. Please try again later.", "error")
            return redirect(url_for("student.quiz"))

        questions = None
        if not current_app.config.get("AI_DEMO_MODE", False):
            try:
                questions = generate_quiz(g.user.class_name, subject, chapter, language)
            except AIError as exc:
                current_app.logger.warning("Quiz generation failed: %s", exc)
            except Exception:
                current_app.logger.exception("Quiz generation error")
            if questions is None:
                flash("The AI service is busy, so sample questions are shown instead.", "warning")
        if questions is None:
            questions = _demo_quiz(chapter, language)
            flash(_demo_notice(language), "warning")

        save_quiz(g.user.id, subject, chapter, questions)
        display = [{"question": q["question"], "options": q["options"]} for q in questions]
        return render_template("quiz_questions.html", questions=display,
                               subject=subject, chapter=chapter)

    return render_template("quiz.html")


@bp.route("/student/quiz/submit", methods=["POST"])
@role_required("student")
def submit_quiz():
    quiz_data = pop_quiz(g.user.id)          # one-time use, expires after 30 minutes
    if not quiz_data:
        flash("Your quiz has expired. Please start again.", "error")
        return redirect(url_for("student.quiz"))

    questions = quiz_data["questions"]
    is_demo = bool(questions and questions[0].get("demo"))
    score = 0
    for i, q in enumerate(questions):
        try:
            if int(request.form.get(f"q{i + 1}", "")) == q["answer_index"]:
                score += 1
        except (ValueError, TypeError):
            pass

    if is_demo:
        flash("Demo quiz: your score and stars were not saved.", "warning")
        return render_template("quiz_result.html", score=score,
                               total=len(questions), stars_earned=0)

    db.session.add(QuizResult(student_id=g.user.id, subject=quiz_data["subject"],
                              chapter=quiz_data["chapter"], score=score,
                              total=len(questions)))
    g.user.total_stars = (g.user.total_stars or 0) + score
    db.session.commit()
    return render_template("quiz_result.html", score=score,
                           total=len(questions), stars_earned=score)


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