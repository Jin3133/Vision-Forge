from uuid import uuid4

from fastapi.testclient import TestClient

from agents.evaluator_agent import EvaluatorAgent
from core.learner_profile import normalize_profile
from core.state import state_manager
from main import app
from services.biz_logic.auth import get_current_user
from services.models.user import User


client = TestClient(app)


def _user(username: str = "portrait-user") -> User:
    return User(username=username, password="unused", name=username, role="student")


def test_normalize_profile_always_returns_six_scored_dimensions():
    profile = normalize_profile({"dimensions": {"知识掌握": {"value": 72, "confidence": "medium", "basis": "完成了辨析题"}}})

    assert len(profile["dimensions"]) == 6
    assert profile["dimensions"]["知识掌握"]["value"] == 72
    assert profile["dimensions"]["代码能力"]["value"] == 50
    assert profile["dimensions"]["代码能力"]["confidence"] == "low"
    assert "尚未评估" not in str(profile)


def test_profile_endpoint_uses_evaluator_and_persists(monkeypatch):
    session_id = f"profile-test-{uuid4()}"
    state_manager.update_state(session_id, {
        "conversation_owner": "portrait-user",
        "conversation_messages": [{"role": "user", "text": "我更喜欢动手实践"}],
    })
    monkeypatch.setattr(EvaluatorAgent, "evaluate_learner_profile", lambda self, state, answers=None: {
        "dimensions": {
            name: {"value": 60, "confidence": "medium", "basis": "基于六问回答", "evidence_count": 1}
            for name in ("知识掌握", "认知风格", "易错点", "学习节奏", "兴趣程度", "代码能力")
        },
        "overallScore": 60,
        "aiReview": {"overall": "B", "level": "建立基础", "highlight": "偏好实践", "weak": "需验证迁移", "next": "完成一个辨析题"},
    })
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        response = client.post(f"/api/learner-profile/{session_id}/evaluate", json={"answers": ["a", "b", "c", "d", "e", "f"]})
        assert response.status_code == 200
        assert response.json()["profile"]["overallScore"] == 60
        assert state_manager.get_state(session_id).learner_profile["evaluation"]["evaluator"] == "Evaluator"
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_profile_endpoint_rejects_other_owner():
    session_id = f"profile-test-{uuid4()}"
    state_manager.update_state(session_id, {"conversation_owner": "alice"})
    app.dependency_overrides[get_current_user] = lambda: _user("bob")
    try:
        assert client.get(f"/api/learner-profile/{session_id}").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)
