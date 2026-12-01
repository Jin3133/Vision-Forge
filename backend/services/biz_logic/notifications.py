import json
from uuid import uuid4

from sqlalchemy.orm import Session

from services.models.notification import Notification


def create_notification(db: Session, owner_user_id: int, category: str, title: str, description: str = "", meta: dict | None = None) -> Notification:
    row = Notification(
        id=f"ntf_{uuid4().hex}", owner_user_id=owner_user_id, category=category,
        title=title, description=description, meta_json=json.dumps(meta or {}, ensure_ascii=False),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row

