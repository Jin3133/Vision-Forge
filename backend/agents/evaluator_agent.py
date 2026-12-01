import json
from typing import Dict, Any
from core.state import TaskState
from core.logger import logger
from core.utils import extract_json_from_llm
from agents.base_agent import AgentBase
from services.external_services.rag_service import rag_service
from services.data_services.benchmark_service import benchmark_service


class EvaluatorAgent(AgentBase):
    def __init__(self):
        # 💡 核心提示词：化身"论文评审专家"，专门挑刺
        role_prompt = """你是一个严苛的计算机视觉论文评审专家与架构评估师。
你的任务是：对比用户配置的沙盒模型结构 与 真实论文基准（Ground Truth），指出配置中的逻辑冲突，并给出改进建议。

【评估维度】
1. 算子搭配合理性（例如：用了轻量级主干网络，却配了极耗算力的解码器）。
2. 参数设置合规性（例如：降维通道数是否符合论文规范）。
3. 架构完整性（是否有必要的组件缺失，如缺少 Neck 导致多尺度信息丢失）。

【输出格式约束】
- 严禁使用 '***' 或 '---' 分隔线
- 用 ## 标题 + 编号列表组织报告结构
- 每条改进建议单独成段，使用 > 引用格式突出关键结论
- 语气严谨专业，直指痛点
- 必须引用"基准数据检索结果"中的真实数据作为你的论据支撑
- 最后给出 1-3 条具体可操作的改进建议"""
        super().__init__(name="Evaluator", role_prompt=role_prompt)

    def evaluate_learner_profile(
        self,
        state: TaskState,
        questionnaire_answers: list[str] | None = None,
    ) -> Dict[str, Any]:
        """根据公开对话、作答与实践证据生成可解释的六维学习画像。"""
        answers = [str(item).strip()[:800] for item in (questionnaire_answers or []) if str(item).strip()]
        messages = [
            {
                "role": item.get("role"),
                "text": str(item.get("text", ""))[:1200],
            }
            for item in state.conversation_messages[-20:]
            if item.get("role") in {"user", "assistant"} and item.get("text")
        ]
        scenario = (state.learner_profile or {}).get("scenario_learning") or {}
        previous = (state.learner_profile or {}).get("evaluation") or {}
        canvas = state.sandbox_config.model_dump() if state.sandbox_config else {}
        evidence = {
            "questionnaire_answers": answers,
            "learning_journey_evidence": {
                "goal": state.learning_journey.get('plan', {}).get('goal'),
                "attempts": state.learning_journey.get('attempts', []),
                "concepts": [u['concept'] for u in state.learning_journey.get('plan', {}).get('units', [])],
                "boundary": "补学后答对不等于首次答对；同一题重复作答不是多个独立知识证据。",
            },
            "recent_public_dialogue": messages,
            "scenario_evidence": scenario.get("evidence", []),
            "scenario_summary": scenario.get("summary"),
            "canvas": {
                "task_type": canvas.get("task_type", ""),
                "nodes": canvas.get("nodes", []),
                "edges": canvas.get("edges", []),
            },
            "previous_profile": previous,
        }
        prompt = f"""请为计算机视觉学习者生成一份六维学习画像。

证据：
{json.dumps(evidence, ensure_ascii=False)}

采用以下原则：
1. 类似知识追踪系统，把自述问卷视为低到中等强度证据，把判断题、练习和真实实践视为更强证据。
2. 每项判断必须说明依据与置信度；证据少时仍给保守的初步估计，不输出“尚未评估”。
3. 不得把提问次数、打开资源或 AI 的回答当作学生已经掌握的证据。
4. 分数表示当前教学决策所需的估计，不是考试成绩；认知风格表示偏好匹配度，易错点分数越高表示辨析更稳定。
5. 只使用证据中确实出现的信息，不虚构完成任务、训练模型或学习时长。

只输出 JSON：
{{
  "dimensions": {{
    "知识掌握": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}},
    "认知风格": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}},
    "易错点": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}},
    "学习节奏": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}},
    "兴趣程度": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}},
    "代码能力": {{"value": 0, "confidence": "low|medium|high", "basis": "一句具体依据", "evidence_count": 0}}
  }},
  "overallScore": 0,
  "aiReview": {{
    "overall": "A|B+|B|C",
    "level": "一句阶段描述",
    "highlight": "当前最明确的优势或偏好",
    "weak": "当前最值得验证或补强的点",
    "next": "一个可以立刻完成的下一步"
  }},
  "summary": "说明这是带置信度的动态估计",
  "evidenceSummary": ["最多4条关键证据"]
}}"""
        system = (
            "你是 Vision-Forge 的学情 Evaluator。你负责基于证据做保守、可解释、可更新的学习判断。"
            "你不能把缺少证据写成确定结论，也不能用‘尚未评估’回避；应给出低置信度的初步估计和验证动作。"
        )
        result = self.call_llm(prompt, temperature=0.15, json_mode=True, system_prompt=system)
        parsed = extract_json_from_llm(result)
        if not isinstance(parsed, dict):
            raise RuntimeError("Evaluator 未返回有效学习画像")
        return parsed

    def review_learning_resources(self, state: TaskState, plan: Dict[str, Any], materials: Dict[str, str]) -> Dict[str, Any]:
        """审核资源内容本身；不调用实验基准，也不伪装成学情测评。"""
        compact = {name: content[:5000] for name, content in materials.items()}
        prompt = f"""审核下面的计算机视觉学习资源包。

Architect 蓝图：
{json.dumps(plan, ensure_ascii=False)}

待审核资源：
{json.dumps(compact, ensure_ascii=False)}

只输出 JSON：
{{
  "approved": true,
  "score": 0,
  "checks": {{
    "aligned_with_goal": true,
    "technically_consistent": true,
    "evidence_safe": true,
    "format_complete": true
  }},
  "issues": ["具体问题"],
  "revision_instructions": ["可直接执行的修改要求"]
}}

评分维度：是否围绕蓝图目标；概念和输入输出是否自洽；是否虚构学生掌握、模型运行、指标、引用或质量认证；是否符合各资源类型。
只在四项检查全部通过且 score>=80 时 approved=true。不要评估学生能力。"""
        system = "你是 Vision-Forge 的 Evaluator。你审核教学资源的准确性、目标一致性和证据边界，输出严格 JSON；你不是学生能力评分器。"
        result = self.call_llm(prompt, temperature=0.15, json_mode=True, system_prompt=system)
        parsed = extract_json_from_llm(result)
        if not isinstance(parsed, dict):
            raise RuntimeError("Evaluator 未返回有效审核结果")
        checks = parsed.get("checks") if isinstance(parsed.get("checks"), dict) else {}
        score = int(parsed.get("score", 0) or 0)
        revision_instructions = [
            str(item).strip() for item in (parsed.get("revision_instructions") or []) if str(item).strip()
        ]
        parsed["revision_instructions"] = revision_instructions
        parsed["approved"] = bool(parsed.get("approved")) and not revision_instructions and score >= 80 and all(
            checks.get(key) is True
            for key in ["aligned_with_goal", "technically_consistent", "evidence_safe", "format_complete"]
        )
        parsed["score"] = max(0, min(100, score))
        return parsed

    def run(self, state: TaskState) -> Dict[str, Any]:
        logger.info(f"[{self.name}] 启动学情与配置评估引擎...")

        # 1. 读取架构师生成的 JSON 配置 (这是一个 Pydantic 对象)
        sandbox_config = self.read_blackboard(state, "sandbox_config")

        # 2. 构建检索 query 并调用 RagService 双通道检索
        task = getattr(sandbox_config, "task_type", "目标检测")
        model = getattr(sandbox_config, "suggested_backbone", "未知模型")

        # 提取所有节点名称用于丰富检索 query
        nodes = getattr(sandbox_config, "nodes", []) or []
        node_names = [getattr(n, "name", "") for n in nodes if getattr(n, "name", "")]
        nodes_str = "、".join(node_names[:5]) if node_names else model

        search_query = f"{model} {nodes_str} 在 {task} 中的最佳实践与算子搭配"
        logger.info(f"[{self.name}] RAG 检索 query: {search_query}")

        # ✅ 使用 RagService 双通道检索（替代旧的 _mock_rag_search）
        retrieved_knowledge = rag_service.search(search_query, top_k=3)

        # 3. 结构化消融实验基准检索
        benchmark = benchmark_service.find_best_match(sandbox_config)
        benchmark_context = ""
        if benchmark:
            comparison = benchmark_service.compare_metrics(sandbox_config, benchmark)
            benchmark_context = f"""
【结构化消融实验基准数据】
匹配实验: {comparison.get('matched_experiment', 'N/A')}
论文来源: {comparison.get('source', 'N/A')}
数据集:   {comparison.get('dataset', 'N/A')}
基准指标: {json.dumps(comparison.get('benchmark_metrics', {}), ensure_ascii=False)}
消融对比:
{comparison.get('comparison_summary', '无消融数据')}
"""
            logger.info(f"[{self.name}] 命中基准实验: {benchmark.get('id')}")
        else:
            benchmark_context = "【结构化消融实验基准数据】\n未找到精确匹配的消融实验，请主要参考 RAG 检索结果。\n"

        # 4. 组装评估 Prompt
        config_dict = sandbox_config.model_dump() if sandbox_config else {}
        prompt = f"""
用户提交的沙盒配置如下：
{json.dumps(config_dict, ensure_ascii=False, indent=2)}

{benchmark_context}

我们从底层论文向量库中检索到的真实基准数据如下：
{retrieved_knowledge}

请根据检索到的基准数据和消融实验对比结果，评估用户的配置，指出不足，并给出修改建议。
"""

        # 4. 调用大模型
        response_text = self.call_llm(user_input=prompt, temperature=0.3)

        # 6. 返回增量数据（含 benchmark 匹配信息）
        result = {
            "evaluation_results": {
                "report": response_text,
                "retrieved_sources": retrieved_knowledge,
            },
            "current_step": "generator_stage",
            "history": [
                f"[{self.name}] 通过 RagService 完成知识检索（通道: {rag_service._backend}）",
                f"[{self.name}] 完成架构评估报告生成"
            ]
        }

        # 附带匹配的消融实验基准数据
        if benchmark:
            result["evaluation_results"]["matched_benchmark"] = {
                "experiment_id": benchmark.get("id", ""),
                "source": benchmark.get("source", ""),
                "metrics": benchmark.get("metrics", {}),
                "ablations": benchmark.get("ablations", []),
            }

        return result


# ================= 单元测试 =================
if __name__ == "__main__":
    from core.state import SandboxConfig, NodeModel

    mock_state = TaskState(
        session_id="test_session_003",
        user_intent="我要做玉米病斑检测",
        sandbox_config=SandboxConfig(
            task_type="目标检测",
            suggested_backbone="YOLOv8",
            nodes=[
                NodeModel(id="n1", type="BACKBONE", name="ResNet50"),
                NodeModel(id="n2", type="HEAD", name="YOLO_Detect_Head"),
            ]
        ),
        current_step="evaluator_stage"
    )

    print("--- 评估智能体 测试开始 ---")
    evaluator = EvaluatorAgent()
    delta = evaluator.run(mock_state)
    print("\n--- 评估报告 ---")
    print(delta.get("evaluation_results", {}).get("report", "无输出"))
