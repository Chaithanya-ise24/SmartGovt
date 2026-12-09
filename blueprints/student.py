
from datetime import date, timedelta
import time

from flask import (
    Blueprint, render_template, request, redirect,
    url_for, flash, g, current_app, session
)
from models import db, QuizResult, User
from auth_utils import role_required
from services.ai_service import AIError, generate_quiz
from blueprints.ai import _rate_limited

bp = Blueprint("student", __name__)

SUBJECTS = ["Science", "Mathematics", "Social Science", "English"]
QUIZ_TTL = 30 * 60

_active_quizzes = {}


def _cleanup():
    now = time.time()

    for uid in [
        u for u, q in _active_quizzes.items()
        if now - q["created"] > QUIZ_TTL
    ]:
        _active_quizzes.pop(uid, None)


def compute_streak(user_id):
    quiz_dates = {
        result.taken_at.date()
        for result in QuizResult.query.filter_by(student_id=user_id).all()
        if result.taken_at is not None
    }
    if not quiz_dates:
        return 0

    current_day = date.today()
    if current_day not in quiz_dates:
        current_day -= timedelta(days=1)

    streak = 0
    while current_day in quiz_dates:
        streak += 1
        current_day -= timedelta(days=1)
    return streak


# --------------------------------------------------
# STUDENT QUIZ
# --------------------------------------------------

@bp.route("/student/quiz", methods=["GET", "POST"])
@role_required("student")
def quiz():
    if request.method == "POST":
        subject = request.form.get("subject")
        chapter = request.form.get("chapter")
        language = request.form.get("language", "en")

        if not subject or not chapter:
            flash("Please select a subject and enter a chapter.", "error")
            return redirect(url_for("student.quiz"))

        if _rate_limited(g.user.id):
            flash("Too many AI requests. Please try again later.", "error")
            return redirect(url_for("student.quiz"))

        chapter = chapter or "General"
        try:
            context = "Subject: {}\nChapter: {}".format(subject, chapter)

            questions = generate_quiz(
                g.user.class_name,
                subject,
                chapter,
                language,
                context,
                n_questions=5
            )
        except AIError as exc:
            current_app.logger.warning("AI quiz generation rejected: %s", exc)
            flash(
                "The external AI service is unavailable, so the quiz could not be generated. "
                "Please try again later.",
                "error"
            )
            return redirect(url_for("student.quiz"))

        except Exception:
            current_app.logger.exception("Quiz generation error")
            flash(
                "The quiz could not be generated. Please try again.",
                "error"
            )
            return redirect(url_for("student.quiz"))

        session["active_quiz"] = {
            "subject": subject,
            "chapter": chapter,
            "questions": questions
        }

        display = [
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
            questions=display,
            subject=subject,
            chapter=chapter
        )

    return render_template("quiz.html")


@bp.route("/student/progress")
@role_required("student")
def progress():

    history = (
        QuizResult.query
        .filter_by(student_id=g.user.id)
        .order_by(QuizResult.taken_at.desc())
        .all()
    )

    # Overall statistics
    total_score = sum(r.score for r in history)
    total_questions = sum(r.total for r in history)

    average = (
        round(total_score / total_questions * 100)
        if total_questions else 0
    )

    quiz_count = len(history)

    # Achievement badges
    badges = []

    if quiz_count >= 1:
        badges.append("First Steps")

    if any(
        r.subject and r.subject.lower() == "science"
        for r in history
    ):
        badges.append("Science Explorer")

    if any(
        r.total > 0 and r.score == r.total
        for r in history
    ):
        badges.append("Quiz Master")

    if quiz_count >= 5:
        badges.append("Consistent Learner")

    if (g.user.total_stars or 0) >= 50:
        badges.append("Star Collector")

    # Recent quiz performance (latest 10, oldest first)
    recent_quizzes = list(reversed(history[:10]))

    chart_labels = [
        r.taken_at.strftime("%d %b")
        for r in recent_quizzes
    ]

    chart_scores = [
        round(r.score / r.total * 100) if r.total else 0
        for r in recent_quizzes
    ]

    # Subject-wise performance
    subject_totals = {}

    for quiz in history:
        subject = quiz.subject or "Other"

        if subject not in subject_totals:
            subject_totals[subject] = {
                "score": 0,
                "total": 0
            }

        subject_totals[subject]["score"] += quiz.score
        subject_totals[subject]["total"] += quiz.total

    subject_labels = list(subject_totals.keys())

    subject_scores = [
        round(data["score"] / data["total"] * 100)
        if data["total"] else 0
        for data in subject_totals.values()
    ]

    return render_template(
        "student/progress.html",
        quiz_count=quiz_count,
        average_score=average,
        streak=compute_streak(g.user.id),
        badges=badges,
        quiz_history=history,
        chart_labels=chart_labels,
        chart_scores=chart_scores,
        subject_labels=subject_labels,
        subject_scores=subject_scores
    )


# --------------------------------------------------
# STUDENT FLASHCARDS
# --------------------------------------------------

@bp.route("/student/flashcards")
@role_required("student")
def flashcards():
    return render_template("student/flashcards.html")


# --------------------------------------------------
# STUDENT LEADERBOARD
# --------------------------------------------------

@bp.route("/student/leaderboard")
@role_required("student")
def submit_quiz():

    quiz_data = session.get("active_quiz")

    if not quiz_data:
        flash("Your quiz session has expired. Please start again.", "error")
        return redirect(url_for("student.quiz"))

    questions = quiz_data["questions"]
    score = 0

    for i, question in enumerate(questions):
        selected_answer = request.form.get(f"q{i + 1}")

        if selected_answer is not None:
            try:
                if int(selected_answer) == question["answer_index"]:
                    score += 1
            except (ValueError, TypeError):
                pass

    total = len(questions)

    # Save quiz result
    result = QuizResult(
        student_id=g.user.id,
        subject=quiz_data["subject"],
        chapter=quiz_data["chapter"],
        score=score,
        total=total
    )

    # Award one star per correct answer
    g.user.total_stars = (g.user.total_stars or 0) + score

    db.session.add(result)
    db.session.commit()

    # Clear completed quiz from session
    session.pop("active_quiz", None)

    return render_template(
        "quiz_result.html",
        score=score,
        total=total,
        stars_earned=score
    )
