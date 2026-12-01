# Evaluator 证据驱动学习画像

## 目标

学习画像由后端 Evaluator 统一生成和保存，不再由前端关键词规则直接打分。画像始终给出可用于教学决策的六维估计，同时明确置信度、判断依据和证据数量；证据较少时使用保守的低置信度初始估计，不显示“尚未评估”。

## 复用的开源设计

- [OATutor](https://github.com/CAHLR/OATutor-LLM-Learner)：复用“知识组件、不同强度证据、随新作答持续更新”的 Knowledge Tracing 思路。当前版本没有直接引入其 React/Firebase 代码，避免把现有 FastAPI 架构改造成两套存储。
- [Learner State Layer](https://github.com/learnerstate/LSL)：复用“状态而非事件、判断必须可追溯、粗粒度置信度、新鲜度”的画像结构。
- [Learning Locker](https://github.com/LearningLocker/learninglocker)：参考学习行为记录与画像推断分离的原则；当前数据量不需要额外部署 MongoDB、Redis 和完整 LRS。

## 六维输出契约

Evaluator 固定输出：知识掌握、认知风格、易错点、学习节奏、兴趣程度、代码能力。每个维度包含：

- `value`：0-100 的动态估计，不等同于考试成绩；
- `confidence`：`low`、`medium` 或 `high`；
- `basis`：面向学生的一句具体判断依据；
- `evidence_count`：参与本次判断的证据数量；
- `trend`：最近八次画像值。

## 证据强度

1. 自述问卷和学习偏好属于低到中等强度证据。
2. 情景判断题、巩固练习和要求说明理由的回答属于中等到较强证据。
3. 真实画布配置、代码实践和训练结果属于较强证据。
4. 提问次数、打开资源、AI 给出的讲解不作为“已经掌握”的证据。

## 当前流程

学生完成六问后，前端调用 `/api/learner-profile/{session_id}/evaluate`。服务端校验账号对会话的所有权，Evaluator 综合问卷、公开对话、情景证据、画布和历史画像，规范化后写入会话黑板。学习中心通过同一接口恢复画像，因此刷新页面后仍保持一致。

## 后续演进

下一步可以把练习、画布编译、训练诊断等事件统一映射为知识组件证据，并加入轻量 Bayesian Knowledge Tracing 更新层。Evaluator 负责解释与教学决策，确定性算法负责概率更新，避免完全依赖大模型自由打分。
