// These are local illustrations of the other entry points. No API shim, session
// credentials, tracking, upload, model call or persistence in the static host.
function renderResearch() {
  const screening = research.screening;
  const labels = {company_match:'公司', role_match:'岗位', round_match:'轮次', topic_match:'主题',
    interview_specificity:'面试细节', recency:'时间'};
  content.innerHTML = `
    <section class="report-lead">
      <div class="eyeline">面试准备 · ${e(research.company)} · ${e(research.role)}</div>
      <h2>这条面经，能拿来做什么？</h2>
      <p>岗位要求你验证提醒功能的效果。公开线索可以帮你准备追问，只有面试里的实际问答才能进入复盘评分。</p>
    </section>
    <div class="resource-grid">
      <section class="paper">
        <div class="line-head"><h3>面经线索</h3><span class="flag">待确认 · 不可引用</span></div>
        <p class="meta">${e(research.title)} · 合成摘要，无对应原帖</p>
        <blockquote>${e(researchLead)}</blockquote>
        <p>这是根据线索设计的练习题。可以先想一想，如果同一周还办了活动，怎么判断增长来自提醒？</p>
        <div class="research-screening">
          <strong>匹配度 ${screening.relevance}/100</strong>
          <p class="meta">根据标题及摘要「${e(research.summary)}」计算。发布日期未知，时间项不计分。匹配度只用于排序。</p>
          <dl>${Object.entries(labels).map(([key,label]) => `<div><dt>${label}</dt>
            <dd>${screening.relevance_breakdown[key] ?? '未知'}</dd></div>`).join('')}</dl>
        </div>
        <a class="text-link" href="${linkFor(rounds[0],rounds[0].questions[0])}">对照一面实际问到的问题 ${arrow}</a>
      </section>
      <section class="paper">
        <h3>资料是怎么找来的？</h3>
        <p class="meta">回放一次小红书公开页的查询示例。本页不联网，不收录资料。</p>
        <nav class="tabs" aria-label="查询方式">
          <button id="discover-button" type="button">搜索预览</button>
          <button id="agent-button" type="button">Agent 调研</button>
        </nav>
        <div id="search-meta"></div>
        <ol id="agent-trace" class="process"></ol>
        <div id="discovery-results" role="status"></div>
      </section>
    </div>`;
  function replay(agent) {
    const meta = agentResult.search_meta;
    $('#discover-button').setAttribute('aria-pressed', String(!agent));
    $('#agent-button').setAttribute('aria-pressed', String(agent));
    $('#search-meta').innerHTML = `<div class="query"><small>示例查询词 · ${e(meta.platform_label)}</small>
      <p>${e(meta.queries_tried[0])}</p></div>`;
    $('#agent-trace').hidden = !agent;
    $('#agent-trace').innerHTML = agent ? agentResult.trace.map(step =>
      `<li><strong>${({search:'限定平台',fetch:'尝试读取',stop:'停止收录'})[step.action]}</strong>
         <p>${e(step.reasoning)}</p></li>`).join('') : '';
    $('#discovery-results').textContent = agent
      ? '这条资料只保留为线索。有原帖正文后，才可以继续核实。'
      : '找到 ' + meta.result_count + ' 条候选。岗位相符，但缺少可以核实的正文。';
  }
  $('#discover-button').onclick = () => replay(false);
  $('#agent-button').onclick = () => replay(true);
  replay(true);
}

let resumeChoice = '';
function renderResume() {
  const first = byID.get('a-growth-r1');
  const third = byID.get('a-growth-r3');
  const verified = first.questions[3].turns.find(t => t.stage === 'supplement');
  const scenario = third.questions[1].turns[0];
  content.innerHTML = `
    <section class="report-lead">
      <div class="eyeline">简历版本 · ${e(resume.name)} · 合成练习</div>
      <h2>多了 80 人报名，这个数字能写进简历吗？</h2>
      <p>试着从面试记录里，分清自己做过的事和面试官给的情境。</p>
    </section>
    <div class="resource-grid">
      <section class="paper">
        <h3>两段原话</h3>
        <div class="turn"><span>一面 · 候选人补答</span><p>${e(verified.text)}</p>
          <button class="source" id="open-project">第 ${verified.line} 行 · 查看上下文 ↗</button></div>
        <div class="turn"><span>三面 · 面试官原问</span><p>${e(scenario.text)}</p>
          <button class="source" id="open-scenario">第 ${scenario.line} 行 · 查看上下文 ↗</button></div>
      </section>
      <section class="paper">
        <h3>选一句有依据的项目经历</h3>
        <div class="claim-options">
          <button data-claim="hypothesis">上线报名提醒后，每万人新增 80 人报名。</button>
          <button data-claim="evidence">负责试点验收，和运营核对改期、取消、正常开报三类提醒。</button>
        </div>
        <p id="resume-feedback" role="status"></p>
        <div class="resume-draft" hidden>
          <p class="eyeline">简历示例 · ${e(resume.target_role)}</p>
          <p>${e(resume.content)}</p>
          <a class="text-link" href="${linkFor(first,first.questions[3])}">看面试官如何追问验收 ${arrow}</a>
        </div>
      </section>
    </div>`;
  $('#open-project').onclick = () => openTranscript(first, verified.line);
  $('#open-scenario').onclick = () => openTranscript(third, scenario.line);
  function choose(value) {
    resumeChoice = value;
    for (const button of $$('[data-claim]')) button.setAttribute('aria-pressed', String(button.dataset.claim === value));
    const right = value === 'evidence';
    $('#resume-feedback').textContent = right ? '这句有依据。它说清了个人职责、验收对象和协作方，原话也支持这三个细节。'
      : resume.note;
    $('.resume-draft').hidden = !right;
  }
  for (const button of $$('[data-claim]')) button.onclick = () => choose(button.dataset.claim);
  if (resumeChoice) choose(resumeChoice);
}

const SENSITIVE_PATTERNS = [
  ['手机号', /(?:\+?86[-\s]?)?1[3-9]\d{9}/],
  ['邮箱地址', /[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/],
  ['身份证号', /\b\d{17}[\dXx]\b/],
];
const sample = window.AUTUMN_SAMPLE_REVIEW;
const noteDraft = {transcript:sample.interview.transcript, job_description:sample.interview.job_description,
  personal_notes:sample.interview.personal_notes || '', outcome:'', questions:false, answers:[]};

function renderMaterials() {
  const review = sample.interview.review;
  content.innerHTML = `
    <section class="report-lead">
      <div class="eyeline">单场手记 · 独立示例</div>
      <h2>把现场问答和面后回忆分开记</h2>
      <p>这里可以查看原问答的示例评分。修改后不会重新评分，输入只保留到本次刷新，与五场演示档案分开。请使用合成内容。</p>
    </section>
    <section class="paper notes">
      <label class="write">岗位 JD<textarea name="job_description" maxlength="12000" rows="3"></textarea></label>
      <label class="write">现场问答 · 示例为手写记录<textarea name="transcript" maxlength="32000" rows="7"></textarea></label>
      <div class="file-pick"><label for="transcript-file">导入现场问答</label>
      <input type="file" id="transcript-file" accept=".txt,.md,.srt">
      <button type="button" class="text-link" id="reset-note">还原示例</button></div>
      <label class="write">面后速记 · 不评分<textarea name="personal_notes" maxlength="40000" rows="3" placeholder="面试后想起的追问、想补充的细节，都可以记在这里。"></textarea></label>
      <p class="meta">面后回忆和问卷回答单独保留，不计入首答、评分或成长趋势。</p>
      <button id="note-questions" type="button" class="outline">展开速记问卷示例</button>
      <section id="note-questions-panel" hidden>
        <p class="note-research-meta">下面是三道预置问题，公开线索只用于出题。把你确实记得的内容填在对应位置。</p>
        ${noteQuestions.map((q,i) => `<label class="write note-question">${e(q.label)} · ${e(q.question)}
          <textarea rows="2" data-note="${i}" maxlength="2000"></textarea></label>`).join('')}
        <button id="collect" class="outline" type="button">整理到面后速记</button>
      </section>
      <p id="sensitive-warning" role="status" aria-live="polite" hidden></p>
      <label class="write">面试结果（自报，可选）
        <select name="outcome"><option value="">暂未填写</option><option value="pending">等待结果</option>
        <option value="passed">通过</option><option value="failed">未通过</option></select></label>
      <p id="outcome-feedback" class="meta">自报只用于训练反馈，不影响评分。</p>
      <div class="foot-row"><button class="primary" type="button" id="review-button">查看原问答的示例复盘</button></div>
    </section>
    <section id="notes-result" hidden>
      <div class="paper">
        <h3>原现场问答的示例评分 · ${review.score_summary.coach_score}/100</h3>
        <p>${e(review.summary)}</p>
        <p class="meta">目前只有一场手记，还需 1 场有原文依据的复盘才能比较变化。自报结果不作为招聘预测。</p>
      </div>
      <div class="score-grid">${scoreCards(review.skill_diagnosis)}</div>
      <div class="paper">
        <h3>下一场验证</h3><p>${e(review.action_plan[0].action)}</p>
        <p class="meta">尚未验证。需要下一场面试的原话来判断。</p>
      </div>
    </section>`;
  const text = $('[name="transcript"]');
  const personal = $('[name="personal_notes"]');
  const originalNotes = sample.interview.personal_notes || '';
  const jd = $('[name="job_description"]');
  const outcome = $('[name="outcome"]');
  const panel = $('#note-questions-panel');
  const result = $('#notes-result');
  const button = $('#review-button');
  const notes = $$('[data-note]');
  text.value = noteDraft.transcript;
  personal.value = noteDraft.personal_notes;
  jd.value = noteDraft.job_description;
  outcome.value = noteDraft.outcome;
  notes.forEach((el,i) => el.value = noteDraft.answers[i] || '');
  function updateSensitiveWarning() {
    const warning = $('#sensitive-warning');
    const material = [jd, text, personal, ...notes].map(el => el.value).join('\n');
    const found = SENSITIVE_PATTERNS.filter(([, re]) => re.test(material)).map(([label]) => label);
    warning.textContent = found.length ? '可能包含敏感信息（' + found.join('、') + '）。此提示不代表完整脱敏。' : '';
    warning.hidden = !found.length;
  }
  function update() {
    Object.assign(noteDraft, {transcript:text.value, personal_notes:personal.value, job_description:jd.value, outcome:outcome.value,
      answers:notes.map(el => el.value)});
    panel.hidden = !noteDraft.questions;
    $('#note-questions').textContent = (panel.hidden ? '展开' : '收起') + '速记问卷示例';
    button.disabled = text.value !== sample.interview.transcript || jd.value !== sample.interview.job_description;
    button.textContent = !text.value.trim() ? '缺少现场问答，速记不评分' :
      button.disabled ? '问答或 JD 已变更，请到工作台复盘' : '查看原问答的示例复盘';
    if (button.disabled) result.hidden = true;
    updateSensitiveWarning();
  }
  function appendNotes(value) {
    const next = [personal.value, value.trim()].filter(Boolean).join('\n\n');
    if (next.length > personal.maxLength) {
      toast('面后速记超过 40000 字，请缩短后再整理。原文已保留。');
      return false;
    }
    personal.value = next;
    return true;
  }
  // Legacy exports can contain both sources. Match the workbench's section marker.
  function separateNotes() {
    const marker = /^[ \t\uFEFF]*【面后速记】[ \t\r]*$/m.exec(text.value);
    if (!marker || !appendNotes(text.value.slice(marker.index + marker[0].length))) return;
    text.value = text.value.slice(0, marker.index).trimEnd();
    toast('已把标记后的内容移到面后速记，不参与评分。');
  }
  text.oninput = separateNotes;
  $('.notes').oninput = update;
  $('#note-questions').onclick = () => { noteDraft.questions = !noteDraft.questions; update(); };
  $('#collect').onclick = () => {
    const added = notes.map((el, i) => el.value.trim() && noteQuestions[i].question + '\n' + el.value.trim()).filter(Boolean);
    if (!added.length) return toast('请先填入你记得的内容。');
    if (!appendNotes(added.join('\n\n'))) return;
    notes.forEach(el => el.value = '');
    noteDraft.questions = false;
    update();
    personal.focus();
    personal.setSelectionRange(personal.value.length, personal.value.length);
    toast('已整理到面后速记，现场问答保持原样。');
  };
  $('#transcript-file').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    const current = text.value;
    try {
      if (!/\.(txt|md|srt)$/i.test(file.name) || file.size > 512000) throw Error();
      const incoming = await file.text();
      if (!text.isConnected || current !== text.value) return;
      if (incoming.length > text.maxLength || !incoming.trim()) throw Error();
      if (current.trim() && current !== sample.interview.transcript &&
          !confirm('用这个文件替换当前页面的现场问答？')) return;
      text.value = incoming;
      separateNotes();
      update();
    } catch { toast('请使用不超过 32000 字的 TXT、MD 或 SRT 文本。'); }
    finally { event.target.value = ''; }
  };
  $('#reset-note').onclick = () => {
    if ((button.disabled || personal.value !== originalNotes || outcome.value || notes.some(el => el.value)) &&
        !confirm('将清空当前输入并恢复合成示例，继续吗？')) return;
    jd.value = sample.interview.job_description;
    text.value = sample.interview.transcript;
    personal.value = originalNotes;
    noteDraft.questions = false;
    outcome.value = '';
    notes.forEach(el => el.value = '');
    update();
  };
  button.onclick = () => {
    result.hidden = false;
    result.scrollIntoView({block:'start'});
  };
  bindScores();
  bindLines(sample.interview);
  update();
}
