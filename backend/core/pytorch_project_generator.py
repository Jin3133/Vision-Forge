"""从已验证的 ExperimentSpec 生成可读、可迁移的 PyTorch 教学工程。"""

from __future__ import annotations

import json
from typing import Any, Dict


def generate_pytorch_project(spec: Dict[str, Any]) -> Dict[str, Any]:
    training = spec["training"]
    model = spec["model"]["backbone"]
    model_options = {
        "resnet50": ("resnet50", ("fc.",)),
        "vit_b_16": ("vit_b_16", ("heads.",)),
        "swin_b": ("swin_b", ("head.",)),
        "efficientnet_v2_s": ("efficientnet_v2_s", ("classifier.",)),
    }
    model_constructor, head_prefixes = model_options[model["name"]]
    resize = spec["pipeline"]["resize"]["size"][0]
    normalize = spec["pipeline"]["normalize"]
    augmentations = spec["pipeline"].get("train_augmentations", [])
    flip = next((item for item in augmentations if item.get("type") == "random_flip"), None)
    flip_line = ""
    if flip:
        transform = "RandomHorizontalFlip" if flip.get("mode") == "horizontal" else "RandomVerticalFlip"
        flip_line = f"        transforms.{transform}(p={float(flip.get('probability', 0.5))}),\n"
    freeze_code = ""
    if model.get("freeze"):
        freeze_code = """    for name, parameter in model.named_parameters():
        parameter.requires_grad = name.startswith(HEAD_PREFIXES)
"""
    elif spec["model"].get("adapter"):
        freeze_code = """    # BitFit：仅训练 bias 与分类头。
    for name, parameter in model.named_parameters():
        parameter.requires_grad = name.endswith("bias") or name.startswith(HEAD_PREFIXES)
"""
    optimizer = "torch.optim.AdamW" if training["optimizer"] == "adamw" else "torch.optim.SGD"
    script = f'''"""由 Vision-Forge 画布导出；配置摘要：{spec["config_hash"]}"""
import argparse
from pathlib import Path

import torch
from torch import nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
from torchvision.models import efficientnet_v2_s, resnet50, swin_b, vit_b_16

HEAD_PREFIXES = {repr(head_prefixes)}


def build_loaders(data_dir: str, batch_size: int):
    train_transform = transforms.Compose([
        transforms.Resize(({resize}, {resize})),
{flip_line}        transforms.ToTensor(),
        transforms.Normalize({normalize["mean"]}, {normalize["std"]}),
    ])
    val_transform = transforms.Compose([
        transforms.Resize(({resize}, {resize})),
        transforms.ToTensor(),
        transforms.Normalize({normalize["mean"]}, {normalize["std"]}),
    ])
    root = Path(data_dir)
    train_set = datasets.ImageFolder(root / "train", transform=train_transform)
    val_set = datasets.ImageFolder(root / "val", transform=val_transform)
    return (
        DataLoader(train_set, batch_size=batch_size, shuffle=True),
        DataLoader(val_set, batch_size=batch_size, shuffle=False),
        len(train_set.classes),
    )


def build_model(num_classes: int):
    # 不自动下载预训练权重，保证脚本行为明确、可复现。
    model = {model_constructor}(weights=None, num_classes=num_classes)
{freeze_code or ""}    return model


def run_epoch(model, loader, criterion, device, optimizer=None):
    model.train(optimizer is not None)
    total_loss = correct = count = 0
    context = torch.enable_grad() if optimizer is not None else torch.no_grad()
    with context:
        for images, labels in loader:
            images, labels = images.to(device), labels.to(device)
            if optimizer is not None:
                optimizer.zero_grad(set_to_none=True)
            logits = model(images)
            loss = criterion(logits, labels)
            if optimizer is not None:
                loss.backward()
                optimizer.step()
            total_loss += loss.item() * labels.size(0)
            correct += (logits.argmax(1) == labels).sum().item()
            count += labels.size(0)
    return total_loss / count, correct / count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True, help="包含 train/ 和 val/ 的 ImageFolder 目录")
    parser.add_argument("--epochs", type=int, default={training["epochs"]})
    parser.add_argument("--batch-size", type=int, default={training["batch_size"]})
    args = parser.parse_args()
    torch.manual_seed({training["seed"]})
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    train_loader, val_loader, num_classes = build_loaders(args.data_dir, args.batch_size)
    model = build_model(num_classes).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = {optimizer}(
        [p for p in model.parameters() if p.requires_grad],
        lr={training["learning_rate"]}, weight_decay={training["weight_decay"]},
    )
    best_accuracy = -1.0
    for epoch in range(1, args.epochs + 1):
        train_loss, train_accuracy = run_epoch(model, train_loader, criterion, device, optimizer)
        val_loss, val_accuracy = run_epoch(model, val_loader, criterion, device)
        print(f"epoch={{epoch}} train_loss={{train_loss:.4f}} train_acc={{train_accuracy:.3f}} val_loss={{val_loss:.4f}} val_acc={{val_accuracy:.3f}}")
        if val_accuracy > best_accuracy:
            best_accuracy = val_accuracy
            torch.save(model.state_dict(), "best.pt")


if __name__ == "__main__":
    main()
'''
    readme = f"""# Vision-Forge 导出工程

这是由已通过画布编译校验的 `{spec['task']}` 工程，本画布主干为 `{model.get('catalog_name', model['name'])}`。平台当前真实支持 ResNet-50、ViT-Base、Swin-B 和 EfficientNetV2-S 图像分类。

## 数据目录

```text
dataset/
  train/类别名/*.jpg
  val/类别名/*.jpg
```

## 运行

```bash
pip install -r requirements.txt
python train.py --data-dir ./dataset
```

配置摘要：`{spec['config_hash']}`
"""
    notebook = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Vision-Forge PyTorch 工程\\n", "先上传 ImageFolder 数据，再运行训练脚本。"]},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["%pip install torch torchvision\\n"]},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": [line + "\\n" for line in script.splitlines()]},
        ],
    }
    return {
        "framework": "pytorch",
        "entrypoint": "train.py",
        "files": {
            "train.py": script,
            "README.md": readme,
            "requirements.txt": "torch>=2.0\ntorchvision>=0.15\n",
            "experiment_spec.json": json.dumps(spec, ensure_ascii=False, indent=2),
            "vision_forge_colab.ipynb": json.dumps(notebook, ensure_ascii=False, indent=2),
        },
    }
