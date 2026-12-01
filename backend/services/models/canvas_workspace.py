"""账号画布工作区：完整草稿、版本及命名画布。"""
from sqlalchemy import Column, ForeignKey, Integer, Text
from core.database import Base


class CanvasWorkspace(Base):
    __tablename__ = "canvas_workspaces"
    owner_user_id = Column(Integer, ForeignKey("user.id"), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    state_json = Column(Text, nullable=False)
