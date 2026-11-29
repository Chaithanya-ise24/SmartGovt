import json
from datetime import datetime, timedelta

from models import db, ActiveQuiz, ChatMessage


def save_quiz(student_id, subject, chapter, questions):
    """Keeps one active quiz per student (replaces any older one)."""
    ActiveQuiz.query.filter_by(student_id=student_id).delete()
    db.session.add(ActiveQuiz(student_id=student_id, subject=subject, chapter=chapter,
                              payload=json.dumps(questions, ensure_ascii=False)))
    db.session.commit()


def pop_quiz(student_id, max_age_minutes=30):
    """Returns {subject, chapter, questions} or None. The row is ALWAYS deleted (one-time use)."""
    row = ActiveQuiz.query.filter_by(student_id=student_id).first()
    if row is None:
        return None
    data = {"subject": row.subject, "chapter": row.chapter,
            "questions": json.loads(row.payload)}
    created = row.created_at
    db.session.delete(row)
    db.session.commit()
    if created and datetime.utcnow() - created > timedelta(minutes=max_age_minutes):
        return None
    return data


def add_chat(student_id, role, content):
    db.session.add(ChatMessage(student_id=student_id, role=role, content=content))
    db.session.commit()


def get_chat(student_id, limit=20):
    """Last `limit` messages, oldest first, as [{"role", "content"}]."""
    rows = (ChatMessage.query.filter_by(student_id=student_id)
            .order_by(ChatMessage.id.desc()).limit(limit).all())
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


def clear_chat(student_id):
    ChatMessage.query.filter_by(student_id=student_id).delete()
    db.session.commit()