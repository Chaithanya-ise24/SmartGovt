from flask import Blueprint, render_template, request
from models import DoubtLog, Resource, User, db
from auth_utils import admin_required

bp = Blueprint("oversight", __name__)

VALID_CLASSES = {"5", "6", "7"}


@bp.route("/admin/content", endpoint="content")
@admin_required
def content_oversight():
    selected_class = (request.args.get("class") or "").strip()
    if selected_class not in VALID_CLASSES:
        selected_class = ""

    # 1. All Resources joined with uploader User (left outer join in case uploader was deleted)
    res_query = (
        db.session.query(Resource, User.name)
        .outerjoin(User, Resource.uploaded_by == User.id)
    )
    if selected_class:
        res_query = res_query.filter(Resource.class_name == selected_class)

    resource_rows = res_query.order_by(Resource.uploaded_at.desc()).all()
    resources = [
        {
            "id": res.id,
            "title": res.title,
            "category": res.category,
            "class_name": res.class_name,
            "subject": res.subject,
            "uploaded_at": res.uploaded_at,
            "uploader_name": uploader_name or "Deleted user",
        }
        for res, uploader_name in resource_rows
    ]

    # 2. Latest 50 DoubtLog rows joined with student User
    doubt_query = (
        db.session.query(DoubtLog, User.name, User.class_name)
        .outerjoin(User, DoubtLog.student_id == User.id)
    )
    if selected_class:
        doubt_query = doubt_query.filter(User.class_name == selected_class)

    doubt_rows = doubt_query.order_by(DoubtLog.asked_at.desc()).limit(50).all()
    doubts = [
        {
            "id": log.id,
            "student_name": student_name or "Unknown student",
            "class_name": student_class or "-",
            "subject": log.subject or "General",
            "topic": log.topic or "—",
            "question": log.question or "",
            "asked_at": log.asked_at,
        }
        for log, student_name, student_class in doubt_rows
    ]

    return render_template(
        "admin/content.html",
        resources=resources,
        doubts=doubts,
        selected_class=selected_class,
    )