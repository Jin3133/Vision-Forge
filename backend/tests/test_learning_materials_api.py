from uuid import uuid4

from fastapi.testclient import TestClient

from core.database import SessionLocal
from core.learning_context import refresh_learning_context
from core.state import state_manager
from main import app
from services.api.v1 import learning_materials
from services.models.learning_material import LearningMaterial
from services.biz_logic.auth import get_current_user
from services.models.user import User


client = TestClient(app)


def _user(username: str = "resource-user") -> User:
    return User(username=username, password="unused", name=username, role="student")


def test_generate_resources_from_conversation_without_canvas(monkeypatch):
    session_id = f"resource-test-{uuid4()}"
    state_manager.update_state(session_id, {
        "conversation_owner": "resource-user",
        "user_intent": "分割和检测有什么区别？",
        "conversation_messages": [{"role": "user", "text": "分割和检测有什么区别？"}],
    })
    refresh_learning_context(session_id)
    def fake_pipeline(_session_id, material_types, topic, focus, on_event=None):
        return {
            "materials": {item: f"# {item}\n\n主题：{topic}\n\n关注：{focus}" for item in material_types},
            "plan": {"learning_goal": "区分检测与分割"},
            "review": {"approved": True, "score": 92},
            "revision_count": 0,
        }

    monkeypatch.setattr(learning_materials, "run_resource_generation", fake_pipeline)
    app.dependency_overrides[get_current_user] = lambda: _user()

    try:
        response = client.post("/api/learning-materials/generate-from-learning", json={
            "session_id": session_id,
            "material_types": ["概念讲解", "练习题"],
            "topic": "检测与分割",
            "focus": "比较输出形式",
        })
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["count"] == 2
        assert [item["material_type"] for item in data["materials"]] == ["概念讲解", "练习题"]
        assert all("检测与分割" in item["content"] for item in data["materials"])
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        db = SessionLocal()
        try:
            db.query(LearningMaterial).filter(LearningMaterial.session_id == session_id).delete()
            db.commit()
        finally:
            db.close()
        state_manager.clear_state(session_id)


def test_generate_resources_rejects_fake_or_excessive_formats():
    session_id = f"resource-test-{uuid4()}"
    state_manager.update_state(session_id, {"user_intent": "认识目标检测", "conversation_owner": "resource-user"})
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        unsupported = client.post("/api/learning-materials/generate-from-learning", json={
            "session_id": session_id,
            "material_types": ["AI视频"],
        })
        assert unsupported.status_code == 400
        assert "暂不支持" in unsupported.json()["detail"]

        too_many = client.post("/api/learning-materials/generate-from-learning", json={
            "session_id": session_id,
            "material_types": ["概念讲解", "对照卡", "练习题", "学习小结"],
        })
        assert too_many.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_generation_requires_a_real_question_or_scenario():
    session_id = f"resource-test-{uuid4()}"
    state_manager.update_state(session_id, {"conversation_owner": "resource-user"})
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        response = client.post("/api/learning-materials/generate-from-learning", json={
            "session_id": session_id,
            "material_types": ["概念讲解"],
        })
        assert response.status_code == 400
        assert "还没有学习问题" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_material_generation_rejects_another_account():
    session_id = f"resource-test-{uuid4()}"
    state_manager.update_state(session_id, {
        "conversation_owner": "alice",
        "user_intent": "认识目标检测",
        "conversation_messages": [{"role": "user", "text": "认识目标检测"}],
    })
    app.dependency_overrides[get_current_user] = lambda: _user("bob")
    try:
        response = client.post("/api/learning-materials/generate-from-learning", json={
            "session_id": session_id,
            "material_types": ["概念讲解"],
        })
        assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)
