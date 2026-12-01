from uuid import uuid4

from fastapi.testclient import TestClient

from core.state import state_manager
from main import app
from services.biz_logic.auth import get_current_user
from services.models.user import User


client = TestClient(app)


def _user(username: str) -> User:
    return User(username=username, password="unused", name=username, role="student")


def test_conversation_history_is_scoped_to_its_owner():
    session_id = f"conversation-test-{uuid4()}"
    state_manager.update_state(session_id, {
        "conversation_owner": "alice",
        "conversation_title": "叶片病斑",
        "conversation_messages": [
            {"role": "user", "text": "怎么识别病斑？"},
            {"role": "assistant", "text": "先区分分类、检测和分割。", "agent": "tutor"},
        ],
    })

    try:
        app.dependency_overrides[get_current_user] = lambda: _user("alice")
        response = client.get(f"/api/conversations/{session_id}")
        assert response.status_code == 200
        assert response.json()["messages"] == [
            {"role": "user", "text": "怎么识别病斑？"},
            {"role": "assistant", "text": "先区分分类、检测和分割。", "agent": "tutor"},
        ]

        app.dependency_overrides[get_current_user] = lambda: _user("bob")
        assert client.get(f"/api/conversations/{session_id}").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_conversation_list_does_not_expose_internal_blackboard_fields():
    session_id = f"conversation-test-{uuid4()}"
    state_manager.update_state(session_id, {
        "conversation_owner": "alice",
        "conversation_title": "视觉任务入门",
        "conversation_messages": [{"role": "user", "text": "什么是分割？"}],
        "history": ["internal agent trace"],
        "learner_profile": {"private_note": "internal"},
    })

    try:
        app.dependency_overrides[get_current_user] = lambda: _user("alice")
        response = client.get("/api/conversations")
        assert response.status_code == 200
        item = next(row for row in response.json()["conversations"] if row["session_id"] == session_id)
        assert item == {
            "session_id": session_id,
            "title": "视觉任务入门",
            "message_count": 1,
        }
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)
