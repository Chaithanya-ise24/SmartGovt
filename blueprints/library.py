import os
import secrets
import warnings
from pathlib import Path

from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, abort, send_file, current_app, g)
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.utils import secure_filename
from pypdf import PdfReader

from models import db, Resource, ResourceChunk
from auth_utils import login_required, teacher_required
from services.rag import index_resource

bp = Blueprint("library", __name__)

VALID_CLASSES = {"5", "6", "7"}
VALID_CATEGORIES = {"Textbook", "Notes", "Worksheet"}
VALID_COVERS = {
    ".jpg": ("JPEG", ".jpg"),
    ".jpeg": ("JPEG", ".jpg"),
    ".png": ("PNG", ".png"),
    ".webp": ("WEBP", ".webp"),
}
PDF_MAGIC = b"%PDF-"
MAX_COVER_BYTES = 5 * 1024 * 1024
MAX_DESCRIPTION_LENGTH = 2000
MAX_CHAPTER_LENGTH = 150


def _is_real_pdf(file):
    """Validate the extension, signature, and basic PDF structure."""
    if not file or not file.filename:
        return False
    if Path(secure_filename(file.filename)).suffix.lower() != ".pdf":
        return False
    head = file.read(5)
    file.seek(0)
    if head != PDF_MAGIC:
        return False
    try:
        reader = PdfReader(file.stream, strict=False)
        if not reader.pages:
            return False
    except Exception as exc:
        current_app.logger.info(
            "Rejected unreadable PDF upload: exception_class=%s",
            type(exc).__name__
        )
        return False
    finally:
        file.seek(0)
    return True


def _visible(resource):
    """Can the current user open this resource?"""
    return g.user.role != "student" or resource.class_name == g.user.class_name


<<<<<<< HEAD
def _resource_disk_path(resource):
    """Resolve the absolute path of an uploaded resource on disk."""
    upload_dir = os.path.abspath(current_app.config["UPLOAD_FOLDER"])
    return os.path.join(upload_dir, resource.file_path)
=======
def _managed_by_current_user(resource):
    return g.user.role == "admin" or resource.uploaded_by == g.user.id
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711


def _load(resource_id):
    resource = db.get_or_404(Resource, resource_id)
    if not _visible(resource):
        abort(403)
    return resource


def _stored_file_path(folder, filename):
    """Resolve a generated upload name without permitting path traversal."""
    if not filename or secure_filename(filename) != filename:
        return None
    root = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(root, filename))
    if os.path.commonpath((root, path)) != root:
        return None
    return path


def _pdf_path(resource):
    return _stored_file_path(current_app.config["UPLOAD_FOLDER"], resource.file_path)


def _cover_path(resource):
    return _stored_file_path(
        current_app.config["COVER_UPLOAD_FOLDER"], resource.cover_path
    )


def _search_resources(query):
    search = request.args.get("q", "").strip()[:100]
    class_name = request.args.get("class_name", "").strip()
    subject = request.args.get("subject", "").strip()[:50]
    category = request.args.get("category", "").strip()

    if g.user.role == "student":
        query = query.filter_by(class_name=g.user.class_name)
    elif class_name in VALID_CLASSES:
        query = query.filter_by(class_name=class_name)
    else:
        class_name = ""

    if subject:
        query = query.filter(Resource.subject == subject)
    if category in VALID_CATEGORIES:
        query = query.filter(Resource.category == category)
    else:
        category = ""
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.filter(
            or_(
                Resource.title.ilike("%" + escaped + "%", escape="\\"),
                Resource.chapter.ilike("%" + escaped + "%", escape="\\"),
            )
        )

    resources = query.order_by(Resource.uploaded_at.desc(), Resource.id.desc()).all()
    # Do not show students actions that point to a missing PDF.
    if g.user.role == "student":
        resources = [
            resource for resource in resources
            if _pdf_path(resource) and os.path.isfile(_pdf_path(resource))
        ]
    subjects = [
        row[0] for row in (
            db.session.query(Resource.subject)
            .filter(Resource.subject.isnot(None), Resource.subject != "")
            .distinct()
            .order_by(Resource.subject)
            .all()
        )
    ]
    if g.user.role == "student":
        subjects = [
            row[0] for row in (
                db.session.query(Resource.subject)
                .filter(
                    Resource.class_name == g.user.class_name,
                    Resource.subject.isnot(None),
                    Resource.subject != "",
                )
                .distinct()
                .order_by(Resource.subject)
                .all()
            )
        ]
    pdf_ids = {
        resource.id for resource in resources
        if _pdf_path(resource) and os.path.isfile(_pdf_path(resource))
    }
    cover_ids = {
        resource.id for resource in resources
        if resource.cover_path and _cover_path(resource)
        and os.path.isfile(_cover_path(resource))
    }
    return resources, subjects, pdf_ids, cover_ids, {
        "q": search,
        "class_name": class_name,
        "subject": subject,
        "category": category,
    }


def _resource_form_values():
    return {
        "title": request.form.get("title", "").strip(),
        "category": request.form.get("category", "").strip(),
        "class_name": request.form.get("class_name", "").strip(),
        "subject": request.form.get("subject", "").strip(),
        "chapter": request.form.get("chapter", "").strip(),
        "description": request.form.get("description", "").strip(),
    }


def _validate_values(values):
    if not values["title"]:
        return "Title is required."
    if len(values["title"]) > 200:
        return "Title must be 200 characters or fewer."
    if values["category"] not in VALID_CATEGORIES:
        return "Choose a resource type: Textbook, Notes or Worksheet."
    if values["class_name"] not in VALID_CLASSES:
        return "Choose a class (5, 6 or 7)."
    if values["category"] == "Textbook" and not values["subject"]:
        return "Subject is required for a textbook."
    if len(values["subject"]) > 50:
        return "Subject must be 50 characters or fewer."
    if len(values["chapter"]) > MAX_CHAPTER_LENGTH:
        return "Chapter must be 150 characters or fewer."
    if len(values["description"]) > MAX_DESCRIPTION_LENGTH:
        return "Description must be 2,000 characters or fewer."
    return None


def _save_cover(file):
    """Validate and re-encode a cover image, dropping unneeded metadata."""
    if not file or not file.filename:
        return None, None
    extension = Path(secure_filename(file.filename)).suffix.lower()
    if extension not in VALID_COVERS:
        return None, "Cover must be a JPG, PNG or WebP image."
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size <= 0 or size > MAX_COVER_BYTES:
        return None, "Cover image must be smaller than 5 MB."

    expected_format, saved_extension = VALID_COVERS[extension]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file.stream) as image:
                if image.format != expected_format:
                    return None, "The cover image content does not match its file type."
                if image.width * image.height > 20_000_000:
                    return None, "Cover image dimensions are too large."
                image.verify()
        file.stream.seek(0)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file.stream) as image:
                image.load()
                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                elif expected_format == "JPEG" and image.mode == "RGBA":
                    image = image.convert("RGB")
                filename = secrets.token_hex(16) + saved_extension
                folder = current_app.config["COVER_UPLOAD_FOLDER"]
                os.makedirs(folder, exist_ok=True)
                image.save(_stored_file_path(folder, filename), format=expected_format)
                return filename, None
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        return None, "Please upload a valid JPG, PNG or WebP cover image."


def _remove_file(path):
    if path and os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            current_app.logger.exception("Could not remove Library upload: %s", path)
            return False
    return True


# ------------------------------------------------------------------ student
@bp.route("/library")
@login_required
def library():
    if g.user.role != "student":
        return redirect(url_for("library.documents"))
    resources, subjects, pdf_ids, cover_ids, filters = _search_resources(Resource.query)
    chunk_counts = dict(
        db.session.query(ResourceChunk.resource_id, func.count(ResourceChunk.id))
        .filter(ResourceChunk.class_name == g.user.class_name)
        .group_by(ResourceChunk.resource_id)
        .all()
    )
    return render_template(
        "student/library.html",
        resources=resources,
        subjects=subjects,
        pdf_ids=pdf_ids,
        cover_ids=cover_ids,
        filters=filters,
        categories=sorted(VALID_CATEGORIES),
        chunk_counts=chunk_counts,
    )


@bp.route("/library/view/<int:resource_id>")
@login_required
def view_resource(resource_id):
    resource = _load(resource_id)
<<<<<<< HEAD
    file_missing = not os.path.isfile(_resource_disk_path(resource))
    if file_missing:
        flash("This PDF file is missing on the server. Please ask a teacher to re-upload it.", "error")
    return render_template("library_view.html", resource=resource, file_missing=file_missing)
=======
    path = _pdf_path(resource)
    if not path or not os.path.isfile(path):
        abort(404)
    cover_path = _cover_path(resource)
    return render_template(
        "library_view.html",
        resource=resource,
        cover_available=bool(cover_path and os.path.isfile(cover_path)),
    )
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711


@bp.route("/library/file/<int:resource_id>")
@login_required
def file_resource(resource_id):
    """Streams the PDF for the viewer iframe (inline, not a download)."""
    resource = _load(resource_id)
<<<<<<< HEAD
    path = _resource_disk_path(resource)
    if not os.path.isfile(path):
=======
    path = _pdf_path(resource)
    if not path or not os.path.isfile(path):
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
        abort(404)
    resp = send_file(path, mimetype="application/pdf", as_attachment=False)
    resp.headers["Content-Disposition"] = "inline"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/library/cover/<int:resource_id>")
@login_required
def cover_resource(resource_id):
    resource = _load(resource_id)
    path = _cover_path(resource)
    if not path or not os.path.isfile(path):
        abort(404)
    response = send_file(path, as_attachment=False, conditional=True)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.route("/library/download/<int:resource_id>")
@login_required
def download_resource(resource_id):
    resource = _load(resource_id)
<<<<<<< HEAD
    path = _resource_disk_path(resource)
    if not os.path.isfile(path):
        flash("PDF file not found on the server.", "error")
        return redirect(url_for("library.view_resource", resource_id=resource_id))
=======
    path = _pdf_path(resource)
    if not path or not os.path.isfile(path):
        abort(404)
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
    name = secure_filename(resource.title) or "document"
    response = send_file(path, mimetype="application/pdf", as_attachment=True,
                         download_name=f"{name}.pdf")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# --------------------------------------------------- teacher / admin documents
@bp.route("/library/documents")
@teacher_required
def documents():
    resources, subjects, pdf_ids, cover_ids, filters = _search_resources(Resource.query)
    chunk_counts = dict(
        db.session.query(ResourceChunk.resource_id, func.count(ResourceChunk.id))
        .group_by(ResourceChunk.resource_id)
        .all()
    )
    return render_template(
        "teacher/documents.html",
        resources=resources,
        subjects=subjects,
        pdf_ids=pdf_ids,
        cover_ids=cover_ids,
        filters=filters,
        categories=sorted(VALID_CATEGORIES),
        can_manage_any=g.user.role == "admin",
        chunk_counts=chunk_counts,
    )


@bp.route("/library/upload", methods=["POST"])
@teacher_required
def upload_resource():
    values = _resource_form_values()
    file = request.files.get("pdf_file")
    error = _validate_values(values)
    if error:
        flash(error, "error")
    elif not _is_real_pdf(file):
        flash("Please upload a real PDF file.", "error")
    else:
<<<<<<< HEAD
        filename = secrets.token_hex(16) + ".pdf"
        upload_dir = os.path.abspath(current_app.config["UPLOAD_FOLDER"])
=======
        cover_filename, cover_error = _save_cover(request.files.get("cover_file"))
        if cover_error:
            flash(cover_error, "error")
            return redirect(url_for("library.documents"))

        filename = secrets.token_hex(16) + ".pdf"
        upload_dir = current_app.config["UPLOAD_FOLDER"]
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
        os.makedirs(upload_dir, exist_ok=True)
        resource = None
        try:
            file.save(_stored_file_path(upload_dir, filename))
            resource = Resource(
                title=values["title"],
                category=values["category"],
                class_name=values["class_name"],
                subject=values["subject"] or None,
                chapter=values["chapter"] or None,
                description=values["description"] or None,
                file_path=filename,
                cover_path=cover_filename,
                uploaded_by=g.user.id,
            )
            db.session.add(resource)
            db.session.commit()
        except (OSError, SQLAlchemyError):
            db.session.rollback()
            _remove_file(_stored_file_path(upload_dir, filename))
            if cover_filename:
                _remove_file(_stored_file_path(
                    current_app.config["COVER_UPLOAD_FOLDER"], cover_filename
                ))
            current_app.logger.exception("Library upload failed")
            flash("The resource could not be uploaded. Please try again.", "error")
            return redirect(url_for("library.documents"))
        indexed_chunks = index_resource(resource.id)
        if indexed_chunks:
            flash(
                f"Uploaded “{values['title']}” and indexed {indexed_chunks} text chunks.",
                "success"
            )
        else:
            flash(
                f"Uploaded “{values['title']}”, but no readable PDF text was indexed. "
                "Scanned PDFs need OCR before flashcards or quizzes can be generated.",
                "warning"
            )
    return redirect(url_for("library.documents"))

<<<<<<< HEAD
        db.session.add(Resource(title=title[:200], category=category,
                                class_name=class_name,
                                subject=subject[:50] or None,
                                file_path=filename, uploaded_by=g.user.id))
        db.session.commit()
        flash("Document uploaded successfully.", "success")

=======

@bp.route("/library/edit/<int:resource_id>", methods=["GET", "POST"])
@teacher_required
def edit_resource(resource_id):
    resource = db.get_or_404(Resource, resource_id)
    if not _managed_by_current_user(resource):
        abort(403)

    if request.method == "POST":
        values = _resource_form_values()
        pdf_file = request.files.get("pdf_file")
        cover_file = request.files.get("cover_file")
        remove_cover = request.form.get("remove_cover") == "1"
        error = _validate_values(values)

        if error:
            flash(error, "error")
        elif pdf_file and pdf_file.filename and not _is_real_pdf(pdf_file):
            flash("Please upload a real PDF file.", "error")
        elif remove_cover and cover_file and cover_file.filename:
            flash("Choose a new cover or remove the current cover, not both.", "error")
        else:
            new_pdf = None
            new_cover = None
            if cover_file and cover_file.filename:
                new_cover, error = _save_cover(cover_file)
            if error:
                flash(error, "error")
            else:
                old_pdf = _pdf_path(resource)
                old_cover = _cover_path(resource)
                reindex = any((
                    pdf_file and pdf_file.filename,
                    values["class_name"] != resource.class_name,
                    values["subject"] != (resource.subject or ""),
                    values["chapter"] != (resource.chapter or ""),
                ))
                try:
                    if pdf_file and pdf_file.filename:
                        new_pdf = secrets.token_hex(16) + ".pdf"
                        os.makedirs(current_app.config["UPLOAD_FOLDER"], exist_ok=True)
                        pdf_file.save(_pdf_path_from_name(new_pdf))

                    resource.title = values["title"]
                    resource.category = values["category"]
                    resource.class_name = values["class_name"]
                    resource.subject = values["subject"] or None
                    resource.chapter = values["chapter"] or None
                    resource.description = values["description"] or None
                    if new_pdf:
                        resource.file_path = new_pdf
                    if new_cover:
                        resource.cover_path = new_cover
                    elif remove_cover:
                        resource.cover_path = None
                    db.session.commit()
                except (OSError, SQLAlchemyError):
                    db.session.rollback()
                    if new_pdf:
                        _remove_file(_pdf_path_from_name(new_pdf))
                    if new_cover:
                        _remove_file(_stored_file_path(
                            current_app.config["COVER_UPLOAD_FOLDER"], new_cover
                        ))
                    current_app.logger.exception("Library resource update failed")
                    flash("The resource could not be saved. Please try again.", "error")
                else:
                    if new_pdf:
                        _remove_file(old_pdf)
                    if new_cover or remove_cover:
                        _remove_file(old_cover)
                    if reindex:
                        indexed_chunks = index_resource(resource.id)
                        if indexed_chunks:
                            flash(
                                f"Resource updated and indexed {indexed_chunks} text chunks.",
                                "success"
                            )
                        else:
                            flash(
                                "Resource updated, but no readable PDF text was indexed.",
                                "warning"
                            )
                    else:
                        flash("Resource updated.", "success")
                    return redirect(url_for("library.documents"))

    cover_path = _cover_path(resource)
    return render_template(
        "teacher/resource_edit.html",
        resource=resource,
        cover_available=bool(cover_path and os.path.isfile(cover_path)),
    )


def _pdf_path_from_name(filename):
    return _stored_file_path(current_app.config["UPLOAD_FOLDER"], filename)


@bp.route("/library/reindex/<int:resource_id>", methods=["POST"])
@teacher_required
def reindex_resource(resource_id):
    resource = db.get_or_404(Resource, resource_id)
    if not _managed_by_current_user(resource):
        abort(403)

    indexed_chunks = index_resource(resource.id)
    if indexed_chunks:
        flash(f"Textbook indexed successfully ({indexed_chunks} text chunks).", "success")
    else:
        flash(
            resource.index_error or "No readable PDF text was indexed.",
            "error"
        )
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
    return redirect(url_for("library.documents"))


@bp.route("/library/delete/<int:resource_id>", methods=["POST"])
@teacher_required
def delete_resource(resource_id):
    resource = db.get_or_404(Resource, resource_id)
<<<<<<< HEAD
    if g.user.role != "admin" and resource.uploaded_by != g.user.id:
        abort(403)

    path = _resource_disk_path(resource)
    if os.path.isfile(path):
        os.remove(path)

    db.session.delete(resource)
    db.session.commit()
    flash("Document deleted.", "success")

    next_url = (request.form.get("next") or "").strip()
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
=======
    if not _managed_by_current_user(resource):
        abort(403)
    pdf_path = _pdf_path(resource)
    cover_path = _cover_path(resource)
    ResourceChunk.query.filter_by(resource_id=resource.id).delete()
    db.session.delete(resource)
    db.session.commit()
    removed_pdf = _remove_file(pdf_path)
    removed_cover = _remove_file(cover_path)
    if removed_pdf and removed_cover:
        flash("Resource deleted.", "success")
    else:
        flash("Resource record deleted, but an uploaded file could not be removed. Contact an administrator.", "warning")
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
    return redirect(url_for("library.documents"))