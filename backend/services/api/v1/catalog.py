"""公开的节点能力与受控 GitHub 模型目录。"""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from core.model_catalog import get_model, get_model_catalog_payload
from core.node_catalog import get_catalog_payload

router = APIRouter(prefix="/api/v1", tags=["catalog"])


@router.get("/node-catalog")
def get_public_node_catalog():
    """返回教学节点及当前 MVP 的真实执行能力。"""
    return get_catalog_payload()


@router.get("/model-catalog")
def get_public_model_catalog(
    task_type: Optional[str] = Query(default=None),
    runtime_status: Optional[str] = Query(default=None, pattern="^(verified|catalog_only)$"),
):
    """返回经过审核的 GitHub 模型来源；不会拉取或执行仓库。"""
    return get_model_catalog_payload(task_type=task_type, runtime_status=runtime_status)


@router.get("/model-catalog/{model_id}")
def get_public_model(model_id: str):
    model = get_model(model_id)
    if not model:
        raise HTTPException(status_code=404, detail="模型目录中不存在该条目")
    return {"schema_version": "model-catalog.v1", "model": model}

