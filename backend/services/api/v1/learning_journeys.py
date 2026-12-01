"""分步学习接口，状态转换由后台验证；浏览记录与作答证据分开。"""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field
from core import learning_journey as journey
from core.state import state_manager
from services.biz_logic.auth import get_current_user
from services.models.user import User

router = APIRouter(prefix='/api/learning-journeys', tags=['learning-journeys'])


class StartRequest(BaseModel):
    goal: str = Field(min_length=2, max_length=300)
    source: Literal['curated', 'ai'] = 'ai'


class ActionRequest(BaseModel):
    revision: int = Field(ge=1)
    action: Literal['advance', 'answer', 'pause', 'resume']
    choice: int | None = Field(default=None, ge=0, le=3)


@router.get('')
def list_journeys(user: User = Depends(get_current_user)):
    return {'journeys': [
        {'session_id': state.session_id, **journey.public_journey(state.learning_journey)}
        for state in state_manager.list_conversations(user.username) if state.learning_journey
    ][:20]}


@router.get('/{session_id}')
def read_journey(session_id: str = Path(min_length=1, max_length=120), user: User = Depends(get_current_user)):
    state = journey.owned_state(session_id, user.username, create=True)
    return {'journey': journey.public_journey(state.learning_journey) if state else None}


@router.post('/{session_id}/start')
def start_journey(request: StartRequest, session_id: str = Path(min_length=1, max_length=120), user: User = Depends(get_current_user)):
    if not request.goal.strip():
        raise HTTPException(422, '请先填写一个学习目标')
    try:
        return {'journey': journey.start(session_id, user.username, request.goal.strip(), request.source)}
    except HTTPException:
        raise
    except (ValueError, RuntimeError):
        raise HTTPException(503, '暂时无法生成或审核这份微课，请缩小目标后重试，也可先体验内置视觉任务微课。')


@router.post('/{session_id}/action')
def act_on_journey(request: ActionRequest, session_id: str = Path(min_length=1, max_length=120), user: User = Depends(get_current_user)):
    return {'journey': journey.transition(session_id, user.username, request.revision, request.action, request.choice)}
