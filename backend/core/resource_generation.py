"""面向学习资源的真实四智能体协作流水线。"""

import threading
from typing import Any, Callable, Dict, List

from core.state import state_manager


_agents: Dict[str, Any] = {}
_agent_lock = threading.Lock()


def _agent(name: str):
    if name in _agents:
        return _agents[name]
    with _agent_lock:
        if name not in _agents:
            if name == "architect":
                from agents.architect_agent import ArchitectAgent
                _agents[name] = ArchitectAgent()
            elif name == "tutor":
                from agents.tutor_agent import TutorAgent
                _agents[name] = TutorAgent()
            elif name == "generator":
                from agents.generator_agent import GeneratorAgent
                _agents[name] = GeneratorAgent()
            elif name == "evaluator":
                from agents.evaluator_agent import EvaluatorAgent
                _agents[name] = EvaluatorAgent()
            else:
                raise ValueError(f"未知智能体: {name}")
    return _agents[name]


def _emit(callback: Callable[[dict], None] | None, event: dict) -> None:
    if callback:
        callback(event)


def run_resource_generation(
    session_id: str,
    material_types: List[str],
    topic: str,
    focus: str,
    on_event: Callable[[dict], None] | None = None,
) -> Dict[str, Any]:
    """依次产出蓝图、教学底稿、成品与审核；每步均写入共享黑板。"""
    state = state_manager.get_state(session_id)
    workflow = {
        "status": "running",
        "topic": topic,
        "focus": focus,
        "material_types": material_types,
        "stages": {},
    }
    state_manager.update_state(session_id, {"resource_workflow": workflow})

    _emit(on_event, {"event": "stage", "agent": "architect", "status": "running", "message": "正在分析学习目标与资源结构"})
    plan = _agent("architect").plan_learning_resources(state_manager.get_state(session_id), material_types, topic, focus)
    workflow["plan"] = plan
    workflow["stages"]["architect"] = "done"
    state_manager.update_state(session_id, {"resource_workflow": workflow})
    _emit(on_event, {"event": "stage", "agent": "architect", "status": "done", "message": plan.get("learning_goal", "资源蓝图已完成")})

    _emit(on_event, {"event": "stage", "agent": "tutor", "status": "running", "message": "正在编写教学内容底稿"})
    brief = _agent("tutor").prepare_learning_brief(state_manager.get_state(session_id), plan)
    workflow["teaching_brief"] = brief
    workflow["stages"]["tutor"] = "done"
    state_manager.update_state(session_id, {"resource_workflow": workflow})
    _emit(on_event, {"event": "stage", "agent": "tutor", "status": "done", "message": "概念、例子与易错点底稿已完成"})

    _emit(on_event, {"event": "stage", "agent": "generator", "status": "running", "message": f"正在制作 {len(material_types)} 份资源"})
    drafts = {
        material_type: _agent("generator").generate_learning_resource(
            state_manager.get_state(session_id),
            material_type,
            topic=topic,
            focus=focus,
            plan=plan,
            teaching_brief=brief,
        )
        for material_type in material_types
    }
    workflow["drafts"] = drafts
    workflow["stages"]["generator"] = "done"
    state_manager.update_state(session_id, {"resource_workflow": workflow})
    _emit(on_event, {"event": "stage", "agent": "generator", "status": "done", "message": "资源初稿已完成"})

    _emit(on_event, {"event": "stage", "agent": "evaluator", "status": "running", "message": "正在审核准确性、目标一致性与证据边界"})
    review = _agent("evaluator").review_learning_resources(state_manager.get_state(session_id), plan, drafts)
    revision_count = 0
    if not review.get("approved") and review.get("revision_instructions"):
        revision_count = 1
        _emit(on_event, {"event": "revision", "agent": "evaluator", "status": "requested", "message": "审核发现问题，Generator 正在修改一次"})
        drafts = {
            material_type: _agent("generator").generate_learning_resource(
                state_manager.get_state(session_id),
                material_type,
                topic=topic,
                focus=focus,
                plan=plan,
                teaching_brief=brief,
                revision_instructions=review.get("revision_instructions", []),
            )
            for material_type in material_types
        }
        review = _agent("evaluator").review_learning_resources(state_manager.get_state(session_id), plan, drafts)

    workflow.update({
        "status": "completed" if review.get("approved") else "review_failed",
        "drafts": drafts,
        "review": review,
        "revision_count": revision_count,
    })
    workflow["stages"]["evaluator"] = "done" if review.get("approved") else "failed"
    state_manager.update_state(session_id, {"resource_workflow": workflow})
    _emit(on_event, {
        "event": "stage",
        "agent": "evaluator",
        "status": "done" if review.get("approved") else "failed",
        "message": f"审核分数 {review.get('score', 0)}，" + ("通过" if review.get("approved") else "未通过"),
    })
    if not review.get("approved"):
        issues = "；".join(str(item) for item in review.get("issues", [])[:3]) or "资源未通过内容审核"
        raise RuntimeError(issues)
    return {"materials": drafts, "plan": plan, "review": review, "revision_count": revision_count}
