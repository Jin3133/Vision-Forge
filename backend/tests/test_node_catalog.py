from core.node_catalog import (
    MVP_NODE_EXECUTION,
    MVP_TASK_TYPE,
    NODE_CATALOG,
    get_catalog_payload,
)
from fastapi.testclient import TestClient
from main import app


def test_every_node_is_teachable_and_only_frozen_mvp_nodes_are_executable():
    executable = set()
    for nodes in NODE_CATALOG.values():
        for node in nodes:
            capabilities = node["capabilities"]
            assert capabilities["teachable"] is True
            if capabilities["executable"]:
                executable.add(node["name"])
                assert capabilities["tasks"] == [MVP_TASK_TYPE]
            else:
                assert capabilities["execution_level"] == "teaching_only"
                assert capabilities["tasks"] == []

    assert executable == set(MVP_NODE_EXECUTION)


def test_catalog_payload_exposes_versioned_mvp_contract():
    payload = get_catalog_payload()

    assert payload["schema_version"] == "node-catalog.v1"
    assert payload["mvp"]["task_type"] == "image_classification"
    assert payload["mvp"]["status"] == "capability_frozen"
    assert payload["total_categories"] == 5
    assert payload["total_nodes"] == sum(
        len(nodes) for nodes in NODE_CATALOG.values()
    )


def test_public_catalog_endpoint_needs_no_login():
    with TestClient(app) as client:
        response = client.get("/api/v1/node-catalog")

    assert response.status_code == 200
    assert response.json()["mvp"]["task_type"] == "image_classification"
