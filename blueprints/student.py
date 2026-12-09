import json
from datetime import date, datetime, timedelta, timezone

from flask import (
    Blueprint, render_template, request, redirect,
    url_for, flash, g, session, current_app
)
from models import db, QuizAttempt, QuizResult, Resource, User
from auth_utils import role_required
from services.ai_service import AIError, generate_quiz
from services.rag import retrieve_resource_chunks
from blueprints.ai import _rate_limited

bp = Blueprint("student", __name__)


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
                raise AIError("Gemini returned an invalid textbook page reference.")
        except AIError as exc:
            current_app.logger.warning("AI quiz generation rejected: %s", exc)
            if current_app.config.get("AI_DEMO_MODE", False):
                flash(
                    "Live Gemini is disabled in demo mode. No sample quiz was returned.",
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

        # Hide correct answers before displaying questions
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


# --------------------------------------------------
# QUIZ SUBMISSION
# --------------------------------------------------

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

    # Save quiz result
    result = QuizResult(
        student_id=g.user.id,
        subject=attempt.subject,
        chapter=attempt.chapter,
        score=score,
        total=total
    )

    # Award one star per correct answer
    g.user.total_stars = (g.user.total_stars or 0) + score

    attempt.submitted = True
    db.session.add(result)
    db.session.commit()

    # Clear completed quiz from session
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

    quiz_count = len(history)

    # Overall statistics
    total_score = sum(r.score for r in history)
    total_questions = sum(r.total for r in history)

    average_score = (
        round(total_score / total_questions * 100)
        if total_questions else 0
    )

    # Achievement badges
    badges = []

    if quiz_count >= 1:
        badges.append("First Steps")

    if any(r.subject and r.subject.lower() == "science" for r in history):
        badges.append("Science Explorer")

    if any(r.total > 0 and r.score == r.total for r in history):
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

    for quiz_item in history:
        subject = quiz_item.subject or "Other"
        if subject not in subject_totals:
            subject_totals[subject] = {"score": 0, "total": 0}
        subject_totals[subject]["score"] += quiz_item.score
        subject_totals[subject]["total"] += quiz_item.total

    subject_labels = list(subject_totals.keys())

    subject_scores = [
        round(data["score"] / data["total"] * 100) if data["total"] else 0
        for data in subject_totals.values()
    ]

    return render_template(
        "student/progress.html",
        quiz_count=quiz_count,
        average_score=average_score,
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

    students = User.query.filter_by(
        role="student",
        class_name=g.user.class_name
    ).all()

    # My Class ranking
    class_ranked = sorted(
        students,
        key=lambda s: (
            -(s.total_stars or 0),
            s.roll_no if s.roll_no is not None else 999999
        )
    )

    # This Week ranking (last 7 days in IST)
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

    def make_entries(ranked_students, score_function):
        entries = []
        for rank, student in enumerate(ranked_students, start=1):
            first_name = (student.name or "Student").split()[0]
            entries.append({
                "rank": rank,
                "first_name": first_name,
                "roll_no": student.roll_no,
                "score": score_function(student),
                "is_current": student.id == current_id
            })

        visible = entries[:10]
        if not any(entry["is_current"] for entry in visible):
            own_entry = next(
                (entry for entry in entries if entry["is_current"]),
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

    active_tab = request.args.get("tab", "class")
    if active_tab not in ("class", "week"):
        active_tab = "class"

    return render_template(
        "student/leaderboard.html",
        class_leaderboard=class_leaderboard,
        weekly_leaderboard=weekly_leaderboard,
        active_tab=active_tab
    )