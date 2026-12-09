from datetime import timedelta
from flask import Blueprint, render_template, request

from auth_utils import admin_required
from models import DoubtLog, Resource, User, db

bp = Blueprint("oversight", __name__)

VALID_CLASSES = ("5", "6", "7")
IST_OFFSET = timedelta(hours=5, minutes=30)


def _format_ist(dt):
    if not dt:
        return "-"
    return (dt + IST_OFFSET).strftime("%d %b %Y, %I:%M %p")


@bp.route("/admin/content", endpoint="content")
@admin_required
def content_oversight():
    raw_class = request.args.get("class", "").strip()
    selected_class = raw_class if raw_class in VALID_CLASSES else ""

    # 1. All Resources joined with uploader User (outerjoin so deleted/missing uploader still shows)
    res_query = (
        db.session.query(Resource, User.name.label("uploader_name"))
        .outerjoin(User, Resource.uploaded_by == User.id)
    )
    if selected_class:
        res_query = res_query.filter(Resource.class_name == selected_class)

    res_rows = res_query.order_by(Resource.uploaded_at.desc(), Resource.id.desc()).all()
    resources = [
        {
            "id": res.id,
            "title": res.title,
            "class_name": res.class_name,
            "category": res.category,
            "subject": res.subject or "-",
            "uploader_name": uploader_name or "Unknown",
            "uploaded_at_ist": _format_ist(res.uploaded_at),
        }
        for res, uploader_name in res_rows
    ]

    # 2. Latest 50 DoubtLog rows joined with student User
    doubt_query = (
        db.session.query(
            DoubtLog,
            User.name.label("student_name"),
            User.class_name.label("student_class"),
        )
        .outerjoin(User, DoubtLog.student_id == User.id)
    )
    if selected_class:
        doubt_query = doubt_query.filter(User.class_name == selected_class)

    doubt_rows = (
        doubt_query.order_by(DoubtLog.asked_at.desc(), DoubtLog.id.desc())
        .limit(50)
        .all()
    )
    doubts = [
        {
            "id": doubt.id,
            "student_name": student_name or "Unknown",
            "class_name": student_class or "-",
            "subject": doubt.subject or "General",
            "topic": doubt.topic or "-",
            "question": doubt.question or "",
            "asked_at_ist": _format_ist(doubt.asked_at),
        }
        for doubt, student_name, student_class in doubt_rows
    ]

    return render_template(
        "admin/content.html",
        resources=resources,
        doubts=doubts,
        selected_class=selected_class,
        valid_classes=VALID_CLASSES,
    )