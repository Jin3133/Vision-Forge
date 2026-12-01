from uuid import uuid4

from fastapi.testclient import TestClient

from main import app


def _account(client: TestClient, prefix: str):
    username = f"{prefix}_{uuid4().hex[:10]}"
    password = "learning-state-2026"
    assert client.post("/api/users/register", json={"username": username, "password": password, "name": prefix}).status_code == 200
    login = client.post("/api/users/login", json={"username": username, "password": password})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_learning_state_is_persistent_and_account_scoped():
    with TestClient(app) as client:
        alice = _account(client, "learn_alice")
        bob = _account(client, "learn_bob")
        payload = {
            "stagesVersion": 2,
            "onboarded": True,
            "goal": "农业遥感",
            "mainStages": [{"id": 1, "title": "理解基础概念", "done": True}],
            "knowledgeMap": {"分割": 72},
        }

        saved = client.put("/api/learning-state", headers=alice, json=payload)
        assert saved.status_code == 200
        assert client.get("/api/learning-state", headers=alice).json()["state"]["knowledgeMap"] == {"分割": 72}
        assert client.get("/api/learning-state", headers=bob).json()["state"] is None
