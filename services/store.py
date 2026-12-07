<<<<<<< HEAD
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
=======
from models import ChatMessage, db


def get_chat(user_id, limit=20):
    if not isinstance(user_id, int):
        return []
    limit = max(1, min(int(limit or 20), 100))
    rows = (
        ChatMessage.query
        .filter_by(user_id=user_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .limit(limit)
        .all()
    )
    return [{"role": row.role, "content": row.content} for row in rows]


def add_chat(user_id, role, content):
    if not isinstance(user_id, int):
        return None
    if role not in ("user", "assistant"):
        return None
    content = str(content or "").strip()
    if not content:
        return None
    row = ChatMessage(user_id=user_id, role=role, content=content[:10000])
    db.session.add(row)
    db.session.commit()
    return {"role": row.role, "content": row.content}


def clear_chat(user_id):
    if not isinstance(user_id, int):
        return 0
    deleted = ChatMessage.query.filter_by(user_id=user_id).delete()
    db.session.commit()
    return deleted
>>>>>>> 6884cca4ffd0f8cdf254d11b0ebde1a700969711
