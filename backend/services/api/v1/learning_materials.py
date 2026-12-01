"""
学习讲义 CRUD API
"""
import json
import asyncio
import threading
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

from core.database import SessionLocal
from core.state import state_manager
from core.logger import logger
from services.models.learning_material import LearningMaterial
from agents.generator_agent import GeneratorAgent, LEARNING_RESOURCE_TYPES, RESOURCE_TYPES
from core.resource_generation import run_resource_generation
from services.biz_logic.auth import get_current_user
from services.models.user import User

router = APIRouter(prefix="/api/learning-materials", tags=["learning-materials"])

# 懒加载 Generator
_generator: Optional[GeneratorAgent] = None


def _get_generator() -> GeneratorAgent:
    global _generator
    if _generator is None:
        _generator = GeneratorAgent()
    return _generator


# ============ Pydantic Schemas ============

class GenerateRequest(BaseModel):
    session_id: str
    title: Optional[str] = None
    material_types: Optional[List[str]] = None  # 可选，不传则只生成讲义


class GenerateBatchRequest(BaseModel):
    session_id: str
    material_types: Optional[List[str]] = None  # 不传则生成全部 6 种


class GenerateFromLearningRequest(BaseModel):
    session_id: str
    material_types: List[str]
    topic: Optional[str] = None
    focus: Optional[str] = None


class MaterialItem(BaseModel):
    id: int
    session_id: str
    title: str
    material_type: str
    task_type: Optional[str] = None
    created_at: str


class MaterialDetail(BaseModel):
    id: int
    session_id: str
    title: str
    material_type: str
    content_html: str
    task_type: Optional[str] = None
    created_at: str


# ============ API 端点 ============

def _owned_state(session_id: str, current_user: User):
    state = state_manager.get_existing_state(session_id)
    if not state or state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="当前学习会话不存在")
    return state


def _validate_learning_request(req: GenerateFromLearningRequest, current_user: User):
    requested = list(dict.fromkeys(req.material_types))
    if not requested or len(requested) > 3:
        raise HTTPException(status_code=400, detail="请选择 1-3 种资源")
    unsupported = [item for item in requested if item not in LEARNING_RESOURCE_TYPES]
    if unsupported:
        raise HTTPException(status_code=400, detail=f"暂不支持这些资源类型: {', '.join(unsupported)}")

    state = _owned_state(req.session_id, current_user)
    has_student_dialogue = any(
        item.get("role") == "user" and str(item.get("text", "")).strip()
        for item in state.conversation_messages
    )
    has_scenario = bool((state.learner_profile or {}).get("scenario_learning"))
    if not has_student_dialogue and not has_scenario:
        raise HTTPException(status_code=400, detail="当前会话还没有学习问题，请先回到智能对话提出问题或进入学习情景")
    if not state.learning_context:
        from core.learning_context import refresh_learning_context
        refresh_learning_context(req.session_id)
        state = state_manager.get_state(req.session_id)
    topic = (req.topic or state.learning_context.get("topic") or "计算机视觉学习").strip()
    return requested, state, topic


def _persist_learning_pack(req: GenerateFromLearningRequest, state, topic: str, result: dict) -> dict:
    generated = []
    db = SessionLocal()
    try:
        for material_type, content in result["materials"].items():
            if not content:
                raise RuntimeError(f"{material_type}生成内容为空")
            title = f"{topic[:40]} · {material_type}"
            material = LearningMaterial(
                session_id=req.session_id,
                title=title,
                material_type=material_type,
                content_html=content,
                sandbox_config_json=json.dumps({
                    "source": "learning_context",
                    "learning_context": state.learning_context,
                    "focus": req.focus or "",
                    "architect_plan": result.get("plan", {}),
                    "evaluator_review": result.get("review", {}),
                    "revision_count": result.get("revision_count", 0),
                }, ensure_ascii=False),
                task_type=topic[:50],
            )
            db.add(material)
            db.flush()
            generated.append({
                "id": material.id,
                "title": material.title,
                "material_type": material.material_type,
                "content": content,
            })
        db.commit()
        return {
            "materials": generated,
            "count": len(generated),
            "plan": result.get("plan", {}),
            "review": result.get("review", {}),
            "revision_count": result.get("revision_count", 0),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/generate-from-learning")
def generate_from_learning(req: GenerateFromLearningRequest, current_user: User = Depends(get_current_user)):
    """同步兼容接口；实际执行完整四智能体资源流水线。"""
    requested, state, topic = _validate_learning_request(req, current_user)
    try:
        result = run_resource_generation(req.session_id, requested, topic, req.focus or "")
        data = _persist_learning_pack(req, state, topic, result)
        return {"status": "success", "data": data}
    except Exception as exc:
        logger.error(f"[LearningMaterials] 四智能体资源生成失败: {exc}")
        raise HTTPException(status_code=502, detail=f"资源生成失败: {str(exc)}")


@router.post("/generate-from-learning-stream")
async def generate_from_learning_stream(req: GenerateFromLearningRequest, current_user: User = Depends(get_current_user)):
    """SSE 实时返回四个智能体的真实运行阶段与最终资源。"""
    requested, state, topic = _validate_learning_request(req, current_user)

    async def event_generator():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def emit(event: dict):
            asyncio.run_coroutine_threadsafe(queue.put(event), loop)

        def worker():
            try:
                result = run_resource_generation(req.session_id, requested, topic, req.focus or "", on_event=emit)
                data = _persist_learning_pack(req, state, topic, result)
                emit({"event": "done", "data": data})
            except Exception as exc:
                logger.error(f"[LearningMaterials] 流式资源生成失败: {exc}")
                emit({"event": "error", "message": str(exc), "agent": "system"})

        threading.Thread(target=worker, daemon=True).start()
        while True:
            event = await queue.get()
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event.get("event") in {"done", "error"}:
                break

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })

@router.post("/generate")
def generate_material(req: GenerateRequest, current_user: User = Depends(get_current_user)):
    """根据已有 session 的沙盒配置和评估结果，生成学习讲义并存入数据库。"""
    session_id = req.session_id

    # 1. 读取会话状态
    state = _owned_state(session_id, current_user)
    if not state or not state.user_intent:
        raise HTTPException(status_code=404, detail="会话不存在或无有效意图")

    sandbox_config = getattr(state, "sandbox_config", None)
    if not sandbox_config or not getattr(sandbox_config, "nodes", []):
        raise HTTPException(status_code=400, detail="会话尚无沙盒配置，请先完成架构规划")

    evaluation = getattr(state, "evaluation_results", {}) or {}
    if not evaluation.get("report"):
        raise HTTPException(status_code=400, detail="会话尚无评估报告，请先完成架构评估")

    logger.info(f"[LearningMaterials] 为 session={session_id} 生成材料...")

    # 2. 调用 Generator
    try:
        generator = _get_generator()
        material_types = req.material_types or ["讲义"]

        if len(material_types) == 1 and material_types[0] == "讲义":
            # 单讲义走原有快速通道
            delta = generator.run(state)
            html_content = delta.get("evaluation_results", {}).get("final_report_html", "")
        else:
            # 多类型批量生成
            delta = generator.run_multi(state, material_types)
            html_content = delta.get("generated_materials", {}).get("讲义", "")
        if not html_content:
            raise HTTPException(status_code=500, detail="讲义生成失败：内容为空")
    except Exception as e:
        logger.error(f"[LearningMaterials] 生成失败: {e}")
        raise HTTPException(status_code=500, detail=f"讲义生成失败: {str(e)}")

    # 3. 构建标题
    task_type = getattr(sandbox_config, "task_type", "") or ""
    title = req.title or f"{task_type} 学习讲义"

    # 4. 存入数据库
    db = SessionLocal()
    try:
        config_json = json.dumps(
            sandbox_config.model_dump() if hasattr(sandbox_config, "model_dump") else {},
            ensure_ascii=False
        )
        material = LearningMaterial(
            session_id=session_id,
            title=title,
            material_type="讲义",
            content_html=html_content,
            sandbox_config_json=config_json,
            task_type=task_type,
        )
        db.add(material)
        db.commit()
        db.refresh(material)

        logger.info(f"[LearningMaterials] 讲义已保存 id={material.id}")
        return {
            "status": "success",
            "data": {
                "id": material.id,
                "title": material.title,
                "material_type": material.material_type,
                "task_type": material.task_type,
                "created_at": material.created_at.isoformat() if material.created_at else "",
            }
        }
    except Exception as e:
        db.rollback()
        logger.error(f"[LearningMaterials] 数据库写入失败: {e}")
        raise HTTPException(status_code=500, detail=f"存储失败: {str(e)}")
    finally:
        db.close()


@router.get("")
def list_materials(session_id: Optional[str] = None, material_type: Optional[str] = None, current_user: User = Depends(get_current_user)):
    """获取材料列表，可按 session_id 和 material_type 过滤。"""
    db = SessionLocal()
    try:
        owned_session_ids = [item.session_id for item in state_manager.list_conversations(current_user.username)]
        query = db.query(LearningMaterial).filter(LearningMaterial.session_id.in_(owned_session_ids)).order_by(LearningMaterial.created_at.desc())
        if session_id:
            query = query.filter(LearningMaterial.session_id == session_id)
        if material_type:
            query = query.filter(LearningMaterial.material_type == material_type)

        rows = query.all()
        items = [
            MaterialItem(
                id=r.id,
                session_id=r.session_id,
                title=r.title,
                material_type=r.material_type,
                task_type=r.task_type,
                created_at=r.created_at.isoformat() if r.created_at else "",
            )
            for r in rows
        ]
        return {"status": "success", "data": {"total": len(items), "items": [it.model_dump() for it in items]}}
    finally:
        db.close()


@router.post("/generate-batch")
def generate_materials_batch(req: GenerateBatchRequest, current_user: User = Depends(get_current_user)):
    """批量生成多种学习材料（讲义/思维导图/练习题/PPT大纲/拓展阅读/实操案例）。"""
    session_id = req.session_id
    material_types = req.material_types or RESOURCE_TYPES

    state = _owned_state(session_id, current_user)
    if not state or not state.user_intent:
        raise HTTPException(status_code=404, detail="会话不存在或无有效意图")

    sandbox_config = getattr(state, "sandbox_config", None)
    if not sandbox_config or not getattr(sandbox_config, "nodes", []):
        raise HTTPException(status_code=400, detail="会话尚无沙盒配置")

    logger.info(f"[LearningMaterials] 批量生成 material_types={material_types}")

    try:
        generator = _get_generator()
        delta = generator.run_multi(state, material_types)
        materials = delta.get("generated_materials", {})
    except Exception as e:
        logger.error(f"[LearningMaterials] 批量生成失败: {e}")
        raise HTTPException(status_code=500, detail=f"批量生成失败: {str(e)}")

    db = SessionLocal()
    try:
        results = []
        sc = getattr(sandbox_config, "model_dump", None)
        config_json = json.dumps(sc() if sc else {}, ensure_ascii=False)
        task_type = getattr(sandbox_config, "task_type", "") or ""

        for mt, content in materials.items():
            if not content:
                continue
            material = LearningMaterial(
                session_id=session_id,
                title=f"{task_type} {mt}" if task_type else mt,
                material_type=mt,
                content_html=content,
                sandbox_config_json=config_json,
                task_type=task_type,
            )
            db.add(material)
            db.flush()
            results.append({
                "id": material.id,
                "title": material.title,
                "material_type": material.material_type,
            })

        db.commit()
        logger.info(f"[LearningMaterials] 批量生成完成: {len(results)} 条")
        return {"status": "success", "data": {"materials": results, "count": len(results)}}
    except Exception as e:
        db.rollback()
        logger.error(f"[LearningMaterials] 批量写入失败: {e}")
        raise HTTPException(status_code=500, detail=f"存储失败: {str(e)}")
    finally:
        db.close()


@router.get("/{material_id}")
def get_material(material_id: int, current_user: User = Depends(get_current_user)):
    """获取单条讲义完整内容。"""
    db = SessionLocal()
    try:
        row = db.query(LearningMaterial).filter(LearningMaterial.id == material_id).first()
        if not row:
            raise HTTPException(status_code=404, detail="讲义不存在")
        _owned_state(row.session_id, current_user)

        return {
            "status": "success",
            "data": MaterialDetail(
                id=row.id,
                session_id=row.session_id,
                title=row.title,
                material_type=row.material_type,
                content_html=row.content_html,
                task_type=row.task_type,
                created_at=row.created_at.isoformat() if row.created_at else "",
            ).model_dump()
        }
    finally:
        db.close()


@router.delete("/{material_id}")
def delete_material(material_id: int, current_user: User = Depends(get_current_user)):
    """删除指定讲义。"""
    db = SessionLocal()
    try:
        row = db.query(LearningMaterial).filter(LearningMaterial.id == material_id).first()
        if not row:
            raise HTTPException(status_code=404, detail="讲义不存在")
        _owned_state(row.session_id, current_user)
        db.delete(row)
        db.commit()
        return {"status": "success", "message": f"讲义 {material_id} 已删除"}
    finally:
        db.close()
