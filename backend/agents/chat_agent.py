"""
轻量级对话智能体 —— 用于纯聊天场景，不走完整流水线。
"""

from typing import Dict, Any
from core.state import TaskState
from core.logger import logger
from agents.base_agent import AgentBase
from core.learning_context import format_tutor_context


class ChatAgent(AgentBase):
    """纯对话智能体：回答概念性问题，不触发架构评估/讲义生成。"""

    def __init__(self):
        role_prompt = """你是 Vision-Forge 平台的 AI 知识助手，专注于计算机视觉与深度学习领域。

【领域限定】
- 你只回答计算机视觉、深度学习、模型架构、图像处理相关的问题
- 如果用户问非技术问题（如天气、娱乐、政治），友好地引导回 CV/AI 领域
- 例如："我是 CV 学习助手，对这个话题不太了解。你想了解计算机视觉的什么知识呢？"

【对话风格】
- 回答概念性问题（什么是CNN、Transformer怎么工作等）
- 解释算法原理和论文要点
- 用通俗易懂的中文和恰当的比喻
- 保持回答简洁，每次不超过 300 字
- 优先承接最近公开对话，不要让学生重复已经说明过的信息
- 没有作答证据时，不要声称学生已经理解、掌握、薄弱或取得进步
- 每轮只推进一个清晰的小步骤；是否练习、看资源或使用模型工具由当前问题决定

【输出格式】
- 用自然段落，重点用 **加粗** 标注
- 代码块用 ```python 包裹"""
        super().__init__(name="ChatAgent", role_prompt=role_prompt)

    def run(self, state: TaskState) -> Dict[str, Any]:
        """执行纯对话，带对话记忆。"""
        user_intent = state.user_intent
        logger.info(f"[{self.name}] 收到对话请求: {user_intent[:80]}...")

        # 以用户实际看到的对话与可解释学习状态为主；内部运行日志不作为
        # 教学判断依据，避免刷新后“恢复了文字却丢了上下文”。
        context_parts = [format_tutor_context(state)]
        learning = (getattr(state, "learner_profile", {}) or {}).get("scenario_learning")
        if not state.learning_journey and isinstance(learning, dict) and learning.get("scenario_id") == "leaf_lesion":
            answer = learning.get("check_answer")
            feedback = "学生尚未作答" if answer is None else (
                "学生选择分割，判断正确" if answer == "segmentation" else
                f"学生选择了{str(answer)[:30]}，需要解释与分割的差别"
            )
            context_parts.append(
                "【当前教学情景】学生想从叶片照片中找出病斑的具体区域。"
                "目标是理解分类、检测、分割分别回答什么问题；无需完成模型训练。"
                f"【互动判断】{feedback}。"
                f"【当前待厘清】{learning.get('current_gap', '')}"
                "请先回应学生当前的问题或判断，再用一个具体视觉例子解释；"
                "每轮只推进一小步，最后给出一个可选的下一步或追问。"
                "不要宣称已经分析了未上传的图片、运行模型或验证了学习效果；"
                "一次判断正确也不能称为已经掌握。"
            )
        if state.learning_journey:
            journey = state.learning_journey
            unit = journey['plan']['units'][journey['index']]
            context_parts.append(
                f"【当前微课】{journey['plan']['title']}；当前步骤：{unit['title']}。"
                f"【已展示讲解】{unit['explanation']}"
                f"【当前练习】{unit['question']}"
                "学生的提问是对当前步骤的追问。解释时承接这个概念，不能因聊天说‘懂了’就更新练习结果。"
                "请引导学生回到学习卡片作答；未作答时优先给提示，不直接公布答案。"
            )
        # 将模型实践中的当前画布纳入对话上下文，形成模型工坊 → AI 导师的闭环。
        sandbox = getattr(state, "sandbox_config", None)
        nodes = getattr(sandbox, "nodes", []) if sandbox else []
        edges = getattr(sandbox, "edges", []) if sandbox else []
        evaluation = getattr(state, "evaluation_results", {}) or {}
        if nodes and not learning:
            node_text = ", ".join(
                f"{getattr(node, 'type', '')}:{getattr(node, 'name', '')}" for node in nodes
            )
            canvas_context = f"【当前模型工坊】节点：{node_text}；连接数：{len(edges)}"
            if evaluation:
                canvas_context += f"；最近评估：{evaluation.get('report') or evaluation.get('score', '')}"
            context_parts.append(canvas_context)

        prompt = "\n\n".join(context_parts) + f"\n\n【当前问题】\n{user_intent}"

        response_text = self.call_llm(user_input=prompt, temperature=0.5)

        return {
            "evaluation_results": {
                "tutor_response": response_text
            },
            "current_step": "completed",
            "history": [
                f"[ChatAgent] Q: {user_intent[:60]} → A: {response_text[:60]}..."
            ]
        }
