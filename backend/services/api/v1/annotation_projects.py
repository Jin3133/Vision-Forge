"""Vision Forge 与 Label Studio 的标注项目编排 API。"""
import json
import shutil
import hmac
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.config import settings
from core.database import get_db
from core.label_studio_service import (
    LabelStudioIntegrationError,
    build_classification_tasks,
    classification_label_config,
    get_label_studio_client,
    label_studio_training_path,
    materialize_classification_export,
)
from services.api.v1.datasets import serialize_version
from services.biz_logic.auth import get_current_user
from services.models.dataset import AnnotationProject, DatasetResource, DatasetVersion
from services.models.user import User

router = APIRouter(prefix="/api/v1/annotation-projects", tags=["annotation-projects"])


class CreateAnnotationProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_version_id: str
    title: str = Field(min_length=1, max_length=255)


def _project_url(project_id: int) -> str:
    return f"{settings.LABEL_STUDIO_PUBLIC_URL.rstrip('/')}/projects/{project_id}/data"


def _serialize(row: AnnotationProject) -> dict:
    return {
        "id": row.id, "dataset_id": row.dataset_id, "source_version_id": row.source_version_id,
        "label_studio_project_id": row.label_studio_project_id, "title": row.title,
        "task_type": row.task_type, "status": row.status, "task_count": row.task_count,
        "completed_count": row.completed_count, "latest_synced_version_id": row.latest_synced_version_id,
        "label_studio_url": _project_url(row.label_studio_project_id),
        "last_synced_at": row.last_synced_at.isoformat() if row.last_synced_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _owned_project(db: Session, project_id: str, user_id: int) -> AnnotationProject:
    row = db.get(AnnotationProject, project_id)
    if not row or row.owner_user_id != user_id:
        raise HTTPException(status_code=404, detail="标注项目不存在")
    return row


@router.post("", status_code=201)
def create_annotation_project(
    payload: CreateAnnotationProjectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    version = db.get(DatasetVersion, payload.source_version_id)
    resource = db.get(DatasetResource, version.dataset_id) if version else None
    if not version or version.status != "READY" or not resource or resource.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="可标注的数据集版本不存在")
    if version.task_type != "image_classification" or not version.training_dir:
        raise HTTPException(status_code=422, detail="当前阶段只支持图像分类数据集标注。")
    existing = db.query(AnnotationProject).filter(
        AnnotationProject.owner_user_id == current_user.id,
        AnnotationProject.source_version_id == version.id,
    ).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "ANNOTATION_PROJECT_EXISTS",
                "message": "该数据版本已有标注项目，请直接继续标注。",
                "annotation_project_id": existing.id,
            },
        )

    class_names = json.loads(version.class_names_json or "[]")
    try:
        tasks = build_classification_tasks(Path(version.root_dir), Path(version.training_dir))
        client = get_label_studio_client()
        external_id = client.create_project(payload.title, classification_label_config(class_names))
        try:
            client.create_local_storage(external_id, label_studio_training_path(Path(version.training_dir)))
            client.import_tasks(external_id, tasks)
        except Exception:
            try:
                client.delete_project(external_id)
            except Exception:
                pass
            raise
    except LabelStudioIntegrationError as error:
        raise HTTPException(status_code=503, detail={"error_code": "LABEL_STUDIO_UNAVAILABLE", "message": str(error)}) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail={"error_code": "LABEL_STUDIO_REQUEST_FAILED", "message": str(error)}) from error

    row = AnnotationProject(
        id=f"ann_{uuid4().hex}", owner_user_id=current_user.id, dataset_id=version.dataset_id,
        source_version_id=version.id, label_studio_project_id=external_id, title=payload.title,
        task_type=version.task_type, status="READY", task_count=len(tasks),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"status": "success", "data": _serialize(row)}


@router.get("")
def list_annotation_projects(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(AnnotationProject).filter(AnnotationProject.owner_user_id == current_user.id).order_by(AnnotationProject.created_at.desc()).all()
    return {"status": "success", "data": [_serialize(row) for row in rows]}


@router.get("/{project_id}")
def get_annotation_project(project_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"status": "success", "data": _serialize(_owned_project(db, project_id, current_user.id))}


@router.post("/{project_id}/sync", status_code=201)
def sync_annotation_project(
    project_id: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _owned_project(db, project_id, current_user.id)
    source = db.get(DatasetVersion, row.source_version_id)
    if not source or source.status != "READY" or not source.training_dir:
        raise HTTPException(status_code=409, detail="源数据版本当前不可用")

    version_id = f"dsv_{uuid4().hex}"
    destination = Path(settings.DATASET_STORAGE_ROOT).resolve() / row.dataset_id / version_id
    destination.mkdir(parents=True, exist_ok=False)
    try:
        exported = get_label_studio_client().export_json(row.label_studio_project_id)
        result = materialize_classification_export(
            exported, Path(source.training_dir), destination, json.loads(source.class_names_json or "[]")
        )
    except LabelStudioIntegrationError as error:
        shutil.rmtree(destination, ignore_errors=True)
        raise HTTPException(status_code=422, detail={"error_code": "ANNOTATION_SYNC_REJECTED", "message": str(error)}) from error
    except Exception as error:
        shutil.rmtree(destination, ignore_errors=True)
        raise HTTPException(status_code=502, detail={"error_code": "LABEL_STUDIO_REQUEST_FAILED", "message": str(error)}) from error

    existing_version = db.query(DatasetVersion).filter(
        DatasetVersion.dataset_id == row.dataset_id,
        DatasetVersion.parent_version_id == source.id,
        DatasetVersion.source_format == "label_studio_json",
        DatasetVersion.content_hash == result["content_hash"],
        DatasetVersion.status == "READY",
    ).first()
    if existing_version:
        shutil.rmtree(destination, ignore_errors=True)
        row.status, row.completed_count = "SYNCED", result["completed_count"]
        row.latest_synced_version_id = existing_version.id
        row.last_synced_at = datetime.now(timezone.utc)
        db.commit()
        response.status_code = 200
        return {
            "status": "success",
            "data": {"project": _serialize(row), "version": serialize_version(existing_version), "created": False},
        }

    version_number = (db.query(DatasetVersion).filter(DatasetVersion.dataset_id == row.dataset_id).count() + 1)
    version = DatasetVersion(
        id=version_id, dataset_id=row.dataset_id, parent_version_id=source.id,
        version_number=version_number, status="READY", source_format="label_studio_json",
        internal_format="datumaro", task_type="image_classification", content_hash=result["content_hash"],
        root_dir=str(destination), training_dir=result["training_dir"],
        class_names_json=json.dumps(result["class_names"], ensure_ascii=False),
        subset_stats_json=json.dumps(result["subset_stats"], ensure_ascii=False),
        quality_report_json=json.dumps(result["quality_report"], ensure_ascii=False),
    )
    now = datetime.now(timezone.utc)
    row.status, row.completed_count = "SYNCED", result["completed_count"]
    row.latest_synced_version_id, row.last_synced_at = version.id, now
    db.add(version)
    db.commit()
    db.refresh(version)
    return {"status": "success", "data": {"project": _serialize(row), "version": serialize_version(version), "created": True}}


@router.post("/webhook/events", status_code=202)
async def label_studio_webhook(
    request: Request,
    x_vision_forge_webhook_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    expected = settings.LABEL_STUDIO_WEBHOOK_SECRET
    supplied = x_vision_forge_webhook_secret or ""
    if not expected or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Webhook 凭据无效")
    payload = await request.json()
    project_value = payload.get("project") or payload.get("task", {}).get("project")
    external_id = project_value.get("id") if isinstance(project_value, dict) else project_value
    event = str(payload.get("action") or "")
    if external_id and event.startswith("ANNOTATION_"):
        row = db.query(AnnotationProject).filter(AnnotationProject.label_studio_project_id == int(external_id)).first()
        if row:
            row.status = "DIRTY"
            db.commit()
    # Webhook 只标记状态，耗时导出由用户显式同步，避免拖慢 Label Studio。
    return {"status": "accepted"}
