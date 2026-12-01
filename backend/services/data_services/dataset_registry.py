"""内置与用户数据集版本的统一只读解析入口。"""
import json

BUILTIN_DATASETS = {
    "dsv_builtin_cifar10": {
        "version_id": "dsv_builtin_cifar10",
        "format": "imagefolder",
        "class_names": ["airplane", "automobile", "bird", "cat", "deer", "dog", "frog", "horse", "ship", "truck"],
        "train_split": "train",
        "validation_split": "val",
    }
}


def get_dataset_version(version_id: str, db=None, owner_user_id=None):
    builtin = BUILTIN_DATASETS.get(version_id)
    if builtin:
        return builtin
    if db is None:
        return None
    from services.models.dataset import DatasetResource, DatasetVersion
    row = db.get(DatasetVersion, version_id)
    resource = db.get(DatasetResource, row.dataset_id) if row else None
    if not row or not resource or owner_user_id is None or resource.owner_user_id != owner_user_id or row.status != "READY" or row.task_type != "image_classification":
        return None
    return {
        "version_id": row.id,
        "format": "imagefolder",
        "class_names": json.loads(row.class_names_json or "[]"),
        "train_split": "train",
        "validation_split": "val",
        "root_dir": row.training_dir,
        "content_hash": row.content_hash,
    }
