from datetime import datetime, timedelta

from flask import Blueprint, render_template
from sqlalchemy import func

from auth_utils import admin_required
from models import db, User, Resource, QuizResult, DoubtLog

bp = Blueprint("overview", __name__)
IST = timedelta(hours=5, minutes=30)
VALID_CLASSES = ("5", "6", "7")


@bp.route("/admin/overview", endpoint="school")
@admin_required
def school():
    totals = {
        "students": User.query.filter_by(role="student", active=True).count(),
        "teachers": User.query.filter_by(role="teacher", active=True).count(),
        "documents": Resource.query.count(),
        "indexed": Resource.query.filter_by(index_status="indexed").count(),
        "quizzes": QuizResult.query.count(),
        "doubts": DoubtLog.query.count(),
    }

    # Quizzes per day for the last 14 days (India time)
    since = datetime.utcnow() - timedelta(days=15)
    counts = {}
    for (taken,) in db.session.query(QuizResult.taken_at).filter(QuizResult.taken_at >= since).all():
        if taken:
            day = (taken + IST).date()
            counts[day] = counts.get(day, 0) + 1
    today = (datetime.utcnow() + IST).date()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    per_day = {"labels": [d.strftime("%d %b") for d in days],
               "values": [counts.get(d, 0) for d in days]}

    doubt_rows = (db.session.query(DoubtLog.subject, func.count(DoubtLog.id))
                  .group_by(DoubtLog.subject).all())
    per_subject = {"labels": [s or "General" for s, _ in doubt_rows],
                   "values": [n for _, n in doubt_rows]}

    students = dict(db.session.query(User.class_name, func.count(User.id))
                    .filter(User.role == "student", User.active.is_(True))
                    .group_by(User.class_name).all())
    avg_rows = (db.session.query(User.class_name, func.sum(QuizResult.score), func.sum(QuizResult.total))
                .select_from(QuizResult).join(User, User.id == QuizResult.student_id)
                .group_by(User.class_name).all())
    avg = {c: (round(s / t * 100) if t else 0) for c, s, t in avg_rows}
    per_class = {"labels": ["Class " + c for c in VALID_CLASSES],
                 "students": [students.get(c, 0) for c in VALID_CLASSES],
                 "avg": [avg.get(c, 0) for c in VALID_CLASSES]}

    top = (User.query.filter_by(role="student", active=True)
           .order_by(User.total_stars.desc()).limit(5).all())
    return render_template("admin/overview.html", totals=totals, per_day=per_day,
                           per_subject=per_subject, per_class=per_class, top=top)