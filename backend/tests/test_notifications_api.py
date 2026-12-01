from uuid import uuid4

from fastapi.testclient import TestClient

from main import app


def register_and_headers(client: TestClient):
    username = f"notify_{uuid4().hex[:10]}"
    password = "notify-pass-2026"
    response = client.post("/api/users/register", json={"username": username, "password": password, "name": "通知测试"})
    assert response.status_code == 200
    login = client.post("/api/users/login", json={"username": username, "password": password})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_notifications_are_account_scoped_and_persistent():
    with TestClient(app) as client:
        first_headers = register_and_headers(client)
        second_headers = register_and_headers(client)

        first = client.get("/api/notifications", headers=first_headers)
        assert first.status_code == 200
        items = first.json()["data"]
        assert len(items) == 1
        assert items[0]["title"] == "欢迎使用 Vision-Forge"
        notification_id = items[0]["id"]

        second = client.get("/api/notifications", headers=second_headers)
        assert all(item["id"] != notification_id for item in second.json()["data"])

        marked = client.post(f"/api/notifications/{notification_id}/read", headers=first_headers)
        assert marked.status_code == 200
        assert client.get("/api/notifications", headers=first_headers).json()["data"][0]["read"] is True

        forbidden = client.delete(f"/api/notifications/{notification_id}", headers=second_headers)
        assert forbidden.status_code == 404
        deleted = client.delete(f"/api/notifications/{notification_id}", headers=first_headers)
        assert deleted.status_code == 200
        assert client.get("/api/notifications", headers=first_headers).json()["data"] == []

