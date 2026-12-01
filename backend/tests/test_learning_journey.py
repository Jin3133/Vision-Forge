"""完整学习闭环回归，不调用外部模型。"""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from core.state import state_manager, StateManager
from core import learning_journey
from services.biz_logic.auth import get_current_user
from services.models.user import User
from main import app


@pytest.fixture
def lesson():
    sid = 'journey-' + uuid4().hex
    app.dependency_overrides[get_current_user] = lambda: User(id=1, username='learner', password='unused')
    client = TestClient(app)
    base = '/api/learning-journeys/' + sid
    yield client, base, sid
    app.dependency_overrides.pop(get_current_user, None)
    state_manager.clear_state(sid)


def start(client, base):
    response = client.post(base + '/start', json={'goal': '区分视觉任务', 'source': 'curated'})
    assert response.status_code == 200
    return response.json()['journey']


def act(client, base, view, action, **extra):
    response = client.post(base + '/action', json={'revision': view['revision'], 'action': action, **extra})
    assert response.status_code == 200, response.text
    return response.json()['journey']


def test_wrong_answer_remediation_completion_and_resume(lesson):
    client, base, sid = lesson
    view = start(client, base)
    assert view['stage'] == 'explain'
    assert view['feedback'] is None
    assert 'answer' not in view['unit'] and 'rationale' not in view['unit']
    assert view['observations'][0]['attempts'] == 0
    assert client.post(base + '/action', json={'revision': 1, 'action': 'answer', 'choice': 0}).status_code == 409
    view = act(client, base, view, 'advance')
    view = act(client, base, view, 'answer', choice=1)
    assert view['stage'] == 'remediate' and not view['feedback']['correct']
    assert view['feedback']['remediation']
    view = act(client, base, view, 'pause')
    assert client.get(base).json()['journey'] == view
    assert client.post(base + '/action', json={'revision': view['revision'], 'action': 'advance'}).status_code == 409
    view = act(client, base, view, 'resume')
    view = act(client, base, view, 'advance')
    assert view['stage'] == 'practice'
    view = act(client, base, view, 'answer', choice=0)
    assert view['feedback']['after_feedback']
    assert view['observations'][0]['result'] == '补学后答对'
    view = act(client, base, view, 'advance')
    for answer in (2, 1):
        view = act(client, base, view, 'advance')
        view = act(client, base, view, 'answer', choice=answer)
        view = act(client, base, view, 'advance')
    assert view['stage'] == 'completed' and view['completed_steps'] == 3
    assert [item['result'] for item in view['summary']['observations']] == ['补学后答对', '首次答对', '首次答对']
    assert '不能据此认定长期掌握' in view['summary']['boundary']
    assert view['summary']['observations'][0]['attempts'] == 2
    assert state_manager.get_state(sid).learning_context['evidence_count'] == 3
    assert state_manager.get_state(sid).learning_context['mode'] == 'journey'
    restored = StateManager().get_existing_state(sid)
    assert restored.learning_journey['stage'] == 'completed'
    assert restored.learning_journey['attempts'] == state_manager.get_state(sid).learning_journey['attempts']
    recent = client.get('/api/learning-journeys').json()['journeys']
    assert any(item['session_id'] == sid and item['stage'] == 'completed' for item in recent)


def test_stale_actions_and_start_are_safe(lesson):
    client, base, sid = lesson
    view = start(client, base)
    assert start(client, base) == view
    current = act(client, base, view, 'advance')
    assert client.post(base + '/action', json={'revision': view['revision'], 'action': 'answer', 'choice': 0}).status_code == 409
    assert client.get(base).json()['journey'] == current
    assert client.post(base + '/action', json={'revision': current['revision'], 'action': 'answer', 'choice': 3}).status_code == 422


def test_generation_failure_does_not_create_fake_lesson(lesson, monkeypatch):
    client, base, sid = lesson
    def fail(*args):
        raise ValueError('内容审核未通过')
    monkeypatch.setattr(learning_journey, 'generate_plan', fail)
    assert client.post(base + '/start', json={'goal': '理解卷积', 'source': 'ai'}).status_code == 503
    assert client.get(base).json()['journey'] is None
    assert state_manager.get_existing_state(sid) is None


def test_ai_plan_uses_same_transition_engine(lesson, monkeypatch):
    client, base, sid = lesson
    monkeypatch.setattr(learning_journey, 'generate_plan', lambda state, goal: learning_journey.curated_plan())
    view = client.post(base + '/start', json={'goal': '理解视觉任务的输出', 'source': 'ai'}).json()['journey']
    assert view['source'] == 'ai'
    assert act(client, base, view, 'advance')['stage'] == 'practice'


def test_journey_does_not_expose_another_session(lesson):
    client, base, sid = lesson
    start(client, base)
    app.dependency_overrides[get_current_user] = lambda: User(id=2, username='other', password='unused')
    assert client.get(base).status_code == 404
    assert client.post(base + '/action', json={'revision': 1, 'action': 'advance'}).status_code == 404


def test_plan_rejects_invalid_answer():
    plan = learning_journey.curated_plan()
    plan['units'][0]['answer'] = 3
    with pytest.raises(ValueError):
        learning_journey.LessonPlan.model_validate(plan)


def test_generation_validates_and_reviews_content(monkeypatch):
    import json
    from agents.tutor_agent import TutorAgent
    from agents.evaluator_agent import EvaluatorAgent
    from core.state import TaskState
    monkeypatch.setattr(TutorAgent, '__init__', lambda self: None)
    monkeypatch.setattr(EvaluatorAgent, '__init__', lambda self: None)
    monkeypatch.setattr(TutorAgent, 'call_llm', lambda *a, **kw: json.dumps(learning_journey.curated_plan(), ensure_ascii=False))
    captured = {}
    def review(self, state, plan, materials):
        captured['materials'] = materials
        return {'approved': True}
    monkeypatch.setattr(EvaluatorAgent, 'review_learning_resources', review)
    plan = learning_journey.generate_plan(TaskState(session_id='review'), '区分视觉任务')
    assert len(plan['units']) == 3
    assert len(captured['materials']) == 3
    assert all('answer' in value for value in captured['materials'].values())
    monkeypatch.setattr(EvaluatorAgent, 'review_learning_resources', lambda *a: {'approved': False})
    with pytest.raises(ValueError, match='审核'):
        learning_journey.generate_plan(TaskState(session_id='review'), '区分视觉任务')


def test_tutor_receives_current_lesson_without_solution(lesson, monkeypatch):
    from agents.chat_agent import ChatAgent
    client, base, sid = lesson
    view = start(client, base)
    view = act(client, base, view, 'advance')
    captured = {}
    monkeypatch.setattr(ChatAgent, '__init__', lambda self: setattr(self, 'name', 'test-tutor'))
    def respond(self, user_input, **kwargs):
        captured['prompt'] = user_input
        return '先想想需要的是整图标签还是位置。'
    monkeypatch.setattr(ChatAgent, 'call_llm', respond)
    state = state_manager.get_state(sid)
    state.user_intent = '为什么要先看输出？'
    ChatAgent().run(state)
    assert '先问：需要什么输出' in captured['prompt']
    assert '未作答时优先给提示' in captured['prompt']
    assert '输出只需要“有或没有”的整图标签' not in captured['prompt']
