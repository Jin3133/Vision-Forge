from core.learning_context import derive_learning_context, format_tutor_context
from core.state import TaskState


def test_general_conversation_does_not_invent_mastery_from_chatting():
    state = TaskState(
        session_id="general-learning-context",
        conversation_messages=[
            {"role": "user", "text": "分割和检测有什么区别？"},
            {"role": "assistant", "text": "检测给框，分割给像素区域。"},
            {"role": "user", "text": "继续"},
        ],
    )

    context = derive_learning_context(state)

    assert context["topic"] == "分割和检测有什么区别？"
    assert context["current_question"] == "继续"
    assert context["evidence_count"] == 0
    assert "不能判断" in context["current_gap"]
    assert "掌握" not in context["observed_understanding"]


def test_tutor_context_uses_public_dialogue_not_internal_trace():
    state = TaskState(
        session_id="public-dialogue-context",
        user_intent="那分割为什么更难？",
        conversation_messages=[
            {"role": "user", "text": "检测会输出什么？"},
            {"role": "assistant", "text": "通常输出类别和矩形框。"},
            {"role": "user", "text": "那分割为什么更难？"},
        ],
        history=["SECRET_INTERNAL_TRACE"],
    )

    prompt_context = format_tutor_context(state)

    assert "检测会输出什么" in prompt_context
    assert "通常输出类别和矩形框" in prompt_context
    assert "SECRET_INTERNAL_TRACE" not in prompt_context


def test_scenario_context_is_grounded_in_answer_evidence():
    state = TaskState(
        session_id="scenario-learning-context",
        learner_profile={
            "scenario_learning": {
                "scenario_id": "leaf_lesion",
                "goal": "理解分类、目标检测与分割",
                "evidence": [{"kind": "task_choice", "choice": "segmentation", "correct": True}],
                "summary": {
                    "observed": "在判断题中选择了分割。",
                    "uncertain": "尚不能确认能迁移到新情景。",
                    "suggested": "再解释一个不同领域的例子。",
                },
            }
        },
    )

    context = derive_learning_context(state)

    assert context["evidence_count"] == 1
    assert context["observed_understanding"] == "在判断题中选择了分割。"
    assert context["current_gap"] == "尚不能确认能迁移到新情景。"
