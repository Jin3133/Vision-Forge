"""从用户可见对话与真实作答证据生成保守、可解释的连续学习上下文。"""

from typing import Any, Dict

from core.state import TaskState, state_manager


_BRIEF_ACKS = {"好", "好的", "可以", "行", "ok", "okay", "继续", "没问题", "知道了", "明白了"}


def _clean_text(value: Any, limit: int = 500) -> str:
    return " ".join(str(value or "").split())[:limit]


def derive_learning_context(state: TaskState) -> Dict[str, Any]:
    """只依据可验证信息描述当前学习位置，不预测能力或掌握程度。"""
    messages = [item for item in state.conversation_messages if item.get("role") in {"user", "assistant"}]
    user_messages = [_clean_text(item.get("text")) for item in messages if item.get("role") == "user"]
    user_messages = [text for text in user_messages if text]
    current_question = user_messages[-1] if user_messages else "尚未提出具体问题"
    journey = state.learning_journey
    if journey:
        from core.learning_journey import public_journey
        view = public_journey(journey)
        labels = {'explain': '先阅读当前讲解，再进入练习', 'practice': '请在学习卡片完成当前题目',
                  'remediate': '先看补学例子，再重新作答', 'feedback': '回顾解析后进入下一步',
                  'completed': '本次微课已完成，可以换一个需求解释选择理由，或按需进入模型实践'}
        observed = '；'.join(f"{item['concept']}：{item['result']}" for item in view['observations'])
        return {'mode': 'journey', 'topic': view['goal'], 'current_question': current_question,
                'observed_understanding': observed,
                'current_gap': '当前结果仅限本次单选练习，不能据此认定长期掌握或代码实践能力。',
                'next_step': '点击继续学习，恢复上次步骤' if view['paused'] else labels[view['stage']],
                'evidence_count': sum(item['attempts'] > 0 for item in view['observations']),
                'basis': '分步学习中实际提交的答案；重试不增加知识点数量'}
    scenario = (state.learner_profile or {}).get("scenario_learning")

    if isinstance(scenario, dict) and scenario.get("scenario_id") == "leaf_lesion":
        evidence = scenario.get("evidence", [])
        summary = scenario.get("summary") or {}
        observed = summary.get("observed") or "尚未获得可用于判断理解情况的作答证据。"
        gap = summary.get("uncertain") or scenario.get("current_gap") or "仍需通过一次判断了解学生当前认识。"
        next_step = summary.get("suggested") or scenario.get("next_step") or "先比较分类、检测和分割的输出。"
        return {
            "mode": "scenario",
            "topic": scenario.get("goal", "叶片病斑视觉任务"),
            "current_question": current_question,
            "observed_understanding": observed,
            "current_gap": gap,
            "next_step": next_step,
            "evidence_count": len(evidence),
            "basis": "情景作答证据与当前对话",
        }

    substantive = [text for text in user_messages if text.lower() not in _BRIEF_ACKS and len(text) >= 4]
    topic = substantive[-1] if substantive else current_question
    if len(topic) > 60:
        topic = topic[:60] + "…"
    return {
        "mode": "conversation",
        "topic": topic,
        "current_question": current_question,
        "observed_understanding": "尚无可用于判断理解程度的作答证据。",
        "current_gap": "仅凭提问和聊天次数，暂时不能判断学生已经理解或掌握哪些内容。",
        "next_step": "先回应当前问题；如需继续学习，再用一个小问题或具体例子确认理解。",
        "evidence_count": 0,
        "basis": "当前对话；未把聊天次数计为掌握证据",
    }


def refresh_learning_context(session_id: str) -> Dict[str, Any]:
    state = state_manager.get_state(session_id)
    context = derive_learning_context(state)
    state_manager.update_state(session_id, {"learning_context": context})
    return context


def format_tutor_context(state: TaskState, max_messages: int = 8) -> str:
    """构造给导师的最小上下文，只包含公开对话和可解释学习状态。"""
    context = state.learning_context or derive_learning_context(state)
    messages = [item for item in state.conversation_messages if item.get("role") in {"user", "assistant"}]
    # 当前提问会在 prompt 末尾单独出现，避免重复。
    if messages and messages[-1].get("role") == "user":
        messages = messages[:-1]
    recent_lines = []
    for item in messages[-max_messages:]:
        label = "学生" if item.get("role") == "user" else "AI导师"
        recent_lines.append(f"{label}：{_clean_text(item.get('text'), 700)}")
    history = "\n".join(recent_lines) or "暂无更早的公开对话。"
    return (
        f"【当前学习主题】{context.get('topic', '')}\n"
        f"【已观察到】{context.get('observed_understanding', '')}\n"
        f"【仍不确定】{context.get('current_gap', '')}\n"
        f"【建议推进】{context.get('next_step', '')}\n"
        f"【最近公开对话】\n{history}"
    )
