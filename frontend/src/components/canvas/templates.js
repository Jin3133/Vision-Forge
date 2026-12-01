// 教学模板库：每套模板明确任务、学习目标与真实执行边界。
const pos = (x, y) => ({ x, y })
const edge = (id, source, target) => ({ id, source, target, animated: true, style: { stroke: '#3b82f6', strokeWidth: 2 } })
const node = (id, type, label, x, y, executionLevel = 'teaching_only', params = {}) => ({
  id, type, data: { label, executionLevel, params }, position: pos(x, y),
})

export const TEMPLATES = [
  {
    id: 'classification-baseline', name: '入门：ResNet-50 分类基线',
    desc: '最小可运行闭环，先认识预处理、特征提取和分类输出。',
    goal: '理解一张图片如何经过预处理、主干网络并输出类别。',
    task: '图像分类', level: '入门', cover: '🌱', color: '#059669', executable: true,
    checkpoints: ['为什么训练集与验证集要分开？', '分类头的类别数由什么决定？'],
    nodes: [
      node('cb-1', 'PROCESSING', 'Resize', 30, 140, 'supported', { target_size: 64, keep_ratio: false }),
      node('cb-2', 'PROCESSING', 'Normalize', 220, 140, 'supported'),
      node('cb-3', 'BACKBONE', 'ResNet50', 420, 140, 'supported', { pretrained: false, freeze: false }),
      node('cb-4', 'HEAD', 'Classification_Head', 640, 140, 'supported'),
    ],
    edges: [edge('cb-e1', 'cb-1', 'cb-2'), edge('cb-e2', 'cb-2', 'cb-3'), edge('cb-e3', 'cb-3', 'cb-4')],
  },
  {
    id: 'classification-augmentation', name: '进阶：加入数据增强',
    desc: '在分类基线上增加随机翻转，观察增强对泛化能力的影响。',
    goal: '理解训练增强只作用于训练集，以及它为何可能缓解过拟合。',
    task: '图像分类', level: '进阶', cover: '🪄', color: '#2563eb', executable: true,
    checkpoints: ['验证集为什么不能随机翻转？', '增强概率过高可能有什么副作用？'],
    nodes: [
      node('ca-1', 'PROCESSING', 'Resize', 20, 140, 'supported', { target_size: 96, keep_ratio: false }),
      node('ca-2', 'PROCESSING', 'Normalize', 190, 140, 'supported'),
      node('ca-3', 'PROCESSING', 'Random_Flip', 370, 140, 'supported', { flip_mode: 'horizontal', probability: 0.5 }),
      node('ca-4', 'BACKBONE', 'ResNet50', 560, 140, 'supported', { pretrained: false, freeze: false }),
      node('ca-5', 'HEAD', 'Classification_Head', 760, 140, 'supported'),
    ],
    edges: [edge('ca-e1', 'ca-1', 'ca-2'), edge('ca-e2', 'ca-2', 'ca-3'), edge('ca-e3', 'ca-3', 'ca-4'), edge('ca-e4', 'ca-4', 'ca-5')],
  },
  {
    id: 'classification-bitfit', name: '进阶：BitFit 轻量微调',
    desc: '只训练偏置与分类头，对比全量训练和参数高效微调。',
    goal: '理解“可训练参数少”与“模型总参数少”不是同一件事。',
    task: '图像分类', level: '进阶', cover: '🔌', color: '#7c3aed', executable: true,
    checkpoints: ['BitFit 冻结了哪些参数？', '什么场景适合参数高效微调？'],
    nodes: [
      node('bf-1', 'PROCESSING', 'Resize', 20, 140, 'supported', { target_size: 64, keep_ratio: false }),
      node('bf-2', 'PROCESSING', 'Normalize', 190, 140, 'supported'),
      node('bf-3', 'BACKBONE', 'ResNet50', 370, 140, 'supported', { pretrained: false, freeze: false }),
      node('bf-4', 'ADAPTER', 'BitFit', 560, 140, 'conditional', { enabled: true, bias_lr: 0.001 }),
      node('bf-5', 'HEAD', 'Classification_Head', 750, 140, 'supported'),
    ],
    edges: [edge('bf-e1', 'bf-1', 'bf-2'), edge('bf-e2', 'bf-2', 'bf-3'), edge('bf-e3', 'bf-3', 'bf-4'), edge('bf-e4', 'bf-4', 'bf-5')],
  },
  {
    id: 'classification-vit', name: '对照：ViT-Base 分类',
    desc: '真实运行 ViT，并与 ResNet 基线的训练表现进行对照。',
    goal: '解释卷积的局部归纳偏置与 ViT 全局注意力的差异。',
    task: '图像分类', level: '模型对照', cover: '⚖️', color: '#0ea5e9', executable: true,
    checkpoints: ['小数据集上 CNN 为什么常更稳定？', 'ViT 如何把图像变成序列？'],
    nodes: [
      node('vc-1', 'PROCESSING', 'Resize', 40, 140, 'supported', { target_size: 224, keep_ratio: false }), node('vc-2', 'PROCESSING', 'Normalize', 230, 140, 'supported'),
      node('vc-3', 'BACKBONE', 'ViT_Base', 430, 140, 'supported', { pretrained: false, freeze: false }), node('vc-4', 'HEAD', 'Classification_Head', 650, 140, 'supported'),
    ],
    edges: [edge('vc-e1', 'vc-1', 'vc-2'), edge('vc-e2', 'vc-2', 'vc-3'), edge('vc-e3', 'vc-3', 'vc-4')],
  },
  {
    id: 'classification-swin', name: '进阶：Swin Transformer 分类',
    desc: '真实运行分层窗口注意力主干，适合与 ViT、ResNet 做同数据对照。',
    goal: '理解窗口注意力和分层特征如何兼顾局部结构与全局建模。',
    task: '图像分类', level: '模型对照', cover: '🪟', color: '#0284c7', executable: true,
    checkpoints: ['窗口注意力如何降低计算量？', '分层特征和 CNN 有什么相似之处？'],
    nodes: [
      node('sw-1', 'PROCESSING', 'Resize', 40, 140, 'supported', { target_size: 224, keep_ratio: false }),
      node('sw-2', 'PROCESSING', 'Normalize', 230, 140, 'supported'),
      node('sw-3', 'BACKBONE', 'Swin_Transformer', 430, 140, 'supported', { pretrained: false, freeze: false }),
      node('sw-4', 'HEAD', 'Classification_Head', 650, 140, 'supported'),
    ],
    edges: [edge('sw-e1', 'sw-1', 'sw-2'), edge('sw-e2', 'sw-2', 'sw-3'), edge('sw-e3', 'sw-3', 'sw-4')],
  },
  {
    id: 'classification-efficientnet', name: '轻量：EfficientNetV2-S 分类',
    desc: '真实运行更轻量的卷积主干，比较准确率、速度和参数规模。',
    goal: '理解模型缩放和效率取舍，而不是只追求更大的网络。',
    task: '图像分类', level: '模型对照', cover: '⚡', color: '#16a34a', executable: true,
    checkpoints: ['参数量少是否一定更快？', '如何公平比较不同主干？'],
    nodes: [
      node('ef-1', 'PROCESSING', 'Resize', 40, 140, 'supported', { target_size: 224, keep_ratio: false }),
      node('ef-2', 'PROCESSING', 'Normalize', 230, 140, 'supported'),
      node('ef-3', 'BACKBONE', 'EfficientNetV2', 430, 140, 'supported', { pretrained: false, freeze: false }),
      node('ef-4', 'HEAD', 'Classification_Head', 650, 140, 'supported'),
    ],
    edges: [edge('ef-e1', 'ef-1', 'ef-2'), edge('ef-e2', 'ef-2', 'ef-3'), edge('ef-e3', 'ef-3', 'ef-4')],
  },
  {
    id: 'leaf-lesion-detection', name: '情景：叶片病斑检测',
    desc: 'ResNet50 → FPN → 检测头，学习“位置与数量”的输出需求。',
    goal: '把“病斑在哪里、有几个”翻译为目标检测任务。',
    task: '目标检测', level: '情景教学', cover: '🍃', color: '#f59e0b', executable: false,
    checkpoints: ['检测框与分割掩膜分别提供什么信息？', 'FPN 为什么适合大小不一的病斑？'],
    nodes: [
      node('ld-1', 'PROCESSING', 'Resize', 30, 140), node('ld-2', 'BACKBONE', 'ResNet50', 230, 140),
      node('ld-3', 'NECK', 'Feature_Pyramid', 440, 140), node('ld-4', 'HEAD', 'BBox_Predictor', 670, 140),
    ],
    edges: [edge('ld-e1', 'ld-1', 'ld-2'), edge('ld-e2', 'ld-2', 'ld-3'), edge('ld-e3', 'ld-3', 'ld-4')],
  },
  {
    id: 'leaf-lesion-segmentation', name: '情景：叶片病斑分割',
    desc: 'SAM 主干 + 轻量适配 + 掩膜解码，学习像素级区域输出。',
    goal: '理解分割为何适合计算病斑面积占比和精确边界。',
    task: '图像分割', level: '情景教学', cover: '🎯', color: '#ec4899', executable: false,
    checkpoints: ['掩膜与边界框的信息量有何不同？', 'LoRA 为什么不等于一个新的主干网络？'],
    nodes: [
      node('ls-1', 'PROCESSING', 'Resize', 20, 140), node('ls-2', 'BACKBONE', 'SAM_ViT_B', 220, 140),
      node('ls-3', 'ADAPTER', 'LoRA_Sampler', 440, 140), node('ls-4', 'HEAD', 'Mask_Decoder', 670, 140),
    ],
    edges: [edge('ls-e1', 'ls-1', 'ls-2'), edge('ls-e2', 'ls-2', 'ls-3'), edge('ls-e3', 'ls-3', 'ls-4')],
  },
]
