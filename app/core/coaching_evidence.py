"""Check an action's source independently of the coach's interpretation and scores."""
import re

from .probe_scope import disputed_timing, scope_correction
from .question_evidence import candidate_quote, has_explanation, question_exchanges, question_text
from .review_identity import stable_id


# A categorical absence claim can be disproved by one first-person observation.
# Vague requests for more detail or clearer thresholds are not absence claims.
_ONLY_TARGET = re.compile(
    r"(?<!不)(?<!并非)(?:仅仅?|只)(?:关注|考虑|提到|看|讨论|用了?|给出|描述|提及)"
    r"(?:了|到)?(?:单一|一个|唯一|核心|主要|正向|业务|增长|报名|转化){1,3}(?:指标|率)"
    r"|(?<!不是)(?<!并非)(?<!并不)(?:完全没有|没有|未曾?|忽略了)(?:提及|提到|考虑|关注|设置|定义|给出|衡量|看)?(?:任何)?(?:护栏指标|负向指标|保护性指标)(?!的?(?:阈值|边界|上限|下限|定义|口径|依据|取舍|决策|优先级|权衡))"
)
# A metric is a named adverse outcome with a measurement term, or an explicit
# named guardrail. Merely repeating “护栏指标” does not establish what was monitored.
_RISK_MEASURE = re.compile(
    r"(?:取消订阅|退出订阅|退订|投诉|举报|退款|退货|关闭(?:推送|通知|提醒)|(?:推送|通知|提醒)关闭|卸载|流失|跳出|误伤|误报|崩溃|错误)"
    r"(?:的?(?:用户|人数|次数|数量))?的?(?:占比|比例|比率|率|数|量)"
    r"|延迟(?:的)?(?:分位数|P(?:95|99))|(?:P(?:95|99))延迟", re.I)
_DECLARED_GUARDRAIL = re.compile(
    r"(?:把|将|用|选)(?P<metric>[\w]{1,20}?(?:率|比例|占比|数|量|时长|耗时|延迟))"
    r"(?:作为|当作|设为)(?:本次|这次|实验的?)?(?:护栏|负向|保护性)指标"
)
_AFFIRM = re.compile(r"(?:看|监控|监测|跟踪|跟进|衡量|关注|检查|观测|观察|记录|比较|统计|护栏.{0,4}(?:是|选|用|为))")
_NEGATION = re.compile(r"(?:不|没|未|忘|忽略|放弃|不必|无需|未能|无法|从未|并非|不会|没打算|不再|暂缓|暂时不)")
_REPORTED = re.compile(r"(?:面试官|别人|对方|他|她)(?:问|说|想|提|会|在|一直)")


def _risk_source(exchange):
    for turn in exchange:
        if turn["role"] != "candidate":
            continue
        for clause in re.split(r"[。；;！!?？\n]", turn["text"]):
            if not _NEGATION.search(clause) and not _REPORTED.search(clause):
                declared = _DECLARED_GUARDRAIL.search(clause)
                if declared:
                    source = candidate_quote(clause.strip(), exchange)
                    if source:
                        return source, declared["metric"]
            for match in _RISK_MEASURE.finditer(clause):
                prefix = clause[:match.start()].rsplit("，", 1)[-1].rsplit(",", 1)[-1]
                if (not _AFFIRM.search(prefix) or _NEGATION.search(prefix)
                        or _REPORTED.search(clause) or re.search(r"没(?:有)?(?:看|监测)|不(?:需要|关心|看)", clause[match.end():])):
                    continue
                quote = clause.strip()
                source = candidate_quote(quote, exchange)
                if source:
                    return source, match.group()
    return None


# These archived actions name an entire framework without posing a decision.
# A narrower, quote-backed exercise can be displayed while old trials keep their target.
_BROAD_GUARDRAIL = re.compile(
    r"(?:练习|学习|完善|补充|建立|设置|构建|设计|增加|明确|制定){1,2}(?:一套|本次)?"
    r"(?:实验的?)?(?:负向|护栏|保护性)指标(?:体系|框架)?[。！]?$")
_PAUSE = re.compile(r"我(?:会|决定|选择|先)(?:暂时)?(?:暂停|暂缓|不)(?:全量|推广|扩量|上线|放量)")
_RISK = r"(?:退订|退出|关闭|投诉|损失|风险)"
_TRADEOFF = re.compile(rf"(?:可(?:以)?接受|能接受|可容忍|可承受)[^。]{{0,20}}{_RISK}"
                       rf"|{_RISK}[^。]{{0,12}}(?:阈值|上限|界限|边界)")
_AGREE = re.compile(r"(?:事前|事先|提前|预先)(?:约定|确定|商定|说清|设定)|预设")
_VALIDATE = re.compile(r"(?:再|接着|然后)?(?:用|在)?(?:下一批|下一轮|新一批)[^。]{0,12}(?:复验|验证|检验|复测)")


def _decision_practice(turns):
    for turn in turns:
        if turn["role"] != "candidate":
            continue
        text = turn["text"]
        pause = _PAUSE.search(text)
        if not pause:
            continue
        # All three choices must be owned by this answer. Give no credit for an
        # interviewer prompt, a reported suggestion, or a negative hypothetical.
        choice = text[pause.start():]
        signals = [pattern.search(choice) for pattern in (_TRADEOFF, _AGREE, _VALIDATE)]
        if not all(signals):
            continue
        choice = choice[:max(match.end() for match in signals)]
        prefix = re.split(r"[。；！？!?]", text[:pause.start()])[-1]
        if (_REPORTED.search(prefix + choice) or re.search(r"假设|比如有人|假如|说[：:“”]", prefix)
                or re.search(r"(?:不|没|未|无法).{0,3}(?:约定|验证|设定|检验|复测)", choice)):
            continue
        source = candidate_quote(choice, [turn])
        if source:
            already_calibrated = any(t["role"] == "candidate" and re.search(
                r"(?:按|拿|用|根据)(?:了)?(?:过去|历史|往期|去年).{0,30}(?:估|算|校准)", t["text"]) for t in turns)
            exercise = ("如果下一批流量换成使用频率更低的新用户，原先估出的代价还能沿用吗？你会怎样检验？"
                        if already_calibrated else "你会用哪批可比的历史数据估计这个代价？如果估算区间跨过约定的界限，下一批试点怎么安排？")
            return {
                "status": "counterevidence", "source": source,
                "finding": "这次%s里，你已提出暂停扩量、事先约定可接受的代价，再用新流量验证。"
                           % ("补答" if turn["stage"] == "supplement" else "首答"),
                "practice": exercise,
                "success_criteria": ["指出哪批用户与试点人群可比，以及支撑判断的数据。",
                                     "说明估算适用的范围，以及哪些结果会改变扩大试点的决定。"],
            }
    return None


def _refine_guardrail(source, turns):
    # Keep the scope of the quoted action. A stated observation limit makes a
    # useful follow-up even when the interview cannot establish the long-term result.
    for clause in re.split(r"[。；，,;]", source["quote"]):
        if len(clause) >= 4 and re.search(r"看不到|观察不到|还无法观测", clause):
            return {
                "status": "practice_refined", "source": source,
                "finding": "你已指出当前观察窗口的限制。",
                "practice": "你说“%s”。如果今天必须做决定，你会用哪批历史数据估一个区间？区间两端会让你做出不同选择吗？" % clause,
                "success_criteria": ["指出可作参照的用户与观察期。", "说明结论依赖的假设和会改变决定的边界。"],
            }
    # Non-exposure in a randomized experiment calls for a denominator decision.
    # The completed first answer may already cover this: only ask if that analysis
    # was not explicitly supplied anywhere in the candidate's exchange.
    candidate_text = " ".join(t["text"] for t in turns if t["role"] == "candidate")
    if not re.search(r"随机.{0,5}分组|随机分流", candidate_text) or re.search(
            r"意向(?:性)?(?:分析|治疗)|ITT|即使.{0,20}也(?:保留|纳入)|仍(?:然)?(?:纳入|计入).{0,8}分母", candidate_text, re.I):
        return None
    for turn in turns:
        if turn["role"] != "candidate":
            continue
        for clause in re.split(r"[。；;]", turn["text"]):
            if _REPORTED.search(clause) or re.search(r"并非|不是没|不能说", clause):
                continue
            if re.search(r"(?:没|未)(?:有)?(?:经历|进入|看到).{0,16}(?:流程|页面|入口|新版)", clause):
                quote = candidate_quote(clause.strip(), [turn])
                if quote:
                    return {"status": "practice_refined", "source": quote,
                            "finding": "你已区分随机入组和实际经历改版的用户。",
                            "practice": "这批绕过新版入口的用户还计入主分析的分母吗？如果改为只看实际经历新版的人，两组还可直接比较吗？",
                            "success_criteria": ["说明主分析保留哪些入组用户。", "说明按实际访问路径筛人会如何影响比较。"]}
    return None


def audit_coaching(record):
    """Recompute display-only checks. Action/question IDs and past practice stay intact."""
    review = record.get("review")
    if not isinstance(review, dict):
        return
    actions = [a for a in review.get("action_plan") or [] if isinstance(a, dict)]
    review.pop("coaching_check", None)
    for action in actions:
        action["coaching_check"] = {"status": "unverified"}
    questions = [q for q in review.get("questions") or [] if isinstance(q, dict)]
    for q in questions:
        q.pop("coaching_practice", None)
        q.pop("scope_feedback", None)
    if not record.get("transcript") or record.get("review_stale") or record.get("transcript_cleared"):
        return
    exchanges = list(zip(questions, question_exchanges(record["transcript"], questions)))
    for question, turns in exchanges:
        scopes = question.get("follow_up_scope") or []
        assessment = disputed_timing(question.get("assessment"), scopes)
        practice = disputed_timing(question.get("next_practice"), scopes)
        for conflict, field in ((assessment, "assessment"), (practice, "practice")):
            correction = scope_correction(conflict, turns) if conflict else None
            if correction and field == "assessment":
                question["scope_feedback"] = {"line": conflict["line"], "assessment": correction["finding"]}
            if correction and field == "practice":
                advice_id = stable_id("advice", question.get("question_id"), correction["practice"])
                question["coaching_practice"] = {"advice_id": advice_id, "practice": correction["practice"]}

    for action in actions:
        title = question_text(action.get("source_question"))
        if title:
            matches = [(q, turns) for q, turns in exchanges if turns and question_text(q.get("question")) == title]
        else:
            skills = {s for s in action.get("source_skill_ids") or () if isinstance(s, str)}
            matches = [(q, turns) for q, turns in exchanges
                       if turns and any(isinstance(s, str) and s in skills for s in q.get("skills") or ())]
        if len(matches) != 1:
            continue
        question, turns = matches[0]
        source = candidate_quote(action.get("evidence"), turns) if title else None
        if source and sum(char.isalnum() for char in source["quote"]) < 4:
            source = None  # A pronoun or punctuation match cannot ground a training priority.
        check = {"status": "cited" if source else "unverified", "question_id": question.get("question_id", "")}
        if source:
            check["source"] = source
        # An instruction ("avoid looking only at...") is not a factual assertion about this answer.
        claim = str(action.get("reason") or "")
        match = _ONLY_TARGET.search(claim)
        if match and re.search(r"(?:避免|防止|切勿|不要|不宜|不能|不应|并不是|并没有|别)[^，。；]{0,8}$", claim[:match.start()]):
            match = None
        # A later supplement cannot refute a claim explicitly limited to the opening answer.
        scope = [t for t in turns if t["stage"] == "first_answer"] if re.search(r"首答|初答|首次回答|开头|一开始", claim) else turns
        counter = _risk_source(scope) if match else None
        broad = bool(_BROAD_GUARDRAIL.fullmatch(str(action.get("action") or "").strip()))
        decision = _decision_practice(scope) if match or (broad and title) else None
        conflict = disputed_timing(claim + "。" + str(action.get("action") or ""), question.get("follow_up_scope") or [])
        correction = scope_correction(conflict, turns) if conflict else None
        if correction:
            check.update(correction)
        elif decision:
            check.update(decision)
        elif counter:
            counter_source, metric = counter
            check.update(
                status="counterevidence", source=counter_source,
                finding="候选人在这道题中已经提出监测%s。" % metric,
                practice="如果核心效果变好、%s却恶化，你会如何决定扩大、暂停还是继续观察？" % metric,
                success_criteria=["说明可接受的变化范围及其依据。", "交代样本不足和触及边界时分别采取什么行动。"],
            )
        elif broad and source and any(t["line"] == source["line"] for t in scope):
            # Prefer a freshly reviewed question's exercise to a locally inferred follow-up.
            practice = question.get("next_practice")
            assessment_source = candidate_quote(question.get("evidence"), scope)
            if ((question.get("assessment_scored_by") or {}).get("stage") == "question_citation_review"
                    and has_explanation(practice) and not _BROAD_GUARDRAIL.fullmatch(practice.strip())
                    and has_explanation(question.get("assessment")) and assessment_source):
                check.update(status="practice_refined", source=assessment_source, finding=question["assessment"],
                             practice=practice, success_criteria=[])
            else:
                check.update(_refine_guardrail(source, scope) or {})
        if check.get("practice"):
            if source:
                check["original_source"] = source
            advice_id = stable_id("advice", question.get("question_id"), check["practice"])
            question["coaching_practice"] = {"advice_id": advice_id, "practice": check["practice"]}
        action["coaching_check"] = check
        if action.get("is_primary") and check.get("practice"):
            review["coaching_check"] = check


def practice_view(action):
    """Use the checked exercise in memory/reports without rewriting the original action or attempts."""
    check = action.get("coaching_check") or {}
    if check.get("status") in {"counterevidence", "practice_refined"}:
        return {**action, "action": check["practice"], "reason": check["finding"],
                "success_criteria": check["success_criteria"], "next_validation": "", "source_gap_ids": [],
                "evidence": check["source"]["quote"]}
    if check.get("status") == "unverified":
        return {**action, "reason": "这是一项可选练习，其依据尚缺本题的候选人原话。", "evidence": ""}
    return action
