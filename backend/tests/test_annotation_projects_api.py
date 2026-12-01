import io
import zipfile
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base, get_db
from main import app
from services.api.v1 import annotation_projects as annotation_api
from services.api.v1 import datasets as datasets_api
from services.biz_logic.auth import get_current_user


def classification_zip():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for split in ("train", "val"):
            for label, color in (("cat", "red"), ("dog", "blue")):
                image = io.BytesIO()
                Image.new("RGB", (12, 12), color=color).save(image, format="PNG")
                archive.writestr(f"dataset/{split}/{label}/{split}-{label}.png", image.getvalue())
    return output.getvalue()


class FakeLabelStudioClient:
    def __init__(self):
        self.tasks = []
        self.label_config = ""

    def create_project(self, title, label_config):
        self.label_config = label_config
        return 321

    def import_tasks(self, project_id, tasks):
        assert project_id == 321
        self.tasks = tasks

    def create_local_storage(self, project_id, path):
        assert project_id == 321
        assert path.endswith("/training")

    def delete_project(self, project_id):
        self.tasks = []

    def export_json(self, project_id):
        assert project_id == 321
        exported = []
        for index, data in enumerate(self.tasks, start=1):
            choice = "dog" if index == 1 else "cat"
            exported.append({
                "id": index, "data": data,
                "annotations": [{
                    "id": index, "created_at": f"2026-01-0{index}T00:00:00Z",
                    "result": [{"from_name": "label", "value": {"choices": [choice]}}],
                }],
            })
        return exported


def test_create_and_sync_annotation_project_creates_immutable_dataset_version(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'annotations.db'}")
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_db():
        with test_session() as db:
            yield db

    fake = FakeLabelStudioClient()
    storage = tmp_path / "storage"
    monkeypatch.setattr(datasets_api.settings, "DATASET_STORAGE_ROOT", str(storage))
    monkeypatch.setattr(annotation_api.settings, "DATASET_STORAGE_ROOT", str(storage))
    monkeypatch.setattr(annotation_api.settings, "LABEL_STUDIO_PUBLIC_URL", "http://labels.test")
    monkeypatch.setattr(annotation_api, "get_label_studio_client", lambda: fake)
    # 服务模块持有同一个 settings 对象，显式设置可让任务 URL 计算使用测试根目录。
    monkeypatch.setattr("core.label_studio_service.settings.DATASET_STORAGE_ROOT", str(storage))
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=8)
    try:
        with TestClient(app) as client:
            upload = client.post(
                "/api/v1/datasets/upload", data={"name": "待复核分类", "source_format": "imagenet_with_subset_dirs"},
                files={"archive": ("dataset.zip", classification_zip(), "application/zip")},
            )
            source_id = upload.json()["data"]["version"]["id"]
            created = client.post("/api/v1/annotation-projects", json={"source_version_id": source_id, "title": "分类复核"})
            project = created.json()["data"]
            duplicate_project = client.post("/api/v1/annotation-projects", json={"source_version_id": source_id, "title": "重复复核"})
            synced = client.post(f"/api/v1/annotation-projects/{project['id']}/sync")
            repeated_sync = client.post(f"/api/v1/annotation-projects/{project['id']}/sync")
            listed = client.get("/api/v1/datasets")
            app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=9)
            other_users_projects = client.get("/api/v1/annotation-projects")
            hidden_from_other_user = client.get(f"/api/v1/annotation-projects/{project['id']}")
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201, created.text
    assert project["label_studio_url"] == "http://labels.test/projects/321/data"
    assert len(fake.tasks) == 4
    assert duplicate_project.status_code == 409
    assert duplicate_project.json()["detail"]["error_code"] == "ANNOTATION_PROJECT_EXISTS"
    assert all(task["image"].startswith("/data/local-files/?d=") for task in fake.tasks)
    assert '<Choice value="cat"/>' in fake.label_config
    assert synced.status_code == 201, synced.text
    version = synced.json()["data"]["version"]
    assert version["parent_version_id"] == source_id
    assert version["source_format"] == "label_studio_json"
    assert version["quality_report"]["annotation_count"] == 4
    assert repeated_sync.status_code == 200
    assert repeated_sync.json()["data"]["created"] is False
    assert repeated_sync.json()["data"]["version"]["id"] == version["id"]
    assert len(listed.json()["data"][0]["versions"]) == 2
    assert other_users_projects.json()["data"] == []
    assert hidden_from_other_user.status_code == 404


def test_webhook_requires_secret(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'webhook.db'}")
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_db():
        with test_session() as db:
            yield db

    monkeypatch.setattr(annotation_api.settings, "LABEL_STUDIO_WEBHOOK_SECRET", "expected")
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            denied = client.post("/api/v1/annotation-projects/webhook/events", json={"action": "ANNOTATION_CREATED"})
            accepted = client.post(
                "/api/v1/annotation-projects/webhook/events", json={"action": "ANNOTATION_CREATED"},
                headers={"X-Vision-Forge-Webhook-Secret": "expected"},
            )
    finally:
        app.dependency_overrides.clear()
    assert denied.status_code == 401
    assert accepted.status_code == 202
