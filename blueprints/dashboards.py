from flask import Blueprint, render_template, request
from sqlalchemy import func

from auth_utils import teacher_required
from models import db, User, QuizResult, DoubtLog, Resource

bp = Blueprint("dashboards", __name__)

VALID_CLASSES = ("5", "6", "7")


def _pct(score, total):
    return round(score / total * 100) if total else 0


@bp.route("/teacher/analytics")
@teacher_required
def analytics():
    students = dict(
        db.session.query(User.class_name, func.count(User.id))
        .filter(User.role == "student", User.active.is_(True))
        .group_by(User.class_name).all()
    )
    quiz_rows = (
        db.session.query(User.class_name, func.count(QuizResult.id),
                         func.coalesce(func.sum(QuizResult.score), 0),
                         func.coalesce(func.sum(QuizResult.total), 0))
        .select_from(QuizResult).join(User, User.id == QuizResult.student_id)
        .group_by(User.class_name).all()
    )
    quizzes = {c: (n, s, t) for c, n, s, t in quiz_rows}
    doubts = dict(
        db.session.query(User.class_name, func.count(DoubtLog.id))
        .select_from(DoubtLog).join(User, User.id == DoubtLog.student_id)
        .group_by(User.class_name).all()
    )
    docs = dict(
        db.session.query(Resource.class_name, func.count(Resource.id))
        .group_by(Resource.class_name).all()
    )

    classes = []
    for c in VALID_CLASSES:
        n, s, t = quizzes.get(c, (0, 0, 0))
        classes.append({"name": c, "students": students.get(c, 0), "quizzes": n,
                        "avg": _pct(s, t), "doubts": doubts.get(c, 0), "docs": docs.get(c, 0)})

    chapter_rows = (
        db.session.query(QuizResult.subject, QuizResult.chapter, func.count(QuizResult.id),
                         func.sum(QuizResult.score), func.sum(QuizResult.total))
        .group_by(QuizResult.subject, QuizResult.chapter).all()
    )
    by_subject = {}
    weak = []
    for subject, chapter, n, s, t in chapter_rows:
        s, t = s or 0, t or 0
        acc = by_subject.setdefault(subject or "-", [0, 0])
        acc[0] += s
        acc[1] += t
        weak.append({"subject": subject or "-", "chapter": chapter or "-", "attempts": n, "avg": _pct(s, t)})
    weak.sort(key=lambda r: (r["avg"], -r["attempts"]))
    subjects = [{"name": k, "avg": _pct(v[0], v[1])} for k, v in sorted(by_subject.items())]

    top = (User.query.filter_by(role="student", active=True)
           .order_by(User.total_stars.desc()).limit(5).all())
    recent = (
        db.session.query(DoubtLog, User)
        .join(User, User.id == DoubtLog.student_id)
        .order_by(DoubtLog.asked_at.desc()).limit(8).all()
    )
    return render_template("teacher/analytics.html", classes=classes, subjects=subjects,
                           weak=weak[:5], top=top, recent=recent)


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