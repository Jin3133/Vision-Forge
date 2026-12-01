"""单机训练队列与子进程生命周期管理。"""
from __future__ import annotations

import multiprocessing
import threading
from datetime import datetime, timezone
from pathlib import Path

from core.config import settings
from core.database import SessionLocal
from core.training_worker import run_training_worker
from services.models.experiment import Experiment


class TrainingManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._pending = []
        self._processes = {}

    def submit(self, experiment_id: str) -> None:
        with self._lock:
            if experiment_id not in self._pending and experiment_id not in self._processes:
                self._pending.append(experiment_id)
            self._dispatch_locked()

    def cancel(self, experiment_id: str, artifact_dir: str) -> None:
        Path(artifact_dir, "CANCEL").touch(exist_ok=True)
        with self._lock:
            if experiment_id in self._pending:
                self._pending.remove(experiment_id)

    def _dispatch_locked(self):
        while self._pending and len(self._processes) < settings.TRAINING_MAX_CONCURRENT:
            experiment_id = self._pending.pop(0)
            with SessionLocal() as db:
                row = db.get(Experiment, experiment_id)
                if not row or row.cancel_requested or row.status != "QUEUED":
                    continue
                artifact_dir = row.artifact_dir
            process = multiprocessing.get_context("spawn").Process(
                target=run_training_worker,
                args=(experiment_id, settings.DATABASE_URL, artifact_dir),
                daemon=False,
            )
            process.start()
            self._processes[experiment_id] = process
            threading.Thread(target=self._watch, args=(experiment_id, process), daemon=True).start()

    def _watch(self, experiment_id, process):
        process.join()
        with self._lock:
            self._processes.pop(experiment_id, None)
            with SessionLocal() as db:
                row = db.get(Experiment, experiment_id)
                if row and row.status not in {"COMPLETED", "FAILED", "CANCELLED"}:
                    row.status = "FAILED"
                    row.error_code = "WORKER_LOST"
                    row.error_message = f"训练子进程异常退出（exit_code={process.exitcode}）。"
                    row.finished_at = datetime.now(timezone.utc)
                    db.commit()
            self._dispatch_locked()


training_manager = TrainingManager()


def recover_interrupted_experiments() -> None:
    with SessionLocal() as db:
        rows = db.query(Experiment).filter(Experiment.status.in_(["PREPARING", "RUNNING", "EVALUATING", "CANCELLING"])).all()
        for row in rows:
            row.status = "FAILED"
            row.error_code = "WORKER_LOST"
            row.error_message = "API 服务重启，旧训练进程不自动恢复。"
            row.finished_at = datetime.now(timezone.utc)
        db.commit()
