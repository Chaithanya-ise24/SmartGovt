import logging
import os
import re
from datetime import datetime

from flask import current_app
from sqlalchemy import func

from pypdf import PdfReader

from models import db, Resource, ResourceChunk


logger = logging.getLogger(__name__)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what",
    "when", "where", "which", "who", "why", "with", "please", "tell", "me"
}


def chunk_text(text, page, size=800, overlap=100):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return chunks


def _garbled(text):
    if not text:
        return True
    allowed = sum(
        1 for char in text
        if char.isalpha() or char.isdigit() or "\u0C80" <= char <= "\u0CFF"
    )
    return allowed < 20 or allowed / max(1, len(text)) < 0.30


def index_resource(resource_id):
    resource = None
    try:
        resource = db.session.get(Resource, resource_id)
        if resource is None:
            logger.error("RAG resource not found: resource_id=%s", resource_id)
            return 0

        filename = resource.file_path
        upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
        pdf_path = os.path.realpath(os.path.join(upload_root, filename or ""))
        if (not filename or os.path.basename(filename) != filename
                or os.path.commonpath((upload_root, pdf_path)) != upload_root
                or not os.path.isfile(pdf_path)):
            logger.error("RAG PDF missing or invalid: resource_id=%s", resource_id)
            _record_index_failure(resource, "PDF file is missing or invalid.")
            return 0

        reader = PdfReader(pdf_path)
        extracted_chunks = []

        for page_number, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:
                logger.exception("RAG page extraction failed: resource_id=%s page=%s", resource_id, page_number)
                continue
            if _garbled(text):
                continue
            for chunk in chunk_text(text, page_number):
                if chunk.strip():
                    extracted_chunks.append(ResourceChunk(
                        resource_id=resource_id,
                        class_name=resource.class_name,
                        subject=resource.subject,
                        page=page_number,
                        text=chunk
                    ))

        if not extracted_chunks:
            logger.warning("RAG extracted no readable text: resource_id=%s", resource_id)
            _record_index_failure(
                resource,
                "No readable text was extracted. Scanned PDFs require OCR before indexing."
            )
            return 0

        ResourceChunk.query.filter_by(resource_id=resource_id).delete(
            synchronize_session=False
        )
        db.session.add_all(extracted_chunks)
        resource.index_status = "indexed"
        resource.index_error = None
        resource.indexed_at = datetime.utcnow()
        db.session.commit()
        logger.info(
            "RAG indexing completed: resource_id=%s chunks=%s",
            resource_id,
            len(extracted_chunks)
        )
        return len(extracted_chunks)
    except Exception:
        db.session.rollback()
        logger.exception("RAG indexing failed: resource_id=%s", resource_id)
        if resource is not None:
            try:
                _record_index_failure(resource, "PDF text could not be indexed.")
            except Exception:
                db.session.rollback()
                logger.exception("Could not save RAG failure status: resource_id=%s", resource_id)
        return 0


def _record_index_failure(resource, message):
    ResourceChunk.query.filter_by(resource_id=resource.id).delete(
        synchronize_session=False
    )
    resource.index_status = "failed"
    resource.index_error = message
    resource.indexed_at = None
    db.session.commit()


def _keywords(query):
    if not isinstance(query, str):
        return set()
    words = re.findall(r"[a-zA-Z0-9\u0C80-\u0CFF]+", query.casefold())
    keywords = set()
    for word in words:
        if word not in STOPWORDS and len(word) > 1:
            keywords.add(word)
    return keywords


def retrieve(class_name, subject, query, k=3):
    try:
        keywords = _keywords(query)
        if not keywords:
            return ""
        rows = ResourceChunk.query.filter_by(class_name=str(class_name)).all()
        if subject:
            subject_fold = str(subject).strip().casefold()
            rows = [
                row for row in rows
                if row.subject and row.subject.strip().casefold() == subject_fold
            ]

        scored = []
        for row in rows:
            text_fold = row.text.casefold()
            score = sum(text_fold.count(keyword) for keyword in keywords)
            if score > 0:
                scored.append((score, row.page, row.text))

        scored.sort(key=lambda item: (-item[0], item[1]))
        if not scored or scored[0][0] <= 0:
            return ""

        context = ""
        limit = max(1, min(int(k or 3), 10))
        for _, _, text in scored[:limit]:
            if len(context) + len(text) + 1 > 3000:
                remaining = 3000 - len(context)
                if remaining > 0:
                    context += ("\n" if context else "") + text[:remaining].rstrip()
                break
            context += ("\n" if context else "") + text
        return context[:3000].strip()
    except Exception:
        logger.exception("RAG retrieval failed")
        return ""


def retrieve_resource_chunks(resource_id, class_name, subject, chapter=None, query=None, k=8):
    """Return ranked, source-attributed chunks from one textbook in one class."""
    try:
        textbook = Resource.query.filter_by(
            id=resource_id,
            class_name=str(class_name),
            category="Textbook",
        ).first()
        if textbook is None or not textbook.subject:
            return []
        if textbook.subject.strip().casefold() != str(subject or "").strip().casefold():
            return []
        if chapter and (
            (textbook.chapter or "").strip().casefold()
            != str(chapter).strip().casefold()
        ):
            return []

        rows = (
            db.session.query(ResourceChunk)
            .filter(
                ResourceChunk.resource_id == textbook.id,
                ResourceChunk.class_name == str(class_name),
                func.lower(func.trim(ResourceChunk.subject))
                == textbook.subject.strip().casefold(),
            )
            .all()
        )
        if not rows:
            return []

        keywords = _keywords(query)
        scored = []
        for row in rows:
            folded = row.text.casefold()
            score = sum(folded.count(keyword) for keyword in keywords)
            scored.append((score, row.page, row))
        if keywords and any(score for score, _, _ in scored):
            scored = [entry for entry in scored if entry[0] > 0]
        scored.sort(key=lambda entry: (-entry[0], entry[1], entry[2].id))

        limit = max(1, min(int(k or 8), 20))
        return [
            {
                "resource_id": textbook.id,
                "title": textbook.title,
                "subject": textbook.subject,
                "chapter": textbook.chapter,
                "page": row.page,
                "text": row.text,
            }
            for _, _, row in scored[:limit]
        ]
    except Exception:
        logger.exception(
            "Textbook retrieval failed: resource_id=%s class=%s subject=%s",
            resource_id,
            class_name,
            subject
        )
        return []
