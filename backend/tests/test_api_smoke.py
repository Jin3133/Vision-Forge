"""不调用外部大模型的 API 冒烟测试。"""

from fastapi.testclient import TestClient

from main import app
from services.biz_logic.auth import get_current_user
from services.models.user import User


client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "data": {"service": "vision-forge-api", "ready": True},
    }


def test_empty_canvas_evaluation_returns_actionable_error():
    app.dependency_overrides[get_current_user] = lambda: User(id=1, username='smoke', password='unused')
    try:
        response = client.post('/api/v1/agent/evaluate', json={
            'session_id': 'smoke-empty-canvas', 'user_intent': '搭建图像分类模型',
            'sandbox_config': {'nodes': [], 'edges': []},
        })
        assert response.status_code == 200
        assert response.json() == {'status': 'error', 'message': '画布为空，请先添加节点'}
    finally:
        app.dependency_overrides.pop(get_current_user, None)



def test_canvas_sync_requires_authentication():
    response = client.post(
        "/api/canvas/sync",
        json={
            "session_id": "smoke-test",
            "sandbox_config": {"nodes": [{"name": "缺少 id 和 type"}], "edges": []},
        },
    )

    assert response.status_code == 401

