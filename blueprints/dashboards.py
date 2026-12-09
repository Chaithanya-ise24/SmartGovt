
import csv
import io

from flask import (
    Blueprint, render_template, request, abort, make_response
)
from sqlalchemy import func

from models import db, User, QuizResult, DoubtLog, Resource
from auth_utils import teacher_required, login_required

bp = Blueprint("dashboards", __name__)

COMING_SOON = [
    {"icon": "🌐", "title": "Kannada / English interface",
     "desc": "Switch every menu and button between Kannada and English.",
     "roles": ["student", "teacher", "admin"]},
    {"icon": "📖", "title": "Answers from your textbook",
     "desc": "The AI will answer using the exact KTBS chapter you uploaded.",
     "roles": ["student", "teacher", "admin"]},
    {"icon": "🏆", "title": "Class Leaderboard",
     "desc": "See the top learners in your class by stars and streaks.",
     "roles": ["student", "teacher", "admin"]},
    {"icon": "📝", "title": "Revision summaries",
     "desc": "One-tap short summary of any chapter, in Kannada or English.",
     "roles": ["student", "teacher"]},
    {"icon": "📄", "title": "Worksheet maker",
     "desc": "Generate a practice worksheet with an answer key in seconds.",
     "roles": ["teacher", "admin"]},
    {"icon": "👀", "title": "Student View preview",
     "desc": "See the app exactly as your students see it.",
     "roles": ["teacher", "admin"]},
    {"icon": "🛡️", "title": "Content oversight and school overview",
     "desc": "Headmaster charts for the whole school and review of all uploads.",
     "roles": ["admin"]},
    {"icon": "🚀", "title": "Live online deployment",
     "desc": "The portal will go live so students can use it from home.",
     "roles": ["admin"]},
]


@bp.route("/coming-soon")
@login_required
def coming_soon():
    from flask import g
    items = [i for i in COMING_SOON if g.user.role in i["roles"]]
    return render_template("coming_soon.html", items=items)


@bp.route("/teacher/analytics")
@teacher_required
def analytics():
    classes = []

    for c in ("5", "6", "7"):
        students = User.query.filter_by(
            role="student", class_name=c, active=True
        ).count()

        quizzes, score, total = (
            db.session.query(
                func.count(QuizResult.id),
                func.coalesce(func.sum(QuizResult.score), 0),
                func.coalesce(func.sum(QuizResult.total), 0)
            )
            .select_from(QuizResult)
            .join(User, User.id == QuizResult.student_id)
            .filter(User.class_name == c)
            .one()
        )

        doubts = (
            db.session.query(func.count(DoubtLog.id))
            .select_from(DoubtLog)
            .join(User, User.id == DoubtLog.student_id)
            .filter(User.class_name == c)
            .scalar()
        )

        classes.append({
            "name": c,
            "students": students,
            "quizzes": quizzes,
            "avg": round(score / total * 100) if total else 0,
            "doubts": doubts or 0,
            "docs": Resource.query.filter_by(class_name=c).count()
        })

    subject_rows = (
        db.session.query(
            QuizResult.subject,
            func.sum(QuizResult.score),
            func.sum(QuizResult.total)
        )
        .group_by(QuizResult.subject)
        .all()
    )

    subjects = [
        {
            "name": subject or "-",
            "avg": round(score / total * 100) if total else 0
        }
        for subject, score, total in subject_rows
    ]

    top = (
        User.query.filter_by(role="student", active=True)
        .order_by(User.total_stars.desc())
        .limit(5)
        .all()
    )

    recent = (
        db.session.query(DoubtLog, User)
        .join(User, User.id == DoubtLog.student_id)
        .order_by(DoubtLog.asked_at.desc())
        .limit(8)
        .all()
    )

    return render_template(
        "teacher/analytics.html",
        classes=classes,
        subjects=subjects,
        top=top,
        recent=recent
    )


# B-4: Class-wise student list
@bp.route("/teacher/students")
@teacher_required
def teacher_students():
    selected_class = request.args.get("class", "5").strip()

    if selected_class not in ("5", "6", "7"):
        abort(404)

    quiz_count = func.count(QuizResult.id)
    total_score = func.coalesce(func.sum(QuizResult.score), 0)
    total_questions = func.coalesce(func.sum(QuizResult.total), 0)

    students = (
        db.session.query(
            User,
            quiz_count.label("quiz_count"),
            total_score.label("total_score"),
            total_questions.label("total_questions")
        )
        .outerjoin(QuizResult, QuizResult.student_id == User.id)
        .filter(
            User.role == "student",
            User.class_name == selected_class,
            User.active.is_(True)
        )
        .group_by(User.id)
        .order_by(User.roll_no.asc(), User.name.asc())
        .all()
    )

    student_rows = []

    for user, quizzes, score, total in students:
        student_rows.append({
            "user": user,
            "quizzes": quizzes,
            "avg": round(score / total * 100) if total else 0
        })

    return render_template(
        "teacher/students.html",
        students=student_rows,
        selected_class=selected_class
    )


# B-4: Individual student details
@bp.route("/teacher/students/<int:uid>")
@teacher_required
def teacher_student_detail(uid):
    student = User.query.filter_by(
        id=uid,
        role="student"
    ).first_or_404()

    quiz_history = (
        QuizResult.query
        .filter_by(student_id=student.id)
        .order_by(QuizResult.taken_at.desc())
        .limit(20)
        .all()
    )

    subject_rows = (
        db.session.query(
            QuizResult.subject,
            func.sum(QuizResult.score),
            func.sum(QuizResult.total),
            func.count(QuizResult.id)
        )
        .filter(QuizResult.student_id == student.id)
        .group_by(QuizResult.subject)
        .all()
    )

    subjects = [
        {
            "name": subject or "General",
            "avg": round(score / total * 100) if total else 0,
            "quizzes": count
        }
        for subject, score, total, count in subject_rows
    ]

    recent_doubts = (
        DoubtLog.query
        .filter_by(student_id=student.id)
        .order_by(DoubtLog.asked_at.desc())
        .limit(10)
        .all()
    )

    return render_template(
        "teacher/student_detail.html",
        student=student,
        quiz_history=quiz_history,
        subjects=subjects,
        recent_doubts=recent_doubts
    )


# B-4: Weak-topic report
@bp.route("/teacher/weak-topics")
@teacher_required
def teacher_weak_topics():
    attempt_count = func.count(QuizResult.id)
    total_score = func.coalesce(func.sum(QuizResult.score), 0)
    total_questions = func.coalesce(func.sum(QuizResult.total), 0)

    weak_topics = (
        db.session.query(
            QuizResult.subject,
            QuizResult.chapter,
            attempt_count.label("attempts"),
            total_score.label("score"),
            total_questions.label("total")
        )
        .filter(
            QuizResult.chapter.isnot(None),
            QuizResult.chapter != ""
        )
        .group_by(QuizResult.subject, QuizResult.chapter)
        .having(attempt_count >= 3)
        .order_by(
            (total_score * 1.0 / func.nullif(total_questions, 0)).asc()
        )
        .all()
    )

    topics = [
        {
            "subject": subject or "General",
            "chapter": chapter,
            "attempts": attempts,
            "avg": round(score / total * 100) if total else 0
        }
        for subject, chapter, attempts, score, total in weak_topics
    ]

    return render_template(
        "teacher/weak_topics.html",
        topics=topics
    )


# B-4: CSV export with spreadsheet formula protection
@bp.route("/teacher/export.csv")
@teacher_required
def teacher_export_csv():

    def safe_csv_text(value):
        value = str(value if value is not None else "")
        if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    quiz_count = func.count(QuizResult.id)
    total_score = func.coalesce(func.sum(QuizResult.score), 0)
    total_questions = func.coalesce(func.sum(QuizResult.total), 0)

    rows = (
        db.session.query(
            User,
            quiz_count.label("quiz_count"),
            total_score.label("total_score"),
            total_questions.label("total_questions")
        )
        .outerjoin(QuizResult, QuizResult.student_id == User.id)
        .filter(User.role == "student")
        .group_by(User.id)
        .order_by(User.class_name.asc(), User.roll_no.asc())
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "Name",
        "Class",
        "Roll Number",
        "Stars",
        "Quizzes Taken",
        "Average Percentage"
    ])

    for user, quizzes, score, total in rows:
        average = round(score / total * 100, 2) if total else 0

        writer.writerow([
            safe_csv_text(user.name),
            safe_csv_text(user.class_name),
            user.roll_no if user.roll_no is not None else "",
            user.total_stars or 0,
            quizzes,
            average
        ])

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        "attachment; filename=teacher_analytics.csv"
    )

    return response

VALID_CLASSES = ("5", "6", "7")


@bp.route("/teacher/student-view")
@teacher_required
def student_view():
    """Read-only preview of what a student of this class sees. Writes nothing."""
    class_name = request.args.get("class", "5")
    if class_name not in VALID_CLASSES:
        class_name = "5"
    resources = (Resource.query.filter_by(class_name=class_name)
                 .order_by(Resource.uploaded_at.desc(), Resource.id.desc()).all())
    students = User.query.filter_by(role="student", class_name=class_name, active=True).count()
    return render_template("teacher/student_view.html", class_name=class_name,
                           resources=resources, students=students, valid_classes=VALID_CLASSES)
