# Vision-Forge MVP 功能边界设计

## 1. 文档目的

本文定义首个“可真实执行”的 Vision-Forge 版本，避免完整产品愿景与当前工程能力混在一起。未列入本范围的功能可以保留展示入口，但不得向用户宣称已经完成真实训练。

## 2. MVP 核心场景

目标用户是一名视觉模型初学者。用户希望完成一次图像分类实验，并理解模型结构、训练参数以及实验结果。

标准路径：

1. 用户选择图像分类任务。
2. Architect 根据目标给出初始结构建议。
3. 用户在画布选择预处理、Backbone 和分类 Head。
4. 编译器检查结构并生成标准实验配置。
5. 用户确认配置后启动短时训练。
6. 页面展示真实 loss、accuracy 和运行状态。
7. Evaluator 判断训练表现并解释问题。
8. 用户修改配置，创建第二个实验进行对比。

## 3. MVP 范围

### 3.1 必须支持

- 单用户发起多次实验，多用户数据逻辑隔离。
- 图像分类任务。
- 内置演示数据集。
- 受限制的 ImageFolder ZIP 上传。
- 画布保存、加载和版本摘要。
- 确定性结构校验。
- CPU 训练，存在 CUDA 时可选单 GPU。
- 训练排队、进度、取消、失败和完成状态。
- loss、train accuracy、validation accuracy。
- 模型最佳检查点与最终配置保存。
- 两次实验的参数和指标对比。
- 智能体基于真实数据生成教学反馈。

### 3.2 明确不支持

- 任意用户 Python 代码执行。
- 用户上传自定义模型类。
- 分布式和多 GPU 训练。
- 自动超参数搜索。
- 目标检测、实例分割、语义分割真实训练。
- SAM ViT-H 等大模型完整训练。
- 视频和 3D 数据。
- 在线推理服务部署。
- 多租户 GPU 资源计费。

## 4. MVP 可执行节点

现有 `NODE_CATALOG` 是教学展示全集。MVP 增加“执行能力矩阵”，只有以下组合可以进入训练器。

| 类型 | 节点 | MVP 状态 | 说明 |
|---|---|---|---|
| PROCESSING | Resize | 可执行 | 训练与验证共同使用 |
| PROCESSING | Normalize | 可执行 | 默认 ImageNet 均值方差 |
| PROCESSING | Random_Flip | 可执行 | 仅训练集使用 |
| BACKBONE | ResNet50 | 可执行 | torchvision 预训练权重可选 |
| HEAD | Classification_Head | 可执行 | 类别数必须与数据集一致 |
| ADAPTER | BitFit | 条件可执行 | 可选，仅训练 bias |
| 其他节点 | 现有白名单节点 | 仅教学 | 可以查看说明和源码，不可启动真实训练 |

为缩短首次闭环，也可以在后续补充 `ResNet18`。如增加该节点，必须先同步节点目录、契约、编译器、训练器和测试。

## 5. 合法拓扑

MVP 只允许以下逻辑结构：

```text
Resize → Normalize → [Random_Flip] → ResNet50 → [BitFit] → Classification_Head
```

其中方括号表示可选节点。画布位置不决定执行顺序，执行顺序由有向边和拓扑排序决定。

约束：

- 恰好一个 Backbone。
- 恰好一个 Classification Head。
- 最多一个 Resize、Normalize、Random Flip 和 Adapter。
- 所有可执行节点必须处于从首节点到 Head 的同一条连通路径。
- 不允许环、孤立节点、自连接和重复边。
- BitFit 只能位于 Backbone 与 Head 之间。
- Classification Head 必须是终点。

## 6. 参数范围

### 6.1 Resize

| 参数 | 类型 | 默认值 | 范围 |
|---|---|---|---|
| target_size | int | 224 | 32～512 |
| keep_ratio | bool | false | true/false |

MVP 实际训练采用正方形输入；`keep_ratio=true` 时需通过 Padding 得到目标尺寸。

### 6.2 Normalize

| 参数 | 类型 | 默认值 | 限制 |
|---|---|---|---|
| mean | float[3] | ImageNet mean | 每项 0～1 |
| std | float[3] | ImageNet std | 每项大于 0 且不超过 1 |

### 6.3 Random_Flip

| 参数 | 类型 | 默认值 | 限制 |
|---|---|---|---|
| flip_mode | string | horizontal | horizontal/vertical |
| probability | float | 0.5 | 0～1 |

### 6.4 ResNet50

| 参数 | 类型 | 默认值 | 限制 |
|---|---|---|---|
| pretrained | bool | false | true/false；离线 MVP 默认关闭，只有服务端预置权重后才可开启 |
| freeze | bool | false | true/false |

### 6.5 BitFit

| 参数 | 类型 | 默认值 | 限制 |
|---|---|---|---|
| enabled | bool | true | true/false |
| bias_lr | float | 0.001 | 1e-6～0.1 |

### 6.6 Classification Head

| 参数 | 类型 | 默认值 | 限制 |
|---|---|---|---|
| num_classes | int | 来自数据集 | 2～1000，必须匹配数据集 |
| in_channels | int | 2048 | MVP 中由 Backbone 推断，不允许前端任意覆盖 |

## 7. 训练参数边界

| 参数 | 默认值 | MVP 限制 |
|---|---:|---:|
| epochs | 5 | 1～20 |
| batch_size | 16 | 1～64 |
| learning_rate | 0.001 | 1e-6～0.1 |
| optimizer | AdamW | AdamW/SGD |
| weight_decay | 0.0001 | 0～0.1 |
| seed | 42 | 0～2^31-1 |
| num_workers | 2 | 0～4 |
| timeout_minutes | 30 | 最大 60 |

服务端必须再次校验所有上限，不能信任前端。

## 8. 数据集边界

### 8.1 内置数据集

至少提供一个无需下载或可以预先随部署准备的小型分类数据集。比赛演示环境应避免首次运行时临时访问公网。

### 8.2 上传数据集

支持 ZIP 内的 ImageFolder 结构：

```text
dataset/
  train/
    class_a/
    class_b/
  val/
    class_a/
    class_b/
```

也可接受只有类别目录的原始数据，由服务端按固定 seed 划分。

安全限制：

- 拒绝绝对路径、`..` 路径穿越和符号链接。
- 限制压缩包大小、解压后大小和文件数量。
- 只接受允许的图片扩展名。
- 校验图片是否能被实际解码。
- 数据文件存放在服务端生成的 ID 目录，不能使用用户提供路径。

## 9. 指标与产物

### 9.1 必须记录

- 每个 epoch 的 train loss。
- 每个 epoch 的 train accuracy。
- 每个 epoch 的 validation loss。
- 每个 epoch 的 validation accuracy。
- 最佳 validation accuracy 和对应 epoch。
- 训练耗时、设备和随机种子。
- 总参数量和可训练参数量。

### 9.2 必须保存

- 规范化 `ExperimentSpec`。
- 画布快照。
- 数据集版本 ID。
- 最佳模型检查点。
- 训练日志。
- 指标 JSON。
- 评估报告。

## 10. 教学反馈边界

确定性诊断负责事实判断，例如：

- train accuracy 上升而 validation accuracy 下降：可能过拟合。
- loss 长期不下降：检查学习率、冻结策略或数据质量。
- 可训练参数量过低：提示冻结范围。
- 验证集样本过少：降低结论可信度。

LLM 负责：

- 用适合学生水平的语言解释诊断。
- 关联节点原理和源码。
- 推荐下一次只修改一个变量。
- 生成练习题和复盘材料。

LLM 不得：

- 修改原始指标。
- 编造论文基准或实验结果。
- 自动执行第二次训练。
- 绕过编译器接受非法配置。

## 11. MVP 验收用例

### 用例 A：正常训练

- 选择内置数据集。
- 使用默认合法模板。
- 训练完成并展示真实曲线。
- Evaluator 输出引用真实最佳准确率的反馈。

### 用例 B：非法连接

- 将 Head 连接到 Backbone 之前。
- 编译失败，返回具体边和修复建议。
- 不创建训练任务和 MLflow Run。

### 用例 C：参数越界

- 设置 `epochs=1000`。
- 服务端拒绝并返回 `PARAM_OUT_OF_RANGE`。

### 用例 D：取消训练

- 训练中点击取消。
- 状态最终进入 `CANCELLED`。
- 已产生的日志和指标仍可查询。

### 用例 E：实验对比

- 两次实验只修改冻结策略。
- 对比页正确展示参数差异、指标差异和教学解释。

## 12. MVP 完成定义

只有同时满足以下条件，才可宣称“真实训练闭环完成”：

- 画布配置经过版本化 Schema 校验。
- 训练由确定性模板执行。
- 指标来自真实训练过程。
- 页面刷新后实验仍可恢复查询。
- 实验能绑定用户、数据集版本和画布版本。
- 智能体报告中的数值可以追溯到实验记录。
