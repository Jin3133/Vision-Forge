"""带乐观锁的账号画布持久化，草稿不要求满足训练拓扑。"""
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from core.database import get_db
from services.biz_logic.auth import get_current_user
from services.models.user import User
from services.models.canvas_workspace import CanvasWorkspace

router = APIRouter(prefix="/api/v1/canvases/workspace", tags=["canvases"])


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=120)
    savedAt: str = Field(max_length=80)
    reason: str = Field(default="manual", max_length=30)
    name: str = Field(default="", max_length=200)
    nodes: list[dict] = Field(max_length=1000)
    edges: list[dict] = Field(max_length=3000)
    nodeCount: int = Field(ge=0)
    edgeCount: int = Field(ge=0)
    datasetVersion: str = Field(default="dsv_builtin_cifar10", max_length=120)


class WorkspacePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    draft: Snapshot | None = None
    versions: list[Snapshot] = Field(default_factory=list, max_length=20)
    savedModels: list[Snapshot] = Field(default_factory=list, max_length=50)


@router.get("")
def read_workspace(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(CanvasWorkspace, user.id)
    return {**json.loads(row.state_json), "revision": row.revision} if row else {
        "revision": 0, "draft": None, "versions": [], "savedModels": []}


@router.put("")
def save_workspace(payload: WorkspacePayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    encoded = json.dumps(payload.model_dump(exclude={"revision"}), ensure_ascii=False)
    if len(encoded.encode("utf-8")) > 5_000_000:
        raise HTTPException(413, "画布工作区过大，请删除不需要的历史版本或画布")
    if payload.revision == 0:
        db.add(CanvasWorkspace(owner_user_id=user.id, revision=1, state_json=encoded))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "画布已在其他页面更新，请重新加载后再保存")
    else:
        changed = db.query(CanvasWorkspace).filter(
            CanvasWorkspace.owner_user_id == user.id,
            CanvasWorkspace.revision == payload.revision,
        ).update({"state_json": encoded, "revision": payload.revision + 1})
        if not changed:
            db.rollback()
            raise HTTPException(409, "画布已在其他页面更新，请重新加载后再保存")
        db.commit()
    return {**json.loads(encoded), "revision": payload.revision + 1}
