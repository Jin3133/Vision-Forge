# 阶段五 Datumaro 数据闭环说明

## 实现原则

格式识别、导入、切分和导出直接复用开源 Datumaro 1.13.x。Vision-Forge 不维护
COCO、VOC、YOLO 等格式的自制转换器，只实现业务系统必须承担的上传安全、权限、
不可变版本、质量摘要和训练衔接。

## 上传边界

- 上传格式为 ZIP，比赛 MVP 前端默认采用带 `train/val` 的 ImageFolder。
- 拒绝绝对路径、`..` 路径穿越、符号链接和未知扩展名。
- 限制上传体积、解压后体积、文件数量和单图像素数。
- 所有图片必须通过 Pillow 实际解码校验。
- 数据目录和版本 ID 由服务端生成，不使用用户文件名作为路径。

## 版本结构

```text
datasets/{dataset_id}/{dataset_version_id}/
  source/       # 安全解压后的原始输入
  canonical/    # Datumaro 标准格式
  training/     # 分类任务的 ImageFolder 训练视图
```

版本创建后不原地修改。`content_hash` 根据规范目录中排序后的相对路径和文件内容计算，
不受 ZIP 压缩参数和服务器绝对路径影响。没有 `train/val` 的分类集由 Datumaro 使用固定
seed 42 按 80/20 切分。

## API

- `POST /api/v1/datasets/upload`
- `GET /api/v1/datasets`
- `GET /api/v1/datasets/versions/{version_id}`
- `POST /api/v1/datasets/versions/{version_id}/convert`

转换接口通过 Datumaro 导出器支持 `datumaro`、`imagenet`、
`imagenet_with_subset_dirs`、`coco`、`coco_instances`、`voc` 和 `yolo`。具体格式是否
适合当前标注任务，最终由 Datumaro 校验；真实训练 MVP 目前只接收图像分类版本。

参考：[Datumaro 使用说明](https://open-edge-platform.github.io/datumaro/latest/docs/user-manual/how_to_use_datumaro)、[Datumaro 架构](https://open-edge-platform.github.io/datumaro/latest/docs/explanation/architecture)、[内置转换](https://open-edge-platform.github.io/datumaro/latest/docs/command-reference/transform.html)。
