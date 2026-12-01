from fastapi.testclient import TestClient

from core.canvas_compiler import CanvasGraph, CompileError, TrainingParams, compile_canvas
from main import app
from services.data_services.dataset_registry import get_dataset_version


def valid_canvas():
    return {
        "schema_version": "canvas.v1",
        "canvas_id": "can_test",
        "canvas_revision": 1,
        "task_type": "image_classification",
        "dataset_version_id": "dsv_builtin_cifar10",
        "nodes": [
            {"id": "resize", "type": "PROCESSING", "name": "Resize", "params": {}},
            {"id": "norm", "type": "PROCESSING", "name": "Normalize", "params": {}},
            {"id": "backbone", "type": "BACKBONE", "name": "ResNet50", "params": {}},
            {"id": "head", "type": "HEAD", "name": "Classification_Head", "params": {}},
        ],
        "edges": [
            {"id": "e1", "source": "resize", "target": "norm"},
            {"id": "e2", "source": "norm", "target": "backbone"},
            {"id": "e3", "source": "backbone", "target": "head"},
        ],
    }


def do_compile(raw):
    return compile_canvas(CanvasGraph.model_validate(raw), TrainingParams(), get_dataset_version("dsv_builtin_cifar10"))


def test_valid_canvas_compiles_with_defaults_and_stable_hash():
    first = do_compile(valid_canvas())
    second_raw = valid_canvas()
    second_raw["metadata"] = {"title": "不参与哈希"}
    second_raw["nodes"][0]["ui"] = {"position": {"x": 99, "y": 42}}
    second = do_compile(second_raw)

    spec = first["experiment_spec"]
    assert spec["pipeline"]["resize"]["size"] == [224, 224]
    assert spec["dataset"]["num_classes"] == 10
    assert spec["model"]["head"]["in_features"] == 2048
    assert spec["config_hash"] == second["experiment_spec"]["config_hash"]

    dataset_a = {**get_dataset_version("dsv_builtin_cifar10"), "root_dir": "/machine-a/data", "content_hash": "sha256:same"}
    dataset_b = {**dataset_a, "root_dir": "/machine-b/data"}
    canvas = CanvasGraph.model_validate(valid_canvas())
    assert compile_canvas(canvas, TrainingParams(), dataset_a)["experiment_spec"]["config_hash"] == compile_canvas(canvas, TrainingParams(), dataset_b)["experiment_spec"]["config_hash"]


def test_supported_backbones_compile_to_real_torchvision_models():
    expected = {"ViT_Base": ("vit_b_16", 768), "Swin_Transformer": ("swin_b", 1024), "EfficientNetV2": ("efficientnet_v2_s", 1280)}
    for catalog_name, (runtime_name, features) in expected.items():
        raw = valid_canvas()
        raw["nodes"][2] = {"id": "backbone", "type": "BACKBONE", "name": catalog_name, "params": {}}
        result = do_compile(raw)
        assert result["experiment_spec"]["model"]["backbone"]["name"] == runtime_name
        assert result["experiment_spec"]["model"]["head"]["in_features"] == features
        compile(result["generated_project"]["files"]["train.py"], "train.py", "exec") if "generated_project" in result else None


def test_teaching_only_node_is_rejected():
    raw = valid_canvas()
    raw["nodes"][2] = {"id": "backbone", "type": "BACKBONE", "name": "DINO_v2", "params": {}}
    try:
        do_compile(raw)
        assert False, "expected CompileError"
    except CompileError as error:
        assert error.error_code == "NODE_NOT_EXECUTABLE"


def test_cycle_and_invalid_parameter_are_rejected():
    cyclic = valid_canvas()
    cyclic["edges"].append({"id": "e4", "source": "head", "target": "resize"})
    try:
        do_compile(cyclic)
        assert False, "expected CompileError"
    except CompileError as error:
        assert error.error_code == "GRAPH_CYCLE_DETECTED"

    invalid = valid_canvas()
    invalid["nodes"][0]["params"] = {"target_size": 2048}
    try:
        do_compile(invalid)
        assert False, "expected CompileError"
    except CompileError as error:
        assert error.error_code == "PARAM_OUT_OF_RANGE"


def test_compile_endpoint_returns_structured_success_and_error():
    with TestClient(app) as client:
        success = client.post("/api/v1/canvases/compile", json={"canvas": valid_canvas(), "training": {}})
        bad = valid_canvas()
        bad["schema_version"] = "canvas.v0"
        failure = client.post("/api/v1/canvases/compile", json={"canvas": bad})

    assert success.status_code == 200
    assert success.json()["data"]["valid"] is True
    project = success.json()["data"]["generated_project"]
    assert project["entrypoint"] == "train.py"
    assert "vision_forge_colab.ipynb" in project["files"]
    compile(project["files"]["train.py"], "train.py", "exec")
    assert failure.status_code == 422
    assert failure.json()["error_code"] == "UNSUPPORTED_SCHEMA_VERSION"
    assert failure.json()["trace_id"].startswith("trc_")
