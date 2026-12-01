"""账号隔离的通知中心 API。"""
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from services.biz_logic.auth import get_current_user
from services.models.notification import Notification
from services.models.user import User

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
VALID_CATEGORIES = {"study", "ai", "experiment", "system", "resource"}


def serialize(row: Notification):
    return {
        "id": row.id, "category": row.category, "title": row.title,
        "description": row.description, "createdAt": row.created_at.isoformat(),
        "read": row.is_read, "meta": json.loads(row.meta_json or "{}"),
    }


@router.get("")
def list_notifications(category: str | None = Query(default=None), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if category and category not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail="未知通知分类")
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    query = db.query(Notification).filter(Notification.owner_user_id == current_user.id, Notification.created_at >= cutoff)
    if category:
        query = query.filter(Notification.category == category)
    rows = query.order_by(Notification.created_at.desc()).limit(200).all()
    return {"code": 0, "data": [serialize(row) for row in rows]}


@router.post("/{notification_id}/read")
def mark_read(notification_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Notification, notification_id)
    if not row or row.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="通知不存在")
    row.is_read = True
    db.commit()
    return {"code": 0, "data": {"id": row.id, "read": True}}


class ReadAllRequest(BaseModel):
    category: str | None = None


@router.post("/read-all")
def mark_all_read(body: ReadAllRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Notification).filter(Notification.owner_user_id == current_user.id, Notification.is_read.is_(False))
    if body.category:
        if body.category not in VALID_CATEGORIES:
            raise HTTPException(status_code=422, detail="未知通知分类")
        query = query.filter(Notification.category == body.category)
    changed = query.update({Notification.is_read: True}, synchronize_session=False)
    db.commit()
    return {"code": 0, "data": {"updated": changed}}


@router.delete("/{notification_id}")
def delete_notification(notification_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Notification, notification_id)
    if not row or row.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="通知不存在")
    db.delete(row)
    db.commit()
    return {"code": 0, "data": {"id": notification_id, "removed": True}}

