"""账号级学习主线状态。"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text

from core.database import Base


class LearningState(Base):
    __tablename__ = "learning_states"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_user_id = Column(Integer, ForeignKey("user.id"), unique=True, nullable=False, index=True)
    state_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
