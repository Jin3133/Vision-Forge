from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base, get_db
from main import app
from services.api.v1 import experiments as experiments_api
from services.biz_logic.auth import get_current_user


def valid_canvas():
    return {
        "schema_version": "canvas.v1", "canvas_id": "can_exp", "canvas_revision": 1,
        "task_type": "image_classification", "dataset_version_id": "dsv_builtin_cifar10",
        "nodes": [
            {"id": "resize", "type": "PROCESSING", "name": "Resize"},
            {"id": "norm", "type": "PROCESSING", "name": "Normalize"},
            {"id": "backbone", "type": "BACKBONE", "name": "ResNet50", "params": {"pretrained": False, "freeze": True}},
            {"id": "head", "type": "HEAD", "name": "Classification_Head"},
        ],
        "edges": [
            {"id": "e1", "source": "resize", "target": "norm"},
            {"id": "e2", "source": "norm", "target": "backbone"},
            {"id": "e3", "source": "backbone", "target": "head"},
        ],
    }


def test_experiment_can_be_created_queried_and_cancelled(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'experiments.db'}")
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_db():
        with test_session() as db:
            yield db

    submitted = []
    monkeypatch.setattr(experiments_api.settings, "EXPERIMENT_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setattr(experiments_api.training_manager, "submit", submitted.append)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=7)
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/experiments", json={"title": "测试实验", "canvas": valid_canvas(), "training": {"epochs": 1}})
            experiment_id = created.json()["data"]["experiment_id"]
            second = client.post("/api/v1/experiments", json={"title": "对比实验", "canvas": valid_canvas(), "training": {"epochs": 2}})
            second_id = second.json()["data"]["experiment_id"]
            queried = client.get(f"/api/v1/experiments/{experiment_id}")
            compared = client.get(f"/api/v1/experiments/compare?ids={experiment_id},{second_id}")
            cancelled = client.post(f"/api/v1/experiments/{experiment_id}/cancel")

        assert created.status_code == 202
        assert submitted == [experiment_id, second_id]
        assert queried.json()["data"]["experiment_spec"]["training"]["epochs"] == 1
        assert [item["id"] for item in compared.json()["data"]] == [experiment_id, second_id]
        assert cancelled.status_code == 202
        assert cancelled.json()["data"]["state"] == "CANCELLED"
        assert (tmp_path / "artifacts" / experiment_id / "config" / "experiment_spec.json").exists()
    finally:
        app.dependency_overrides.clear()
