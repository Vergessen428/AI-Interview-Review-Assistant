"""Literal conversion definitions used for evidence-backed comparisons."""
import re

from .question_evidence import question_text


# Only literal, endorsed formula answers qualify. A per-visit yield, a rejected
# alternative, and a hand-written or ambiguous speaker turn all remain unclassified.
CONVERSION_OPENING = re.compile(
    r"(?:如何(?:计算|定义))?(?:用户)?(?P<event>报名|注册|下单|支付|付费|购买)(?:用户)?转化率"
    r"(?:的统计口径)?(?:具体|应该)?(?:怎么算|怎么计算|如何计算|怎么定义|如何定义|是什么)?"
)
USER_OVER_VIEWS = re.compile(
    r"(?:我(?:会|是)?(?:用|拿)?|用|公式是)?(?:完成|提交|成功|已)?(?P<event>报名|注册|下单|支付|付费|购买)"
    r"(?:的)?(?:去重)?(?:人数|用户数)[，,]?(?:除以|÷|/)(?:该页面|活动页|页面|总)?(?:总)?"
    r"(?:访问次数|浏览次数|浏览量|PV)[。.]?", re.I
)
PER_VISIT = re.compile(r"每(?:一)?次(?:访问|浏览|曝光)|按(?:访问|浏览|曝光)(?:次数|量|算)|每千次|事件口径")


def conversion_event(opening):
    topic = CONVERSION_OPENING.fullmatch(question_text(opening))
    return topic["event"] if topic else ""


# Require an affirmed, complete equation in one sentence. Seeing “去重” alone
# doesn't tell us which quantity it qualifies, or whether the candidate adopted it.
_UNIQUE_USERS = re.compile(
    r"(?:我(?:会)?用|每组都用|用|公式是)?(?:[一二三四五六七八九十两0-9]+天内)?"
    r"(?:成功|完成|提交)?(?P<event>报名|注册|下单|支付|付费|购买)的去重用户数[，,]?(?:除以|÷|/)"
    r"(?:这组|该组|同周期|同期)?(?:打开过?|访问过?|浏览过?)(?:该|这个)?(?:活动页|页面|网页)的去重用户数"
)
_RESERVATION = re.compile(r"假如|假设|如果|并非|并不|并不是|不能用|不应该|不采用|说错|不对|收回|不确定|不赞同|据说|有人说|对方说|说法|错误|不合理|[「『“\"?？]")


def formula_observation(event, turns):
    """Classify only an in-scope, directly stated user-conversion equation."""
    answers = [t for t in turns if t["role"] == "candidate"]
    if any(PER_VISIT.search(t["text"]) for t in answers):
        return None
    first = [t for t in answers if t["stage"] == "first_answer"]
    if len(first) != 1:
        return None
    wrong = USER_OVER_VIEWS.fullmatch(re.sub(r"\s+", "", first[0]["text"]))
    wrong = bool(wrong and wrong["event"] == event)
    confirmed = []
    for turn in answers:
        if _RESERVATION.search(turn["text"]):
            return None
        sentences = re.split(r"[。；;.!！]", re.sub(r"\s+", "", turn["text"]))
        for sentence in sentences:
            good = _UNIQUE_USERS.fullmatch(sentence)
            if good and good["event"] == event:
                confirmed.append(turn)
            elif ("除以" in sentence or "÷" in sentence or "/" in sentence) and not (wrong and turn is first[0]):
                return None  # A competing formula needs interpretation in context.
    if confirmed:
        turn = confirmed[0]
        return ("first_answer" if turn["stage"] == "first_answer" else "prompted", turn)
    return ("recurring", first[0]) if wrong else None
