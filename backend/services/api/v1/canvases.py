"""画布预编译 API。"""
from typing import Any, Dict
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.canvas_compiler import CanvasGraph, CompileError, TrainingParams, compile_canvas
from core.pytorch_project_generator import generate_pytorch_project
from services.data_services.dataset_registry import get_dataset_version
from core.database import get_db
from fastapi import Depends
from sqlalchemy.orm import Session
from services.biz_logic.auth import get_optional_current_user
from services.models.user import User

router = APIRouter(prefix="/api/v1/canvases", tags=["canvases"])


class CompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canvas: CanvasGraph
    training: TrainingParams = Field(default_factory=TrainingParams)


@router.post("/compile")
def compile_canvas_endpoint(body: Dict[str, Any], db: Session = Depends(get_db), current_user: User | None = Depends(get_optional_current_user)):
    trace_id = f"trc_{uuid4().hex}"
    try:
        request = CompileRequest.model_validate(body)
    except ValidationError as validation_error:
        canvas = body.get("canvas", {}) if isinstance(body, dict) else {}
        code = "UNSUPPORTED_SCHEMA_VERSION" if canvas.get("schema_version") != "canvas.v1" else "SCHEMA_VALIDATION_ERROR"
        error = CompileError(code, "画布请求不符合 CanvasGraph v1 契约。", {"errors": validation_error.errors(include_url=False)})
        return _error_response(error, trace_id)
    dataset = get_dataset_version(request.canvas.dataset_version_id, db, current_user.id if current_user else None)
    if dataset is None:
        error = CompileError("DATASET_VERSION_NOT_FOUND", "找不到指定的数据集版本。", {"dataset_version_id": request.canvas.dataset_version_id})
        return _error_response(error, trace_id)
    try:
        data = compile_canvas(request.canvas, request.training, dataset)
        data["generated_project"] = generate_pytorch_project(data["experiment_spec"])
        return {"status": "success", "data": {"valid": True, **data}, "trace_id": trace_id}
    except CompileError as error:
        return _error_response(error, trace_id)


def _error_response(error: CompileError, trace_id: str) -> JSONResponse:
    return JSONResponse(status_code=422, content={"status": "error", "error_code": error.error_code, "message": error.message, "details": error.details, "trace_id": trace_id})
