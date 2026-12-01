from mlflow import MlflowClient

from core.experiment_tracking import MlflowTracker


def test_mlflow_tracker_uses_official_store_for_params_metrics_tags_and_artifacts(tmp_path):
    tracking_uri = f"sqlite:///{tmp_path / 'mlflow.db'}"
    tracker = MlflowTracker(tracking_uri, str(tmp_path / "artifacts"), "tracking-test")
    run_id = tracker.create_run("exp_tracking", 9, "sha256:test")
    tracker.log_config(run_id, {"training": {"epochs": 2}, "classes": ["a", "b"]})
    tracker.log_epoch(run_id, {"epoch": 1, "train_loss": 0.8, "validation_accuracy": 0.6})
    report = tmp_path / "run" / "reports"
    report.mkdir(parents=True)
    (report / "evaluation.json").write_text("{}", encoding="utf-8")
    tracker.log_artifacts(run_id, str(tmp_path / "run"))
    tracker.finish(run_id, "FINISHED")

    run = MlflowClient(tracking_uri=tracking_uri).get_run(run_id)
    assert run.info.status == "FINISHED"
    assert run.data.params["training.epochs"] == "2"
    assert run.data.metrics["validation_accuracy"] == 0.6
    assert run.data.tags["vision_forge.experiment_id"] == "exp_tracking"
    assert any(item.path == "reports" for item in MlflowClient(tracking_uri=tracking_uri).list_artifacts(run_id))

    failed_id = tracker.create_run("exp_failed", 9, "sha256:failed")
    killed_id = tracker.create_run("exp_cancelled", 9, "sha256:cancelled")
    tracker.finish(failed_id, "FAILED")
    tracker.finish(killed_id, "KILLED")
    client = MlflowClient(tracking_uri=tracking_uri)
    assert client.get_run(failed_id).info.status == "FAILED"
    assert client.get_run(killed_id).info.status == "KILLED"
