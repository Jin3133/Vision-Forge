"""真实训练实验的持久化模型。"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from core.database import Base


class Experiment(Base):
    __tablename__ = "experiments"

    id = Column(String(64), primary_key=True)
    owner_user_id = Column(Integer, nullable=False, index=True)
    title = Column(String(255), nullable=False, default="图像分类实验")
    task_type = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, index=True, default="QUEUED")
    canvas_id = Column(String(128), nullable=False)
    canvas_revision = Column(Integer, nullable=False)
    dataset_version_id = Column(String(128), nullable=False)
    config_hash = Column(String(80), nullable=False, index=True)
    experiment_spec_json = Column(Text, nullable=False)
    canvas_snapshot_json = Column(Text, nullable=False)
    artifact_dir = Column(Text, nullable=False)
    progress = Column(Float, nullable=False, default=0.0)
    cancel_requested = Column(Boolean, nullable=False, default=False)
    error_code = Column(String(80), nullable=True)
    error_message = Column(Text, nullable=True)
    metrics_json = Column(Text, nullable=True)
    mlflow_run_id = Column(String(64), nullable=True, unique=True, index=True)
    mlflow_experiment_id = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)


def ensure_experiment_schema(engine) -> None:
    """为没有迁移工具的旧开发数据库补充阶段四字段。"""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "experiments" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("experiments")}
    if "mlflow_run_id" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE experiments ADD COLUMN mlflow_run_id VARCHAR(64)"))
    if "mlflow_experiment_id" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE experiments ADD COLUMN mlflow_experiment_id VARCHAR(64)"))
