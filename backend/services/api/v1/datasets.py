"""安全数据集上传、版本查询与 Datumaro 格式转换 API。"""
import json
import shutil
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from core.config import settings
from core.database import get_db
from core.dataset_service import DatasetImportError, convert_canonical_dataset, directory_sha256, import_dataset_archive
from services.biz_logic.auth import get_current_user
from services.models.dataset import DatasetResource, DatasetVersion
from services.models.user import User

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])


class ConvertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_format: str


def serialize_version(row: DatasetVersion):
    return {
        "id": row.id, "dataset_id": row.dataset_id, "parent_version_id": row.parent_version_id,
        "version_number": row.version_number, "status": row.status,
        "source_format": row.source_format, "internal_format": row.internal_format,
        "task_type": row.task_type, "content_hash": row.content_hash,
        "class_names": json.loads(row.class_names_json or "[]"),
        "subset_stats": json.loads(row.subset_stats_json or "{}"),
        "quality_report": json.loads(row.quality_report_json or "{}"),
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/upload", status_code=201)
def upload_dataset(
    name: str = Form(min_length=1, max_length=255),
    source_format: Optional[str] = Form(default=None),
    archive: UploadFile = File(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not archive.filename or not archive.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=422, detail="只接受 ZIP 数据集归档。")
    dataset_id, version_id = f"dset_{uuid4().hex}", f"dsv_{uuid4().hex}"
    storage_root = Path(settings.DATASET_STORAGE_ROOT).resolve()
    version_root = (storage_root / dataset_id / version_id).resolve()
    if storage_root not in version_root.parents:
        raise HTTPException(status_code=500, detail="数据集目录解析失败")
    version_root.mkdir(parents=True, exist_ok=False)
    upload_path = version_root / "upload.zip"
    size = 0
    with upload_path.open("wb") as output:
        while chunk := archive.file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.DATASET_MAX_UPLOAD_MB * 1024 * 1024:
                output.close()
                upload_path.unlink(missing_ok=True)
                shutil.rmtree(version_root, ignore_errors=True)
                raise HTTPException(status_code=413, detail="上传文件超过服务端大小限制。")
            output.write(chunk)

    resource = DatasetResource(id=dataset_id, owner_user_id=current_user.id, name=name)
    version = DatasetVersion(id=version_id, dataset_id=dataset_id, version_number=1, status="PROCESSING", root_dir=str(version_root))
    db.add_all([resource, version])
    db.commit()
    try:
        imported = import_dataset_archive(upload_path, version_root, source_format)
        version.status = "READY"
        version.source_format = imported["source_format"]
        version.task_type = imported["task_type"]
        version.content_hash = directory_sha256(version_root / "canonical")
        version.training_dir = imported["training_dir"]
        version.class_names_json = json.dumps(imported["class_names"], ensure_ascii=False)
        version.subset_stats_json = json.dumps(imported["subset_stats"], ensure_ascii=False)
        version.quality_report_json = json.dumps(imported["quality_report"], ensure_ascii=False)
    except DatasetImportError as error:
        version.status, version.error_message = "REJECTED", str(error)
        db.commit()
        shutil.rmtree(version_root, ignore_errors=True)
        raise HTTPException(status_code=422, detail={"error_code": "DATASET_IMPORT_REJECTED", "message": str(error), "dataset_version_id": version_id}) from error
    finally:
        upload_path.unlink(missing_ok=True)
    db.commit()
    db.refresh(version)
    return {"status": "success", "data": {"dataset": {"id": resource.id, "name": resource.name}, "version": serialize_version(version)}}


@router.get("")
def list_datasets(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resources = db.query(DatasetResource).filter(DatasetResource.owner_user_id == current_user.id).order_by(DatasetResource.created_at.desc()).all()
    data = []
    for resource in resources:
        versions = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == resource.id).order_by(DatasetVersion.version_number.desc()).all()
        data.append({"id": resource.id, "name": resource.name, "versions": [serialize_version(row) for row in versions]})
    return {"status": "success", "data": data}


@router.get("/versions/{version_id}")
def get_dataset_version(version_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    version = db.get(DatasetVersion, version_id)
    resource = db.get(DatasetResource, version.dataset_id) if version else None
    if not version or not resource or resource.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="数据集版本不存在")
    return {"status": "success", "data": serialize_version(version)}


@router.post("/versions/{version_id}/convert", status_code=201)
def convert_dataset(version_id: str, request: ConvertRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    source = db.get(DatasetVersion, version_id)
    resource = db.get(DatasetResource, source.dataset_id) if source else None
    if not source or source.status != "READY" or not resource or resource.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="可转换的数据集版本不存在")
    version_number = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == source.dataset_id).count() + 1
    converted_id = f"dsv_{uuid4().hex}"
    destination = Path(settings.DATASET_STORAGE_ROOT).resolve() / source.dataset_id / converted_id
    destination.mkdir(parents=True, exist_ok=False)
    try:
        content_hash = convert_canonical_dataset(Path(source.root_dir), destination, request.target_format)
    except Exception as error:
        shutil.rmtree(destination, ignore_errors=True)
        raise HTTPException(status_code=422, detail={"error_code": "DATASET_CONVERSION_FAILED", "message": str(error)}) from error
    version = DatasetVersion(
        id=converted_id, dataset_id=source.dataset_id, parent_version_id=source.id,
        version_number=version_number, status="READY", source_format=source.internal_format,
        internal_format=request.target_format, task_type=source.task_type, content_hash=content_hash,
        root_dir=str(destination), class_names_json=source.class_names_json,
        subset_stats_json=source.subset_stats_json, quality_report_json=source.quality_report_json,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return {"status": "success", "data": serialize_version(version)}
