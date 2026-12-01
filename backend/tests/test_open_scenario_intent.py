from core.intent_classifier import classify_intent
from agents.architect_agent import ArchitectAgent


def test_open_visual_scenarios_are_explored_before_teaching():
    examples = [
        "我想通过照片判断水果是不是坏了",
        "我想让计算机找出没有戴安全帽的人",
        "我希望统计停车场里有多少辆车",
        "帮我圈出叶片上坏掉的区域",
    ]

    assert [classify_intent(item) for item in examples] == ["explore"] * len(examples)


def test_concept_question_still_uses_chat_mode():
    assert classify_intent("什么是语义分割？") == "chat"


def test_explicit_build_request_still_has_highest_priority():
    assert classify_intent("帮我设计一个识别水果好坏的模型架构") == "build"


def test_exact_boundary_language_maps_to_semantic_segmentation():
    facts = ArchitectAgent()._extract_facts("我希望精确到坏掉部分的边界轮廓")

    assert facts["task"] == "语义分割"
    assert facts["output_need"] == "精确标出目标区域的边界"


def test_rough_box_language_maps_to_object_detection():
    facts = ArchitectAgent()._extract_facts("我只需要把坏掉的位置框出来")

    assert facts["task"] == "目标检测"
    assert facts["output_need"] == "用框标出目标的大致位置"
