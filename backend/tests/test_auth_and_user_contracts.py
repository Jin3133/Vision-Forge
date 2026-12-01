"""认证与用户管理基础契约测试。"""

from datetime import datetime, timedelta, timezone

from jose import jwt
from pydantic import ValidationError
import pytest

from core.config import settings
from services.api.v1.user import AddUserRequest, RoleUpdateRequest, UserDeleteRequest
from services.biz_logic.auth import create_access_token, hash_password, verify_password


def test_password_hash_is_not_plaintext_and_can_be_verified():
    password = "safe-password-123"
    hashed = hash_password(password)

    assert hashed != password
    assert verify_password(password, hashed)
    assert not verify_password("wrong-password", hashed)


def test_access_token_contains_subject_and_future_expiry():
    token = create_access_token(
        {"sub": "admin", "role": "admin"},
        expires_delta=timedelta(minutes=5),
    )
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])

    assert payload["sub"] == "admin"
    assert payload["role"] == "admin"
    assert datetime.fromtimestamp(payload["exp"], timezone.utc) > datetime.now(timezone.utc)


def test_admin_mutation_contract_uses_user_id_and_new_role():
    role_request = RoleUpdateRequest(user_id=7, new_role="teacher")
    delete_request = UserDeleteRequest(user_id=7)

    assert role_request.model_dump() == {"user_id": 7, "new_role": "teacher"}
    assert delete_request.model_dump() == {"user_id": 7}


def test_add_user_requires_explicit_password():
    with pytest.raises(ValidationError):
        AddUserRequest(username="new_user", name="新用户", role="student")

    request = AddUserRequest(
        username="new_user",
        password="password123",
        name="新用户",
        role="student",
        class_name="软件工程 1 班",
    )
    assert request.password == "password123"
    assert request.class_name == "软件工程 1 班"

