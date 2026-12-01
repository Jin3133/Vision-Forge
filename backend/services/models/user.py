"""
用户持久化 ORM 模型
"""
from sqlalchemy import Column, Integer, String, DateTime, inspect, text
from datetime import datetime
from core.database import Base


class User(Base):
    __tablename__ = 'user'

    id = Column(Integer, primary_key=True, autoincrement=True, comment="用户ID")
    username = Column(String(50), unique=True, nullable=False, comment="用户名")
    password = Column(String(255), nullable=False, comment="密码（bcrypt 哈希）")
    name = Column(String(100), default="", comment="姓名")
    role = Column(String(20), default="student", comment="角色: admin/teacher/student（兼容中文: 管理员/教师/学生）")
    class_name = Column(String(100), nullable=True, comment="班级")
    avatar = Column(String(16), default="👤", comment="头像")
    student_id = Column(String(64), nullable=True, comment="学号或工号")
    college = Column(String(120), nullable=True, comment="学院或部门")
    major = Column(String(120), nullable=True, comment="专业或岗位")
    email = Column(String(255), nullable=True, comment="邮箱")
    phone = Column(String(32), nullable=True, comment="手机号")
    create_time = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    password_changed_at = Column(DateTime, nullable=True, comment="密码最后修改时间")
    last_login = Column(DateTime, nullable=True, comment="最后登录时间")
    login_ip = Column(String(50), nullable=True, comment="登录IP地址")


def ensure_user_schema(engine) -> None:
    """为已有开发数据库补充账号资料字段。"""
    inspector = inspect(engine)
    if "user" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("user")}
    definitions = {
        "avatar": "VARCHAR(16)", "student_id": "VARCHAR(64)", "college": "VARCHAR(120)",
        "major": "VARCHAR(120)", "email": "VARCHAR(255)", "phone": "VARCHAR(32)",
        "password_changed_at": "DATETIME",
    }
    with engine.begin() as connection:
        for name, definition in definitions.items():
            if name not in columns:
                connection.execute(text(f"ALTER TABLE user ADD COLUMN {name} {definition}"))
