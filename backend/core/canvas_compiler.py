"""CanvasGraph v1 到 ExperimentSpec v1 的确定性编译器。"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from core.node_catalog import MVP_TASK_TYPE, NAME_TO_TYPE, get_node_info


class CanvasNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128)
    type: Literal["PROCESSING", "BACKBONE", "ADAPTER", "HEAD"]
    name: str
    spec_version: Literal["1.0"] = "1.0"
    params: Dict[str, Any] = Field(default_factory=dict)
    ui: Dict[str, Any] = Field(default_factory=dict)


class CanvasEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128)
    source: str
    target: str
    source_handle: str = "output"
    target_handle: str = "input"


class CanvasGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["canvas.v1"]
    canvas_id: str = Field(min_length=1, max_length=128)
    canvas_revision: int = Field(ge=1)
    task_type: Literal["image_classification"]
    dataset_version_id: str = Field(min_length=1, max_length=128)
    nodes: List[CanvasNode]
    edges: List[CanvasEdge]
    metadata: Dict[str, Any] = Field(default_factory=dict)


class TrainingParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epochs: int = Field(default=5, ge=1, le=20)
    batch_size: int = Field(default=16, ge=1, le=64)
    learning_rate: float = Field(default=0.001, ge=1e-6, le=0.1)
    optimizer: Literal["adamw", "sgd"] = "adamw"
    weight_decay: float = Field(default=0.0001, ge=0, le=0.1)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)
    num_workers: int = Field(default=2, ge=0, le=4)
    timeout_minutes: int = Field(default=30, ge=1, le=60)


class CompileError(Exception):
    def __init__(self, error_code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}


PARAM_SPECS = {
    "Resize": {
        "target_size": (224, lambda v: isinstance(v, int) and not isinstance(v, bool) and 32 <= v <= 512),
        "keep_ratio": (False, lambda v: isinstance(v, bool)),
    },
    "Normalize": {
        "mean": ([0.485, 0.456, 0.406], lambda v: _float_triplet(v, positive=False)),
        "std": ([0.229, 0.224, 0.225], lambda v: _float_triplet(v, positive=True)),
    },
    "Random_Flip": {
        "flip_mode": ("horizontal", lambda v: v in {"horizontal", "vertical"}),
        "probability": (0.5, lambda v: _number(v) and 0 <= v <= 1),
    },
    "ResNet50": {
        "pretrained": (False, lambda v: isinstance(v, bool)),
        "freeze": (False, lambda v: isinstance(v, bool)),
    },
    "ViT_Base": {"pretrained": (False, lambda v: isinstance(v, bool)), "freeze": (False, lambda v: isinstance(v, bool))},
    "Swin_Transformer": {"pretrained": (False, lambda v: isinstance(v, bool)), "freeze": (False, lambda v: isinstance(v, bool))},
    "EfficientNetV2": {"pretrained": (False, lambda v: isinstance(v, bool)), "freeze": (False, lambda v: isinstance(v, bool))},
    "BitFit": {
        "enabled": (True, lambda v: isinstance(v, bool)),
        "bias_lr": (0.001, lambda v: _number(v) and 1e-6 <= v <= 0.1),
    },
    "Classification_Head": {},
}

EXECUTABLE_BACKBONES = {
    "ResNet50": {"runtime_name": "resnet50", "output_features": 2048, "total_parameters": 25_557_032},
    "ViT_Base": {"runtime_name": "vit_b_16", "output_features": 768, "total_parameters": 86_567_656},
    "Swin_Transformer": {"runtime_name": "swin_b", "output_features": 1024, "total_parameters": 87_768_224},
    "EfficientNetV2": {"runtime_name": "efficientnet_v2_s", "output_features": 1280, "total_parameters": 21_458_488},
}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _float_triplet(value: Any, *, positive: bool) -> bool:
    if not isinstance(value, list) or len(value) != 3:
        return False
    return all(_number(item) and (0 < item <= 1 if positive else 0 <= item <= 1) for item in value)


def _normalize_params(node: CanvasNode, num_classes: int) -> Dict[str, Any]:
    if node.name == "Classification_Head":
        unknown = set(node.params) - {"num_classes"}
        if unknown:
            raise CompileError("PARAM_UNKNOWN", f"{node.name} 包含未知参数：{', '.join(sorted(unknown))}", {"node_id": node.id})
        requested = node.params.get("num_classes", num_classes)
        if requested != num_classes:
            raise CompileError("DATASET_CLASS_MISMATCH", "分类头类别数必须与数据集一致。", {"node_id": node.id, "expected": num_classes, "actual": requested})
        return {"num_classes": num_classes}

    schema = PARAM_SPECS[node.name]
    unknown = set(node.params) - set(schema)
    if unknown:
        raise CompileError("PARAM_UNKNOWN", f"{node.name} 包含未知参数：{', '.join(sorted(unknown))}", {"node_id": node.id})
    result = {}
    for key, (default, validator) in schema.items():
        value = node.params.get(key, default)
        if not validator(value):
            raise CompileError("PARAM_OUT_OF_RANGE", f"{node.name}.{key} 超出 MVP 允许范围。", {"node_id": node.id, "field": key, "value": value})
        result[key] = value
    return result


def compile_canvas(canvas: CanvasGraph, training: TrainingParams, dataset: Dict[str, Any]) -> Dict[str, Any]:
    """校验并编译画布；不访问数据库、不调用 LLM、无外部副作用。"""
    if canvas.task_type != MVP_TASK_TYPE:
        raise CompileError("NODE_TASK_INCOMPATIBLE", "MVP 仅支持图像分类任务。")
    if dataset.get("version_id") != canvas.dataset_version_id:
        raise CompileError("DATASET_VERSION_NOT_FOUND", "找不到指定的数据集版本。")
    class_names = dataset.get("class_names") or []
    if not 2 <= len(class_names) <= 1000:
        raise CompileError("DATASET_CLASS_MISMATCH", "数据集类别数量必须在 2 到 1000 之间。")

    if len({node.id for node in canvas.nodes}) != len(canvas.nodes):
        raise CompileError("DUPLICATE_NODE_ID", "画布中存在重复节点 ID。")
    by_id = {node.id: node for node in canvas.nodes}
    names = [node.name for node in canvas.nodes]
    for node in canvas.nodes:
        info = get_node_info(node.name)
        if not info or info.get("capabilities", {}).get("teachable") is not True:
            raise CompileError("UNKNOWN_NODE", f"未知节点：{node.name}", {"node_id": node.id})
        if node.type != NAME_TO_TYPE.get(node.name):
            raise CompileError("UNKNOWN_NODE", f"节点类型与目录不匹配：{node.type}:{node.name}", {"node_id": node.id})
        caps = info["capabilities"]
        if not caps["executable"]:
            raise CompileError("NODE_NOT_EXECUTABLE", f"{node.name} 当前仅支持教学，不能进入训练。", {"node_id": node.id})
        if canvas.task_type not in caps["tasks"]:
            raise CompileError("NODE_TASK_INCOMPATIBLE", f"{node.name} 不支持当前任务。", {"node_id": node.id})

    required_counts = {"Resize": 1, "Normalize": 1, "Classification_Head": 1}
    for name, expected in required_counts.items():
        actual = names.count(name)
        if actual != expected:
            code = "HEAD_COUNT_INVALID" if name == "Classification_Head" else "NODE_COUNT_INVALID"
            raise CompileError(code, f"MVP 要求恰好一个 {name} 节点。", {"node": name, "expected": expected, "actual": actual})
    backbone_names = [name for name in names if name in EXECUTABLE_BACKBONES]
    if len(backbone_names) != 1:
        raise CompileError("BACKBONE_COUNT_INVALID", "图像分类画布要求恰好一个可执行主干网络。", {"actual": backbone_names})
    backbone_name = backbone_names[0]
    for name in ("Random_Flip", "BitFit"):
        if names.count(name) > 1:
            raise CompileError("NODE_COUNT_INVALID", f"MVP 最多允许一个 {name} 节点。", {"node": name})

    seen_edges = set()
    outgoing = {node.id: [] for node in canvas.nodes}
    incoming = {node.id: [] for node in canvas.nodes}
    for edge in canvas.edges:
        if edge.source not in by_id or edge.target not in by_id:
            raise CompileError("EDGE_NODE_NOT_FOUND", "连线引用了不存在的节点。", {"edge_id": edge.id})
        if edge.source == edge.target:
            raise CompileError("SELF_LOOP", "节点不能连接到自身。", {"edge_id": edge.id})
        signature = (edge.source, edge.target, edge.source_handle, edge.target_handle)
        if signature in seen_edges:
            raise CompileError("DUPLICATE_EDGE", "画布中存在重复连线。", {"edge_id": edge.id})
        seen_edges.add(signature)
        outgoing[edge.source].append(edge.target)
        incoming[edge.target].append(edge.source)

    indegree = {node_id: len(items) for node_id, items in incoming.items()}
    queue = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
    ordered_ids = []
    while queue:
        node_id = queue.pop(0)
        ordered_ids.append(node_id)
        for target in outgoing[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
                queue.sort()
    if len(ordered_ids) != len(canvas.nodes):
        raise CompileError("GRAPH_CYCLE_DETECTED", "模型结构中存在循环连接。")
    if len(canvas.edges) != len(canvas.nodes) - 1 or any(len(v) > 1 for v in outgoing.values()) or any(len(v) > 1 for v in incoming.values()):
        raise CompileError("DISCONNECTED_NODE", "MVP 的所有节点必须组成一条无分支的连续路径。")

    ordered_names = [by_id[node_id].name for node_id in ordered_ids]
    expected_order = [name for name in ["Resize", "Normalize", "Random_Flip", backbone_name, "BitFit", "Classification_Head"] if name in names]
    if ordered_names != expected_order:
        raise CompileError("EDGE_PORT_INCOMPATIBLE", f"节点顺序应为：{' → '.join(expected_order)}。", {"actual": ordered_names, "expected": expected_order})

    params = {node.name: _normalize_params(node, len(class_names)) for node in canvas.nodes}
    resize = params["Resize"]
    normalize = params["Normalize"]
    flip = params.get("Random_Flip")
    backbone = params[backbone_name]
    backbone_meta = EXECUTABLE_BACKBONES[backbone_name]
    if backbone_name == "ViT_Base" and resize["target_size"] != 224:
        raise CompileError("PARAM_OUT_OF_RANGE", "torchvision ViT-Base 当前要求 Resize.target_size 为 224。", {"node": backbone_name, "field": "target_size", "value": resize["target_size"]})
    adapter = params.get("BitFit")
    spec = {
        "schema_version": "experiment.v1",
        "task": MVP_TASK_TYPE,
        "source": {"canvas_id": canvas.canvas_id, "canvas_revision": canvas.canvas_revision, "dataset_version_id": canvas.dataset_version_id},
        "dataset": {"format": dataset.get("format", "imagefolder"), "num_classes": len(class_names), "class_names": class_names, "train_split": dataset.get("train_split", "train"), "validation_split": dataset.get("validation_split", "val"), "root_dir": dataset.get("root_dir"), "content_hash": dataset.get("content_hash")},
        "pipeline": {"resize": {"size": [resize["target_size"], resize["target_size"]], "keep_ratio": resize["keep_ratio"]}, "normalize": normalize, "train_augmentations": [] if not flip else [{"type": "random_flip", "mode": flip["flip_mode"], "probability": flip["probability"]}]},
        "model": {"backbone": {"name": backbone_meta["runtime_name"], "catalog_name": backbone_name, **backbone, "output_features": backbone_meta["output_features"]}, "adapter": None if not adapter or not adapter["enabled"] else {"name": "bitfit", **adapter}, "head": {"name": "linear_classification", "in_features": backbone_meta["output_features"], "num_classes": len(class_names)}},
        "training": training.model_dump(),
        "runtime": {"device_preference": "auto", "precision": "fp32"},
    }
    hash_input = deepcopy({key: value for key, value in spec.items() if key != "source"})
    hash_input["dataset"].pop("root_dir", None)
    hash_input["dataset_version_id"] = canvas.dataset_version_id
    canonical = json.dumps(hash_input, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    spec["config_hash"] = f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
    classifier_parameters = (backbone_meta["output_features"] + 1) * len(class_names)
    trainable_parameters = max(classifier_parameters, int(backbone_meta["total_parameters"] * 0.01)) if spec["model"]["adapter"] else (classifier_parameters if backbone["freeze"] else backbone_meta["total_parameters"])
    return {
        "normalized_canvas": {
            **canvas.model_dump(exclude={"metadata", "nodes"}),
            "nodes": [
                {**by_id[node_id].model_dump(exclude={"ui"}), "params": params[by_id[node_id].name]}
                for node_id in ordered_ids
            ],
        },
        "experiment_spec": spec,
        "warnings": [],
        "estimated": {"total_parameters": backbone_meta["total_parameters"], "trainable_parameters": trainable_parameters},
    }
