from datetime import datetime, timedelta
from flask import Blueprint, render_template
from sqlalchemy import func

from auth_utils import admin_required
from models import DoubtLog, QuizResult, Resource, User, db

bp = Blueprint("overview", __name__)

IST_OFFSET = timedelta(hours=5, minutes=30)
SCHOOL_CLASSES = ("5", "6", "7")


@bp.route("/admin/overview", endpoint="school")
@admin_required
def school_overview():
    # 1. Totals via SQLAlchemy aggregate scalar queries (no per-row queries)
    total_students = (
        db.session.query(func.count(User.id))
        .filter(User.role == "student", User.active.is_(True))
        .scalar()
        or 0
    )
    total_teachers = (
        db.session.query(func.count(User.id))
        .filter(User.role == "teacher", User.active.is_(True))
        .scalar()
        or 0
    )
    total_documents = db.session.query(func.count(Resource.id)).scalar() or 0
    total_quizzes = db.session.query(func.count(QuizResult.id)).scalar() or 0
    total_doubts = db.session.query(func.count(DoubtLog.id)).scalar() or 0

    # 2. Quizzes per day for the last 14 days in IST (UTC+5:30), filling missing days with 0
    now_ist = datetime.utcnow() + IST_OFFSET
    today_ist = now_ist.date()
    start_date_ist = today_ist - timedelta(days=13)
    start_utc = datetime(start_date_ist.year, start_date_ist.month, start_date_ist.day) - IST_OFFSET

    ist_day_expr = func.date(func.datetime(QuizResult.taken_at, "+5 hours", "+30 minutes"))
    daily_rows = (
        db.session.query(ist_day_expr.label("day"), func.count(QuizResult.id))
        .filter(QuizResult.taken_at >= start_utc)
        .group_by("day")
        .all()
    )
    daily_map = {row[0]: int(row[1]) for row in daily_rows if row[0]}

    quiz_days_labels = []
    quiz_days_counts = []
    for offset in range(14):
        day_obj = start_date_ist + timedelta(days=offset)
        iso_day = day_obj.isoformat()
        quiz_days_labels.append(day_obj.strftime("%d %b"))
        quiz_days_counts.append(daily_map.get(iso_day, 0))

    # 3. Doubts per subject (grouped aggregate)
    subject_expr = func.coalesce(func.nullif(func.trim(DoubtLog.subject), ""), "General")
    doubt_rows = (
        db.session.query(subject_expr.label("subj"), func.count(DoubtLog.id))
        .group_by("subj")
        .order_by(func.count(DoubtLog.id).desc())
        .all()
    )
    doubt_subject_labels = [row[0] for row in doubt_rows]
    doubt_subject_counts = [int(row[1]) for row in doubt_rows]

    # 4. Average quiz % per class (5, 6, 7) via JOIN + SUM aggregate
    class_rows = (
        db.session.query(
            User.class_name,
            func.sum(QuizResult.score),
            func.sum(QuizResult.total),
        )
        .join(QuizResult, QuizResult.student_id == User.id)
        .filter(
            User.role == "student",
            User.active.is_(True),
            User.class_name.in_(SCHOOL_CLASSES),
        )
        .group_by(User.class_name)
        .all()
    )
    class_pct_map = {}
    for cls_name, sum_score, sum_total in class_rows:
        if sum_total and sum_total > 0:
            class_pct_map[cls_name] = round((float(sum_score or 0) / float(sum_total)) * 100, 1)
        else:
            class_pct_map[cls_name] = 0.0

    class_labels = [f"Class {c}" for c in SCHOOL_CLASSES]
    class_averages = [class_pct_map.get(c, 0.0) for c in SCHOOL_CLASSES]

    # 5. Top 5 active students by total_stars (single ordered query)
    top_students_rows = (
        db.session.query(User.name, User.class_name, User.roll_no, User.total_stars)
        .filter(User.role == "student", User.active.is_(True))
        .order_by(func.coalesce(User.total_stars, 0).desc(), User.name.asc())
        .limit(5)
        .all()
    )
    top_students = [
        {
            "name": row[0],
            "class_name": row[1] or "-",
            "roll_no": row[2] if row[2] is not None else "-",
            "stars": int(row[3] or 0),
        }
        for row in top_students_rows
    ]

    has_any_data = any(
        (total_students, total_teachers, total_documents, total_quizzes, total_doubts)
    )

    chart_data = {
        "quizDaysLabels": quiz_days_labels,
        "quizDaysCounts": quiz_days_counts,
        "doubtSubjectLabels": doubt_subject_labels,
        "doubtSubjectCounts": doubt_subject_counts,
        "classLabels": class_labels,
        "classAverages": class_averages,
        "hasQuizzes": total_quizzes > 0,
        "hasDoubts": total_doubts > 0,
    }

    return render_template(
        "admin/overview.html",
        totals={
            "students": total_students,
            "teachers": total_teachers,
            "documents": total_documents,
            "quizzes": total_quizzes,
            "doubts": total_doubts,
        },
        top_students=top_students,
        has_any_data=has_any_data,
        chart_data=chart_data,
    )