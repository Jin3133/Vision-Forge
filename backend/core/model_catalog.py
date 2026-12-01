"""受控 GitHub 模型目录。

目录只保存经过审核的上游来源与平台能力，不在请求期间执行任意仓库代码。
`runtime.status=verified` 只表示当前 Vision-Forge 适配器已在声明环境完成无权重初始化，
不表示预训练权重适合学生的具体数据。
"""

from copy import deepcopy
from typing import Any, Dict, List, Optional


MODEL_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "torchvision-deeplabv3-resnet50",
        "display_name": "DeepLabV3 + ResNet-50",
        "provider": "PyTorch",
        "task_types": ["semantic_segmentation"],
        "learning_tags": ["pixel_level_output", "aspp", "encoder_decoder"],
        "github_repo": "https://github.com/pytorch/vision",
        "upstream_ref": "v0.29.0",
        "config_path": "torchvision.models.segmentation.deeplabv3_resnet50",
        "weights_source": "DeepLabV3_ResNet50_Weights.DEFAULT（由 TorchVision 官方 API 下载）",
        "code_license": "BSD-3-Clause",
        "weights_license": "需同时核对 TorchVision 权重说明及训练数据条款",
        "citation": "DeepLabV3; TorchVision",
        "runtime": {
            "status": "verified",
            "framework": "pytorch",
            "framework_version": "2.14.0",
            "adapter": "torchvision",
            "devices": ["cpu", "cuda"],
            "weights_cached": False,
        },
        "teaching": {
            "why_recommended": "输出与输入图对应的像素级类别结果，适合解释语义分割和精确区域。",
            "prerequisites": ["理解分类、检测与分割的输出差别"],
            "limitations": ["官方预训练权重没有针对学生的水果坏斑数据训练", "真实任务仍需标注数据与微调"],
        },
    },
    {
        "id": "torchvision-fasterrcnn-resnet50-fpn",
        "display_name": "Faster R-CNN + ResNet-50 FPN",
        "provider": "PyTorch",
        "task_types": ["object_detection"],
        "learning_tags": ["bounding_box", "two_stage_detector", "feature_pyramid"],
        "github_repo": "https://github.com/pytorch/vision",
        "upstream_ref": "v0.29.0",
        "config_path": "torchvision.models.detection.fasterrcnn_resnet50_fpn",
        "weights_source": "FasterRCNN_ResNet50_FPN_Weights.DEFAULT（由 TorchVision 官方 API 下载）",
        "code_license": "BSD-3-Clause",
        "weights_license": "需同时核对 TorchVision 权重说明及训练数据条款",
        "citation": "Faster R-CNN; Feature Pyramid Networks; TorchVision",
        "runtime": {
            "status": "catalog_only",
            "framework": "pytorch",
            "framework_version": "2.14.0",
            "adapter": "planned",
            "devices": ["cpu", "cuda"],
            "weights_cached": False,
        },
        "teaching": {
            "why_recommended": "使用边界框给出目标的大致位置，适合与像素级分割进行输出对比。",
            "prerequisites": ["理解边界框表示的位置范围"],
            "limitations": ["尚未接入 Vision-Forge 执行适配器", "边界框不能表达坏斑的精确轮廓"],
        },
    },
    {
        "id": "torchvision-maskrcnn-resnet50-fpn",
        "display_name": "Mask R-CNN + ResNet-50 FPN",
        "provider": "PyTorch",
        "task_types": ["instance_segmentation"],
        "learning_tags": ["instance_mask", "bounding_box", "feature_pyramid"],
        "github_repo": "https://github.com/pytorch/vision",
        "upstream_ref": "v0.29.0",
        "config_path": "torchvision.models.detection.maskrcnn_resnet50_fpn",
        "weights_source": "MaskRCNN_ResNet50_FPN_Weights.DEFAULT（由 TorchVision 官方 API 下载）",
        "code_license": "BSD-3-Clause",
        "weights_license": "需同时核对 TorchVision 权重说明及训练数据条款",
        "citation": "Mask R-CNN; TorchVision",
        "runtime": {
            "status": "catalog_only",
            "framework": "pytorch",
            "framework_version": "2.14.0",
            "adapter": "planned",
            "devices": ["cpu", "cuda"],
            "weights_cached": False,
        },
        "teaching": {
            "why_recommended": "同时区分每个目标并给出掩膜，适合进一步理解实例分割。",
            "prerequisites": ["理解语义分割与目标检测"],
            "limitations": ["尚未接入 Vision-Forge 执行适配器", "实例分割与当前语义分割目标不完全相同"],
        },
    },
    {
        "id": "mmseg-segformer-b0",
        "display_name": "SegFormer-B0",
        "provider": "OpenMMLab",
        "task_types": ["semantic_segmentation"],
        "learning_tags": ["transformer", "lightweight_decoder", "pixel_level_output"],
        "github_repo": "https://github.com/open-mmlab/mmsegmentation",
        "upstream_ref": "v1.2.2",
        "config_path": "configs/segformer/segformer_mit-b0_8xb1-160k_ade20k-512x512.py",
        "weights_source": "MMSegmentation 官方 Model Zoo",
        "code_license": "Apache-2.0",
        "weights_license": "按具体 checkpoint 与训练数据条款逐项核对",
        "citation": "SegFormer; MMSegmentation",
        "runtime": {
            "status": "catalog_only",
            "framework": "pytorch",
            "framework_version": "未在当前环境验证",
            "adapter": "planned",
            "devices": ["cuda"],
            "weights_cached": False,
        },
        "teaching": {
            "why_recommended": "提供 Transformer 分割结构的进阶对照，便于比较卷积与 Transformer 表征。",
            "prerequisites": ["理解语义分割输入输出", "了解编码器与解码器"],
            "limitations": ["当前仅提供官方来源阅读", "尚未在本平台环境执行验证"],
        },
    },
    {
        "id": "mmdet-faster-rcnn-r50-fpn",
        "display_name": "Faster R-CNN R50-FPN（MMDetection）",
        "provider": "OpenMMLab",
        "task_types": ["object_detection"],
        "learning_tags": ["bounding_box", "two_stage_detector", "model_zoo"],
        "github_repo": "https://github.com/open-mmlab/mmdetection",
        "upstream_ref": "v3.3.0",
        "config_path": "configs/faster_rcnn/faster-rcnn_r50_fpn_1x_coco.py",
        "weights_source": "MMDetection 官方 Model Zoo",
        "code_license": "Apache-2.0",
        "weights_license": "按具体 checkpoint 与训练数据条款逐项核对",
        "citation": "Faster R-CNN; FPN; MMDetection",
        "runtime": {
            "status": "catalog_only",
            "framework": "pytorch",
            "framework_version": "未在当前环境验证",
            "adapter": "planned",
            "devices": ["cuda"],
            "weights_cached": False,
        },
        "teaching": {
            "why_recommended": "官方 Model Zoo 提供完整配置和基准，适合进阶理解检测管线。",
            "prerequisites": ["理解目标检测输出", "了解 Backbone、FPN 与 Head"],
            "limitations": ["当前仅提供官方来源阅读", "尚未在本平台环境执行验证"],
        },
    },
]


def list_models(task_type: Optional[str] = None, runtime_status: Optional[str] = None) -> List[Dict[str, Any]]:
    """按任务与运行状态筛选；已验证模型优先。"""
    items = MODEL_CATALOG
    if task_type:
        items = [item for item in items if task_type in item["task_types"]]
    if runtime_status:
        items = [item for item in items if item["runtime"]["status"] == runtime_status]
    items = sorted(items, key=lambda item: (item["runtime"]["status"] != "verified", item["display_name"]))
    return deepcopy(items)


def get_model(model_id: str) -> Optional[Dict[str, Any]]:
    for item in MODEL_CATALOG:
        if item["id"] == model_id:
            return deepcopy(item)
    return None


def get_model_catalog_payload(task_type: Optional[str] = None, runtime_status: Optional[str] = None) -> Dict[str, Any]:
    models = list_models(task_type=task_type, runtime_status=runtime_status)
    return {
        "schema_version": "model-catalog.v1",
        "source_policy": "curated_github_only",
        "filters": {"task_type": task_type, "runtime_status": runtime_status},
        "total": len(models),
        "models": models,
    }

