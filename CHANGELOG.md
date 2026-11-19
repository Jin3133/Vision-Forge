# 更新日志

本文档记录 Vision-Forge 项目的重要变更。

## [未发布]

### 新增
- 开放现实情景学习入口，学生无需先选择计算机视觉任务或模型术语
- 对话中按需调用四智能体生成并审核场景化对照卡
- Markdown 开发文档记录规范与开放情景学习专题记录
- 平台统一迭代流程、阶段路线图、优先级规则和完成定义
- GitHub 模型目录与受控引入规范
- 受控 GitHub 模型目录接口与资源中心模型页签，首个 TorchVision DeepLabV3 条目完成本地初始化验证
- 可视化拖拽式算子沙盒（ReactFlow 画布）
- 四智能体教学流水线（Architect → Tutor → Evaluator → Generator）
- 共享黑板状态机（Blackboard Pattern + SQLite 持久化）
- 双通道论文检索（ChromaDB + RagFlow）
- 6 维学习画像雷达图
- 多类型资源生成（讲义/练习题/思维导图/实操案例等）
- Windows 单文件 EXE 打包（PyInstaller + GitHub Actions）
- 前端认证系统（Mock JWT）

### 变更
- 关联 GitHub 远程仓库并建立开发分支；停止跟踪数据库、实验产物、IDE 配置、Node 安装包和可重复生成的前端构建文件
- 首页学习主线由固定答题/微课调整为“说场景—理需求—懂概念—按需实践”
- Architect 对明确概念求助先直接回答，再结合学生情景进行轻量引导
- 对照卡继承原始学习情景并限制为简洁概念比较，不附加强制练习
- 基于 React 19 + Vite 重构前端
- FastAPI 替代原有后端框架
- 统一 API 契约文档

### 修复
- 将聊天错误标记与教学上下文分离，避免审核失败说明和旧 Generator 成品污染后续资源
- 修复“精确边界轮廓”未映射为语义分割的问题
- 修复移动端桌面侧栏占据聊天宽度的问题
- 修复学生请求对比材料时仅返回文字代码、未调用 Generator 的问题
- 移除明文 API Key 泄露
- 修复 Windows CI workflow 语法错误
- 补全项目治理文件（LICENSE/CONTRIBUTING/CODE_OF_CONDUCT）

---

## 版本规范

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/) 格式，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。
