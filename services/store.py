from models import ChatMessage, db


def get_chat(user_id, limit=20):
    """Last `limit` messages, oldest first."""
    if not isinstance(user_id, int):
        return []
    limit = max(1, min(int(limit or 20), 100))
    rows = (
        ChatMessage.query
        .filter_by(user_id=user_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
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