"""MLflow 官方 SDK 的薄适配层。

业务代码只依赖这个小接口；本地 SQLite、独立 Tracking Server 或云端 MLflow
均通过 tracking URI 切换，不在训练器里散落 MLflow 配置。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict


def _flatten(values: Dict[str, Any], prefix: str = "") -> Dict[str, str]:
    result = {}
    for key, value in values.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            result.update(_flatten(value, name))
        elif isinstance(value, list):
            result[name] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        elif value is None:
            result[name] = "null"
        else:
            result[name] = str(value)
    return result


class MlflowTracker:
    """对一个 Vision-Forge 实验对应的单个 MLflow Run 进行管理。"""

    def __init__(self, tracking_uri: str, artifact_root: str, experiment_name: str):
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        from mlflow import MlflowClient, set_tracking_uri

        self.artifact_root = Path(artifact_root).resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        set_tracking_uri(tracking_uri)
        self.client = MlflowClient(tracking_uri=tracking_uri)
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            # 远程 Tracking Server 自己管理 Artifact 位置；直连 SQLite 时才使用本地目录。
            artifact_location = None if tracking_uri.startswith(("http://", "https://")) else self.artifact_root.as_uri()
            experiment_id = self.client.create_experiment(experiment_name, artifact_location=artifact_location)
        else:
            experiment_id = experiment.experiment_id
        self.experiment_id = experiment_id

    def create_run(self, experiment_id: str, owner_user_id: int, config_hash: str) -> str:
        run = self.client.create_run(
            self.experiment_id,
            tags={
                "mlflow.runName": experiment_id,
                "vision_forge.experiment_id": experiment_id,
                "vision_forge.owner_user_id": str(owner_user_id),
                "vision_forge.config_hash": config_hash,
                "vision_forge.schema_version": "experiment.v1",
            },
        )
        return run.info.run_id

    def log_config(self, run_id: str, spec: Dict[str, Any]) -> None:
        from mlflow.entities import Param

        params = [Param(key, value[:6000]) for key, value in _flatten(spec).items()]
        self.client.log_batch(run_id, params=params)

    def log_epoch(self, run_id: str, metrics: Dict[str, float]) -> None:
        from mlflow.entities import Metric

        timestamp = int(time.time() * 1000)
        step = int(metrics["epoch"])
        batch = [
            Metric(key, float(value), timestamp, step)
            for key, value in metrics.items()
            if key != "epoch"
        ]
        self.client.log_batch(run_id, metrics=batch)

    def log_summary(self, run_id: str, summary: Dict[str, Any]) -> None:
        from mlflow.entities import Metric

        timestamp = int(time.time() * 1000)
        keys = ("best_epoch", "best_validation_accuracy", "duration_seconds", "total_parameters", "trainable_parameters")
        self.client.log_batch(
            run_id,
            metrics=[Metric(key, float(summary[key]), timestamp, 0) for key in keys],
        )

    def log_artifacts(self, run_id: str, artifact_dir: str) -> None:
        root = Path(artifact_dir)
        for relative in ("config", "dataset", "reports", "logs"):
            path = root / relative
            if path.exists():
                self.client.log_artifacts(run_id, str(path), artifact_path=relative)
        checkpoint = root / "model" / "best.pt"
        if checkpoint.exists():
            self.client.log_artifact(run_id, str(checkpoint), artifact_path="model")

    def finish(self, run_id: str, status: str) -> None:
        self.client.set_terminated(run_id, status=status)
