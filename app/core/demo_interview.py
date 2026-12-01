"""Recognise only the shipped sample when reading archives without a fixture identifier."""
from typing import Dict

from .review_identity import has_current_review


def sample_interview() -> Dict[str, str]:
    return {
        "company": "示例科技",
        "role": "AI 产品经理实习生",
        "round_name": "业务一面",
        "date": "2026-09-18",
        "status": "已面试",
        "outcome": "pending",
        "outcome_source": "self_reported",
        "job_description": "负责 AI 产品需求分析、指标设计、跨团队推进和用户反馈闭环。要求能清晰拆解问题并使用数据验证方案。",
        "resume_context": "做过校园产品项目，负责用户调研、PRD、埋点设计和两周迭代。希望转向 AI 产品方向。",
        "transcript": "面试官让我先介绍一个自己主导的项目，我讲了校园活动小程序，目标是提升同学报名率。\n他问我怎么判断项目是否成功，我说主要看 DAU 和报名人数，后来 DAU 涨了。\n接着追问为什么是这两个指标，这里我答得比较虚，大意是用户多了报名就会多。\n又问项目里最大的分歧，我说运营想多做活动入口、开发觉得时间不够，我把需求拆成两期，先上线报名提醒。\n最后问这个取舍带来什么结果，我说第一周报名比以前多了一些，但具体数值记不清了。",
        "personal_notes": "面试时被追问指标定义，回答得比较虚。",
    }


_SAMPLE = sample_interview()
_IDENTITY_FIELDS = ("company", "role", "round_name", "date", "transcript", "job_description", "resume_context")


def is_builtin_demo(record):
    return all(record.get(field) == _SAMPLE[field] for field in _IDENTITY_FIELDS)


def preferred_demo(interviews):
    # Preserve the oldest copy with a current review; a legacy unreviewed copy
    # must never mask a usable review. File order breaks creation-time ties.
    return min((row for row in interviews if is_builtin_demo(row)),
               key=lambda row: (not (has_current_review(row) and row["review"]), row.get("created_at") or ""),
               default=None)


def distinct_interviews(interviews):
    chosen = preferred_demo(interviews)
    if chosen is None:
        return interviews
    return [record for record in interviews if record is chosen or not is_builtin_demo(record)]
