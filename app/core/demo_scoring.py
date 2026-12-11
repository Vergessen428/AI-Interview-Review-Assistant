"""Curated rubric observations from the five lines of the built-in interview notes."""


def _observed(dimension, score, line, quote, reason):
    return {"id": dimension, "status": "observed", "score": score, "source_line": line,
            "evidence": quote, "rationale": reason}


def _missing(dimension, reason):
    return {"id": dimension, "status": "missing", "rationale": reason}


GOAL = "我讲了校园活动小程序，目标是提升同学报名率。"
METRICS = "我说主要看 DAU 和报名人数，后来 DAU 涨了。"
ATTRIBUTION = "大意是用户多了报名就会多。"
DISAGREEMENT = "运营想多做活动入口、开发觉得时间不够，我把需求拆成两期，先上线报名提醒。"
DECISION = "我把需求拆成两期，先上线报名提醒。"
RESULT = "我说第一周报名比以前多了一些，但具体数值记不清了。"


def sample_skill_diagnosis():
    return [
        {
            "skill_id": "product_sense", "evidence": GOAL, "source_line": 1,
            "diagnosis": "目标落在同学完成报名这个行为上。记录还缺少学生在哪一步遇到困难的例子。",
            "score_rationale": "目标、分期和首期选择都有记录。用户问题的判断缺少材料。",
            "next_practice": "用一次真实观察说明学生在哪里放弃报名，再解释为什么先做提醒。",
            "dimensions": [
                _missing("user_problem", "手记只写了想提升报名率，未记录学生在报名时遇到的具体困难。"),
                _observed("goal_definition", 3, 1, GOAL, "指出了目标人群和要改善的行为，报名率的统计口径与目标值仍待说明。"),
                _observed("tradeoff", 3, 4, DISAGREEMENT, "交代了增加入口和开发时间之间的冲突，但未比较两种功能能解决多少报名流失。"),
                _observed("prioritization", 3, 4, DECISION, "明确把报名提醒放在第一期，手记未交代它排在新增入口前面的依据。"),
            ],
        },
        {
            "skill_id": "story_ownership", "evidence": DECISION, "source_line": 4,
            "diagnosis": "能指出自己做的分期决策，回顾结果时只记得报名有所增加。",
            "score_rationale": "手记写清了个人决定、参与方和结果方向，职责范围与决策后的验证仍有空缺。",
            "next_practice": "在分期决策后，补一句你负责追踪的指标，以及哪项结果会让你调整第二期。",
            "dimensions": [
                _missing("scope", "开头提到主导项目，手记未写清本人负责哪些交付、哪些由同事负责。"),
                _observed("decision", 3, 4, DECISION, "用第一人称指出了分期和首期功能这两个具体决定。手记未说明选中提醒的判断标准。"),
                _observed("collaboration", 3, 4, DISAGREEMENT, "记录了两方诉求和自己提出的折中安排，未交代双方怎样确认安排。"),
                _observed("result_learning", 2, 5, RESULT, "能给出观察窗口和变化方向，缺少幅度，也未讲结果怎样影响后续决策。"),
            ],
        },
        {
            "skill_id": "metrics_experiment", "evidence": ATTRIBUTION, "source_line": 3,
            "diagnosis": "选了 DAU 和报名人数。追问两者关系时，回答停在用户变多可能带来更多报名。",
            "score_rationale": "能报出观察量和变化方向，缺少报名率口径与排除其他原因的验证。",
            "next_practice": "先交代报名率的分子、分母和周期，再说明怎样区分流量增长与提醒功能的贡献。",
            "dimensions": [
                _observed("definition", 2, 2, METRICS, "列出了活跃人数和报名人数，但把人数同目标报名率对应起来还需要分母与时间窗口。"),
                _missing("decomposition", "手记没有拆出从看到活动、进入详情到完成报名的环节。"),
                _observed("attribution", 2, 3, ATTRIBUTION, "给出了流量增加的解释，未检验转化率是否也变了，无法单独判断提醒的作用。"),
                _observed("experiment_quantify", 2, 5, RESULT, "知道要看上线第一周，但比较对象、人数和变化幅度未记清。"),
            ],
        },
        {
            "skill_id": "execution_collaboration", "evidence": DISAGREEMENT, "source_line": 4,
            "diagnosis": "面对运营想加入口、开发工期紧的分歧，提出分两期交付，首期上线报名提醒。",
            "score_rationale": "分期和资源取舍可在第 4 行核对。团队是否达成共识、如何验收上线仍待补充。",
            "next_practice": "补上分期后谁确认了首期范围、谁负责验收，以及第二期在什么条件下启动。",
            "dimensions": [
                _observed("planning", 3, 4, DISAGREEMENT, "识别了工期约束，用两期安排降低一次性交付压力。未记录里程碑或延期预案。"),
                _missing("alignment", "记录了运营与开发的不同意见，以及自己提出的方案，缺少双方确认范围的过程。"),
                _observed("resource_tradeoff", 3, 4, DISAGREEMENT, "在开发时间有限时优先保留提醒功能。尚缺少对入口和提醒各自成本、收益的比较。"),
                _missing("closure", "手记提及上线后第一周的报名变化，但没有记载验收标准、问题跟进或第二期行动。"),
            ],
        },
        {
            "skill_id": "structured_communication", "evidence": RESULT, "source_line": 5,
            "diagnosis": "被追问指标时只给出了大致关系，讲结果时也缺少可以复核的数字。",
            "score_rationale": "追问的主题和回答大意有记录，表达顺序与完整措辞无法从手记还原。",
            "next_practice": "重答结果题时先说比较周期、口径和实际变化，记不清的数字明确标注待核。",
            "dimensions": [
                _missing("structure", "五行手记经过整理，无法还原候选人当场怎样组织整段回答。"),
                _missing("directness", "记录保留了答意，没有保留首答的开头，无法判断当时是否先说结论。"),
                _observed("precision", 2, 5, RESULT, "给出了第一周这个时间范围，但“多了一些”不足以确定变化量。"),
                _observed("probe_response", 2, 3, ATTRIBUTION, "手记明确记录追问后的答意，只重述用户量与报名的关系，缺少解释或验证。"),
            ],
        },
        {
            "skill_id": "business_context", "evidence": GOAL, "source_line": 1,
            "diagnosis": "能把目标落在校园活动的报名环节。如何把这段经验迁移到 AI 产品岗位，手记没有交代。",
            "score_rationale": "只依据校园用户和业务目标的联系评分，岗位匹配和市场判断缺少面试证据。",
            "next_practice": "说明活动组织方为什么在意报名率，再结合一个具体的 AI 产品使用场景解释这段经验如何迁移。",
            "dimensions": [
                _missing("jd_link", "岗位要求包含 AI 产品需求分析，手记没有将校园项目与这项职责联系起来。"),
                _observed("user_business", 2, 1, GOAL, "指出了服务对象和报名这一业务目标，仍缺少对学生动机和组织方收益的解释。"),
                _missing("market_context", "五行手记没有涉及其他校园活动渠道、竞品或市场变化。"),
                _missing("role_fit", "手记没有收录对这个岗位的理解或个人匹配理由；简历背景不能代替本场回答。"),
            ],
        },
    ]


def sample_jd_coverage():
    return [
        {"requirement_id": "J1", "skill_id": "execution_collaboration", "status": "partial",
         "evidence": DISAGREEMENT, "source_line": 4,
         "rationale": "运营与开发的分歧和分期决策可核对。手记没有记录 AI 需求分析或用户反馈闭环。"},
        {"requirement_id": "J2", "skill_id": "metrics_experiment", "status": "partial",
         "evidence": METRICS, "source_line": 2,
         "rationale": "提到了 DAU 和报名人数，缺少报名率口径和能验证提醒效果的对照。"},
    ]
