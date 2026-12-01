# 阶段六：Label Studio 标注闭环说明

## 结论

阶段六采用“复用官方服务，Vision Forge 只负责编排”的方案。Label Studio 继续提供成熟的标注界面、任务管理和标注结果存储；Vision Forge 不复制其前端，也不另造一套标注数据库。

当前 MVP 支持图像单标签分类：从已有不可变数据版本创建标注项目，跳转到 Label Studio 工作，随后把已完成标注同步为新的 Datumaro 标准版本，并直接进入现有训练链路。

## 复用与自研边界

| 能力 | 实现来源 | 处理方式 |
| --- | --- | --- |
| 标注界面、快捷键、任务列表 | Label Studio 1.23.0 | 直接使用官方容器 |
| 项目创建、批量导入、导出快照 | `label-studio-sdk` 2.x | 直接使用官方 SDK |
| 数据标准化、canonical 导出 | Datumaro 1.13.x | 延续阶段五实现 |
| 用户与数据版本权限 | Vision Forge | 自研薄编排层 |
| Label Studio 项目映射 | Vision Forge | 自研数据库映射表 |
| 导出结果生成新版本 | Vision Forge + Datumaro | 自研流程，格式处理交给 Datumaro |
| 检测、分割、关键点结果映射 | 暂未实现 | 后续按任务类型增加 |

## 数据流

1. 用户选择一个归属自己的 `READY` 图像分类版本。
2. Vision Forge 根据类别生成 Label Studio XML 配置。
3. 官方 SDK 创建项目、关联该项目可访问的只读本地存储目录，并批量导入 local-files 图片引用。
4. 用户在 Label Studio 中提交或修改标注。
5. Webhook 只把项目状态标记为 `DIRTY`，不在回调中执行耗时工作。
6. 用户点击“同步为新版本”，官方 SDK 创建并下载 JSON 导出快照。
7. Vision Forge 校验任务路径与类别，Datumaro 生成 canonical 数据，数据库写入新的 `DatasetVersion`。
8. 新版本自动出现在训练数据集选择器中；旧版本不被覆盖。

## 安全与部署约束

- Label Studio API Key 和 Webhook Secret 仅从后端环境变量读取。
- 容器端口默认只监听 `127.0.0.1`。
- 数据集根目录只读挂载到 Label Studio，不能通过标注服务改写源版本。
- 导出中的相对路径必须留在源训练目录内，未知类别和路径穿越会被拒绝。
- local-files 只适合受信任的本机或内网部署；公网部署必须增加 HTTPS、访问控制和网络隔离。

## 接口

- `POST /api/v1/annotation-projects`：创建项目并导入任务。
- `GET /api/v1/annotation-projects`：查询当前用户项目。
- `GET /api/v1/annotation-projects/{id}`：读取项目状态与跳转地址。
- `POST /api/v1/annotation-projects/{id}/sync`：导出标注并创建新数据版本。
- `POST /api/v1/annotation-projects/webhook/events`：接收带共享密钥的轻量事件通知。

## 已知边界与下一步

- 当前只接受单标签分类结果；检测、语义分割和实例分割需要各自的严格结果映射与质量规则。
- 当前采用本机共享文件；多人或云部署应切换到 S3/MinIO 等对象存储及受控 URL。
- 批量导入失败时会尝试补偿删除刚创建的空项目；跨服务故障仍应在后续增加持久化重试队列。
- 大规模项目同步应进一步异步化，并在 Vision Forge 中展示导出进度。

## 阶段验收记录（2026-09-14）

- 官方 Label Studio 1.23.0 本地实例完成 4 张图片、4 条真实标注往返，项目显示 `4/4`。
- 修正 1.23.0 本地文件环境变量名称，并增加项目级 Local Files Storage 关联。
- 同一源版本重复创建标注项目返回 `409`，避免外部项目重复。
- 同一份未变化的导出重复同步返回已有版本，不再制造重复数据版本。
- 已验证其他用户无法枚举或读取不属于自己的标注项目。
- 标注同步版本已通过真实 ResNet50 单轮训练冒烟测试覆盖的同类 ImageFolder 训练路径。
- 全量后端测试为 `22 passed, 1 skipped`，前端生产构建通过。
