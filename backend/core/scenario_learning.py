"""情景学习的最小会话记录与证据驱动小结。"""

from typing import Any, Dict

from core.state import state_manager
from core.scenario_resources import RESOURCE_CATALOG


def _refresh_context(session_id: str) -> None:
    # 局部导入避免状态模块初始化时产生循环依赖。
    from core.learning_context import refresh_learning_context
    refresh_learning_context(session_id)


SCENARIO_ID = "leaf_lesion"
CHOICE_LABELS = {
    "classification": "分类",
    "detection": "目标检测",
    "segmentation": "分割",
}


def get_learning(session_id: str) -> Dict[str, Any] | None:
    state = state_manager.get_state(session_id)
    learning = state.learner_profile.get("scenario_learning")
    if not isinstance(learning, dict) or learning.get("scenario_id") != SCENARIO_ID:
        return None
    # 旧会话缺少后来新增的资源字段时就地补齐，并重新计算可解释小结。
    normalized = {"opened_resource_ids": [], **learning}
    if normalized.get("evidence"):
        normalized = _with_evidence(normalized, normalized["evidence"])
    if normalized != learning:
        state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": normalized}})
    return normalized


def start_learning(session_id: str) -> Dict[str, Any]:
    existing = get_learning(session_id)
    if existing:
        return existing
    learning = {
        "scenario_id": SCENARIO_ID,
        "goal": "理解分类、目标检测与分割如何用于叶片病斑分析",
        "check_answer": None,
        "evidence": [],
        "dialogue_turns": 0,
        "last_student_question": None,
        "current_gap": "尚未观察到学生对三种视觉任务的判断",
        "next_step": "先比较分类、检测与分割各自的输出，再做一次判断",
        "summary": None,
        "opened_resource_ids": [],
    }
    state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": learning}})
    _refresh_context(session_id)
    return learning


def _with_evidence(learning: Dict[str, Any], evidence: list[Dict[str, Any]]) -> Dict[str, Any]:
    """只按学生作答更新小结；打开资源和聊天次数不算掌握证据。"""
    first = next((item for item in evidence if item.get("kind") == "task_choice"), None)
    followup = next((item for item in evidence if item.get("kind") == "followup_choice"), None)
    observations = []
    if first:
        label = CHOICE_LABELS[first["choice"]]
        observations.append(
            "在“精确圈出病斑”题中，你选择了" + label +
            ("，与像素级区域的需求相符。" if first["correct"] else "，尚不能给出病斑的精确边界。")
        )
    if followup:
        label = CHOICE_LABELS[followup["choice"]]
        observations.append(
            "在“数量与大致位置”题中，你选择了" + label +
            ("，与检测框的输出相符。" if followup["correct"] else "，还需比较三种任务的输出。")
        )
    if first and followup and first["correct"] and followup["correct"]:
        gap = "两道判断都正确，但还不能确认你能在新情景中独立选择任务。"
        next_step = "可以请导师再给一个不同领域的例子，试着说明选择理由。"
    elif first and not first["correct"]:
        gap = "还需要区分“大致位置”和“像素级边界”的不同。"
        next_step = (
            "对照已打开的任务卡，说明检测框与分割掩膜有什么不同。"
            if "task_comparison" in learning.get("opened_resource_ids", [])
            else "建议打开任务对照卡，比较检测框与分割掩膜。"
        )
    elif followup and not followup["correct"]:
        gap = "还需要区分整图标签与病斑数量、大致位置的不同。"
        next_step = (
            "对照已打开的任务卡，说明分类与目标检测各输出什么。"
            if "task_comparison" in learning.get("opened_resource_ids", [])
            else "建议打开任务对照卡，比较分类与目标检测。"
        )
    elif first:
        gap = "目前只观察到一道题的判断，不能据此认定已经掌握。"
        next_step = "可以做巩固练习，尝试判断另一种需求。"
    else:
        gap = "还没有完成“精确圈出区域”的判断题。"
        next_step = "可以先看任务对照卡，再完成上方的判断题。"
    observed = " ".join(observations)
    updated = {
        **learning,
        "check_answer": first["choice"] if first else None,
        "evidence": evidence,
        "current_gap": gap,
        "next_step": next_step,
        "summary": {"observed": observed, "uncertain": gap, "suggested": next_step},
    }
    return updated


def record_answer(session_id: str, choice: str) -> Dict[str, Any] | None:
    learning = get_learning(session_id)
    if learning is None:
        return None
    # 本试点只有一道主线判断题；重答更新证据，不虚增“完成次数”。
    evidence = [item for item in learning.get("evidence", []) if item.get("kind") != "task_choice"]
    evidence.insert(0, {"kind": "task_choice", "choice": choice, "correct": choice == "segmentation"})
    updated = _with_evidence(learning, evidence)
    state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": updated}})
    _refresh_context(session_id)
    return updated


def open_resource(session_id: str, resource_id: str) -> Dict[str, Any] | None:
    learning = get_learning(session_id)
    if learning is None or resource_id not in RESOURCE_CATALOG:
        return None
    opened = list(learning.get("opened_resource_ids", []))
    if resource_id not in opened:
        opened.append(resource_id)
    updated = {**learning, "opened_resource_ids": opened}
    if updated.get("evidence"):
        updated = _with_evidence(updated, updated["evidence"])
    state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": updated}})
    _refresh_context(session_id)
    return updated


def record_followup_answer(session_id: str, choice: str) -> Dict[str, Any] | None:
    learning = get_learning(session_id)
    if learning is None or "followup_practice" not in learning.get("opened_resource_ids", []):
        return None
    evidence = [item for item in learning.get("evidence", []) if item.get("kind") != "followup_choice"]
    evidence.append({"kind": "followup_choice", "choice": choice, "correct": choice == "detection"})
    updated = _with_evidence(learning, evidence)
    state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": updated}})
    _refresh_context(session_id)
    return updated


def record_dialogue(session_id: str, student_question: str) -> None:
    learning = get_learning(session_id)
    if learning is None:
        return
    updated = {
        **learning,
        "dialogue_turns": learning.get("dialogue_turns", 0) + 1,
        "last_student_question": student_question[:500],
    }
    state_manager.update_state(session_id, {"learner_profile": {"scenario_learning": updated}})
    _refresh_context(session_id)
