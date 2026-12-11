// Static-only fixture overrides. Keep these clearly synthetic and never present them as verified posts.
window.AUTUMN_DEMO_DATA_OVERRIDES = {
  research: {
    id: "r1",
    title: "小红书公开候选（演示资料）",
    url: "https://www.xiaohongshu.com/explore/demo-pm-coach",
    platform: "小红书",
    platform_id: "xiaohongshu",
    company: "示例公司",
    role: "产品经理",
    round_name: "一面",
    published_date: "",
    tags: "演示, 相关性, 一面",
    status: "needs_review",
    confidence: 0,
    screening: {
      recommendation: "needs_review",
      relevance: 76,
      relevance_breakdown: { company_match: 100, role_match: 70, round_match: 50, topic_match: 70, interview_specificity: 70, recency: null },
      relevance_method: "deterministic_v1",
      not_applicable_dimensions: ["recency"],
      match_reasons: ["命中岗位与主题线索"],
      reason: "岗位和主题命中，但这是演示候选，必须打开原帖确认具体面试内容。",
    },
    source_kind: "demo_synthetic",
    provenance_status: "manual_check_required",
    search_query: "site:xiaohongshu.com/explore 示例公司 产品经理 一面 指标 面经",
    retrieved_at: "2026-09-05T12:00:00+00:00",
    source_text: "这是静态 Demo 的合成资料卡，用来展示小红书公开搜索候选、相关度拆解和人工确认流程，不对应任何真实原帖。",
    comments_text: "",
    assessment: {
      recommendation: "needs_review",
      confidence: 0,
      summary: "演示合成内容，不对应可验证的原帖；需要人工打开真实链接并摘录正文。",
      claims: [],
      question_leads: [{
        question: "如果报名提醒上线后 DAU 上升但报名率不变，你如何区分触达、转化和归因问题？",
        topic: "指标归因",
        evidence: "",
        evidence_status: "unverified",
      }],
      credibility_signals: [],
      concerns: ["演示合成内容", "当前链接不是原帖", "必须人工确认原帖正文"],
      review_reason: "搜索候选不自动进入可信资料库。",
    },
    updated_at: "2026-09-05T12:00:00",
  },
  agentResult: {
    collected: [{
      url: "https://www.xiaohongshu.com/explore/demo-pm-coach",
      title: "小红书候选资料（演示，待人工打开确认）",
      platform: "小红书",
      platform_id: "xiaohongshu",
      summary: "演示候选：仅用于展示平台限定搜索、相关度分解和来源状态，不是可引用原帖。",
      published_date: "",
      search_query: "site:xiaohongshu.com/explore 字节 产品经理 一面 指标 面经",
      source_kind: "demo_synthetic",
      provenance_status: "manual_check_required",
      fetch_status: "shell_only",
      fetch: { fetch_status: "shell_only", fetch_reason: "静态演示不联网；真实后端会尝试读取公开 HTML，遇到脚本壳则保留待确认。" },
      screening: {
        recommendation: "needs_review",
        relevance: 76,
        relevance_breakdown: { company_match: 100, role_match: 70, round_match: 50, topic_match: 70, interview_specificity: 70, recency: null },
        relevance_method: "deterministic_v1",
        not_applicable_dimensions: ["recency"],
        match_reasons: ["命中岗位与主题线索"],
        reason: "岗位和主题命中，但这是演示候选，必须打开原帖确认具体面试内容。",
      },
    }],
    persisted: [],
    assessed: [],
    skipped: [],
    trace: [
      { round: 1, reasoning: "先用平台限定词搜索公司、岗位和轮次", action: "search", query: "site:xiaohongshu.com/explore 字节 产品经理 一面 指标 面经", added: 1 },
      { round: 2, reasoning: "已尝试读取公开页面；演示环境不联网，保留待确认状态", action: "fetch", query: "打开候选公开链接并提取可见正文", added: 0, fetched: 0 },
      { round: 3, reasoning: "不把搜索摘要或页面壳当作证据", action: "stop", stop_reason: "候选仍需来源确认后才能进入可信资料库。", added: 0 },
    ],
    stop_reason: "候选仍需来源确认后才能进入可信资料库。",
    found_enough: false,
    search_meta: {
      platform: "xiaohongshu",
      platform_label: "小红书",
      queries_tried: ["site:xiaohongshu.com/explore 字节 产品经理 一面 指标 面经", "site:xiaohongshu.com/explore 字节 AI产品 项目深挖"],
      result_count: 1,
      relevance_method: "deterministic_v1",
      query_source: "agent_planned",
      fetch_status_counts: { shell_only: 1 },
      failure_reasons: ["静态演示未联网；真实后端会记录公开页读取失败原因。"],
      empty_reason: "",
    },
  },
};
// Full static fixture data lives in demo_data.js so page logic and demo content stay separate.
window.AUTUMN_DEMO_DATA = (() => {
  const { interview, interviewSummary, memory } = window.AUTUMN_SAMPLE_REVIEW;

  const resume = {
    id: "resume1", name: "产品 PM v2", target_role: "AI 产品经理",
    content: "教育背景：某大学，市场营销。\n项目经历：校园活动小程序（负责人）——用户调研、PRD、埋点设计、两周迭代。\n技能：SQL、Axure、数据分析。\n求职方向：AI 产品经理。",
    updated_at: "2026-09-10T09:00:00",
  };
  const resumeSummary = { id: resume.id, name: resume.name, target_role: resume.target_role, updated_at: resume.updated_at };

  const research = {
    id: "r1", title: "公开面经示例（演示资料）", url: "https://www.nowcoder.com/", platform: "牛客",
    company: "示例公司", role: "产品经理", round_name: "一面", published_date: "",
    tags: "演示, 相关性, 一面", status: "needs_review", confidence: 0,
    source_text: "一面主要问了项目：如何定义指标、如何做 A/B 实验、遇到的取舍。面试官很关注指标口径和归因，会追问『为什么是这个指标』。整体偏考察数据敏感度和结构化表达。",
    comments_text: "",
    assessment: {
      recommendation: "needs_review", confidence: 0,
      summary: "这是静态 Demo 的合成示例，用来展示相关性提示与人工确认流程，不对应一篇可验证的原帖。",
      claims: [],
      credibility_signals: [],
      concerns: ["演示合成内容，不对应可验证原帖", "完整版必须人工摘录原文后再预审"],
      review_reason: "演示资料不应被当作真实面经；完整版需要先打开原帖并摘录正文。",
    },
    updated_at: "2026-09-05T12:00:00",
  };

  const skills = [
    { id: "product_sense", name: "产品判断", focus: "用户问题、目标定义、方案取舍与优先级。", score_anchors: { "1": "没有定义问题", "3": "能说明目标和基本取舍", "5": "连接用户、业务、约束和验证" } },
    { id: "story_ownership", name: "项目主导力", focus: "个人职责边界、关键动作、结果与复盘，而非团队泛泛叙述。", score_anchors: { "1": "只描述团队工作", "3": "能说明个人动作和结果", "5": "决策、结果、复盘形成闭环" } },
    { id: "metrics_experiment", name: "指标与实验", focus: "指标定义、拆解、归因、实验设计和量化结果。", score_anchors: { "1": "没有可核对指标", "3": "能定义指标但验证不完整", "5": "指标、归因、实验和结果闭环" } },
    { id: "execution_collaboration", name: "推进与协作", focus: "跨团队分歧、资源约束、风险取舍和落地闭环。", score_anchors: { "1": "没有推进动作", "3": "能描述协调和基本落地", "5": "解释分歧、取舍、风险和闭环" } },
    { id: "structured_communication", name: "结构化表达", focus: "结论先行、信息层次、追问应对与表达简洁度。", score_anchors: { "1": "回答与问题脱节", "3": "结构基本清楚但有遗漏", "5": "结论、证据、取舍和复盘清晰" } },
    { id: "business_context", name: "业务与岗位理解", focus: "将个人经历连接到 JD、公司业务和具体岗位场景。", score_anchors: { "1": "没有岗位连接", "3": "能对应部分 JD 要求", "5": "能连接公司业务、岗位和个人证据" } },
  ];

  const noteQuestions = [
    { id: "hit_1", question_id: "hit_1", type: "命中", skill_id: "metrics_experiment", question: "面试官追问校园活动小程序的指标时，你是怎么定义“成功”的？口径讲清了吗？", why_asked: "简历核心项目 × JD 指标设计要求" },
    { id: "hit_2", question_id: "hit_2", type: "命中", skill_id: "story_ownership", question: "被问到需求取舍（活动入口 vs 报名提醒）时，你的决策依据是什么？", why_asked: "命中 JD 的问题拆解与推进能力" },
    { id: "gap_1", question_id: "gap_1", type: "补刀", skill_id: "metrics_experiment", question: "JD 强调数据验证方案，你有没有被问到 A/B 实验或归因？答得如何？", why_asked: "JD 要求但简历未体现的实验能力" },
    { id: "gap_2", question_id: "gap_2", type: "补刀", skill_id: "execution_collaboration", question: "跨团队推进闭环这块，面试官有没有追问你如何对齐目标、收敛分歧？", why_asked: "JD 要求跨团队推进，简历偏弱" },
    { id: "common_1", question_id: "common_1", type: "通用", question: "这场面试里，哪个问题你答得最卡？当时你是怎么回应的？", why_asked: "定位当场最大失分点" },
    { id: "common_2", question_id: "common_2", type: "通用", question: "面完你最后悔哪句话没说出来，或哪个点没讲清？", why_asked: "捕捉遗漏，供下场改进" },
  ];

  const agentResult = {
    collected: [
      { url: "https://www.xiaohongshu.com/explore/demo-pm-coach", title: "小红书公开面经候选（演示资料）", platform: "小红书", summary: "静态演示用的合成候选：展示指标定义、A/B 实验与归因主题的相关度提示，不对应可验证原帖。", published_date: "", source_kind: "demo_synthetic", provenance_status: "manual_check_required", query_source: "agent_planned", screening: { recommendation: "needs_review", relevance: 76, relevance_method: "deterministic_v1", relevance_breakdown: { company_match: 100, role_match: 70, round_match: 50, topic_match: 70, interview_specificity: 70, recency: null }, not_applicable_dimensions: ["recency"], match_reasons: ["命中岗位与主题线索"], reason: "演示相关度提示，需打开真实原帖确认" } },
    ],
    trace: [
      { round: 1, reasoning: "静态演示不联网；先用公司+岗位+一面直搜", action: "search", query: "字节 产品经理 一面 面经", added: 0 },
      { round: 2, reasoning: "静态演示不联网；首轮无达标，换岗位同义词并保持平台限定", action: "search", query: "site:xiaohongshu.com/explore 字节跳动 AI产品 实习 一面", added: 1 },
      { round: 3, reasoning: "已收集到 1 条待确认，预算内主动停", action: "stop", stop_reason: "达成部分目标，交人工摘录", added: 0 },
    ],
    stop_reason: "达成部分目标，交人工摘录",
    found_enough: false,
    search_meta: {
      platform: "xiaohongshu",
      platform_label: "小红书",
      queries_tried: ["site:xiaohongshu.com/explore 字节 产品经理 一面 指标 面经", "site:xiaohongshu.com/explore 字节 AI产品 项目深挖"],
      result_count: 1,
      relevance_method: "deterministic_v1",
      query_source: "agent_planned",
      fetch_status_counts: { shell_only: 1 },
      failure_reasons: ["静态演示未联网；真实后端会记录公开页读取失败原因。"],
      empty_reason: "",
    },
  };

  const jdAnalysis = { role_title: "AI 产品经理实习生", responsibilities: ["需求分析与用户反馈闭环", "跨团队推进产品迭代"], requirements: ["指标设计", "数据验证方案", "结构化拆解问题"], keywords: ["AI 产品", "指标", "实验", "协作"], interview_focus: ["项目深挖", "指标与归因", "产品 case"], search_topics: ["项目深挖", "指标与实验", "AI 产品 case"] };
  const overrides = window.AUTUMN_DEMO_DATA_OVERRIDES || {};
  return { interview, interviewSummary, resume, resumeSummary, research, memory, skills, noteQuestions, agentResult, jdAnalysis, ...overrides };
})();
