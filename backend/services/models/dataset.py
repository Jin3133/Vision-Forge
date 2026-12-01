"""数据集与不可变版本模型。"""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from core.database import Base


class DatasetResource(Base):
    __tablename__ = "datasets"

    id = Column(String(64), primary_key=True)
    owner_user_id = Column(Integer, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "version_number", name="uq_dataset_version_number"),)

    id = Column(String(64), primary_key=True)
    dataset_id = Column(String(64), ForeignKey("datasets.id"), nullable=False, index=True)
    parent_version_id = Column(String(64), nullable=True)
    version_number = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="PROCESSING")
    source_format = Column(String(80), nullable=True)
    internal_format = Column(String(80), nullable=False, default="datumaro")
    task_type = Column(String(80), nullable=True)
    content_hash = Column(String(80), nullable=True, index=True)
    root_dir = Column(Text, nullable=False)
    training_dir = Column(Text, nullable=True)
    class_names_json = Column(Text, nullable=True)
    subset_stats_json = Column(Text, nullable=True)
    quality_report_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class AnnotationProject(Base):
    """Vision Forge 数据版本与外部 Label Studio 项目的安全映射。"""

    __tablename__ = "annotation_projects"

    id = Column(String(64), primary_key=True)
    owner_user_id = Column(Integer, nullable=False, index=True)
    dataset_id = Column(String(64), ForeignKey("datasets.id"), nullable=False, index=True)
    source_version_id = Column(String(64), ForeignKey("dataset_versions.id"), nullable=False, index=True)
    label_studio_project_id = Column(Integer, nullable=False, unique=True, index=True)
    title = Column(String(255), nullable=False)
    task_type = Column(String(80), nullable=False, default="image_classification")
    status = Column(String(32), nullable=False, default="READY")
    task_count = Column(Integer, nullable=False, default=0)
    completed_count = Column(Integer, nullable=False, default=0)
    latest_synced_version_id = Column(String(64), nullable=True)
    last_synced_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
