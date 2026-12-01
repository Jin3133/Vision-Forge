"""实验创建、查询和取消 API。"""
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.canvas_compiler import CanvasGraph, CompileError, TrainingParams, compile_canvas
from core.config import settings
from core.database import get_db
from core.training_manager import training_manager
from services.biz_logic.auth import get_current_user
from services.data_services.dataset_registry import get_dataset_version
from services.models.experiment import Experiment
from services.models.user import User
from services.biz_logic.notifications import create_notification

router = APIRouter(prefix="/api/v1/experiments", tags=["experiments"])


class CreateExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="图像分类实验", min_length=1, max_length=255)
    canvas: CanvasGraph
    training: TrainingParams = Field(default_factory=TrainingParams)


def serialize_experiment(row: Experiment, include_spec: bool = False):
    data = {
        "id": row.id, "title": row.title, "task_type": row.task_type,
        "state": row.status, "progress": row.progress,
        "canvas_id": row.canvas_id, "canvas_revision": row.canvas_revision,
        "dataset_version_id": row.dataset_version_id, "config_hash": row.config_hash,
        "mlflow_run_id": row.mlflow_run_id,
        "mlflow_url": f"{settings.MLFLOW_UI_URL.rstrip('/')}/#/experiments/{row.mlflow_experiment_id}/runs/{row.mlflow_run_id}" if row.mlflow_run_id and row.mlflow_experiment_id else None,
        "cancel_requested": row.cancel_requested,
        "error": None if not row.error_code else {"code": row.error_code, "message": row.error_message},
        "metrics": json.loads(row.metrics_json) if row.metrics_json else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }
    if include_spec:
        data["experiment_spec"] = json.loads(row.experiment_spec_json)
    return data


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_experiment(request: CreateExperimentRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    dataset = get_dataset_version(request.canvas.dataset_version_id, db, current_user.id)
    if dataset is None:
        raise HTTPException(status_code=422, detail={"error_code": "DATASET_VERSION_NOT_FOUND", "message": "找不到指定的数据集版本。"})
    try:
        compiled = compile_canvas(request.canvas, request.training, dataset)
    except CompileError as error:
        raise HTTPException(status_code=422, detail={"error_code": error.error_code, "message": error.message, "details": error.details}) from error

    experiment_id = f"exp_{uuid4().hex}"
    artifact_root = Path(settings.EXPERIMENT_ARTIFACT_ROOT).resolve()
    artifact_dir = (artifact_root / experiment_id).resolve()
    if artifact_root not in artifact_dir.parents:
        raise HTTPException(status_code=500, detail="实验目录解析失败")
    for child in ("config", "dataset", "model", "reports", "logs"):
        (artifact_dir / child).mkdir(parents=True, exist_ok=True)
    spec = compiled["experiment_spec"]
    canvas_snapshot = request.canvas.model_dump()
    (artifact_dir / "config" / "experiment_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (artifact_dir / "config" / "canvas_snapshot.json").write_text(json.dumps(canvas_snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    (artifact_dir / "dataset" / "summary.json").write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")

    row = Experiment(
        id=experiment_id, owner_user_id=current_user.id, title=request.title,
        task_type=spec["task"], status="QUEUED", canvas_id=request.canvas.canvas_id,
        canvas_revision=request.canvas.canvas_revision, dataset_version_id=request.canvas.dataset_version_id,
        config_hash=spec["config_hash"], experiment_spec_json=json.dumps(spec, ensure_ascii=False),
        canvas_snapshot_json=json.dumps(canvas_snapshot, ensure_ascii=False), artifact_dir=str(artifact_dir),
    )
    db.add(row)
    db.commit()
    training_manager.submit(experiment_id)
    return {"status": "success", "data": {"experiment_id": experiment_id, "state": "QUEUED", "status_url": f"/api/v1/experiments/{experiment_id}"}}


@router.get("")
def list_experiments(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Experiment).filter(Experiment.owner_user_id == current_user.id).order_by(Experiment.created_at.desc()).limit(100).all()
    return {"status": "success", "data": [serialize_experiment(row) for row in rows]}


@router.get("/compare")
def compare_experiments(ids: str = Query(min_length=1), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    experiment_ids = list(dict.fromkeys(item.strip() for item in ids.split(",") if item.strip()))
    if not 2 <= len(experiment_ids) <= 10:
        raise HTTPException(status_code=422, detail="请选择 2 到 10 个实验进行比较")
    rows = db.query(Experiment).filter(Experiment.id.in_(experiment_ids), Experiment.owner_user_id == current_user.id).all()
    if len(rows) != len(experiment_ids):
        raise HTTPException(status_code=404, detail="部分实验不存在或无权访问")
    by_id = {row.id: row for row in rows}
    return {"status": "success", "data": [serialize_experiment(by_id[item], include_spec=True) for item in experiment_ids]}


@router.get("/{experiment_id}")
def get_experiment(experiment_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Experiment, experiment_id)
    if not row or row.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="实验不存在")
    return {"status": "success", "data": serialize_experiment(row, include_spec=True)}


@router.post("/{experiment_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
def cancel_experiment(experiment_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Experiment, experiment_id)
    if not row or row.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="实验不存在")
    if row.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        return {"status": "success", "data": serialize_experiment(row)}
    row.cancel_requested = True
    if row.status == "QUEUED":
        row.status, row.finished_at = "CANCELLED", datetime.now(timezone.utc)
    else:
        row.status = "CANCELLING"
    db.commit()
    training_manager.cancel(row.id, row.artifact_dir)
    db.refresh(row)
    if row.status == "CANCELLED":
        create_notification(db, current_user.id, "experiment", "实验已取消", f"“{row.title}”已停止。", {"link": "/canvas?tab=record", "experimentId": row.id})
    return {"status": "success", "data": serialize_experiment(row)}
