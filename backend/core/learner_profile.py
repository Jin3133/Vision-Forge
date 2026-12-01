"""证据驱动的学习画像规范化与持久化。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from agents.evaluator_agent import EvaluatorAgent
from core.state import TaskState, state_manager


DIMENSIONS = ("知识掌握", "认知风格", "易错点", "学习节奏", "兴趣程度", "代码能力")
CONFIDENCE = {"low", "medium", "high"}


def _default_dimension(name: str) -> Dict[str, Any]:
    basis = {
        "知识掌握": "根据当前学习目标给出保守的入门基线，后续由作答和实践结果修正。",
        "认知风格": "暂按兼顾讲解与实践的混合方式组织学习，后续根据选择偏好修正。",
        "易错点": "暂按需要通过对照题确认辨析稳定性处理，后续由具体错误修正。",
        "学习节奏": "暂按每次推进一个小步骤的稳健节奏安排，后续根据投入情况修正。",
        "兴趣程度": "已主动进入学习流程，先按中等学习动机估计，后续根据持续选择修正。",
        "代码能力": "暂按能够阅读示例、需要脚手架辅助实践的起点安排，后续由实践证据修正。",
    }[name]
    return {"value": 50, "confidence": "low", "basis": basis, "evidence_count": 0, "trend": [50]}


def normalize_profile(raw: Dict[str, Any], previous: Dict[str, Any] | None = None) -> Dict[str, Any]:
    previous = previous or {}
    previous_dimensions = previous.get("dimensions") if isinstance(previous.get("dimensions"), dict) else {}
    raw_dimensions = raw.get("dimensions") if isinstance(raw.get("dimensions"), dict) else {}
    dimensions: Dict[str, Any] = {}
    for name in DIMENSIONS:
        default = _default_dimension(name)
        item = raw_dimensions.get(name) if isinstance(raw_dimensions.get(name), dict) else {}
        try:
            value = max(0, min(100, int(round(float(item.get("value", default["value"]))))))
        except (TypeError, ValueError):
            value = default["value"]
        confidence = str(item.get("confidence", "low")).lower()
        if confidence not in CONFIDENCE:
            confidence = "low"
        previous_item = previous_dimensions.get(name) if isinstance(previous_dimensions.get(name), dict) else {}
        old_trend = previous_item.get("trend") if isinstance(previous_item.get("trend"), list) else []
        trend = [int(v) for v in old_trend[-7:] if isinstance(v, (int, float))] + [value]
        try:
            evidence_count = max(0, int(item.get("evidence_count", 0) or 0))
        except (TypeError, ValueError):
            evidence_count = 0
        dimensions[name] = {
            "value": value,
            "confidence": confidence,
            "basis": str(item.get("basis") or default["basis"])[:300],
            "evidence_count": evidence_count,
            "trend": trend,
        }
    overall = round(sum(item["value"] for item in dimensions.values()) / len(dimensions))
    review = raw.get("aiReview") if isinstance(raw.get("aiReview"), dict) else {}
    try:
        supplied_overall = int(round(float(raw.get("overallScore", overall) or overall)))
    except (TypeError, ValueError):
        supplied_overall = overall
    return {
        "schema_version": "learner-profile.v1",
        "dimensions": dimensions,
        "overallScore": max(0, min(100, supplied_overall)),
        "aiReview": {
            "overall": str(review.get("overall") or ("A" if overall >= 80 else "B+" if overall >= 65 else "B" if overall >= 50 else "C")),
            "level": str(review.get("level") or "正在建立学习基线")[:80],
            "highlight": str(review.get("highlight") or "当前画像会随新的作答和实践证据持续更新。")[:300],
            "weak": str(review.get("weak") or "优先通过一个小任务验证当前估计。")[:300],
            "next": str(review.get("next") or "完成一个与当前主题相关的判断题，并说明选择理由。")[:300],
        },
        "summary": str(raw.get("summary") or "这是基于现有证据与低置信度先验形成的动态估计。")[:300],
        "evidenceSummary": [str(item)[:240] for item in (raw.get("evidenceSummary") or [])[:4]],
        "lastUpdated": datetime.now(timezone.utc).isoformat(),
        "evaluator": "Evaluator",
    }


def evaluate_profile(session_id: str, answers: list[str] | None = None) -> Dict[str, Any]:
    state: TaskState = state_manager.get_state(session_id)
    previous = (state.learner_profile or {}).get("evaluation") or {}
    raw = EvaluatorAgent().evaluate_learner_profile(state, answers)
    profile = normalize_profile(raw, previous)
    state_manager.update_state(session_id, {"learner_profile": {"evaluation": profile}})
    return profile


def get_profile(session_id: str) -> Dict[str, Any] | None:
    state = state_manager.get_existing_state(session_id)
    if not state:
        return None
    profile = (state.learner_profile or {}).get("evaluation")
    return profile if isinstance(profile, dict) else None
