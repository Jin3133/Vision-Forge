import io
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base, get_db
from core.dataset_service import DatasetImportError, safe_extract_zip
from main import app
from services.api.v1 import datasets as datasets_api
from services.biz_logic.auth import get_current_user
from services.data_services.dataset_registry import get_dataset_version


def classification_zip():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for split in ("train", "val"):
            for label, color in (("cat", "red"), ("dog", "blue")):
                image = io.BytesIO()
                Image.new("RGB", (16, 16), color=color).save(image, format="PNG")
                archive.writestr(f"dataset/{split}/{label}/{split}-{label}.png", image.getvalue())
    return output.getvalue()


def test_upload_creates_immutable_datumaro_version_and_training_view(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'datasets.db'}")
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_db():
        with test_session() as db:
            yield db

    monkeypatch.setattr(datasets_api.settings, "DATASET_STORAGE_ROOT", str(tmp_path / "storage"))
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=11)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/datasets/upload",
                data={"name": "猫狗分类", "source_format": "imagenet_with_subset_dirs"},
                files={"archive": ("cats-dogs.zip", classification_zip(), "application/zip")},
            )
            version_id = response.json()["data"]["version"]["id"]
            converted = client.post(f"/api/v1/datasets/versions/{version_id}/convert", json={"target_format": "voc"})
            listed = client.get("/api/v1/datasets")
        assert response.status_code == 201, response.text
        version = response.json()["data"]["version"]
        assert version["status"] == "READY"
        assert version["class_names"] == ["cat", "dog"]
        assert version["subset_stats"] == {"train": 2, "val": 2}
        assert version["quality_report"]["invalid_images"] == 0
        assert converted.status_code == 201, converted.text
        assert converted.json()["data"]["internal_format"] == "voc"
        assert converted.json()["data"]["parent_version_id"] == version["id"]
        assert listed.json()["data"][0]["versions"][0]["content_hash"].startswith("sha256:")
        with test_session() as db:
            trusted = get_dataset_version(version["id"], db, owner_user_id=11)
            assert trusted["root_dir"]
            assert get_dataset_version(version["id"], db, owner_user_id=12) is None
    finally:
        app.dependency_overrides.clear()


def test_zip_path_traversal_is_rejected(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.png", b"not-an-image")
    with pytest.raises(DatasetImportError, match="路径穿越"):
        safe_extract_zip(archive, tmp_path / "output")


def test_zip_case_colliding_paths_are_rejected(tmp_path):
    archive = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("train/cat/A.png", b"first")
        bundle.writestr("train/cat/a.png", b"second")
    with pytest.raises(DatasetImportError, match="大小写冲突"):
        safe_extract_zip(archive, tmp_path / "duplicate-output")
