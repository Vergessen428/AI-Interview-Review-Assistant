"""Keep a question's practice feedback with the attempt, separate from interview evidence."""

from .conversion_formula import conversion_event, formula_observation


def conversion_exercise(question, exchange):
    first = question.get("first_answer_source")
    if not first:
        return None
    event = conversion_event(question.get("question"))
    observation = formula_observation(event, exchange) if event else None
    if not observation or observation[0] != "recurring":
        return None
    return {
        "id": "user-conversion-counts-v1",
        "prompt": f"本周只有一位用户访问了页面，共访问三次，成功{event}一次。按用户计算{event}转化率，分子和分母各是多少？",
        "criterion": f"分子是本周访问后成功{event}的去重用户数，分母是本周的去重访问用户数。",
    }


def attempt_feedback(question, advice, actions, counts):
    example = question.get("practice_example")
    # A report comparison or a refined follow-up has its own specific exercise.
    if (advice.get("practice_source") == "growth_comparison"
            or advice.get("advice_id") != question.get("advice_id")):
        example = None
    if counts is not None:
        if not example or not isinstance(counts, dict) or counts.get("id") != example["id"]:
            raise ValueError("本题的算例已更新，请重新打开这道题。")
        values = [counts.get(key) for key in ("numerator", "denominator")]
        if any(type(value) is not int or not 0 <= value <= 9999 for value in values):
            raise ValueError("请为算例的分子和分母各填写一个 0 到 9999 的整数。")
        numerator, denominator = values
        notes = []
        if numerator != 1:
            notes.append("本周成功转化的用户只有一人，分子应为 1。")
        if denominator != 1:
            notes.append("三次访问来自同一人，分母应为 1。")
        return {
            "status": "example_retry" if notes else "example_correct", "example": example,
            "numerator": numerator, "denominator": denominator,
            "message": "".join(notes) or "同一人重复访问只计一次。这道算例的分子和分母都填对了。",
        }
    if example:
        return {"status": "self_check", "example": example,
                "message": "对照你的试答：这位用户贡献 1 个转化用户、1 个访问用户，按用户算是 1 ÷ 1。"}
    checks = [action.get("coaching_check") or {} for action in actions if isinstance(action, dict)]
    criteria = next((check.get("success_criteria") for check in checks
                     if check.get("question_id") == question.get("question_id")
                     and check.get("practice") == advice.get("advice")
                     and check.get("success_criteria")), None)
    own_advice = advice.get("advice_id") == question.get("advice_id")
    target = ((question.get("practice_criterion") if own_advice else "")
              or advice.get("advice") or question.get("question") or "")
    return {"status": "self_check", "criteria": criteria or [target],
            "message": "回读这次试答，找出直接回应下面要求的那一句。还需要额外解释的部分，可以写进下一次试答。"}
