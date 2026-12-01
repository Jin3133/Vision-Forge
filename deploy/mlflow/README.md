# MLflow Tracking Server

本目录直接使用 MLflow 官方容器，不维护自制追踪服务。

## 启动

```bash
docker compose -f deploy/mlflow/compose.yml up -d
```

浏览器访问 `http://127.0.0.1:5000`。后端配置：

```dotenv
MLFLOW_TRACKING_URI=http://127.0.0.1:5000
MLFLOW_UI_URL=http://127.0.0.1:5000
```

默认仅绑定本机回环地址。若要提供团队访问，应配置反向代理、HTTPS、身份认证、
`--allowed-hosts` 与 CORS，不要直接把开发实例暴露到公网。

参考：[MLflow Tracking Server](https://mlflow.org/docs/latest/self-hosting/architecture/tracking-server/)、[官方 Docker 镜像](https://github.com/mlflow/mlflow/pkgs/container/mlflow)。
