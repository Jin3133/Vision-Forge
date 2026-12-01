import json
import os
from datetime import datetime, timezone

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.training_worker import run_training_worker
from services.models.experiment import Experiment


@pytest.mark.skipif(os.getenv("VF_RUN_TRAINING_TEST") != "1", reason="真实 ResNet50 训练冒烟测试按需运行")
def test_real_resnet50_worker_produces_metrics_checkpoint_and_mlflow_run(tmp_path, monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "MLFLOW_TRACKING_ENABLED", True)
    monkeypatch.setattr(settings, "MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setattr(settings, "MLFLOW_ARTIFACT_ROOT", str(tmp_path / "mlflow_artifacts"))
    monkeypatch.setattr(settings, "MLFLOW_EXPERIMENT_NAME", "worker-test")
    database_url = f"sqlite:///{tmp_path / 'worker.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    artifact = tmp_path / "exp_real"
    for child in ("config", "model", "reports", "logs"):
        (artifact / child).mkdir(parents=True)
    training_data = tmp_path / "uploaded_training"
    for split, count in (("train", 4), ("val", 2)):
        for label, color in (("a", "red"), ("b", "blue")):
            folder = training_data / split / label
            folder.mkdir(parents=True)
            for index in range(count):
                Image.new("RGB", (32, 32), color=color).save(folder / f"{index}.png")
    spec = {
        "schema_version": "experiment.v1", "task": "image_classification",
        "source": {"canvas_id": "can_real", "canvas_revision": 1, "dataset_version_id": "dsv_test"},
        "dataset": {"format": "imagefolder", "num_classes": 2, "class_names": ["a", "b"], "root_dir": str(training_data), "train_split": "train", "validation_split": "val"},
        "pipeline": {"resize": {"size": [32, 32], "keep_ratio": False}, "normalize": {"mean": [0.485, 0.456, 0.406], "std": [0.229, 0.224, 0.225]}, "train_augmentations": []},
        "model": {"backbone": {"name": "resnet50", "pretrained": False, "freeze": True, "output_features": 2048}, "adapter": None, "head": {"name": "linear_classification", "in_features": 2048, "num_classes": 2}},
        "training": {"epochs": 1, "batch_size": 8, "optimizer": "adamw", "learning_rate": 0.001, "weight_decay": 0.0001, "seed": 42, "num_workers": 0, "timeout_minutes": 5},
        "runtime": {"device_preference": "auto", "precision": "fp32"}, "config_hash": "sha256:test",
    }
    (artifact / "config" / "experiment_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    with session_factory() as db:
        db.add(Experiment(id="exp_real", owner_user_id=1, title="real", task_type="image_classification", status="QUEUED", canvas_id="can_real", canvas_revision=1, dataset_version_id="dsv_test", config_hash="sha256:test", experiment_spec_json=json.dumps(spec), canvas_snapshot_json="{}", artifact_dir=str(artifact), created_at=datetime.now(timezone.utc)))
        db.commit()

    run_training_worker("exp_real", database_url, str(artifact))

    with session_factory() as db:
        row = db.get(Experiment, "exp_real")
        assert row.status == "COMPLETED", row.error_message
        metrics = json.loads(row.metrics_json)
        assert len(metrics["history"]) == 1
        assert metrics["total_parameters"] > 20_000_000
        assert metrics["trainable_parameters"] < metrics["total_parameters"]
        assert row.mlflow_run_id
        mlflow_run_id = row.mlflow_run_id
    assert (artifact / "model" / "best.pt").exists()
    assert (artifact / "reports" / "evaluation.json").exists()
    from mlflow import MlflowClient
    run = MlflowClient(tracking_uri=settings.MLFLOW_TRACKING_URI).get_run(mlflow_run_id)
    assert run.info.status == "FINISHED"
    assert run.data.tags["vision_forge.experiment_id"] == "exp_real"
    assert run.data.metrics["best_validation_accuracy"] >= 0
