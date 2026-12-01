"""情景学习会话 API；教学证据与小结由服务端统一维护。"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel

from core.scenario_learning import (
    get_learning, open_resource, record_answer, record_followup_answer, start_learning,
)
from core.scenario_resources import RESOURCE_CATALOG
from core.state import state_manager
from services.biz_logic.auth import get_current_user
from services.models.user import User


router = APIRouter(prefix="/api/learning-sessions", tags=["scenario-learning"])


def _owned_session(session_id: str, current_user: User):
    state = state_manager.get_existing_state(session_id)
    if state and state.conversation_owner and state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")
    if not state:
        state = state_manager.get_state(session_id)
    if not state.conversation_owner:
        state = state_manager.update_state(session_id, {"conversation_owner": current_user.username})
    return state


def _session_payload(session_id: str, learning, **extra):
    return {
        "learning": learning,
        "learning_context": state_manager.get_state(session_id).learning_context,
        **extra,
    }


class StartRequest(BaseModel):
    scenario_id: Literal["leaf_lesion"]


class AnswerRequest(BaseModel):
    choice: Literal["classification", "detection", "segmentation"]


class ResourceAnswerRequest(AnswerRequest):
    pass


@router.get("/{session_id}")
def get_session(session_id: str = Path(min_length=1, max_length=120), current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    return _session_payload(session_id, get_learning(session_id))


@router.post("/{session_id}/start")
def start_session(request: StartRequest, session_id: str = Path(min_length=1, max_length=120), current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    return _session_payload(session_id, start_learning(session_id))


@router.post("/{session_id}/answer")
def answer_session(request: AnswerRequest, session_id: str = Path(min_length=1, max_length=120), current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    learning = record_answer(session_id, request.choice)
    if learning is None:
        raise HTTPException(status_code=404, detail="请先开始学习情景")
    return _session_payload(session_id, learning)


@router.get("/{session_id}/resources")
def list_resources(session_id: str = Path(min_length=1, max_length=120), current_user: User = Depends(get_current_user)):
    _owned_session(session_id, current_user)
    if get_learning(session_id) is None:
        raise HTTPException(status_code=404, detail="请先开始学习情景")
    return {"resources": list(RESOURCE_CATALOG.values())}


@router.post("/{session_id}/resources/{resource_id}/open")
def open_learning_resource(
    session_id: str = Path(min_length=1, max_length=120),
    resource_id: Literal["task_comparison", "followup_practice"] = Path(),
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    learning = open_resource(session_id, resource_id)
    if learning is None:
        raise HTTPException(status_code=404, detail="学习情景或资源不存在")
    return _session_payload(session_id, learning, resource=RESOURCE_CATALOG[resource_id])


@router.post("/{session_id}/resources/followup_practice/answer")
def answer_followup(
    request: ResourceAnswerRequest,
    session_id: str = Path(min_length=1, max_length=120),
    current_user: User = Depends(get_current_user),
):
    _owned_session(session_id, current_user)
    learning = record_followup_answer(session_id, request.choice)
    if learning is None:
        raise HTTPException(status_code=404, detail="请先打开巩固练习")
    return _session_payload(session_id, learning)
