"""当前账号的学习目标、主线阶段和知识地图。"""

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.database import get_db
from services.biz_logic.auth import get_current_user
from services.models.learning_state import LearningState
from services.models.user import User


router = APIRouter(prefix="/api/learning-state", tags=["learning-state"])


class LearningStatePayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    stagesVersion: int = Field(default=2, ge=1, le=100)
    onboarded: bool = False
    goal: str = Field(default="", max_length=200)
    mainStages: list[dict] = Field(default_factory=list, max_length=20)


@router.get("")
def read_learning_state(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(LearningState).filter(LearningState.owner_user_id == current_user.id).first()
    return {"state": json.loads(row.state_json) if row else None, "updated_at": row.updated_at.isoformat() if row else None}


@router.put("")
def save_learning_state(payload: LearningStatePayload, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = payload.model_dump()
    encoded = json.dumps(data, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > 256_000:
        raise HTTPException(status_code=413, detail="学习状态过大")
    row = db.query(LearningState).filter(LearningState.owner_user_id == current_user.id).first()
    if row:
        row.state_json = encoded
    else:
        row = LearningState(owner_user_id=current_user.id, state_json=encoded)
        db.add(row)
    db.commit()
    db.refresh(row)
    return {"state": data, "updated_at": row.updated_at.isoformat()}
