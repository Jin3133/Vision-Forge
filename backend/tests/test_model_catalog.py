from fastapi.testclient import TestClient

from core.model_catalog import MODEL_CATALOG, get_model_catalog_payload, list_models
from main import app


def test_catalog_entries_have_traceable_fixed_github_sources():
    assert 3 <= len(MODEL_CATALOG) <= 5
    ids = set()
    for model in MODEL_CATALOG:
        assert model["id"] not in ids
        ids.add(model["id"])
        assert model["github_repo"].startswith("https://github.com/")
        assert model["upstream_ref"] not in {"main", "master", "latest", ""}
        assert model["code_license"]
        assert model["weights_source"]
        assert model["weights_license"]
        assert model["runtime"]["status"] in {"verified", "catalog_only"}
        assert model["teaching"]["why_recommended"]
        assert model["teaching"]["limitations"]


def test_verified_model_is_first_and_semantic_filter_is_deterministic():
    models = list_models(task_type="semantic_segmentation")

    assert models[0]["id"] == "torchvision-deeplabv3-resnet50"
    assert models[0]["runtime"]["status"] == "verified"
    assert all("semantic_segmentation" in model["task_types"] for model in models)


def test_catalog_payload_has_versioned_source_policy():
    payload = get_model_catalog_payload(runtime_status="verified")

    assert payload["schema_version"] == "model-catalog.v1"
    assert payload["source_policy"] == "curated_github_only"
    assert payload["total"] == 1


def test_public_model_catalog_endpoints_need_no_login():
    with TestClient(app) as client:
        response = client.get("/api/v1/model-catalog", params={"task_type": "semantic_segmentation"})
        detail = client.get("/api/v1/model-catalog/torchvision-deeplabv3-resnet50")
        missing = client.get("/api/v1/model-catalog/not-a-model")

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert detail.status_code == 200
    assert detail.json()["model"]["runtime"]["status"] == "verified"
    assert missing.status_code == 404


def test_verified_torchvision_adapter_initializes_without_downloading_weights():
    from torchvision.models.segmentation import deeplabv3_resnet50

    model = deeplabv3_resnet50(weights=None, weights_backbone=None)

    assert model.__class__.__name__ == "DeepLabV3"

