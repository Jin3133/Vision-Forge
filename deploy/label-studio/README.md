# Label Studio 本地标注服务

本目录只编排官方 Label Studio 镜像，不复制或修改它的前端、任务管理和标注存储实现。

## 启动

1. 在本目录运行 `docker compose up -d`。
2. 打开 `http://127.0.0.1:8080` 创建本地管理员。
3. 在 Label Studio 的账户设置中生成 API Key，并写入 `backend/.env`：

   ```env
   LABEL_STUDIO_ENABLED=true
   LABEL_STUDIO_URL=http://127.0.0.1:8080
   LABEL_STUDIO_PUBLIC_URL=http://127.0.0.1:8080
   LABEL_STUDIO_API_KEY=只放在本机环境变量中
   LABEL_STUDIO_WEBHOOK_SECRET=自行生成的高强度随机值
   LABEL_STUDIO_LOCAL_FILES_ROOT=/label-studio/files
   ```

4. 重启 Vision Forge 后端。

数据集目录以只读方式挂载进容器。Label Studio 通过官方 local-files 路径读取图片，不拥有修改原始版本的权限。

> Label Studio 1.23.0 使用 `LOCAL_FILES_SERVING_ENABLED` 与
> `LOCAL_FILES_DOCUMENT_ROOT`；不要再添加旧版 `LABEL_STUDIO_` 前缀。

## 可选 Webhook

在 Label Studio 中为 Vision Forge 后端地址
`http://host.docker.internal:17077/api/v1/annotation-projects/webhook/events`
创建 Webhook，仅勾选 `ANNOTATION_CREATED`、`ANNOTATION_UPDATED` 和 `ANNOTATION_DELETED`，并添加请求头：

```text
X-Vision-Forge-Webhook-Secret: 与 backend/.env 相同的值
```

Webhook 只把项目标为“有更新”，不会在回调请求里执行耗时导出；新数据版本仍由 Vision Forge 的“同步标注”按钮显式创建。

## 安全边界

- 端口默认只监听本机；需要多人协作时应放在带 HTTPS 与身份认证的反向代理之后。
- 不要把 API Key 或 Webhook Secret 提交到版本库。
- 官方文档明确提示 local-files 会暴露挂载根目录内的文件，因此这里只挂载数据集目录，并保持只读。
