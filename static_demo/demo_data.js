// Editorial copy and fictional practice prompts only. Evidence is exported by Python.
window.AUTUMN_DEMO_DATA = {
  // Editorial labels point to dated observations; no quote or score is authored here.
  chapters: [
    { id: "opening", nav: "首答的变化", round: "a-growth-r2", topic: "step-",
      title: "这次，没等追问就提到了对照组",
      caption: "一面先看上线前后的报名量，二面一开口就提出随机分组。",
      emphasis: ["比较实验组和对照组的报名率", "比较实验组和对照组的报名率"], badges: ["追问后补答", "主动答出"],
      focus: "讲到了对照组，实验就说清楚了吗？",
      insight: "还差一步。两组要比报名率，得先说清楚这个比例怎么算。",
      next: "再看报名率", to: "repeat" },
    { id: "repeat", nav: "反复的问题", round: "a-growth-r2", topic: "user-conversion:",
      title: "换了说法，分母还是用错了",
      caption: "一人多看两次，分母就多算两次，报名率看起来也更低了。",
      emphasis: ["页面访问次数", "总浏览量"], badges: ["按访问次数", "仍按次数"],
      focus: "一个人访问三次，报了一次名。报名率是多少？",
      insight: "试着答一遍，再对照三面里候选人自己改了哪一句。",
      next: "重答这道题" },
    { id: "check", nav: "三面的验证", round: "a-growth-r3", topic: "user-conversion:",
      title: "三面，首答就把分母说对了",
      caption: "这次给出了七天的观察期，分子和分母也都按用户去重。",
      emphasis: ["总浏览量", "这组打开过活动页的去重用户数"], badges: ["按浏览量", "按用户去重"],
      focus: "没收到提醒的人，也要算进分母吗？",
      insight: "这是三面紧跟着的追问。试试解释业务上为什么不能只看收到通知的人。",
      next: "试答这句追问" }
  ],
  resume: {
    name: "校园活动项目 · 增长方向", target_role: "增长产品经理",
    content: "跟访六名学生后，优先在提前预热的讲座试点开报提醒。我写明发送和停发条件，和运营一起验证改期、取消和正常开报三种场景，确认无误后再开放试点。",
    note: "一面只核实了消息是否送对。三面里多出的报名人数是面试官给的假设条件，不能写成自己的项目结果。"
  },
  noteQuestions: [
    {label: "岗位要求", question: "当时怎么定义报名转化率？分子、分母和时间范围各是什么？"},
    {label: "简历追问", question: "哪项取舍是你亲自拍板的？你怎么和运营核对提醒是否发对？"},
    {label: "公开线索", question: "如果访问量上涨而报名率不变，怎样排除流量变化的影响？"}
  ],
  researchLead: "如果报名提醒上线后 DAU 上升但报名率不变，你如何区分触达、转化和归因问题？",
  agentResult: {
    trace: [
      { action: "search", reasoning: "先按平台、公司、岗位和轮次查找。候选标题写的是 PM 初面，与目标岗位有交集。" },
      { action: "fetch", reasoning: "模拟读取公开页面，只能看到标题和摘要，读不到原帖正文。" },
      { action: "stop", reasoning: "缺少可引用的原文，不能把搜索摘要当作面试现场记录。" },
    ],
    search_meta: {
      platform_label: "小红书",
      queries_tried: ["site:xiaohongshu.com/explore 合成甲公司 增长产品经理 一面 指标 面经"],
      result_count: 1,
    },
  },
};
