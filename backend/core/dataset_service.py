"""安全归档处理与 Datumaro 数据集标准化。"""
from __future__ import annotations

import hashlib
import json
import shutil
import stat
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Optional

from PIL import Image, UnidentifiedImageError

from core.config import settings

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
METADATA_EXTENSIONS = {".json", ".xml", ".txt", ".yaml", ".yml", ".names", ".data"}
SUPPORTED_FORMATS = {"imagenet", "imagenet_with_subset_dirs", "datumaro", "coco", "coco_instances", "voc", "yolo"}


class DatasetImportError(Exception):
    pass


def directory_sha256(root: Path) -> str:
    """按相对路径和文件内容计算稳定摘要，与 ZIP 压缩方式无关。"""
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def safe_extract_zip(archive: Path, destination: Path) -> list[Path]:
    destination.mkdir(parents=True, exist_ok=False)
    extracted = []
    total_size = 0
    try:
        bundle = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as error:
        raise DatasetImportError("上传文件不是有效的 ZIP 归档。") from error
    with bundle:
        members = bundle.infolist()
        files = [member for member in members if not member.is_dir()]
        normalized_names = [PurePosixPath(member.filename).as_posix().casefold() for member in files]
        if len(normalized_names) != len(set(normalized_names)):
            raise DatasetImportError("ZIP 包含重复或大小写冲突的文件路径。")
        if len(files) > settings.DATASET_MAX_FILES:
            raise DatasetImportError(f"文件数量超过上限 {settings.DATASET_MAX_FILES}。")
        for member in members:
            relative = PurePosixPath(member.filename)
            if relative.is_absolute() or ".." in relative.parts:
                raise DatasetImportError("ZIP 包含路径穿越或绝对路径。")
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise DatasetImportError("ZIP 包含符号链接。")
            if member.is_dir():
                continue
            suffix = relative.suffix.lower()
            if suffix not in IMAGE_EXTENSIONS | METADATA_EXTENSIONS:
                raise DatasetImportError(f"不允许的文件类型：{suffix or member.filename}")
            total_size += member.file_size
            if total_size > settings.DATASET_MAX_EXTRACTED_MB * 1024 * 1024:
                raise DatasetImportError("解压后数据超过服务端上限。")
            target = destination.joinpath(*relative.parts).resolve()
            if destination.resolve() not in target.parents:
                raise DatasetImportError("ZIP 文件目标路径越界。")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            extracted.append(target)
    if not extracted:
        raise DatasetImportError("ZIP 中没有可用文件。")
    return extracted


def validate_images(files: list[Path]) -> dict:
    image_files = [path for path in files if path.suffix.lower() in IMAGE_EXTENSIONS]
    if not image_files:
        raise DatasetImportError("数据集中没有受支持的图片。")
    sizes = Counter()
    for path in image_files:
        try:
            with Image.open(path) as image:
                width, height = image.size
                if width * height > settings.DATASET_MAX_IMAGE_PIXELS:
                    raise DatasetImportError(f"图片像素数量超过上限：{path.name}")
                image.verify()
                sizes[f"{width}x{height}"] += 1
        except (UnidentifiedImageError, OSError) as error:
            raise DatasetImportError(f"图片无法解码：{path.name}") from error
    return {"image_count": len(image_files), "image_sizes": dict(sizes), "invalid_images": 0}


def _dataset_root(source: Path) -> Path:
    children = [path for path in source.iterdir() if path.name not in {"__MACOSX", ".DS_Store"}]
    return children[0] if len(children) == 1 and children[0].is_dir() else source


def import_dataset_archive(archive: Path, version_root: Path, requested_format: Optional[str] = None) -> dict:
    """安全解压、Datumaro 导入、确定性切分并导出内部格式。"""
    from datumaro import AnnotationType, Dataset
    from datumaro.components.environment import Environment

    source_dir = version_root / "source"
    files = safe_extract_zip(archive, source_dir)
    quality = validate_images(files)
    dataset_root = _dataset_root(source_dir)
    if requested_format and requested_format not in SUPPORTED_FORMATS:
        raise DatasetImportError(f"不支持的数据集格式：{requested_format}")
    if requested_format:
        source_format = requested_format
    else:
        detected = Environment().detect_dataset(str(dataset_root), depth=2)
        preferred = [fmt for fmt in detected if fmt in SUPPORTED_FORMATS]
        if len(preferred) != 1:
            raise DatasetImportError(f"无法唯一识别数据集格式，检测结果：{detected or '无'}。请显式指定 source_format。")
        source_format = preferred[0]
    try:
        dataset = Dataset.import_from(str(dataset_root), source_format)
        dataset.init_cache()
    except Exception as error:
        raise DatasetImportError(f"Datumaro 导入失败：{error}") from error
    if len(dataset) == 0:
        raise DatasetImportError("Datumaro 未读取到任何数据项。")

    labels = dataset.categories().get(AnnotationType.label)
    class_names = sorted(item.name for item in labels.items) if labels else []
    annotation_types = {annotation.type.name for item in dataset for annotation in item.annotations}
    task_type = "image_classification" if annotation_types <= {"label"} and class_names else "vision_annotation"
    subsets = Counter(item.subset or "default" for item in dataset)
    if task_type == "image_classification" and ("train" not in subsets or "val" not in subsets):
        dataset.transform("random_split", splits=[("train", 0.8), ("val", 0.2)], seed=42)
        dataset.init_cache()
        subsets = Counter(item.subset or "default" for item in dataset)

    canonical_dir = version_root / "canonical"
    dataset.export(str(canonical_dir), "datumaro", save_media=True)
    training_dir = None
    if task_type == "image_classification":
        training_dir = version_root / "training"
        dataset.export(str(training_dir), "imagenet_with_subset_dirs", save_media=True)
    label_counts = Counter()
    if labels:
        original_names = [item.name for item in labels.items]
        for item in dataset:
            for annotation in item.annotations:
                if annotation.type == AnnotationType.label:
                    label_counts[original_names[annotation.label]] += 1
    quality.update({
        "item_count": len(dataset), "annotation_count": sum(len(item.annotations) for item in dataset),
        "class_count": len(class_names), "class_distribution": dict(label_counts),
        "empty_classes": [name for name in class_names if label_counts[name] == 0], "subset_stats": dict(subsets),
        "warnings": ["验证集样本少于 10，实验结论可信度较低。"] if subsets.get("val", 0) < 10 else [],
    })
    return {"source_format": source_format, "task_type": task_type, "class_names": class_names, "subset_stats": dict(subsets), "quality_report": quality, "training_dir": str(training_dir) if training_dir else None}


def convert_canonical_dataset(source_root: Path, destination_root: Path, target_format: str) -> str:
    """通过 Datumaro 官方导出器生成一个新的不可变格式版本。"""
    from datumaro import Dataset

    if target_format not in SUPPORTED_FORMATS:
        raise DatasetImportError(f"不支持的目标格式：{target_format}")
    dataset = Dataset.import_from(str(source_root / "canonical"), "datumaro")
    output = destination_root / "converted"
    dataset.export(str(output), target_format, save_media=True)
    return directory_sha256(output)
