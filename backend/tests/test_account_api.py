from uuid import uuid4

from fastapi.testclient import TestClient

from main import app


def test_profile_and_password_are_persisted_by_account():
    username = f"account_{uuid4().hex[:10]}"
    old_password = "old-password-2026"
    new_password = "new-password-2026"
    with TestClient(app) as client:
        assert client.post("/api/users/register", json={"username": username, "password": old_password, "name": "初始姓名"}).status_code == 200
        login = client.post("/api/users/login", json={"username": username, "password": old_password})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        updated = client.put("/api/users/me", headers=headers, json={
            "name": "更新姓名", "avatar": "🚀", "student_id": "S2026001",
            "college": "计算机学院", "major": "软件工程", "email": "student@example.com", "phone": "13800000000",
        })
        assert updated.status_code == 200
        assert updated.json()["student_id"] == "S2026001"
        assert client.get("/api/users/me", headers=headers).json()["college"] == "计算机学院"

        changed = client.post("/api/users/change-password", headers=headers, json={"old_password": old_password, "new_password": new_password})
        assert changed.status_code == 200
        assert client.post("/api/users/login", json={"username": username, "password": old_password}).status_code == 401
        assert client.post("/api/users/login", json={"username": username, "password": new_password}).status_code == 200


def test_public_registration_cannot_elevate_role_or_list_users():
    username = f"public_{uuid4().hex[:10]}"
    password = "public-password-2026"
    with TestClient(app) as client:
        registered = client.post("/api/users/register", json={
            "username": username,
            "password": password,
            "name": "公开注册用户",
            "role": "admin",
        })
        assert registered.status_code == 200

        login = client.post("/api/users/login", json={"username": username, "password": password})
        assert login.status_code == 200
        assert login.json()["role"] == "student"

        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assert client.get("/api/users/list", headers=headers).status_code == 403

