from uuid import uuid4

from core import resource_generation
from core.state import state_manager
from agents.evaluator_agent import EvaluatorAgent
from core.state import TaskState


class _Architect:
    def plan_learning_resources(self, state, material_types, topic, focus):
        return {"learning_goal": f"理解{topic}", "key_concepts": ["输入", "输出"]}


class _Tutor:
    def prepare_learning_brief(self, state, plan):
        return "# 教学底稿\n\n解释输入与输出。"


class _Generator:
    def __init__(self):
        self.calls = []

    def generate_learning_resource(self, state, material_type, **kwargs):
        self.calls.append((material_type, kwargs.get("revision_instructions") or []))
        return f"# {material_type}\n\n正文"


class _Evaluator:
    def review_learning_resources(self, state, plan, materials):
        return {
            "approved": True,
            "score": 91,
            "checks": {
                "aligned_with_goal": True,
                "technically_consistent": True,
                "evidence_safe": True,
                "format_complete": True,
            },
            "issues": [],
            "revision_instructions": [],
        }


def test_resource_pipeline_runs_real_role_order_and_writes_blackboard(monkeypatch):
    session_id = f"pipeline-test-{uuid4()}"
    state_manager.update_state(session_id, {"user_intent": "区分检测和分割"})
    generator = _Generator()
    agents = {
        "architect": _Architect(),
        "tutor": _Tutor(),
        "generator": generator,
        "evaluator": _Evaluator(),
    }
    monkeypatch.setattr(resource_generation, "_agent", lambda name: agents[name])
    events = []

    try:
        result = resource_generation.run_resource_generation(
            session_id,
            ["概念讲解", "练习题"],
            "检测与分割",
            "比较输出形式",
            on_event=events.append,
        )
        done_agents = [event["agent"] for event in events if event.get("event") == "stage" and event.get("status") == "done"]
        assert done_agents == ["architect", "tutor", "generator", "evaluator"]
        assert result["review"]["approved"] is True
        assert list(result["materials"]) == ["概念讲解", "练习题"]
        workflow = state_manager.get_state(session_id).resource_workflow
        assert workflow["status"] == "completed"
        assert workflow["plan"]["learning_goal"] == "理解检测与分割"
        assert workflow["review"]["score"] == 91
    finally:
        state_manager.clear_state(session_id)


def test_evaluator_cannot_approve_while_requesting_revisions(monkeypatch):
    evaluator = object.__new__(EvaluatorAgent)
    monkeypatch.setattr(evaluator, "call_llm", lambda *args, **kwargs: """{
      "approved": true,
      "score": 88,
      "checks": {
        "aligned_with_goal": true,
        "technically_consistent": true,
        "evidence_safe": true,
        "format_complete": true
      },
      "issues": ["检测框数量与示例对象数量不一致"],
      "revision_instructions": ["修正框数量"]
    }""")

    review = evaluator.review_learning_resources(
        TaskState(session_id="review-test"),
        {"learning_goal": "区分检测和分割"},
        {"对照卡": "正文"},
    )

    assert review["score"] == 88
    assert review["approved"] is False
