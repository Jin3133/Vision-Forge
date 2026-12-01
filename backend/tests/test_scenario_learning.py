"""情景学习对话不依赖真实大模型的回归测试。"""

from agents.chat_agent import ChatAgent
from core.state import TaskState, state_manager
from fastapi.testclient import TestClient
from main import app
from services.biz_logic.auth import get_current_user
from services.models.user import User


def _user(username: str = "scenario-user") -> User:
    return User(username=username, password="unused", name=username, role="student")


def test_learning_progress_and_summary_survive_reload():
    session_id = "test-leaf-learning-progress"
    state_manager.clear_state(session_id)
    client = TestClient(app)
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        empty_payload = client.get(f"/api/learning-sessions/{session_id}").json()
        assert empty_payload["learning"] is None
        assert empty_payload["learning_context"] == {}
        started = client.post(
            f"/api/learning-sessions/{session_id}/start",
            json={"scenario_id": "leaf_lesion"},
        ).json()["learning"]
        assert started["summary"] is None
        assert started["evidence"] == []

        answered = client.post(
            f"/api/learning-sessions/{session_id}/answer",
            json={"choice": "detection"},
        ).json()["learning"]
        assert answered["evidence"] == [
            {"kind": "task_choice", "choice": "detection", "correct": False}
        ]
        assert "还需要区分" in answered["summary"]["uncertain"]
        assert "掌握" not in answered["summary"]["observed"]
        assert client.get(f"/api/learning-sessions/{session_id}").json()["learning"] == answered
        assert client.post(
            f"/api/learning-sessions/{session_id}/start",
            json={"scenario_id": "leaf_lesion"},
        ).json()["learning"] == answered
        after_open = client.post(
            f"/api/learning-sessions/{session_id}/resources/task_comparison/open"
        ).json()["learning"]
        assert after_open["evidence"] == answered["evidence"]
        assert "已打开的任务卡" in after_open["next_step"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_answer_requires_a_started_scenario():
    session_id = "test-leaf-unstarted"
    state_manager.clear_state(session_id)
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        response = TestClient(app).post(
            f"/api/learning-sessions/{session_id}/answer",
            json={"choice": "segmentation"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_on_demand_resources_and_followup_evidence_survive_reload():
    session_id = "test-leaf-resources"
    state_manager.clear_state(session_id)
    client = TestClient(app)
    app.dependency_overrides[get_current_user] = lambda: _user()
    base = f"/api/learning-sessions/{session_id}"
    try:
        client.post(f"{base}/start", json={"scenario_id": "leaf_lesion"})
        resources = client.get(f"{base}/resources").json()["resources"]
        assert [item["id"] for item in resources] == ["task_comparison", "followup_practice"]
        assert client.post(f"{base}/resources/followup_practice/answer", json={"choice": "detection"}).status_code == 404

        opened = client.post(f"{base}/resources/task_comparison/open").json()["learning"]
        assert opened["opened_resource_ids"] == ["task_comparison"]
        assert opened["evidence"] == []  # 看过资料不等于已经学会
        client.post(f"{base}/resources/followup_practice/open")
        answered = client.post(f"{base}/resources/followup_practice/answer", json={"choice": "detection"}).json()["learning"]
        assert answered["evidence"] == [{"kind": "followup_choice", "choice": "detection", "correct": True}]
        assert "还没有完成" in answered["summary"]["uncertain"]

        both = client.post(f"{base}/answer", json={"choice": "segmentation"}).json()["learning"]
        assert len(both["evidence"]) == 2
        assert "不能确认" in both["summary"]["uncertain"]
        assert client.get(base).json()["learning"] == both
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_learning_session_rejects_another_account():
    session_id = "test-leaf-account-isolation"
    state_manager.clear_state(session_id)
    client = TestClient(app)
    try:
        app.dependency_overrides[get_current_user] = lambda: _user("alice")
        assert client.post(f"/api/learning-sessions/{session_id}/start", json={"scenario_id": "leaf_lesion"}).status_code == 200
        app.dependency_overrides[get_current_user] = lambda: _user("bob")
        assert client.get(f"/api/learning-sessions/{session_id}").status_code == 404
        assert client.post(f"/api/learning-sessions/{session_id}/answer", json={"choice": "segmentation"}).status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        state_manager.clear_state(session_id)


def test_leaf_scenario_answer_is_available_to_tutor(monkeypatch):
    captured = {}

    def fake_call(_self, user_input, temperature):
        captured["prompt"] = user_input
        return "分割能圈出病斑的像素级区域。"

    monkeypatch.setattr(ChatAgent, "call_llm", fake_call)
    state = TaskState(
        session_id="scenario-test",
        user_intent="我选了目标检测，为什么不够？",
        learner_profile={
            "scenario_learning": {
                "scenario_id": "leaf_lesion",
                "check_answer": "detection",
            }
        },
    )

    result = ChatAgent().run(state)

    assert "叶片" in captured["prompt"]
    assert "detection" in captured["prompt"]
    assert "无需完成模型训练" in captured["prompt"]
    assert result["evaluation_results"]["tutor_response"] == "分割能圈出病斑的像素级区域。"
