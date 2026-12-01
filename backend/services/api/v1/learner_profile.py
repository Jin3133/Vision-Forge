"""账号隔离的 Evaluator 学习画像接口。"""

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field

from core.learner_profile import evaluate_profile, get_profile
from core.state import state_manager
from services.biz_logic.auth import get_current_user
from services.models.user import User


router = APIRouter(prefix="/api/learner-profile", tags=["learner-profile"])


class EvaluateProfileRequest(BaseModel):
    answers: list[str] = Field(default_factory=list, max_length=12)


def _owned_state(session_id: str, current_user: User):
    state = state_manager.get_existing_state(session_id)
    if state and state.conversation_owner and state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="学习会话不存在")
    if not state:
        state = state_manager.get_state(session_id)
    if not state.conversation_owner:
        state = state_manager.update_state(session_id, {"conversation_owner": current_user.username})
    return state


@router.get("/{session_id}")
def read_profile(
    session_id: str = Path(min_length=1, max_length=120),
    current_user: User = Depends(get_current_user),
):
    _owned_state(session_id, current_user)
    profile = get_profile(session_id)
    if profile is None:
        profile = evaluate_profile(session_id)
    return {"profile": profile}


@router.post("/{session_id}/evaluate")
def run_profile_evaluation(
    request: EvaluateProfileRequest,
    session_id: str = Path(min_length=1, max_length=120),
    current_user: User = Depends(get_current_user),
):
    _owned_state(session_id, current_user)
    if request.answers and len(request.answers) != 6:
        raise HTTPException(status_code=422, detail="完整画像问卷需要 6 个回答")
    profile = evaluate_profile(session_id, request.answers)
    return {"profile": profile}
