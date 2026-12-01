"""Label Studio 官方 SDK 适配与分类标注数据版本化。"""
from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from PIL import Image

from core.config import settings
from core.dataset_service import directory_sha256


class LabelStudioIntegrationError(RuntimeError):
    pass


class LabelStudioClient:
    """把生成式官方 SDK 隔离在稳定的小接口之后，便于升级和测试。"""

    def __init__(self):
        if not settings.LABEL_STUDIO_ENABLED or not settings.LABEL_STUDIO_API_KEY.strip():
            raise LabelStudioIntegrationError("Label Studio 尚未启用或未配置 API Key。")
        from label_studio_sdk import LabelStudio

        self._client = LabelStudio(
            base_url=settings.LABEL_STUDIO_URL.rstrip("/"),
            api_key=settings.LABEL_STUDIO_API_KEY,
        )

    def create_project(self, title: str, label_config: str) -> int:
        project = self._client.projects.create(title=title, label_config=label_config)
        self._client.projects.validate_label_config(id=project.id, label_config=label_config)
        return int(project.id)

    def import_tasks(self, project_id: int, tasks: list[dict]) -> None:
        self._client.projects.import_tasks(id=project_id, request=tasks, return_task_ids=False)

    def create_local_storage(self, project_id: int, path: str) -> None:
        # Label Studio 1.23+ 只允许项目读取已显式关联的本地存储目录。
        self._client.import_storage.local.create(
            project=project_id, title="Vision Forge dataset (read-only)", path=path,
            recursive_scan=False, synchronizable=False, use_blob_urls=True,
        )

    def delete_project(self, project_id: int) -> None:
        self._client.projects.delete(id=project_id)

    def export_json(self, project_id: int) -> list[dict]:
        result = self._client.projects.exports.as_json(project_id=project_id, timeout=120)
        if not isinstance(result, list):
            raise LabelStudioIntegrationError("Label Studio 返回了无法识别的导出内容。")
        return result


def get_label_studio_client() -> LabelStudioClient:
    return LabelStudioClient()


def classification_label_config(class_names: list[str]) -> str:
    if not class_names:
        raise LabelStudioIntegrationError("分类数据集没有可用类别。")
    choices = "".join(f'<Choice value="{escape(name, {chr(34): "&quot;"})}"/>' for name in class_names)
    return (
        '<View><Image name="image" value="$image"/>'
        '<Choices name="label" toName="image" choice="single" required="true">'
        f"{choices}</Choices></View>"
    )


def build_classification_tasks(version_root: Path, training_dir: Path) -> list[dict]:
    storage_root = Path(settings.DATASET_STORAGE_ROOT).resolve()
    resolved_root = version_root.resolve()
    resolved_training = training_dir.resolve()
    if storage_root not in resolved_root.parents or resolved_root not in resolved_training.parents:
        raise LabelStudioIntegrationError("数据集路径不在共享存储范围内。")

    tasks = []
    for image_path in sorted(path for path in resolved_training.rglob("*") if path.is_file()):
        if image_path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}:
            continue
        relative_training = image_path.relative_to(resolved_training)
        parts = relative_training.parts
        if len(parts) < 3:
            continue
        relative_storage = image_path.relative_to(storage_root).as_posix()
        tasks.append({
            "image": f"/data/local-files/?d={quote(relative_storage, safe='/')}",
            "source_relative_path": relative_training.as_posix(),
            "source_subset": parts[0],
        })
    if not tasks:
        raise LabelStudioIntegrationError("训练视图中没有可标注图片。")
    return tasks


def label_studio_training_path(training_dir: Path) -> str:
    storage_root = Path(settings.DATASET_STORAGE_ROOT).resolve()
    resolved = training_dir.resolve()
    if storage_root not in resolved.parents:
        raise LabelStudioIntegrationError("训练目录不在数据集存储范围内。")
    return str(Path(settings.LABEL_STUDIO_LOCAL_FILES_ROOT) / resolved.relative_to(storage_root))


def _selected_choice(task: dict) -> str | None:
    annotations = [item for item in task.get("annotations", []) if not item.get("was_cancelled")]
    if not annotations:
        return None
    # 同一任务有多次提交时，以最新有效标注为准。
    annotation = max(annotations, key=lambda item: (item.get("updated_at") or item.get("created_at") or "", item.get("id") or 0))
    for result in annotation.get("result", []):
        choices = result.get("value", {}).get("choices", [])
        if result.get("from_name") == "label" and len(choices) == 1:
            return str(choices[0])
    return None


def materialize_classification_export(
    exported_tasks: list[dict], source_training_dir: Path, destination_root: Path, class_names: list[str]
) -> dict:
    """把 Label Studio 的薄映射交给 Datumaro，生成不可变 canonical/training 版本。"""
    from datumaro import AnnotationType, Dataset, DatasetItem, Image as DatumaroImage, Label

    allowed_labels = set(class_names)
    destination_training = destination_root / "training"
    completed = 0
    materialized = []
    for task in exported_tasks:
        choice = _selected_choice(task)
        if choice is None:
            continue
        if choice not in allowed_labels:
            raise LabelStudioIntegrationError(f"标注结果包含未知类别：{choice}")
        data = task.get("data", task)
        relative = Path(str(data.get("source_relative_path", "")))
        if relative.is_absolute() or ".." in relative.parts or len(relative.parts) < 3:
            raise LabelStudioIntegrationError("标注任务包含不安全的源文件路径。")
        source = (source_training_dir / relative).resolve()
        if source_training_dir.resolve() not in source.parents or not source.is_file():
            raise LabelStudioIntegrationError("标注任务引用的源图片不存在。")
        subset = str(data.get("source_subset") or relative.parts[0])
        target = destination_training / subset / choice / relative.name
        if target.exists():
            target = target.with_name(f"{task.get('id', completed)}-{target.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        materialized.append((target, subset, choice))
        completed += 1
    if completed == 0:
        raise LabelStudioIntegrationError("还没有已完成的有效标注，暂时无法生成新版本。")

    try:
        label_to_id = {name: index for index, name in enumerate(class_names)}
        items = [
            DatasetItem(
                id=target.relative_to(destination_training / subset).with_suffix("").as_posix(),
                subset=subset,
                media=DatumaroImage.from_file(path=str(target)),
                annotations=[Label(label_to_id[choice])],
            )
            for target, subset, choice in materialized
        ]
        dataset = Dataset.from_iterable(items, categories=class_names)
        dataset.init_cache()
        dataset.export(str(destination_root / "canonical"), "datumaro", save_media=True)
    except Exception as error:
        cause = error.__cause__ or error
        raise LabelStudioIntegrationError(f"Datumaro 标准化标注结果失败：{cause}") from error

    labels = dataset.categories().get(AnnotationType.label)
    ordered_names = [item.name for item in labels.items] if labels else []
    subsets = Counter(item.subset or "default" for item in dataset)
    distribution = Counter()
    for item in dataset:
        for annotation in item.annotations:
            if annotation.type == AnnotationType.label:
                distribution[ordered_names[annotation.label]] += 1
    sizes = Counter()
    for image_path in destination_training.rglob("*"):
        if image_path.is_file():
            with Image.open(image_path) as image:
                sizes[f"{image.width}x{image.height}"] += 1
    quality = {
        "image_count": len(dataset), "item_count": len(dataset), "invalid_images": 0,
        "annotation_count": sum(len(item.annotations) for item in dataset),
        "class_count": len(ordered_names), "class_distribution": dict(distribution),
        "empty_classes": [name for name in class_names if distribution[name] == 0],
        "image_sizes": dict(sizes), "subset_stats": dict(subsets),
        "warnings": ["存在未标注任务，本版本只包含已完成标注。"] if completed < len(exported_tasks) else [],
    }
    return {
        "training_dir": str(destination_training), "class_names": ordered_names,
        "subset_stats": dict(subsets), "quality_report": quality,
        "content_hash": directory_sha256(destination_root / "canonical"), "completed_count": completed,
    }
