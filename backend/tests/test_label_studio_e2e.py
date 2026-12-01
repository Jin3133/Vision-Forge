"""真实 Label Studio 联调；默认跳过，需要显式提供本地服务环境变量。"""
import io
import os
import zipfile

import httpx
import pytest
from PIL import Image


BACKEND_URL = os.getenv("VISION_FORGE_E2E_BASE_URL")
LABEL_STUDIO_URL = os.getenv("VISION_FORGE_E2E_LABEL_STUDIO_URL")
LABEL_STUDIO_API_KEY = os.getenv("VISION_FORGE_E2E_LABEL_STUDIO_API_KEY")

pytestmark = pytest.mark.skipif(
    not all((BACKEND_URL, LABEL_STUDIO_URL, LABEL_STUDIO_API_KEY)),
    reason="需要显式配置 Vision Forge 与 Label Studio 联调服务",
)


def _classification_archive() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for split in ("train", "val"):
            for label, color in (("cat", "red"), ("dog", "blue")):
                image = io.BytesIO()
                Image.new("RGB", (24, 24), color=color).save(image, format="PNG")
                archive.writestr(f"dataset/{split}/{label}/{split}-{label}.png", image.getvalue())
    return output.getvalue()


def test_real_label_studio_round_trip():
    from label_studio_sdk import LabelStudio

    backend = httpx.Client(base_url=BACKEND_URL, timeout=120, trust_env=False)
    login = backend.post("/api/users/login", json={"username": "e2e-admin", "password": "vf-e2e-admin-2026"})
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    uploaded = backend.post(
        "/api/v1/datasets/upload",
        headers=headers,
        data={"name": "Label Studio E2E", "source_format": "imagenet_with_subset_dirs"},
        files={"archive": ("classification.zip", _classification_archive(), "application/zip")},
    )
    uploaded.raise_for_status()
    source_version = uploaded.json()["data"]["version"]

    created = backend.post(
        "/api/v1/annotation-projects", headers=headers,
        json={"source_version_id": source_version["id"], "title": "Vision Forge 真实联调"},
    )
    assert created.is_success, created.text
    project = created.json()["data"]

    label_studio = LabelStudio(base_url=LABEL_STUDIO_URL, api_key=LABEL_STUDIO_API_KEY)
    tasks = list(label_studio.tasks.list(project=project["label_studio_project_id"]))
    assert len(tasks) == 4
    media_response = httpx.get(
        f"{LABEL_STUDIO_URL}{tasks[0].data['image']}", timeout=30, trust_env=False,
        headers={"Authorization": f"Token {LABEL_STUDIO_API_KEY}"},
    )
    assert media_response.status_code == 200

    for index, task in enumerate(tasks):
        choice = "cat" if index % 2 == 0 else "dog"
        label_studio.annotations.create(
            id=task.id, project=project["label_studio_project_id"],
            result=[{
                "from_name": "label", "to_name": "image", "type": "choices",
                "origin": "manual", "value": {"choices": [choice]},
            }],
        )

    synced = backend.post(f"/api/v1/annotation-projects/{project['id']}/sync", headers=headers)
    synced.raise_for_status()
    result = synced.json()["data"]
    assert result["project"]["completed_count"] == 4
    assert result["version"]["parent_version_id"] == source_version["id"]
    assert result["version"]["source_format"] == "label_studio_json"
    assert result["version"]["quality_report"]["annotation_count"] == 4

    versions = backend.get("/api/v1/datasets", headers=headers)
    versions.raise_for_status()
    all_version_ids = [
        version["id"]
        for dataset in versions.json()["data"]
        for version in dataset["versions"]
    ]
    assert result["version"]["id"] in all_version_ids
