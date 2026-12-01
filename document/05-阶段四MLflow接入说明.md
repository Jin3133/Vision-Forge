# 阶段四 MLflow 接入说明

## 实现边界

阶段四直接复用开源 MLflow 3.x，不自行实现 Run、指标时序、Artifact Store 或实验查询引擎。
Vision-Forge 只保留一个薄适配层，把业务 `experiment_id` 映射到 MLflow `run_id`。

业务数据库负责用户权限、任务状态和页面摘要；MLflow 负责参数、逐轮指标、标签与产物。
智能体和前端只读取 Vision-Forge API，不直接读取 MLflow 数据库。

## 本地开发

默认配置使用 SQLite Tracking Store 和本地 Artifact Store，无需单独服务即可训练：

```dotenv
MLFLOW_TRACKING_URI=sqlite:///./mlflow.db
MLFLOW_ARTIFACT_ROOT=./artifacts/mlflow
```

需要查看 MLflow UI 时，在 `backend` 目录运行：

```bash
.venv/bin/mlflow server --backend-store-uri sqlite:///./mlflow.db --host 127.0.0.1 --port 5000
```

## 独立服务

仓库提供 `deploy/mlflow/compose.yml`，直接使用 MLflow 官方镜像。启动后将后端的
`MLFLOW_TRACKING_URI` 改为 `http://127.0.0.1:5000`。团队或生产环境应进一步使用
PostgreSQL、对象存储、HTTPS 和身份认证。

## 记录内容

- 标签：业务实验 ID、用户 ID、配置哈希和 Schema 版本。
- 参数：完整 `ExperimentSpec` 的扁平化参数。
- 指标：每个 epoch 的训练/验证 loss 与 accuracy，以及最终摘要。
- 产物：编译配置、画布快照、数据集摘要、日志、评估报告和最佳检查点。
- 终态：成功为 `FINISHED`，失败为 `FAILED`，取消为 `KILLED`。

参考：[MLflow Tracking Server](https://mlflow.org/docs/latest/self-hosting/architecture/tracking-server/)、[Backend Store](https://mlflow.org/docs/latest/self-hosting/architecture/backend-store/)、[Artifact Store](https://mlflow.org/docs/latest/self-hosting/architecture/artifact-store/)。
