from fastapi import APIRouter, Depends, HTTPException

from core.state import TaskState, state_manager
from core.learning_context import refresh_learning_context
from services.biz_logic.auth import get_current_user
from services.models.user import User


router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _public_conversation(state: TaskState) -> dict:
    return {
        "session_id": state.session_id,
        "title": state.conversation_title or "新对话",
        "message_count": len(state.conversation_messages),
        "messages": state.conversation_messages,
        "learning_context": state.learning_context,
        "learner_profile": (state.learner_profile or {}).get("evaluation"),
    }


@router.get("")
def list_conversations(current_user: User = Depends(get_current_user)):
    conversations = state_manager.list_conversations(current_user.username)
    return {
        "conversations": [
            {
                "session_id": item.session_id,
                "title": item.conversation_title or "新对话",
                "message_count": len(item.conversation_messages),
            }
            for item in conversations
        ]
    }


@router.get("/{session_id}")
def get_conversation(session_id: str, current_user: User = Depends(get_current_user)):
    state = state_manager.get_existing_state(session_id)
    if not state or state.conversation_owner != current_user.username:
        raise HTTPException(status_code=404, detail="对话不存在")
    if not state.learning_context and state.conversation_messages:
        refresh_learning_context(session_id)
        state = state_manager.get_state(session_id)
    return _public_conversation(state)


@router.delete("")
def clear_conversations(current_user: User = Depends(get_current_user)):
    conversations = state_manager.list_conversations(current_user.username)
    for item in conversations:
        state_manager.clear_state(item.session_id)
    return {"deleted": len(conversations)}
