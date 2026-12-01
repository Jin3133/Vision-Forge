import sys
import json
import asyncio
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from typing import Dict, Any, List, Optional

# 强行把当前 backend 目录加入 Python 搜索路径
current_dir = Path(__file__).resolve().parent
sys.path.append(str(current_dir))

from main_workflow import dispatch_agent
from core.node_catalog import NODE_CATALOG, NAME_TO_TYPE, is_valid_node
from core.config import settings
from core.logger import logger
from core.intent_classifier import classify_intent
from core.database import engine, Base
from agents.base_agent import AgentBase
from agents.chat_agent import ChatAgent
from core.state import TaskState
from services.api.v1.learning_materials import router as learning_materials_router
from services.api.v1.user import router as user_router
from services.api.v1.admin import router as admin_router
from services.api.v1.catalog import router as catalog_router
from services.api.v1.canvases import router as canvases_router
from services.api.v1.canvas_workspace import router as canvas_workspace_router
from services.api.v1.experiments import router as experiments_router
from services.api.v1.datasets import router as datasets_router
from services.api.v1.annotation_projects import router as annotation_projects_router
from services.api.v1.scenario_learning import router as scenario_learning_router
from services.api.v1.conversations import router as conversations_router
from services.api.v1.learner_profile import router as learner_profile_router
from services.api.v1.notifications import router as notifications_router
from services.api.v1.learning_state import router as learning_state_router
from services.api.v1.learning_journeys import router as learning_journeys_router
from services.biz_logic.auth import get_optional_current_user, get_current_user
from services.models.learning_material import LearningMaterial  # 确保 Base.metadata 注册该表
from services.models.user import User, ensure_user_schema  # 确保 Base.metadata 注册用户表
from services.models.module_usage_logs import AgentUsageLog  # 确保 Base.metadata 注册日志表
from services.models.experiment import Experiment, ensure_experiment_schema  # 确保 Base.metadata 注册实验表
from services.models.dataset import AnnotationProject, DatasetResource, DatasetVersion  # 确保 Base.metadata 注册数据集表
from services.models.notification import Notification  # 确保 Base.metadata 注册通知表
from services.models.learning_state import LearningState  # 确保 Base.metadata 注册学习状态表

@asynccontextmanager
async def lifespan(_app: FastAPI):
    on_startup()
    yield


# 初始化 FastAPI 应用
app = FastAPI(
    title="Vision-Forge API",
    description="视觉大模型多智能体教研平台",
    lifespan=lifespan,
)

# 配置跨域资源共享 (CORS)。携带凭据时不能使用通配符来源。
_cors_origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态文件目录（构建后自动检测）
import os as _os
from fastapi.staticfiles import StaticFiles
_static_dir = _os.environ.get("FRONTEND_STATIC_DIR", str(current_dir / "static"))
_has_static = _os.path.isdir(_static_dir) and _os.path.isfile(_os.path.join(_static_dir, "index.html"))
if _has_static:
    logger.info(f"✅ 前端静态文件托管: {_static_dir}")

# 注册学习讲义 API 路由
app.include_router(learning_materials_router)

# 注册用户管理 API 路由（登录/注册/角色管理）
app.include_router(user_router, prefix="/api/users")
app.include_router(admin_router)
app.include_router(catalog_router)
app.include_router(canvases_router)
app.include_router(canvas_workspace_router)
app.include_router(experiments_router)
app.include_router(datasets_router)
app.include_router(annotation_projects_router)
app.include_router(scenario_learning_router)
app.include_router(conversations_router)
app.include_router(learner_profile_router)
app.include_router(notifications_router)
app.include_router(learning_state_router)
app.include_router(learning_journeys_router)

# 启动时自动建表 + 创建默认管理员账号
def on_startup():
    Base.metadata.create_all(bind=engine)
    ensure_user_schema(engine)
    ensure_experiment_schema(engine)
    logger.info("✅ 数据库表已就绪")
    from core.training_manager import recover_interrupted_experiments
    recover_interrupted_experiments()

    # 仅在显式配置凭据时创建管理员，避免部署固定弱口令。
    from services.models.user import User
    from services.biz_logic.auth import hash_password
    from core.database import SessionLocal
    db = SessionLocal()
    try:
        admin_username = settings.DEFAULT_ADMIN_USERNAME.strip()
        admin_password = settings.DEFAULT_ADMIN_PASSWORD
        if not admin_username or not admin_password:
            logger.info("🔐 未配置 DEFAULT_ADMIN_USERNAME/DEFAULT_ADMIN_PASSWORD，跳过默认管理员创建")
            return
        admin = db.query(User).filter(User.username == admin_username).first()
        if not admin:
            admin_user = User(
                username=admin_username,
                password=hash_password(admin_password),
                name="系统管理员",
                role="admin",
                class_name="",
            )
            db.add(admin_user)
            db.commit()
            logger.info(f"🔐 默认管理员账号已创建 — 用户名: {admin_username}")
        else:
            logger.info(f"🔐 管理员账号已存在 — 用户名: {admin.username}")
    except Exception as e:
        db.rollback()
        logger.warning(f"⚠️ 默认管理员创建跳过: {e}")
    finally:
        db.close()


# ==================== 请求体数据模型 ====================
class ChatRequest(BaseModel):
    user_intent: str
    session_id: str = "default_session"
    conversation_title: str = ""


class EvaluateRequest(BaseModel):
    session_id: str
    user_intent: str
    sandbox_config: Dict[str, Any]
    experiment_id: Optional[str] = None


# ==================== 评估专用 LLM（懒加载，仅生成反馈文案） ====================
class _EvalFeedbackAgent(AgentBase):
    """内部轻量 Agent，为画板评估接口生成自然语言反馈。"""
    def __init__(self):
        super().__init__(
            name="EvalFeedback",
            role_prompt="你是一个友好且专业的视觉模型架构评审助手。"
                        "根据结构化评分数据，生成一段简洁中文评审意见（1-2 段话）。"
                        "突出亮点和最关键的改进方向，语气鼓励但不回避问题。"
        )

    def run(self, state):
        pass  # 不走流水线


_eval_agent: Optional[_EvalFeedbackAgent] = None


def _get_eval_agent() -> _EvalFeedbackAgent:
    global _eval_agent
    if _eval_agent is None:
        _eval_agent = _EvalFeedbackAgent()
    return _eval_agent


# ==================== 接口 1：智能对话与流水线（SSE 流式版） ====================
@app.post("/api/chat")
async def chat_with_agents(
    request: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """SSE 流式接口 —— 实时推送每个 Agent 的执行进度与产出内容。

    事件格式（SSE data 字段为 JSON）：
      {"event":"stage", "agent":"architect", "status":"running"|"done"}
      {"event":"content", "type":"tutor"|"evaluation"|"report", "text":"..."}
      {"event":"error", "message":"...", "agent":"..."}
      {"event":"done", "data":{...}}
    """
    logger.info(f"\n🌐 接收到前端 SSE 请求: {request.user_intent}")

    # 登录用户的可见消息与内部黑板分开保存。匿名调用仍保持兼容，
    # 但不会出现在账号级历史列表中。
    from core.state import state_manager
    owner = current_user.username if current_user else ""
    existing = state_manager.get_existing_state(request.session_id)
    if existing and existing.conversation_owner and existing.conversation_owner != owner:
        raise HTTPException(status_code=404, detail="对话不存在")
    requested_title = request.conversation_title.strip()
    title_source = request.user_intent if not requested_title or requested_title == "新对话" else requested_title
    title = title_source[:24] or "新对话"
    initial_delta = {
        "user_intent": request.user_intent,
        "conversation_messages": [{"role": "user", "text": request.user_intent}],
    }
    if owner:
        initial_delta["conversation_owner"] = owner
    if not existing or existing.conversation_title == "新对话":
        initial_delta["conversation_title"] = title
    state_manager.update_state(request.session_id, initial_delta)
    from core.learning_context import refresh_learning_context
    refresh_learning_context(request.session_id)

    # 0. 三分类意图路由：
    #    chat    → ChatAgent（纯概念问答）
    #    explore → Architect 苏格拉底引导（场景探索 + 任务翻译）
    #    build   → Architect + 完整流水线（明确搭建请求）
    # 教学情景始终由对话导师接手，不因「分割/检测」等词跳进搭建流程。
    from core.scenario_learning import get_learning
    intent = "chat" if (get_learning(request.session_id) or state_manager.get_state(request.session_id).learning_journey) else classify_intent(request.user_intent)
    logger.info(f"🧭 [Router] 意图分类: '{request.user_intent[:60]}...' → {intent}")

    async def event_generator():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        if intent == "chat":
            # ====== chat 模式：纯概念问答 → ChatAgent ======
            def run_chat():
                try:
                    # 读取同一会话的共享黑板，让智能对话能够看到模型工坊
                    # 已同步的画布、评估结果和历史对话，而不是每次创建空状态。
                    state = state_manager.get_state(request.session_id)
                    chat_agent = ChatAgent()
                    delta = chat_agent.run(state)
                    # 将本轮回答写回共享黑板，供下一轮对话及其他智能体继续使用。
                    state_manager.update_state(request.session_id, delta)
                    from core.scenario_learning import record_dialogue
                    record_dialogue(request.session_id, request.user_intent)
                    text = delta.get("evaluation_results", {}).get("tutor_response", "")
                    if text:
                        state_manager.update_state(request.session_id, {
                            "conversation_messages": [{"role": "assistant", "text": text, "agent": "tutor"}]
                        })
                    learning_context = refresh_learning_context(request.session_id)
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "mode", "mode": "chat"}),
                        loop,
                    )
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "content", "type": "chat", "text": text}),
                        loop,
                    )
                    asyncio.run_coroutine_threadsafe(
                        queue.put({
                            "event": "done",
                            "data": {**delta, "session_id": request.session_id, "learning_context": learning_context},
                        }),
                        loop,
                    )
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "error", "message": f"对话失败: {str(e)}", "agent": "system"}),
                        loop,
                    )

            threading.Thread(target=run_chat, daemon=True).start()

        else:
            # ====== explore / build 模式：按需调度单个智能体 ======
            # 每次请求只执行一个智能体，不做链式调用。
            # Architect → Tutor / Evaluator / Generator 各自独立触发。
            def run_pipeline():
                """调度一个智能体执行，通过 queue 推送事件。"""
                public_content = []

                def emit(event: dict):
                    if event.get("event") == "content" and event.get("text"):
                        public_content.append(str(event["text"]))
                    asyncio.run_coroutine_threadsafe(queue.put(event), loop)

                try:
                    mode = "pipeline" if intent == "build" else "explore"
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "mode", "mode": mode}),
                        loop,
                    )
                    result = dispatch_agent(
                        request.session_id,
                        request.user_intent,
                        intent,  # "explore" | "build" | "chat"
                        on_progress=emit,
                    )
                    final_text = "".join(public_content).strip()
                    if not final_text:
                        final_text = str(result.get("evaluation_results", {}).get("tutor_response", "")).strip()
                    if final_text:
                        state_manager.update_state(request.session_id, {
                            "conversation_messages": [{"role": "assistant", "text": final_text, "agent": "tutor"}]
                        })
                    learning_context = refresh_learning_context(request.session_id)
                    result = {**result, "learning_context": learning_context}
                    # 调度完成后发送 done 事件
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "done", "data": result}),
                        loop,
                    )
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    asyncio.run_coroutine_threadsafe(
                        queue.put({"event": "error", "message": f"调度失败: {str(e)}", "agent": "system"}),
                        loop,
                    )

            threading.Thread(target=run_pipeline, daemon=True).start()

        # 从队列读取事件并输出为 SSE（带超时保护）
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=120.0)  # 2 分钟超时
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event.get("event") in ("done", "error"):
                    break
            except asyncio.TimeoutError:
                yield f"data: {json.dumps({'event': 'error', 'message': '请求超时，请重试', 'agent': 'system'}, ensure_ascii=False)}\n\n"
                break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 nginx 缓冲
        },
    )


# ==================== 接口 2：画板动态智能评估（重构版） ====================
@app.post("/api/v1/agent/evaluate")
async def evaluate_sandbox(request: EvaluateRequest, current_user: User = Depends(get_current_user)):
    """基于 node_catalog 白名单的结构化评估 + LLM 生成自然语言反馈。

    评估逻辑分两层：
    1. 规则层（确定性）：白名单校验、拓扑完整性检查、启发式评分
    2. LLM 层（生成性）：将规则层结果交给大模型生成专业反馈文案
    """
    logger.info(f"\n🎨 接收到画板评估请求 | Session: {request.session_id}")

    from core.state import state_manager
    existing = state_manager.get_existing_state(request.session_id)
    if existing and existing.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")

    nodes = request.sandbox_config.get("nodes", [])
    edges = request.sandbox_config.get("edges", [])

    # 若画布已关联真实训练实验，读取持久化指标作为教学事实来源。
    real_metrics: Dict[str, Any] = {}
    if request.experiment_id:
        db = None
        try:
            import json as _json
            from core.database import SessionLocal
            from services.models.experiment import Experiment
            db = SessionLocal()
            row = db.get(Experiment, request.experiment_id)
            if not row or row.owner_user_id != current_user.id:
                raise HTTPException(status_code=404, detail="实验不存在")
            if row.metrics_json:
                real_metrics = _json.loads(row.metrics_json)
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(f"[Evaluate] 读取实验指标失败（不影响结构评估）: {e}")
        finally:
            if db:
                db.close()

    if len(nodes) == 0:
        return {"status": "error", "message": "画布为空，请先添加节点"}

    # ==================== 规则层评估 ====================
    strengths = []
    warnings = []
    suggestions = []
    score_val = 10  # 基础分

    # --- 1. 白名单校验（核心改进：用 node_catalog 代替关键词匹配） ---
    valid_nodes = []
    invalid_nodes = []
    type_counts: Dict[str, int] = {}

    for node in nodes:
        n_type = str(node.get("type", "")).upper()
        n_name = node.get("name", "")
        if is_valid_node(n_type, n_name):
            valid_nodes.append(node)
            type_counts[n_type] = type_counts.get(n_type, 0) + 1
        else:
            invalid_nodes.append(f"{n_type}:{n_name}")

    if invalid_nodes:
        warnings.append(f"⚠️ 检测到 {len(invalid_nodes)} 个非法算子（不在白名单内）: {', '.join(invalid_nodes[:5])}")
        score_val -= 5 * min(len(invalid_nodes), 3)

    if valid_nodes:
        strengths.append(f"✅ {len(valid_nodes)} 个算子通过白名单校验。")

    # --- 2. 架构完整性检查（基于 type 维度） ---
    has_backbone = type_counts.get("BACKBONE", 0) > 0
    has_head = type_counts.get("HEAD", 0) > 0
    has_neck = type_counts.get("NECK", 0) > 0
    has_adapter = type_counts.get("ADAPTER", 0) > 0

    if has_backbone:
        score_val += 25
        strengths.append("✅ 包含特征提取骨干（BACKBONE），具备基础的视觉理解能力。")
    else:
        warnings.append("❌ 缺少 BACKBONE 节点！模型无法提取图像特征，属于无效架构。")
        score_val -= 15

    if has_head:
        score_val += 25
        strengths.append("✅ 包含任务输出头（HEAD），架构闭环完整。")
    else:
        warnings.append("⚠️ 缺少 HEAD 节点，模型无法产生预测结果。")
        return {
            "status": "success",
            "data": {
                "is_valid": False,
                "estimated_metrics": {"metric_name": "预估精度", "baseline_value": "N/A", "optimized_value": "0%"},
                "feedback": {
                    "strengths": strengths,
                    "warnings": warnings,
                    "learning_suggestions": ["💡 请添加 HEAD 节点（如 YOLO_Detect_Head、Mask_Decoder）使架构闭环。"]
                }
            }
        }

    if has_neck:
        score_val += 15
        strengths.append("✅ 使用了特征融合模块（NECK），有助于多尺度信息整合。")
    else:
        suggestions.append("💡 建议添加 NECK 模块（如 Feature_Pyramid、BiFPN）以增强多尺度特征融合。")

    if has_adapter:
        score_val += 10
        strengths.append("✅ 引入了参数高效微调适配器（ADAPTER），支持轻量化训练。")

    # --- 3. 拓扑连通性检查 ---
    node_ids = {n.get("id") for n in nodes}
    connected_ids = set()
    for edge in edges:
        connected_ids.add(edge.get("source"))
        connected_ids.add(edge.get("target"))

    isolated = node_ids - connected_ids
    if isolated and len(nodes) > 1:
        warnings.append(f"⚠️ 拓扑断裂：存在 {len(isolated)} 个孤立节点未连接到数据流。")
        score_val -= 3 * min(len(isolated), 3)

    if edges and len(edges) >= len(nodes) - 1:
        strengths.append("✅ 节点间连接充分，数据流路径完整。")
        score_val += 5

    # --- 4. 深度惩罚 ---
    if len(valid_nodes) <= 2:
        warnings.append("⚠️ 模型过于浅层，在复杂任务上会严重欠拟合。")
        score_val = min(score_val, 35)

    # --- 5. 分数边界 ---
    score_val = max(0, min(99, score_val))
    is_valid = score_val >= 40

    if not is_valid:
        suggestions.append("💡 当前架构评分较低，建议参考白名单添加更多功能模块。")

    # --- 6. 真实训练诊断（确定性规则，LLM 只负责解释） ---
    diagnostics = []
    diagnostic_knowledge = {
        "OVERFITTING": {"topics": ["泛化能力", "正则化", "数据增强"], "source_files": ["training_worker.py", "ResNet50.py"]},
        "UNDERFITTING": {"topics": ["模型容量", "学习率", "欠拟合与偏差"], "source_files": ["training_worker.py", "Classification_Head.py"]},
        "NAN_LOSS": {"topics": ["数值稳定性", "损失函数", "数据归一化"], "source_files": ["training_worker.py", "Normalize.py"]},
    }
    history = real_metrics.get("history", []) if isinstance(real_metrics, dict) else []
    if len(history) >= 2:
        first, last = history[0], history[-1]
        train_acc = float(last.get("train_accuracy", 0))
        val_acc = float(last.get("validation_accuracy", 0))
        train_loss = float(last.get("train_loss", 0))
        val_loss = float(last.get("validation_loss", 0))
        gap = train_acc - val_acc
        if gap >= 0.15 and val_loss > train_loss * 1.15:
            diagnostics.append({"code": "OVERFITTING", "severity": "warning", "evidence": {"accuracy_gap": round(gap, 4), "train_loss": train_loss, "validation_loss": val_loss}})
            warnings.append("⚠️ 训练集明显优于验证集，存在过拟合迹象。")
            suggestions.append("💡 可尝试数据增强、正则化或减少训练轮数。")
        elif train_acc < 0.65 and val_acc < 0.65 and train_loss > 0.5:
            diagnostics.append({"code": "UNDERFITTING", "severity": "warning", "evidence": {"train_accuracy": train_acc, "validation_accuracy": val_acc, "train_loss": train_loss}})
            warnings.append("⚠️ 训练集和验证集表现都偏低，存在欠拟合迹象。")
            suggestions.append("💡 可增加训练轮数、检查学习率或提升模型容量。")
        if val_loss != val_loss or train_loss != train_loss:
            diagnostics.append({"code": "NAN_LOSS", "severity": "error", "evidence": {"train_loss": train_loss, "validation_loss": val_loss}})
            warnings.append("❌ 检测到损失值异常（NaN），需要检查数据和训练配置。")

    knowledge_refs = [
        {"diagnostic": item["code"], **diagnostic_knowledge[item["code"]]}
        for item in diagnostics if item["code"] in diagnostic_knowledge
    ]

    # ==================== LLM 层：生成自然语言反馈 ====================
    llm_summary = ""
    try:
        agent = _get_eval_agent()
        eval_context = (
            f"用户意图: {request.user_intent}\n"
            f"有效节点: {[n.get('name') for n in valid_nodes]}\n"
            f"类型分布: {type_counts}\n"
            f"评分: {score_val}/99\n"
            f"亮点: {strengths}\n"
            f"问题: {warnings}\n"
            f"真实训练指标: {real_metrics}\n"
            f"确定性诊断: {diagnostics}\n"
        )
        llm_summary = agent.call_llm(
            user_input=f"请为以下画板评估结果生成一段简洁的评审意见:\n{eval_context}",
            temperature=0.4
        )
    except Exception as e:
        logger.warning(f"[Evaluate] LLM 反馈生成失败（不影响主流程）: {e}")

    # ========== 将评估结果写入会话状态，供后续 Tutor/Generator 使用 ==========
    task_type = ""
    backbone_name = ""
    for n in valid_nodes:
        if n.get("type", "").upper() == "BACKBONE":
            backbone_name = n.get("name", "")
    if backbone_name:
        task_type = request.user_intent if request.user_intent else "视觉任务"

    try:
        from core.state import state_manager, SandboxConfig, NodeModel, EdgeModel
        # 将前端传来的 dict 转为 Pydantic 模型
        config_nodes = [NodeModel(**n) for n in valid_nodes]
        config_edges = [EdgeModel(**e) for e in edges]
        sandbox = SandboxConfig(
            task_type=task_type,
            suggested_backbone=backbone_name,
            nodes=config_nodes,
            edges=config_edges,
        )
        state_manager.update_state(request.session_id, {
            "conversation_owner": current_user.username,
            "user_intent": request.user_intent,
            "sandbox_config": sandbox,
            "evaluation_results": {
                "report": llm_summary,
                "score": score_val,
                "strengths": strengths,
                "warnings": warnings,
                "diagnostics": diagnostics,
            },
            "current_step": "tutor_stage",  # 准备好让 Tutor 接棒
            "socratic_state": "done",
        })
        logger.info(f"[Evaluate] 评估结果已写入会话 {request.session_id}，current_step → tutor_stage")
    except Exception as e:
        logger.warning(f"[Evaluate] 写入会话状态失败（不影响评估返回）: {e}")

    return {
        "status": "success",
        "data": {
            "is_valid": is_valid,
            "estimated_metrics": {
                "metric_name": "验证准确率" if real_metrics.get("best_validation_accuracy") is not None else "结构评分",
                "baseline_value": real_metrics.get("final_train_loss", "N/A"),
                "optimized_value": (
                    f"{real_metrics['best_validation_accuracy'] * 100:.2f}%"
                    if real_metrics.get("best_validation_accuracy") is not None
                    else f"{score_val}%"
                ),
                "source": "training_metrics" if real_metrics else "topology_rules"
            },
            "feedback": {
                "strengths": strengths,
                "warnings": warnings,
                "learning_suggestions": suggestions,
                "diagnostics": diagnostics,
                "knowledge_refs": knowledge_refs,
                "llm_summary": llm_summary
            },
            "validation_details": {
                "total_nodes": len(nodes),
                "valid_nodes": len(valid_nodes),
                "invalid_nodes": invalid_nodes,
                "type_distribution": type_counts,
                "isolated_count": len(isolated) if len(nodes) > 1 else 0
            },
            "next_step": "返回首页继续对话，让算法教研智能体为你讲解源码"
        }
    }


# ==================== 接口 3：Canvas 状态同步 ====================

class CanvasSyncRequest(BaseModel):
    session_id: str
    sandbox_config: Dict[str, Any]

@app.post("/api/canvas/sync")
def canvas_sync(request: CanvasSyncRequest, current_user: User = Depends(get_current_user)):
    """Canvas 画布自动同步：每次画布改动时，将当前节点/边推送到会话黑板。
    这样聊天中的智能体就能看到用户在 Canvas 上搭建了什么。"""
    from core.state import state_manager, SandboxConfig, NodeModel, EdgeModel
    state = state_manager.get_existing_state(request.session_id)
    if state and state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")
    if not state:
        state_manager.update_state(request.session_id, {"conversation_owner": current_user.username})
    nodes_raw = request.sandbox_config.get("nodes", [])
    edges_raw = request.sandbox_config.get("edges", [])
    try:
        nodes = [NodeModel(**n) for n in nodes_raw]
        edges = [EdgeModel(**e) for e in edges_raw]
        config = SandboxConfig(
            task_type="",
            suggested_backbone="",
            nodes=nodes,
            edges=edges,
        )
        state_manager.update_state(request.session_id, {
            "sandbox_config": config,
        })
        logger.info(f"[CanvasSync] session={request.session_id} nodes={len(nodes)} edges={len(edges)}")
        return {"status": "success"}
    except Exception as e:
        logger.error(f"[CanvasSync] 失败: {e}")
        return {"status": "error", "message": str(e)}

@app.get("/api/session/{session_id}")
def get_session_state(session_id: str, current_user: User = Depends(get_current_user)):
    """获取会话黑板状态（Canvas 加载时拉取建议配置）。"""
    from core.state import state_manager
    state = state_manager.get_existing_state(session_id)
    if not state or state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")
    return {"status": "success", "data": {
        "session_id": state.session_id,
        "sandbox_config": state.sandbox_config.model_dump(),
    }}

# ==================== 接口 4：健康检查 / SPA 前端托管 ====================
@app.post("/api/cancel/{session_id}")
def cancel_session(session_id: str, current_user: User = Depends(get_current_user)):
    """取消指定会话的智能体执行。"""
    from agents.base_agent import AgentBase
    from core.state import state_manager
    state = state_manager.get_existing_state(session_id)
    if not state or state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")
    AgentBase.cancel_session(session_id)
    logger.info(f"🛑 [API] 会话 {session_id} 取消信号已发送")
    return {"status": "cancelled", "session_id": session_id}


@app.get("/api/health")
def health_check():
    return {
        "status": "success",
        "data": {"service": "vision-forge-api", "ready": True},
    }

if _has_static:
    # 托管前端静态资源
    app.mount("/assets", StaticFiles(directory=_os.path.join(_static_dir, "assets")), name="vf_assets")
    from fastapi.responses import FileResponse
    # SPA fallback：非 API 路径返回 index.html（必须放在所有 API 路由之后）
    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        file_path = _os.path.join(_static_dir, full_path)
        if _os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(_os.path.join(_static_dir, "index.html"))
    # 根路径也返回前端
    @app.get("/")
    async def serve_root():
        return FileResponse(_os.path.join(_static_dir, "index.html"))
else:
    @app.get("/")
    def health_check():
        return {
            "status": "success",
            "data": {"service": "vision-forge-api", "ready": True},
        }
