"""受控分类训练子进程；只读取编译后的 ExperimentSpec。"""
from __future__ import annotations

import json
import os
import random
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path


class SyntheticVisionDataset:
    """完全本地、可复现的彩色图案分类集，用于验证真实训练闭环。"""
    def __init__(self, size, offset, num_classes, image_size, seed, mean, std):
        self.size = size
        self.offset = offset
        self.num_classes = num_classes
        self.image_size = image_size
        self.seed = seed
        self.mean = mean
        self.std = std

    def __len__(self):
        return self.size

    def __getitem__(self, index):
        import torch
        label = (index + self.offset) % self.num_classes
        generator = torch.Generator().manual_seed(self.seed + index + self.offset * 1000)
        image = torch.rand((3, self.image_size, self.image_size), generator=generator) * 0.08
        channel = label % 3
        stride = max(2, self.image_size // 8)
        band = label % stride
        image[channel, band::stride, :] += 0.85
        image = image.clamp(0, 1)
        mean = torch.tensor(self.mean).view(3, 1, 1)
        std = torch.tensor(self.std).view(3, 1, 1)
        return (image - mean) / std, label


def run_training_worker(experiment_id: str, database_url: str, artifact_dir: str) -> None:
    # 重型依赖只在训练子进程中导入，避免拖慢 API 启动。
    import torch
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from torch.utils.data import DataLoader
    from torchvision import datasets, transforms
    from torchvision.models import efficientnet_v2_s, resnet50, swin_b, vit_b_16

    from services.models.experiment import Experiment

    engine = create_engine(database_url, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    root = Path(artifact_dir).resolve()
    spec_path = root / "config" / "experiment_spec.json"
    cancel_path = root / "CANCEL"
    log_path = root / "logs" / "train.log"
    tracker = None
    run_id = None

    def update(**values):
        with session_factory() as db:
            row = db.get(Experiment, experiment_id)
            if row:
                for key, value in values.items():
                    setattr(row, key, value)
                db.commit()

    def log(message: str):
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")

    def notify(title: str, description: str):
        from services.biz_logic.notifications import create_notification
        with session_factory() as db:
            experiment = db.get(Experiment, experiment_id)
            if experiment:
                create_notification(db, experiment.owner_user_id, "experiment", title, description, {"link": "/canvas?tab=record", "experimentId": experiment_id})

    try:
        update(status="PREPARING", started_at=datetime.now(timezone.utc), progress=1)
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        training = spec["training"]
        model_spec = spec["model"]["backbone"]

        seed = training["seed"]
        random.seed(seed)
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        image_size = spec["pipeline"]["resize"]["size"][0]
        num_classes = spec["dataset"]["num_classes"]

        from core.config import settings
        if settings.MLFLOW_TRACKING_ENABLED:
            try:
                from core.experiment_tracking import MlflowTracker
                tracker = MlflowTracker(
                    settings.MLFLOW_TRACKING_URI,
                    settings.MLFLOW_ARTIFACT_ROOT,
                    settings.MLFLOW_EXPERIMENT_NAME,
                )
            except Exception as tracking_error:
                raise RuntimeError(f"MLFLOW_TRACKING_UNAVAILABLE: {tracking_error}") from tracking_error
            with session_factory() as db:
                row = db.get(Experiment, experiment_id)
                if not row:
                    raise RuntimeError("EXPERIMENT_NOT_FOUND: 训练实验记录不存在。")
                run_id = row.mlflow_run_id
                if not run_id:
                    run_id = tracker.create_run(experiment_id, row.owner_user_id, spec["config_hash"])
                    row.mlflow_run_id = run_id
                    row.mlflow_experiment_id = tracker.experiment_id
                    db.commit()
            tracker.log_config(run_id, spec)
            log(f"mlflow run created run_id={run_id}")

        # Run 必须先创建：后续准备阶段的失败和取消也需要在 MLflow 中留下记录。
        if cancel_path.exists():
            update(status="CANCELLED", finished_at=datetime.now(timezone.utc))
            log("training cancelled before model initialization")
            if tracker and run_id:
                tracker.log_artifacts(run_id, str(root))
                tracker.finish(run_id, "KILLED")
            return
        if model_spec.get("pretrained"):
            raise RuntimeError("PRETRAINED_WEIGHTS_UNAVAILABLE: MVP 禁止训练进程联网下载权重，请关闭 pretrained 或预置权重。")

        mean, std = spec["pipeline"]["normalize"]["mean"], spec["pipeline"]["normalize"]["std"]
        dataset_root = spec["dataset"].get("root_dir")
        if dataset_root:
            trusted_root = Path(dataset_root).resolve()
            train_transform = [transforms.Resize((image_size, image_size))]
            for augmentation in spec["pipeline"]["train_augmentations"]:
                if augmentation["type"] == "random_flip":
                    flip_cls = transforms.RandomHorizontalFlip if augmentation["mode"] == "horizontal" else transforms.RandomVerticalFlip
                    train_transform.append(flip_cls(p=augmentation["probability"]))
            train_transform.extend([transforms.ToTensor(), transforms.Normalize(mean, std)])
            validation_transform = transforms.Compose([transforms.Resize((image_size, image_size)), transforms.ToTensor(), transforms.Normalize(mean, std)])
            train_dataset = datasets.ImageFolder(trusted_root / spec["dataset"]["train_split"], transform=transforms.Compose(train_transform))
            val_dataset = datasets.ImageFolder(trusted_root / spec["dataset"]["validation_split"], transform=validation_transform)
            if train_dataset.classes != spec["dataset"]["class_names"] or val_dataset.classes != spec["dataset"]["class_names"]:
                raise RuntimeError("DATASET_CLASS_MISMATCH: 训练目录类别与不可变数据集版本不一致。")
        else:
            dataset_args = (num_classes, image_size, seed, mean, std)
            train_dataset = SyntheticVisionDataset(max(40, num_classes * 4), 0, *dataset_args)
            val_dataset = SyntheticVisionDataset(max(20, num_classes * 2), 10_000, *dataset_args)
        train_loader = DataLoader(train_dataset, batch_size=training["batch_size"], shuffle=True, num_workers=training["num_workers"])
        val_loader = DataLoader(val_dataset, batch_size=training["batch_size"], shuffle=False, num_workers=training["num_workers"])
        model_factories = {
            "resnet50": (resnet50, ("fc.",)),
            "vit_b_16": (vit_b_16, ("heads.",)),
            "swin_b": (swin_b, ("head.",)),
            "efficientnet_v2_s": (efficientnet_v2_s, ("classifier.",)),
        }
        model_entry = model_factories.get(model_spec["name"])
        if not model_entry:
            raise RuntimeError(f"BACKBONE_NOT_IMPLEMENTED: {model_spec['name']}")
        model_factory, head_prefixes = model_entry
        model = model_factory(weights=None, num_classes=num_classes).to(device)
        if model_spec.get("freeze"):
            for name, parameter in model.named_parameters():
                parameter.requires_grad = name.startswith(head_prefixes)
        adapter = spec["model"].get("adapter")
        if adapter and adapter.get("enabled"):
            for name, parameter in model.named_parameters():
                parameter.requires_grad = name.endswith("bias") or name.startswith(head_prefixes)

        parameters = [parameter for parameter in model.parameters() if parameter.requires_grad]
        optimizer_cls = torch.optim.AdamW if training["optimizer"] == "adamw" else torch.optim.SGD
        optimizer = optimizer_cls(parameters, lr=training["learning_rate"], weight_decay=training["weight_decay"])
        criterion = torch.nn.CrossEntropyLoss()
        total_parameters = sum(p.numel() for p in model.parameters())
        trainable_parameters = sum(p.numel() for p in parameters)
        started = time.monotonic()
        timeout_seconds = training["timeout_minutes"] * 60
        history, best_accuracy, best_epoch = [], -1.0, 0
        update(status="RUNNING", progress=5)
        log(f"training started device={device} total_parameters={total_parameters} trainable_parameters={trainable_parameters}")

        for epoch in range(1, training["epochs"] + 1):
            if cancel_path.exists():
                update(status="CANCELLED", finished_at=datetime.now(timezone.utc))
                log("training cancelled")
                if tracker and run_id:
                    tracker.log_artifacts(run_id, str(root))
                    tracker.finish(run_id, "KILLED")
                return
            if time.monotonic() - started > timeout_seconds:
                raise TimeoutError("训练超过服务端允许时限。")
            model.train()
            train_loss = train_correct = train_total = 0
            for images, labels in train_loader:
                if cancel_path.exists():
                    update(status="CANCELLED", finished_at=datetime.now(timezone.utc))
                    log("training cancelled at batch boundary")
                    if tracker and run_id:
                        tracker.log_artifacts(run_id, str(root))
                        tracker.finish(run_id, "KILLED")
                    return
                images, labels = images.to(device), labels.to(device)
                optimizer.zero_grad(set_to_none=True)
                outputs = model(images)
                loss = criterion(outputs, labels)
                loss.backward()
                optimizer.step()
                train_loss += loss.item() * labels.size(0)
                train_correct += (outputs.argmax(1) == labels).sum().item()
                train_total += labels.size(0)

            model.eval()
            val_loss = val_correct = val_total = 0
            with torch.no_grad():
                for images, labels in val_loader:
                    images, labels = images.to(device), labels.to(device)
                    outputs = model(images)
                    loss = criterion(outputs, labels)
                    val_loss += loss.item() * labels.size(0)
                    val_correct += (outputs.argmax(1) == labels).sum().item()
                    val_total += labels.size(0)
            metrics = {"epoch": epoch, "train_loss": train_loss / train_total, "train_accuracy": train_correct / train_total, "validation_loss": val_loss / val_total, "validation_accuracy": val_correct / val_total}
            history.append(metrics)
            if tracker and run_id:
                tracker.log_epoch(run_id, metrics)
            if metrics["validation_accuracy"] > best_accuracy:
                best_accuracy, best_epoch = metrics["validation_accuracy"], epoch
                torch.save({"model_state_dict": model.state_dict(), "config_hash": spec["config_hash"], "epoch": epoch}, root / "model" / "best.pt")
            update(progress=5 + epoch / training["epochs"] * 85, metrics_json=json.dumps({"history": history}, ensure_ascii=False))
            log(json.dumps(metrics, ensure_ascii=False))

        update(status="EVALUATING", progress=95)
        summary = {"history": history, "best_epoch": best_epoch, "best_validation_accuracy": best_accuracy, "final_train_loss": history[-1]["train_loss"], "final_validation_loss": history[-1]["validation_loss"], "duration_seconds": round(time.monotonic() - started, 3), "device": str(device), "seed": seed, "total_parameters": total_parameters, "trainable_parameters": trainable_parameters}
        (root / "reports" / "evaluation.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        if tracker and run_id:
            tracker.log_summary(run_id, summary)
            tracker.log_artifacts(run_id, str(root))
            tracker.finish(run_id, "FINISHED")
        update(status="COMPLETED", progress=100, metrics_json=json.dumps(summary, ensure_ascii=False), finished_at=datetime.now(timezone.utc))
        notify("实验训练已完成", f"实验 {experiment_id} 已完成，最佳验证准确率为 {best_accuracy:.1%}。")
        log("training completed")
    except Exception as error:
        if tracker and run_id:
            try:
                tracker.log_artifacts(run_id, str(root))
                tracker.finish(run_id, "FAILED")
            except Exception as tracking_error:
                log(f"mlflow failure finalization failed: {tracking_error}")
        if isinstance(error, TimeoutError):
            code = "TIMEOUT"
        elif error.__class__.__module__.startswith("mlflow"):
            code = "MLFLOW_TRACKING_UNAVAILABLE"
        else:
            code = str(error).split(":", 1)[0] if ":" in str(error) else "TRAINING_FAILED"
        update(status="FAILED", error_code=code, error_message=str(error), finished_at=datetime.now(timezone.utc))
        notify("实验运行失败", f"实验 {experiment_id} 未能完成：{str(error)[:180]}")
        log(f"training failed: {error}\n{traceback.format_exc()}")
