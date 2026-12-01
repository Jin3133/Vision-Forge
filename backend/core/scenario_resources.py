"""首个教学情景的人工校订资源；不伪装成实时 AI 生成内容。"""

RESOURCE_CATALOG = {
    "task_comparison": {
        "id": "task_comparison",
        "type": "对照卡",
        "title": "同一张叶片照片，三种任务各输出什么？",
        "description": "用一个例子对照分类、检测与分割。",
        "sections": [
            {"name": "分类", "output": "整张图的一个类别标签", "example": "这张叶片是否出现病斑？", "limit": "不能指出病斑位置。"},
            {"name": "目标检测", "output": "病斑的大致矩形位置和类别", "example": "图中有几处病斑，各在哪个区域？", "limit": "框内可能包含健康叶肉，不能当作精确面积。"},
            {"name": "分割", "output": "标出病斑像素的掩膜", "example": "哪些像素属于病斑？", "limit": "通常需要更精细的标注；结果仍需检查。"},
        ],
        "note": "以上是教学示意，不是对某张图片运行模型得到的结果。",
    },
    "followup_practice": {
        "id": "followup_practice",
        "type": "巩固练习",
        "title": "换一个需求，再判断一次",
        "description": "农技员只想数出病斑数量和大致位置，不要求描出边缘。",
        "question": "哪类视觉任务最贴合这个需求？",
        "options": [
            {"id": "classification", "label": "分类"},
            {"id": "detection", "label": "目标检测"},
            {"id": "segmentation", "label": "分割"},
        ],
        "note": "这仍是一道判断题；答对也不代表已经掌握所有视觉任务。",
    },
}
