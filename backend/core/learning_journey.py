"""可恢复的分步教学：讲解、练习、补学、反馈与基于实际作答的小结。"""
from datetime import datetime, timezone
from threading import RLock
from typing import Literal
import json

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from core.state import state_manager

_lock = RLock()


class LessonUnit(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    concept: str = Field(min_length=1, max_length=120)
    explanation: str = Field(min_length=20, max_length=1600)
    question: str = Field(min_length=10, max_length=500)
    options: list[str] = Field(min_length=3, max_length=4)
    answer: int = Field(ge=0, le=3)
    rationale: str = Field(min_length=10, max_length=800)
    remediation: str = Field(min_length=20, max_length=1200)

    @model_validator(mode='after')
    def valid_options(self):
        if self.answer >= len(self.options) or len(set(self.options)) != len(self.options):
            raise ValueError('题目选项或答案无效')
        if any(not option.strip() or len(option) > 250 for option in self.options):
            raise ValueError('选项为空或过长')
        return self


class LessonPlan(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    goal: str = Field(min_length=1, max_length=300)
    units: list[LessonUnit] = Field(min_length=3, max_length=3)


def now():
    return datetime.now(timezone.utc).isoformat()


def curated_plan():
    return LessonPlan.model_validate({
        'title': '从输出需求选择视觉任务',
        'goal': '能根据标签、位置或精确区域的需求，区分分类、检测和分割。',
        'units': [
            {'title': '先问：需要什么输出？', 'concept': '分类与定位',
             'explanation': '同一张叶片照片可以回答不同的问题。分类给整张图片一个标签，例如“有病斑”或“健康”；目标检测给出病斑的位置框；分割标出病斑像素。选择任务时先确定需要什么输出，而不是先挑模型名字。',
             'question': '只需要判断一张叶片照片是否有病斑，不需要位置。哪种任务最直接？',
             'options': ['图像分类', '目标检测', '图像分割'], 'answer': 0,
             'rationale': '输出只需要“有或没有”的整图标签，分类最直接；定位和边界是额外需求。',
             'remediation': '想象只给照片贴一个标签：这张图有没有病斑？此时还没有问“在哪里”。请把整图标签和位置框分开考虑，再回答一次。'},
            {'title': '位置框不等于精确面积', 'concept': '检测与分割',
             'explanation': '检测框可以标出每处病斑的大致位置，但框内可能包含健康叶肉。如果要统计病斑占叶片面积的比例，需要像素级掩膜来区分病斑和背景。分割更贴合这个输出需求，但通常也需要更精细的标注。',
             'question': '要精确描出病斑边界，进一步估计病斑面积占比，哪种输出更合适？',
             'options': ['整图类别标签', '每处病斑的矩形框', '病斑的像素级掩膜'], 'answer': 2,
             'rationale': '掩膜标明哪些像素属于病斑，才能支持精确区域统计；矩形框包含非病斑区域。',
             'remediation': '把一片不规则叶子装进矩形框，框里的面积显然不全是叶子。病斑也一样：精确面积需要知道每个像素属于哪一类，而不是只知道外接矩形。'},
            {'title': '换个场景，检验选择', 'concept': '任务选择迁移',
             'explanation': '把需求换成仓库货架：判断“有没有商品”可用分类；统计每个商品并画出大致位置需要检测；描出每个商品的轮廓则需要分割。领域变了，按输出需求选择任务的原则不变。',
             'question': '仓库希望数出货架上的箱子，并标出每个箱子的大致位置，不要求轮廓。最贴合的是？',
             'options': ['分类：给整图一个标签', '检测：给每个箱子一个位置框', '分割：必须给每个像素分类'], 'answer': 1,
             'rationale': '数量与每个物体的大致位置需要实例级位置框，目标检测最贴合。分割能提供更多信息，但这里不必要求。',
             'remediation': '整图的“有箱子”标签不能告诉你有几个箱子；逐个画框可以数数量并定位。题目没有要求精确轮廓，因此不必把任务升级为像素级分割。'},
        ],
    }).model_dump()


def generate_plan(state, goal):
    from agents.tutor_agent import TutorAgent
    from agents.evaluator_agent import EvaluatorAgent
    from core.utils import extract_json_from_llm
    schema = LessonPlan.model_json_schema()
    prompt = f'''为学生目标设计三步计算机视觉微课：{goal}
当前公开学习上下文：{json.dumps(state.learning_context, ensure_ascii=False)}
只输出符合下列 JSON Schema 的对象：{json.dumps(schema, ensure_ascii=False)}
要求：每步聚焦一个概念，先通俗讲解，再给三到四选一的单选题；answer 是从0开始的正确选项下标。
第一步建立概念，第二步辨析易错点，第三步换新场景迁移。rationale说明为什么；remediation换一个例子补学，不能只复述答案。
每题必须只有一个明确正确答案，措辞不能含糊。不要把题目答案写入题干或选项标记。
不得宣称学生已经掌握，不要求训练模型，不虚构论文、实验数据或上传图片。
目标与视觉/深度学习无关时返回 {{"error":"请提出计算机视觉或深度学习相关目标"}}。'''
    tutor = TutorAgent()
    evaluator = EvaluatorAgent()
    for attempt in range(2):
        raw = tutor.call_llm(prompt, temperature=0.25, json_mode=True,
                            system_prompt='你是计算机视觉教学导师，设计短小、准确、可检验且无需训练模型的学习步骤。')
        parsed = extract_json_from_llm(raw)
        if isinstance(parsed, dict) and parsed.get('error'):
            raise ValueError(str(parsed['error'])[:200])
        plan = LessonPlan.model_validate(parsed).model_dump()
        review = evaluator.review_learning_resources(
            state, {'learning_goal': goal, 'resource_type': '三步单选微课，含后台答案、解析和补学例子',
                    'review_focus': '逐题检查唯一正确答案、答案索引、解析与补学材料是否正确且一致'},
            {f"第 {index + 1} 步：{unit['title']}": json.dumps(unit, ensure_ascii=False) for index, unit in enumerate(plan['units'])})
        if review.get('approved') is True:
            return plan
        if attempt == 0:
            prompt += '\n请修订下面的初稿，解决审核指出的问题，重新输出完整 JSON。\n初稿：' + json.dumps(plan, ensure_ascii=False)
            prompt += '\n审核意见：' + json.dumps({key: review.get(key) for key in ('issues', 'revision_instructions')}, ensure_ascii=False)
    raise ValueError('教学内容未通过审核，请缩小学习目标后重试。')


def owned_state(session_id, username, create=False):
    state = state_manager.get_existing_state(session_id)
    if state and state.conversation_owner != username:
        raise HTTPException(404, '学习记录不存在')
    if not state and not create:
        raise HTTPException(404, '学习记录不存在')
    return state


def save(session_id, journey):
    journey = {**journey, 'updated_at': now()}
    state_manager.update_state(session_id, {'learning_journey': journey})
    from core.learning_context import refresh_learning_context
    refresh_learning_context(session_id)
    return public_journey(journey)


def start(session_id, username, goal, source):
    with _lock:
        state = owned_state(session_id, username, create=True)
        if state and state.learning_journey:
            return public_journey(state.learning_journey)
    # 大模型调用在锁外，生成或审核失败时不会覆盖原学习过程。
    from core.state import TaskState
    plan = curated_plan() if source == 'curated' else generate_plan(state or TaskState(session_id=session_id), goal)
    with _lock:
        current = owned_state(session_id, username, create=True)
        if current and current.learning_journey:
            return public_journey(current.learning_journey)
        delta = {'conversation_owner': username}
        if not current or not current.conversation_messages:
            delta.update(conversation_title=plan['title'][:24], conversation_messages=[
                {'role': 'user', 'text': '本次学习目标：' + goal},
                {'role': 'assistant', 'text': '已安排三步学习。每一步先理解，再作答；遇到困难可以补学，也可以随时暂停。', 'agent': 'tutor'}])
        state_manager.update_state(session_id, delta)
        return save(session_id, {'plan': plan, 'source': source, 'requested_goal': goal,
                                 'revision': 1, 'index': 0, 'stage': 'explain', 'paused': False,
                                 'attempts': [], 'created_at': now(), 'completed_at': None})


def transition(session_id, username, revision, action, choice=None):
    with _lock:
        state = owned_state(session_id, username)
        journey = state.learning_journey
        if not journey:
            raise HTTPException(404, '请先开始分步学习')
        if journey['revision'] != revision:
            raise HTTPException(409, '学习进度已变化，请刷新学习卡片后继续')
        updated = {**journey, 'attempts': list(journey['attempts']), 'revision': revision + 1}
        stage = journey['stage']
        if action == 'pause' and stage != 'completed':
            updated['paused'] = True
        elif action == 'resume':
            updated['paused'] = False
        elif journey['paused'] or stage == 'completed':
            raise HTTPException(409, '请先继续学习，或开始一个新目标')
        elif action == 'advance' and stage in ('explain', 'remediate'):
            updated['stage'] = 'practice'
        elif action == 'advance' and stage == 'feedback':
            if journey['index'] + 1 == len(journey['plan']['units']):
                updated.update(stage='completed', completed_at=now())
            else:
                updated.update(index=journey['index'] + 1, stage='explain')
        elif action == 'answer' and stage == 'practice':
            unit = journey['plan']['units'][journey['index']]
            if choice is None or not 0 <= choice < len(unit['options']):
                raise HTTPException(422, '请选择当前题目的一个选项')
            previous = [a for a in journey['attempts'] if a['index'] == journey['index']]
            correct = choice == unit['answer']
            updated['attempts'].append({'index': journey['index'], 'choice': choice, 'correct': correct,
                                        'attempt': len(previous) + 1, 'after_feedback': bool(previous), 'at': now()})
            updated['stage'] = 'feedback' if correct else 'remediate'
        else:
            raise HTTPException(409, '请先完成当前学习步骤')
        return save(session_id, updated)


def public_journey(journey):
    if not journey:
        return None
    plan = journey['plan']
    index = journey['index']
    unit = plan['units'][index]
    attempts = [a for a in journey['attempts'] if a['index'] == index]
    feedback = None
    if journey['stage'] in ('feedback', 'remediate') and attempts:
        feedback = {'correct': attempts[-1]['correct'], 'choice': attempts[-1]['choice'],
                    'rationale': unit['rationale'], 'remediation': unit['remediation'] if not attempts[-1]['correct'] else '',
                    'after_feedback': attempts[-1]['after_feedback']}
    observations = []
    for i, lesson in enumerate(plan['units']):
        history = [a for a in journey['attempts'] if a['index'] == i]
        observations.append({'concept': lesson['concept'], 'attempts': len(history),
                             'result': '尚未作答' if not history else '首次答对' if history[0]['correct'] else
                             '补学后答对' if history[-1]['correct'] else '仍需补学'})
    completed = journey['stage'] == 'completed'
    return {
        'title': plan['title'], 'goal': plan['goal'], 'requested_goal': journey['requested_goal'],
        'source': journey['source'], 'revision': journey['revision'], 'stage': journey['stage'],
        'paused': journey['paused'], 'index': index, 'total': len(plan['units']),
        'completed_steps': len(plan['units']) if completed else index,
        'steps': [u['title'] for u in plan['units']],
        'unit': {key: unit[key] for key in ('title', 'concept', 'explanation', 'question', 'options')},
        'feedback': feedback, 'observations': observations,
        'summary': {'observations': observations,
                    'boundary': '这些记录只说明本次练习的表现；补学后答对不等于首次独立判断正确，也不能据此认定长期掌握。',
                    'next_step': '换一个新场景，用自己的话解释本次概念及判断理由。可继续向导师提问，或按需进入模型工坊。'} if completed else None,
        'updated_at': journey['updated_at'], 'completed_at': journey['completed_at'],
    }
