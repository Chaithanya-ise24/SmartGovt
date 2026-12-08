
import time
from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint, render_template, request, redirect,
    url_for, flash, g, current_app
)

from models import db, QuizResult, User
from auth_utils import role_required
from services.ai_service import AIError, generate_quiz
from services.stats import compute_streak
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


# --------------------------------------------------
# STUDENT QUIZ
# --------------------------------------------------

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

        try:
            questions = generate_quiz(
                g.user.class_name,
                subject,
                chapter,
                language
            )

        except AIError as exc:
            current_app.logger.warning(
                "Quiz generation failed: %s", exc
            )
            flash(
                "The AI service is busy, so the quiz could not be made. Please try again.",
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

        _cleanup()

        _active_quizzes[g.user.id] = {
            "subject": subject,
            "chapter": chapter,
            "questions": questions,
            "created": time.time()
        }

        display = [
            {
                "question": q["question"],
                "options": q["options"]
            }
            for q in questions
        ]

        return render_template(
            "quiz_questions.html",
            questions=display,
            subject=subject,
            chapter=chapter,
            language=language
        )

    return render_template(
        "quiz.html",
        subjects=SUBJECTS,
        chapters=[
            "Introduction",
            "Chapter 1",
            "Chapter 2",
            "Chapter 3",
            "Chapter 4",
            "Chapter 5"
        ]
    )


# --------------------------------------------------
# QUIZ SUBMISSION
# --------------------------------------------------

@bp.route("/student/quiz/submit", methods=["POST"])
@role_required("student")
def submit_quiz():

    _cleanup()

    quiz_data = _active_quizzes.pop(g.user.id, None)

    if not quiz_data:
        flash("Your quiz has expired. Please start again.", "error")
        return redirect(url_for("student.quiz"))

    questions = quiz_data["questions"]
    score = 0

    for i, q in enumerate(questions):

        try:
            if int(request.form.get(f"q{i + 1}", "")) == q["answer_index"]:
                score += 1

        except (ValueError, TypeError):
            pass

    db.session.add(
        QuizResult(
            student_id=g.user.id,
            subject=quiz_data["subject"],
            chapter=quiz_data["chapter"],
            score=score,
            total=len(questions)
        )
    )

    g.user.total_stars = (g.user.total_stars or 0) + score

    db.session.commit()

    return render_template(
        "quiz_result.html",
        score=score,
        total=len(questions),
        stars_earned=score
    )


# --------------------------------------------------
# STUDENT PROGRESS
# --------------------------------------------------


# --------------------------------------------------
# STUDENT PROGRESS
# --------------------------------------------------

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
def leaderboard():

    current_id = g.user.id

    # Get students belonging to the same class.
    students = User.query.filter_by(
        role="student",
        class_name=g.user.class_name
    ).all()

    # ----------------------------------------------
    # MY CLASS RANKING
    # ----------------------------------------------

    class_ranked = sorted(
        students,
        key=lambda s: (
            -(s.total_stars or 0),
            s.roll_no if s.roll_no is not None else 999999
        )
    )

    # ----------------------------------------------
    # THIS WEEK RANKING
    # ----------------------------------------------

    # Database timestamps are stored in UTC.
    # Calculate the last 7 days using IST.
    ist = timezone(timedelta(hours=5, minutes=30))

    now_ist = datetime.now(ist)

    cutoff_utc = (
        now_ist - timedelta(days=7)
    ).astimezone(timezone.utc).replace(tzinfo=None)

    student_ids = [student.id for student in students]

    weekly_scores = {}

    if student_ids:

        results = (
            db.session.query(
                QuizResult.student_id,
                db.func.sum(QuizResult.score)
            )
            .filter(
                QuizResult.student_id.in_(student_ids),
                QuizResult.taken_at >= cutoff_utc
            )
            .group_by(QuizResult.student_id)
            .all()
        )

        weekly_scores = {
            student_id: int(score or 0)
            for student_id, score in results
        }

    weekly_ranked = sorted(
        students,
        key=lambda s: (
            -weekly_scores.get(s.id, 0),
            s.roll_no if s.roll_no is not None else 999999
        )
    )

    # ----------------------------------------------
    # PREPARE LEADERBOARD ENTRIES
    # ----------------------------------------------

    def make_entries(ranked_students, score_function):

        entries = []

        for rank, student in enumerate(
            ranked_students, start=1
        ):

            first_name = (
                (student.name or "Student").split()[0]
            )

            entries.append({
                "rank": rank,
                "first_name": first_name,
                "roll_no": student.roll_no,
                "score": score_function(student),
                "is_current": student.id == current_id
            })

        # Show top 10 students.
        visible = entries[:10]

        # Also show logged-in student's own rank.
        if not any(
            entry["is_current"] for entry in visible
        ):

            own_entry = next(
                (
                    entry for entry in entries
                    if entry["is_current"]
                ),
                None
            )

            if own_entry:
                visible.append(own_entry)

        return visible

    class_leaderboard = make_entries(
        class_ranked,
        lambda s: s.total_stars or 0
    )

    weekly_leaderboard = make_entries(
        weekly_ranked,
        lambda s: weekly_scores.get(s.id, 0)
    )

    # ----------------------------------------------
    # SELECT ACTIVE TAB
    # ----------------------------------------------

    active_tab = request.args.get("tab", "class")

    if active_tab not in ("class", "week"):
        active_tab = "class"

    return render_template(
        "student/leaderboard.html",
        class_leaderboard=class_leaderboard,
        weekly_leaderboard=weekly_leaderboard,
        active_tab=active_tab
    )
