"""Narrow evidence checks for training goals with explicit observable behaviours.

Run these on a located candidate quote, never on a model's explanation of it.
The guards can veto a proposed match but cannot turn a partial answer into a pass.
"""
import re

from .conversion_formula import conflicting_user_counts


_CONTROL = re.compile(r"对照组|控制组|随机分[组流配]|同期对照|A/?B(?:实验|测试)", re.I)
_COMPARISON = re.compile(r"对照|控制组|实验组|留出|比[较对]|对比|不发|不收|不触达|不干预|原版|旧版")
_ALLOCATION_GOAL = re.compile(r"分组(?:方式|方法)|(?:如何|怎样|怎么)分[组配流]|随机分[组流配]|留出|如何选取")
_RANDOM = re.compile(r"随机.{0,8}(?:分[组流配成到为]|留出|抽取|抽出|划分|拆分)")
_SPLIT = re.compile(r"分[为成]了?(?:两|2)组|留出?一组|一组.{0,14}另一组|一半.{0,14}一半|按.{1,10}分[组流桶]|配对|匹配对照")
_MEASUREMENT = re.compile(r"分母|分子|统计口径|转化率|报名率|计算")
_DENIED = re.compile(
    r"(?:没有|并未|无法|不打算|不做|不用|不能|不需要|不会|取消|放弃).{0,5}(?:随机分[组流]|分组|分流|对照组|留出)"
    r"|(?:随机分[组流]|留出对照组).{0,5}(?:做不到|不适用|不可行)")


def validate_action_evidence(target, check, turns):
    """Re-check a located observation against its original, versioned target."""
    if not target or not check or check.get("target_key") != target["target_key"]:
        return None
    criteria = target.get("success_criteria") or []
    goal = " ".join([str(target.get("action") or ""), *map(str, criteria)])
    ref = check["source"]
    text = next((t["text"] for t in turns if t["line"] == ref["line"] and t["role"] == "candidate"), "")
    if not text:
        return None
    if ("分母" in goal or "转化率" in goal) and ("去重" in goal or "按用户" in goal):
        if conflicting_user_counts(text):
            return None
    # Calculating a metric in two existing groups doesn't require the
    # candidate to propose a way of splitting them again.
    needs_allocation = _ALLOCATION_GOAL.search(goal)
    if not _CONTROL.search(goal) or (_MEASUREMENT.search(goal) and not needs_allocation):
        return check

    quote = ref["quote"]
    randomized = _RANDOM.search(quote)
    allocation = randomized or _SPLIT.search(quote)
    if not (allocation or _CONTROL.search(quote)) or _DENIED.search(text):
        return None
    if check["result"] != "demonstrated":
        return check
    opening = turns[0]["text"]
    # Merely asking *how* to split the groups doesn't supply a method.
    cued = (_RANDOM.search(opening) or
            (_CONTROL.search(opening) and (not allocation or re.search(r"已有|已经|假设|给定", opening))) or
            (_SPLIT.search(opening) and not randomized))
    if ref["stage"] == "first_answer" and cued:
        return {**check, "result": "partial",
                "reason": "原问已提供分组或对照方法，尚不能据此判断能否独立提出该方法。"}
    if ("对照" in goal or "控制组" in goal) and not _COMPARISON.search(quote):
        # Splitting a work team into groups says nothing about an experimental control.
        if not randomized:
            return None
        return {**check, "result": "partial",
                "reason": "提到了随机分组，但原话还不能确认用哪组作对照。"}
    if needs_allocation and not allocation:
        return {**check, "result": "partial",
                "reason": "原话提到了对照，但还无法核对两组是怎样分配的。"}
    return check
