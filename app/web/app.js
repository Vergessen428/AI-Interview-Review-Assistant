const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const interviewForm = $('#interview-form');
const interviewFields = ['company', 'role', 'round_name', 'date', 'status', 'outcome', 'job_description', 'resume_context', 'transcript'];
const app = { selectedId: null, current: null, interviews: [], resumes: [], research: [], researchCandidates: [], resumeId: '', jdAnalysis: null, selectedAudio: null, selectedResumeFile: null, editingResumeId: null, editingResearchId: null, pendingResearchMeta: null, noteQuestions: [], activeTask: null };
const ACCESS_TOKEN_KEY = 'autumn-assistant-access-token';
function provenanceLabel(value) { return ({ auto_fetched_unverified: '自动读取 · 未人工确认', manual_check_required: '需人工打开 / 摘录', citation_verified: '搜索引用已核对' })[value] || '来源状态未知'; }
const renderResearchListWithProvenance = renderResearchList;
renderResearchList = () => { renderResearchListWithProvenance(); $$('#research-list .research-item').forEach((card, index) => { const badge = document.createElement('span'); badge.className = 'provenance-badge'; badge.textContent = provenanceLabel(app.research[index]?.provenance_status); card.querySelector('.status-badge')?.after(badge); }); };

async function api(url, options = {}) {
  const response = await fetch(url, { headers: { 'Content-Type': 'application/json', ...accessHeaders(), ...(options.headers || {}) }, ...options });
  const data = await response.json();
  if (response.status === 401) throw Error('需要访问口令。');
  if (!response.ok || !data.ok) { const error = Error(data.error || '请求没有完成。'); error.status = response.status; error.payload = data; throw error; }
  return data;
}
async function waitForTask(task, onUpdate = () => {}, allowRetry = true) {
  if (!task?.id) throw Error('服务没有返回有效任务。');
  renderTaskStatus(task);
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const current = (await api(`/api/tasks/${task.id}`)).task;
    renderTaskStatus(current);
    onUpdate(current);
    if (current.status === 'succeeded') return current.result || {};
    if (['failed', 'timed_out', 'abandoned', 'cancelled'].includes(current.status)) {
      if (current.status === 'failed' && allowRetry && current.attempt < current.max_attempts && window.confirm(`任务第 ${current.attempt} 次执行失败：${current.error || '未知错误'}\n是否按原步骤重试？`)) {
        const retried = await api(`/api/tasks/${current.id}/retry`, { method: 'POST', body: '{}' });
        return waitForTask(retried.task, onUpdate, false);
      }
      const error = Error(current.error || (current.status === 'abandoned' ? '应用重启时任务中断，请重新提交。' : (current.status === 'cancelled' ? '任务已取消。' : '后台任务失败。')));
      error.task = current;
      throw error;
    }
    await new Promise(resolve => setTimeout(resolve, 750));
  }
  throw Error('任务等待超时，请稍后到任务状态中重试。');
}
function renderTaskStatus(task) {
  const root = $('#task-status');
  const label = $('#task-status-label');
  const cancel = $('#cancel-task');
  if (!root || !label || !cancel) return;
  if (!task) { root.hidden = true; app.activeTask = null; return; }
  const labels = { queued: '任务排队中', running: '后台执行中', cancel_requested: '正在取消', succeeded: '任务已完成', failed: '任务失败', timed_out: '任务超时', cancelled: '任务已取消', abandoned: '任务因重启中断' };
  root.hidden = false;
  root.className = `task-status ${task.status || ''}`;
  label.textContent = `${labels[task.status] || '后台任务'} · 第 ${task.attempt || 0} 次`;
  cancel.hidden = !['queued', 'running'].includes(task.status);
  cancel.disabled = task.status === 'cancel_requested';
  app.activeTask = task;
}
async function cancelActiveTask() {
  const task = app.activeTask;
  if (!task?.id || !['queued', 'running'].includes(task.status)) return;
  try {
    const data = await api(`/api/tasks/${task.id}/cancel`, { method: 'POST', body: '{}' });
    renderTaskStatus(data.task);
    toast(data.task.status === 'cancelled' ? '任务已取消。' : '已请求取消，当前网络调用可能仍在收尾。');
  } catch (error) { toast(error.message); }
}
function accessHeaders() { const token = sessionStorage.getItem(ACCESS_TOKEN_KEY); return token ? { 'X-App-Token': token } : {}; }
function toast(message) { const box = $('#toast'); box.textContent = message; box.hidden = false; clearTimeout(toast.timer); toast.timer = setTimeout(() => box.hidden = true, 5000); }
function busy(button, isBusy, label) { button.disabled = isBusy; button.textContent = isBusy ? label : button.dataset.label; }
function field(name) { return interviewForm.elements.namedItem(name); }
const SENSITIVE_PATTERNS = [
  ['手机号', /(?:\+?86[-\s]?)?1[3-9]\d{9}/],
  ['邮箱地址', /[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/],
  ['身份证号', /\b\d{17}[\dXx]\b/],
];
function updateSensitiveWarning() {
  const warning = $('#sensitive-warning');
  if (!warning) return;
  const material = ['job_description', 'resume_context', 'transcript', 'personal_notes']
    .map(name => field(name)?.value || '').join('\n');
  const labels = SENSITIVE_PATTERNS.filter(([, pattern]) => pattern.test(material)).map(([label]) => label);
  warning.hidden = !labels.length;
  warning.textContent = labels.length
    ? `可能包含敏感信息：检测到${labels.join('、')}。请发送前自行删减；此提示不代表完整脱敏。`
    : '';
}
const viewTitles = { 'review-view': '面试复盘', 'growth-view': '成长报告', 'research-view': '面经资料库', 'resume-view': '简历库' };
let workspaceReady = false;
let navigationVersion = 0;
function syncWorkspaceUrl(viewId, replace = false) {
  if (!workspaceReady) return;
  const route = viewId === 'review-view' && app.selectedId ? `interview/${encodeURIComponent(app.selectedId)}` : viewId.replace('-view', '');
  if (location.hash !== `#${route}`) history[replace ? 'replaceState' : 'pushState'](null, '', `#${route}`);
}
function setView(viewId) {
  navigationVersion++;
  $$('.view').forEach(view => view.classList.toggle('active', view.id === viewId));
  $$('.nav-button').forEach(button => {
    const active = button.dataset.view === viewId;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  const reviewPage = viewId === 'review-view';
  $('#page-title').textContent = reviewPage
    ? (app.current ? `${app.current.company} · ${app.current.role}` : '新建面试复盘')
    : viewTitles[viewId];
  $('#top-eyebrow').textContent = reviewPage && app.current
    ? [app.current.round_name || '面试档案', app.current.date].filter(Boolean).join(' · ')
    : '秋招工作台';
  syncWorkspaceUrl(viewId);
}
async function openWorkspaceLocation() {
  const route = location.hash.slice(1);
  const interview = /^interview\/([a-zA-Z0-9_-]+)$/.exec(route);
  if (interview) {
    if (app.selectedId === interview[1]) setView('review-view');
    else if (app.interviews.some(item => item.id === interview[1])) await loadInterview(interview[1]);
    else {
      history.replaceState(null, '', '#review');
      resetInterview();
      toast('这场面试已移除，或保存在另一份本地档案中。');
    }
    return;
  }
  const viewId = route + '-view';
  if (!Object.hasOwn(viewTitles, viewId) || viewId === 'review-view') {
    if (route !== 'review') history.replaceState(null, '', '#review');
    if (app.selectedId) resetInterview();
    else setView('review-view');
    return;
  }
  setView(viewId);
  if (viewId === 'growth-view') await refreshGrowthMemory();
}
function interviewPayload() { const data = Object.fromEntries(interviewFields.map(name => [name, field(name).value])); const resume = app.resumes.find(item => item.id === app.resumeId); return { ...data, outcome_source: data.outcome ? 'self_reported' : '', resume_id: app.resumeId, resume_name: resume?.name || app.current?.resume_name || '', jd_analysis: app.jdAnalysis, jd_profile: app.jdAnalysis?.jd_profile || app.current?.jd_profile || null, research_context: app.researchCandidates }; }
function outcomeDisplay(value) { return ({ '': '暂未填写', pending: '等待结果', passed: '已通过（自报）', failed: '未通过（自报）' })[value] || '未识别状态'; }
function renderOutcomeFeedback() { const value = field('outcome')?.value || ''; const status = $('#outcome-feedback-status'); const note = $('#outcome-feedback-note'); if (!status || !note) return; status.textContent = outcomeDisplay(value); status.className = value ? `outcome-${value}` : ''; note.textContent = value ? '这是你主动回填的训练反馈，只用于长期记忆的样本统计，不用于推断录用概率，也不会改变本场 PM 评分。' : '面试结束后可以回来补填。它只作为你的训练反馈，不代表录用结果，也不会改变本场 PM 评分。'; }

function renderInterviewList() {
  const list = $('#interview-list');
  const filter = $('#archive-filter');
  const groups = new Map();
  // Keep the newest interview near the top even when an older archive is edited.
  const byDate = [...app.interviews].sort((a, b) =>
    (b.date || '').localeCompare(a.date || '') || Number(!!a.demo_duplicate) - Number(!!b.demo_duplicate));
  for (const item of byDate) {
    const company = item.company || '未填写公司';
    if (!groups.has(company)) groups.set(company, []);
    groups.get(company).push(item);
  }
  const selectedCompany = groups.has(filter.value) ? filter.value : '';
  filter.replaceChildren(new Option('全部公司', ''));
  for (const [company, items] of groups) filter.add(new Option(`${company}（${items.length}）`, company));
  filter.value = selectedCompany;
  $('#archive-filter-wrap').hidden = groups.size < 2;
  $('#interview-total').textContent = selectedCompany ? `${groups.get(selectedCompany).length} / ${app.interviews.length}` : app.interviews.length;
  list.replaceChildren();
  if (!groups.size) {
    const empty = document.createElement('p');
    empty.className = 'empty-copy';
    empty.textContent = '还没有面试档案。';
    list.append(empty);
  }
  for (const [company, items] of groups) {
    if (selectedCompany && company !== selectedCompany) continue;
    const heading = document.createElement('p');
    heading.className = 'archive-company-heading';
    heading.textContent = company;
    list.append(heading);
    for (const item of items) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'interview-item';
      if (item.id === app.selectedId) {
        button.classList.add('active');
        button.setAttribute('aria-current', 'true');
      }
      const title = document.createElement('strong');
      title.className = 'archive-title';
      title.textContent = [item.role, item.round_name].filter(Boolean).join(' · ') || '面试档案';
      const date = document.createElement('span');
      date.className = 'archive-date';
      const status = item.demo_duplicate ? '示例副本' : item.review_stale ? '转写已改，待复盘' : item.has_review ? '已复盘' : '待复盘';
      date.textContent = `${item.date || '未填日期'} · ${status}`;
      button.setAttribute('aria-label', `${company} · ${title.textContent} · ${date.textContent}`);
      button.append(title, date);
      button.onclick = () => loadInterview(item.id);
      list.append(button);
    }
  }
}
function renderMetrics() {
  const independent = app.interviews.filter(item => !item.demo_duplicate);
  $('#metric-total').textContent = app.interviews.length;
  $('#metric-actions').textContent = independent.reduce((sum, item) => sum + item.open_actions, 0);
  $('#metric-reviews').textContent = independent.filter(item => item.has_review && !item.review_stale).length;
  const usable = app.research.filter(item => item.status === 'approved').length;
  $('#metric-research').textContent = usable;
  $('#research-nav-count').textContent = usable;
}
async function refreshInterviews() { app.interviews = (await api('/api/interviews')).interviews; renderInterviewList(); renderMetrics(); }
async function refreshResumes() { app.resumes = (await api('/api/resumes')).resumes; const select = $('#resume-select'); const old = app.resumeId; select.replaceChildren(new Option('暂不关联简历', '')); app.resumes.forEach(item => select.add(new Option(`${item.name}${item.target_role ? ' · ' + item.target_role : ''}`, item.id))); select.value = old; renderResumeList(); }
async function refreshResearch() { const data = await api('/api/research'); app.research = data.research; $('#research-total').textContent = data.stats.total; $('#research-usable').textContent = data.stats.usable; $('#research-review').textContent = data.stats.needs_review; renderResearchList(); renderMetrics(); }

const validationLabels = {
  supported: '可比能力分上升', recurring: '同一缺口再现', inconclusive: '改善尚未确认', pending: '等待后续原话',
};
function validationScoreChange(value) {
  return value.delta == null ? '' : `能力分 ${value.before_score} → ${value.after_score}（${value.delta > 0 ? '+' : ''}${value.delta}）`;
}
function renderValidationHint(record = app.current) { const root = $('#validation-hint'); if (!root) return; const action = record?.review?.action_plan?.find(item => item.is_primary) || record?.review?.action_plan?.[0]; root.hidden = !action || Boolean(record?.review_stale); root.textContent = action ? `训练行动：${action.action} · 验证状态：${validationLabels[action.validation?.status] || '等待后续原话'}` : ''; }
function resetInterview() { app.selectedId = null; app.current = null; app.resumeId = ''; app.jdAnalysis = null; app.researchCandidates = []; app.selectedAudio = null; app.noteQuestions = []; renderNoteQuestions([]); interviewFields.forEach(name => field(name).value = name === 'status' ? '待复盘' : ''); $('#resume-select').value = ''; $('#resume-preview').textContent = '选择一份简历；保存面试时会记录当时的内容快照。'; $('#jd-analysis').hidden = true; $('#jd-research-handoff').hidden = true; $('#audio-state').textContent = '尚未选择录音'; $('#consent-check').checked = false; $('#delete-interview').hidden = true; $('#page-title').textContent = '新建一场面试复盘'; renderValidationHint(null); renderOutcomeFeedback(); updateSensitiveWarning(); setSaveState('未保存'); setReviewState('等待资料'); renderReview(null); renderInterviewList(); setView('review-view'); }
function setSaveState(text, kind = '') { $('#save-state').textContent = text; $('#save-state').className = `save-state ${kind}`; }
function setReviewState(text, kind = '') { $('#review-state').textContent = text; $('#review-state').className = `review-state ${kind}`; }
function legacyTranscript(record) { const transcript = String(record?.transcript || '').trim(); const notes = String(record?.personal_notes || '').trim(); if (!notes || transcript.includes(notes)) return transcript; return transcript ? `${transcript}\n\n【面后补充复盘】\n${notes}` : `【面后补充复盘】\n${notes}`; }
function fillInterview(record) { interviewFields.forEach(name => field(name).value = name === 'transcript' ? legacyTranscript(record) : (record?.[name] || '')); app.resumeId = record?.resume_id || ''; app.researchCandidates = record?.research_context || []; $('#resume-select').value = app.resumeId; $('#delete-interview').hidden = !record?.id; app.jdAnalysis = record?.jd_analysis || (record?.jd_profile ? { role_title: record.role, jd_profile: record.jd_profile } : null); if (app.jdAnalysis && record?.jd_profile) app.jdAnalysis.jd_profile = record.jd_profile; renderValidationHint(record); renderOutcomeFeedback(); updateSensitiveWarning(); renderJd(); renderJdResearch({ candidates: app.researchCandidates, search_meta: app.researchCandidates.length ? { result_count: app.researchCandidates.length, platform_label: '已保存线索' } : null }); $('#resume-preview').textContent = record?.resume_name ? `已关联：${record.resume_name}。此场面试已保存当时的简历快照。` : '暂未关联简历。'; }
async function loadInterview(id) {
  const version = ++navigationVersion;
  try {
    const record = (await api(`/api/interviews/${encodeURIComponent(id)}`)).interview;
    if (version !== navigationVersion) return;
    app.current = record;
    app.selectedId = id;
    const filter = $('#archive-filter');
    if (filter.value && filter.value !== record.company) filter.value = '';
    fillInterview(record);
    setSaveState('已保存', 'saved');
    setReviewState(record.review_stale ? '转写已改，待复盘' : record.review ? '已生成' : '等待复盘', record.review && !record.review_stale ? 'ready' : '');
    renderReview(record.review);
    renderInterviewList();
    setView('review-view');
  } catch (error) { if (version === navigationVersion) toast(error.message); }
}
async function saveInterview() {
  const button = $('#save-button');
  const selectedId = app.selectedId;
  const payload = interviewPayload();
  busy(button, true, '正在保存...');
  try {
    const data = await api(selectedId ? `/api/interviews/${selectedId}` : '/api/interviews', {
      method: selectedId ? 'PUT' : 'POST',
      body: JSON.stringify(payload),
    });
    const record = data.interview;
    if (app.selectedId === selectedId) {
      const showPrevious = record.review_stale &&
        (!app.current?.review_stale || record.transcript !== app.current?.transcript);
      app.selectedId = record.id;
      app.current = record;
      const filter = $('#archive-filter');
      if (filter.value && filter.value !== record.company) filter.value = '';
      if (showPrevious) {
        setReviewState('转写已改，待复盘');
        renderValidationHint(record);
        renderReview(record.review);
      }
      if ($('#review-view').classList.contains('active')) {
        syncWorkspaceUrl('review-view', !selectedId);
        setView('review-view');
      }
      setSaveState('已保存', 'saved');
    }
    await refreshInterviews();
    return record;
  } finally {
    busy(button, false, '');
  }
}

function reviewSection(title) { const section = document.createElement('section'); section.className = 'review-section'; const heading = document.createElement('h4'); heading.textContent = title; section.append(heading); return section; }
function renderCoachItems(root, title, items, detailKey) { if (!items?.length) return; const section = reviewSection(title); const grid = document.createElement('div'); grid.className = 'coach-grid'; items.forEach(item => { const card = document.createElement('article'); card.className = 'coach-item'; card.innerHTML = '<strong></strong><p class="evidence"></p><p class="detail"></p>'; card.querySelector('strong').textContent = item.title || '观察项'; card.querySelector('.evidence').textContent = `证据：${item.evidence || '未提供'}`; card.querySelector('.detail').textContent = item[detailKey] || ''; grid.append(card); }); section.append(grid); root.append(section); }
function renderScoreSummary(review) {
  const summary = review.score_summary || {};
  const quality = review.review_quality || {};
  const card = document.createElement('section');
  card.className = 'score-summary';
  card.innerHTML = '<div class="score-summary-main"><span class="eyebrow">COACHING SIGNAL</span><strong></strong><span></span></div><div class="score-summary-stats"><div><span>证据覆盖</span><strong></strong></div><div><span>诊断置信度</span><strong></strong></div><div><span>训练阶段</span><strong></strong></div></div><p class="score-summary-note"></p><p class="score-summary-outcome"></p><p class="score-summary-provenance"></p>';
  card.querySelector('.score-summary-main strong').textContent = summary.coach_score != null ? `${summary.coach_score}/100` : '待生成';
  card.querySelector('.score-summary-main span:last-child').textContent = summary.training_band || '训练信号';
  card.querySelector('.score-summary-stats div:nth-child(1) strong').textContent = `${Math.round((quality.evidence_coverage || 0) * 100)}%`;
  card.querySelector('.score-summary-stats div:nth-child(2) strong').textContent = quality.confidence || '未知';
  card.querySelector('.score-summary-stats div:nth-child(3) strong').textContent = summary.priority_skills?.length ? `优先补强 ${summary.priority_skills.length} 项` : '暂无优先项';
  card.querySelector('.score-summary-note').textContent = quality.data_quality || '评分仅用于训练优先级，不代表录用判断。';
  card.querySelector('.score-summary-outcome').textContent = `本场结果反馈：${outcomeDisplay(field('outcome')?.value || app.current?.outcome || '')} · 仅作为自报训练反馈`;
  const scoredBy = review.scored_by || {};
  card.querySelector('.score-summary-provenance').textContent = `评分记录：${scoredBy.provider || '历史未知'} / ${scoredBy.model || '模型未知'} · Prompt ${scoredBy.prompt_version || '历史未知'} · ${scoredBy.scored_at || '时间未知'}`;
  return card;
}

function renderShortTermMemory(review) {
  const section = reviewSection('本场短期记忆');
  const card = document.createElement('div'); card.className = 'memory-callout';
  const summary = review.score_summary || {};
  card.innerHTML = '<strong></strong><p></p><span></span>';
  card.querySelector('strong').textContent = summary.priority_skills?.length ? `优先训练：${summary.priority_skills.join('、')}` : '本场训练重点';
  card.querySelector('p').textContent = review.follow_up || '把本场证据转成下一次可验收的练习。';
  card.querySelector('span').textContent = `保留 ${review.action_plan?.length || 0} 个行动 · 评分只表示训练优先级，不代表录用判断`;
  section.append(card); return section;
}

function renderSkillCard(skill) {
  const card = document.createElement('article');
  card.className = 'skill-score';
  card.innerHTML = '<div class="skill-score-head"><div><strong></strong><small></small></div><span></span></div><p class="evidence"></p><p class="skill-diagnosis-copy"></p><div class="evidence-profile"></div><details><summary>展开评分依据</summary><div class="dimension-list"></div><div class="skill-gap-list"></div><div class="practice-plan"></div></details>';
  card.querySelector('.skill-score-head strong').textContent = skill.skill_name || skill.skill_id || 'PM 能力';
  card.querySelector('.skill-score-head small').textContent = `${skill.confidence || '未知'} 置信度 · 覆盖 ${Math.round((skill.evidence_coverage || 0) * 100)}%`;
  card.querySelector('.skill-score-head > span').textContent = skill.score == null ? '未评分' : `${skill.score}/5`;
  card.querySelector('.evidence').textContent = `证据：${skill.evidence || '未提供'}`;
  card.querySelector('.skill-diagnosis-copy').textContent = skill.diagnosis || '暂无诊断。';
  const profileLabels = { specificity: '具体性', ownership: '个人归因', causality: '因果验证', result_quality: '结果质量', reflection: '复盘迁移', probe_resilience: '追问韧性' };
  card.querySelector('.evidence-profile').textContent = `证据剖面：${Object.entries(profileLabels).map(([key, label]) => `${label} ${skill.evidence_profile?.[key] ?? 0}/3`).join(' · ')}`;
  const dimensions = card.querySelector('.dimension-list');
  (skill.dimensions || []).forEach(dimension => {
    const row = document.createElement('div');
    row.className = 'dimension-row';
    row.innerHTML = '<div><strong></strong><span></span></div><p></p><small></small>';
    row.querySelector('strong').textContent = dimension.label || dimension.id;
    row.querySelector('span').textContent = dimension.score == null ? '未展示' : `${dimension.score}/5`;
    row.querySelector('p').textContent = `状态：${dimension.status || 'unknown'} · ${dimension.rationale || ''}`;
    row.querySelector('small').textContent = `证据：${dimension.evidence || '未提供'}`;
    dimensions.append(row);
  });
  const gaps = card.querySelector('.skill-gap-list');
  (skill.gaps || []).forEach(gap => {
    const item = document.createElement('p');
    item.textContent = `缺口 ${gap.severity || 'medium'}：${gap.impact || gap.gap_id} · 证据：${gap.evidence || '未提供'}`;
    gaps.append(item);
  });
  const plan = skill.practice_plan || {};
  if (plan.action || plan.prompt || plan.success_criteria?.length) {
    const practice = card.querySelector('.practice-plan');
    practice.innerHTML = '<strong>下一步训练</strong><p></p><ul></ul><small></small>';
    practice.querySelector('p').textContent = plan.prompt ? `${plan.action || '训练'}：${plan.prompt}` : (plan.action || skill.next_practice || '补充一轮练习');
    (plan.success_criteria || []).forEach(item => { const li = document.createElement('li'); li.textContent = item; practice.querySelector('ul').append(li); });
    practice.querySelector('small').textContent = plan.follow_up_question ? `下一条追问：${plan.follow_up_question}` : '';
  }
  return card;
}

function renderJdCoverage(review) {
  if (!review.jd_coverage?.length) return null;
  const section = reviewSection('JD 要求覆盖');
  const list = document.createElement('div'); list.className = 'jd-coverage-list';
  const labels = { not_asked: '本场未问到', covered: '已有覆盖', partial: '部分覆盖', contradicted: '回答存在冲突' };
  review.jd_coverage.forEach(item => {
    const row = document.createElement('article'); row.className = `jd-coverage-item coverage-${item.status || 'not_asked'}`;
    row.innerHTML = '<div><strong></strong><span></span></div><p></p><small></small>';
    row.querySelector('strong').textContent = item.requirement || item.skill_id;
    row.querySelector('span').textContent = labels[item.status] || item.status || '未判断';
    row.querySelector('p').textContent = item.rationale || '暂无补充说明。';
    row.querySelector('small').textContent = `证据：${item.evidence || '本场没有可核对原文'} · ${item.evidence_status || 'missing'}`;
    list.append(row);
  });
  section.append(list); return section;
}

function renderReview(review) {
  const root = $('#review-content'); root.replaceChildren(); root.hidden = !review; $('#review-empty').hidden = !!review; if (!review) return;
  root.append(renderScoreSummary(review));
  root.append(renderShortTermMemory(review));
  const summary = document.createElement('div'); summary.className = 'review-summary'; summary.textContent = review.summary || ''; root.append(summary);
  renderCoachItems(root, '表现亮点', review.strengths, 'why_it_worked'); renderCoachItems(root, '需要补强', review.gaps, 'improvement');
  const coverage = renderJdCoverage(review); if (coverage) root.append(coverage);
  if (review.skill_diagnosis?.length) { const section = reviewSection('PM 能力诊断'); const grid = document.createElement('div'); grid.className = 'skill-score-grid'; review.skill_diagnosis.forEach(skill => grid.append(renderSkillCard(skill))); section.append(grid); root.append(section); }
  if (review.questions?.length) {
    const section = reviewSection('逐题复盘');
    const list = document.createElement('div');
    list.className = 'question-list';
    review.questions.forEach(question => list.append(renderQuestion(question)));
    section.append(list);
    root.append(section);
  }
  if (review.unmatched_practice?.length) {
    const section = reviewSection('旧版练习记录');
    review.unmatched_practice.forEach(item => {
      const heading = document.createElement('strong');
      heading.textContent = item.question || item.action || '历史练习';
      section.append(heading);
      appendAttempts(section, item.attempts);
      if (item.acceptance_note) {
        const note = document.createElement('p');
        note.textContent = item.acceptance_note;
        section.append(note);
      }
    });
    root.append(section);
  }
  if (review.action_plan?.length) { const section = reviewSection('下一步行动'); const list = document.createElement('div'); list.className = 'action-list'; review.action_plan.forEach(action => { const row = document.createElement('label'); row.className = `action-item ${action.done ? 'done' : ''} ${action.is_primary ? 'primary-action' : ''}`; row.innerHTML = '<input type="checkbox" /><div><strong></strong><span></span></div><b></b>'; const checkbox = row.querySelector('input'); checkbox.checked = !!action.done; checkbox.onchange = () => toggleAction(action.id, checkbox.checked); row.querySelector('strong').textContent = `${action.is_primary ? '主要训练 · ' : ''}${action.action}`; row.querySelector('span').textContent = action.reason; row.querySelector('b').textContent = action.priority || '中'; list.append(row); }); section.append(list); root.append(section); }
  if (review.follow_up) { const section = reviewSection('后续建议'); const text = document.createElement('div'); text.className = 'follow-up'; text.textContent = review.follow_up; section.append(text); root.append(section); }
}

function appendAttempts(parent, attempts) {
  (attempts || []).forEach(attempt => {
    const line = document.createElement('p');
    line.textContent = [attempt.advice, attempt.response || attempt].filter(Boolean).join(' · ');
    parent.append(line);
  });
}

function renderQuestion(question) {
  const card = document.createElement('article');
  card.className = 'question-item';
  card.dataset.questionId = question.question_id || '';
  card.innerHTML = '<div class="question-top"><strong></strong><span class="score"></span></div><p class="answer"></p><p class="evidence"></p><p class="assessment"></p><p class="question-meta"></p><p class="next"></p>';
  card.querySelector('strong').textContent = question.question;
  card.querySelector('.score').textContent = question.score == null ? '' : `${question.score}/5`;
  card.querySelector('.answer').textContent = question.answer_summary || '';
  const source = question.evidence_source;
  card.querySelector('.evidence').textContent = source ? `候选人 · 转写第 ${source.line} 行：${source.quote}` : (question.evidence || '');
  card.querySelector('.assessment').textContent = question.assessment || '';
  const evidenceLabel = source ? '已核验' : question.evidence_quality === 'missing' ? '缺少原话' : '未核验';
  card.querySelector('.question-meta').textContent = [evidenceLabel, ...(question.skills || [])].join(' · ');
  card.querySelector('.next').textContent = question.next_practice || '';
  appendQuestionPractice(card, app.selectedId, question);
  return card;
}

function appendQuestionPractice(parent, interviewId, question) {
  const history = document.createElement('div');
  history.dataset.practiceInterview = interviewId || '';
  history.dataset.practiceQuestion = question.question_id || '';
  appendAttempts(history, question.attempts);
  parent.append(history);
  if (!interviewId || !question.question_id || !question.advice_id) return;

  const answer = document.createElement('textarea');
  answer.rows = 2;
  answer.maxLength = 4000;
  answer.placeholder = '写下这道题的新回答';
  answer.setAttribute('aria-label', `试答 · ${question.question}`);
  const save = document.createElement('button');
  save.type = 'button';
  save.className = 'secondary-button compact-button';
  save.textContent = save.dataset.label = '保存本题试答';
  save.onclick = async () => {
    const response = answer.value;
    if (!response.trim()) { toast('请先填写试答。'); return; }
    busy(save, true, '保存中...');
    try {
      const {interview} = await api(`/api/interviews/${encodeURIComponent(interviewId)}/questions/${encodeURIComponent(question.question_id)}/attempts`, {
        method: 'POST', body: JSON.stringify({ advice_id: question.advice_id, response }),
      });
      if (app.selectedId === interviewId) app.current = interview;
      const updated = interview.review.questions.find(item => item.question_id === question.question_id);
      if (updated) {
        $$('[data-practice-question]').forEach(view => {
          if (view.dataset.practiceInterview !== interviewId || view.dataset.practiceQuestion !== question.question_id) return;
          view.replaceChildren();
          appendAttempts(view, updated.attempts);
        });
      }
      if (answer.value === response) answer.value = '';
      toast('试答已保存到这道原题。');
    } catch (error) { toast(error.message); } finally { busy(save, false, ''); }
  };
  parent.append(answer, save);
}

function enhanceActionItems(review) {
  $$('#review-content .action-item').forEach((row, index) => {
    const action = review.action_plan?.[index];
    if (!action) return;
    const content = row.querySelector('div');
    if (!content || content.querySelector('.action-verification')) return;
    const verification = document.createElement('div');
    verification.className = 'action-verification';
    const criteria = document.createElement('small');
    criteria.textContent = action.success_criteria?.length ? `验收标准：${action.success_criteria.join('；')}` : '验收标准：完成后补充下一场验证。';
    const nextValidation = document.createElement('small');
    nextValidation.textContent = action.next_validation ? `下一场验证：${action.next_validation}` : '下一场验证：尚未填写。';
    const validation = action.validation || {};
    const validationBadge = document.createElement('span');
    validationBadge.className = `validation-badge validation-${validation.status || 'pending'}`;
    validationBadge.textContent = `验证 · ${validationLabels[validation.status] || '等待后续原话'}`;
    const validationDetail = document.createElement('small');
    validationDetail.textContent = validation.interview_id
      ? `自动匹配：${validation.match_reason || '已找到后续面试'}${validationScoreChange(validation) ? ` · ${validationScoreChange(validation)}` : ''}${validation.evidence ? ` · 证据：${validation.evidence}` : ''}`
      : (validation.match_reason || '完成下一场兼容面试后自动验证。');
    const select = document.createElement('select');
    select.innerHTML = '<option value="pending">待验收</option><option value="passed">已通过</option><option value="needs_retry">需重练</option>';
    select.value = action.acceptance_status || 'pending';
    const note = document.createElement('input');
    note.type = 'text'; note.maxLength = 800; note.placeholder = '验收备注（可选）'; note.value = action.acceptance_note || '';
    const sync = () => toggleAction(action.id, row.querySelector('input').checked, select.value, note.value);
    row.querySelector('input').onchange = sync;
    select.onchange = sync;
    note.onchange = sync;
    const progress = action.training_progress || {};
    const progressLabel = document.createElement('small');
    progressLabel.className = 'training-progress';
    progressLabel.textContent = `训练闭环：${progress.pre_test ? '前测' : '前测待做'} · ${progress.rewrite ? '重写' : '重写待做'} · ${progress.post_test ? '后测' : '后测待做'}${progress.attempt_count ? ` · ${progress.attempt_count} 次记录` : ''}`;
    const attempts = document.createElement('div');
    attempts.className = 'training-attempts';
    (action.attempts || []).slice(-3).forEach(attempt => {
      const item = document.createElement('small');
      item.textContent = `${({ pre_test: '前测', rewrite: '重写', post_test: '后测' })[attempt.phase] || attempt.phase}：${attempt.response}`;
      attempts.append(item);
    });
    const phase = document.createElement('select');
    phase.innerHTML = '<option value="pre_test">记录前测</option><option value="rewrite">记录重写</option><option value="post_test">记录后测</option>';
    const response = document.createElement('textarea');
    response.rows = 2; response.maxLength = 4000; response.placeholder = '填写本阶段的回答，再保存训练记录';
    const addAttempt = document.createElement('button');
    addAttempt.type = 'button'; addAttempt.className = 'secondary-button compact-button'; addAttempt.textContent = '保存训练记录';
    addAttempt.onclick = () => recordTrainingAttempt(action.id, phase.value, response.value, addAttempt);
    const completion = document.createElement('small');
    completion.textContent = action.completed_at ? `完成时间：${action.completed_at}` : '完成时间：尚未完成';
    verification.append(criteria, nextValidation, validationBadge, validationDetail, progressLabel, attempts, completion, select, note, phase, response, addAttempt);
    content.append(verification);
  });
}
const renderReviewWithActions = renderReview;
renderReview = review => {
  renderReviewWithActions(review);
  if (!review) return;
  enhanceActionItems(review);
  if (app.current?.review_stale) {
    const root = $('#review-content');
    const history = document.createElement('details');
    const label = document.createElement('summary');
    label.textContent = '查看上次复盘与试答';
    history.append(label, ...Array.from(root.children));
    const notice = document.createElement('p');
    notice.className = 'body-copy';
    notice.textContent = '转写已修改。请用当前材料重新生成复盘，完成后这场面试会重新计入成长报告。';
    root.replaceChildren(notice, history);
  }
};
async function toggleAction(id, done, acceptanceStatus = 'pending', acceptanceNote = '') { const action = app.current?.review?.action_plan?.find(item => item.id === id); if (acceptanceStatus === 'passed' && !action?.training_progress?.post_test) { toast('请先完成前测、重写和后测，再标记训练为已通过。'); renderReview(app.current.review); return; } try { app.current = (await api(`/api/interviews/${app.selectedId}/actions/${id}`, { method: 'PATCH', body: JSON.stringify({ done, acceptance_status: acceptanceStatus, acceptance_note: acceptanceNote }) })).interview; renderReview(app.current.review); await refreshInterviews(); } catch (error) { toast(error.message); } }
async function recordTrainingAttempt(actionId, phase, response, button) { if (!response.trim()) { toast('请先填写这一阶段的回答。'); return; } busy(button, true, '保存中...'); try { app.current = (await api(`/api/interviews/${app.selectedId}/actions/${actionId}/attempts`, { method: 'POST', body: JSON.stringify({ phase, response }) })).interview; renderReview(app.current.review); await refreshInterviews(); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function deleteInterview() { if (!app.selectedId || !window.confirm('删除后会同时移除这场复盘及其长期记忆来源，确定继续吗？')) return; try { await api(`/api/interviews/${app.selectedId}`, { method: 'DELETE' }); toast('已删除这场记录，长期记忆会在下次读取时重新计算。'); resetInterview(); await refreshInterviews(); await refreshGrowthMemory(); } catch (error) { toast(error.message); } }
function renderJd() { const root = $('#jd-analysis'); root.replaceChildren(); if (!app.jdAnalysis) { root.hidden = true; return; } root.hidden = false; const title = document.createElement('strong'); title.textContent = app.jdAnalysis.role_title || '岗位画像'; root.append(title); [['职责', 'responsibilities'], ['要求', 'requirements'], ['关键词', 'keywords'], ['可能追问', 'interview_focus'], ['搜索主题', 'search_topics']].forEach(([label, key]) => { if (!app.jdAnalysis[key]?.length) return; const group = document.createElement('div'); group.innerHTML = '<span></span><ul></ul>'; group.querySelector('span').textContent = label; app.jdAnalysis[key].forEach(item => { const li = document.createElement('li'); li.textContent = item; group.querySelector('ul').append(li); }); root.append(group); }); const profile = app.jdAnalysis.jd_profile; if (profile?.core_capabilities?.length) { const group = document.createElement('div'); group.innerHTML = '<span></span><ul></ul>'; group.querySelector('span').textContent = '核心能力'; profile.core_capabilities.forEach(item => { const li = document.createElement('li'); li.textContent = `${item.skill_id} · ${item.importance === 'must_have' ? '重点' : '相关'} · ${(item.evidence_expected || []).join('、')}`; group.querySelector('ul').append(li); }); root.append(group); } }
function renderJdResearch(data) { const root = $('#jd-research-handoff'); if (!root) return; const candidates = data?.candidates || []; root.hidden = !candidates.length; if (!candidates.length) return; root.querySelector('strong').textContent = `已按 JD 自动发现 ${candidates.length} 条面经线索`; root.querySelector('span').textContent = 'Agent 已自动规划查询、读取公开页面并由后端收录；自动读取结果仍需来源确认后才可作为证据。'; }
async function autoSearchFromJd(raw, analysis) { const topic = [...(analysis.search_topics || []), ...(analysis.search_synonyms || []), ...(analysis.interview_focus || []), ...(analysis.keywords || [])].slice(0, 10).join(' '); const payload = { company: field('company').value, role: field('role').value || analysis.role_title || '产品经理', round_name: field('round_name').value, topic, job_description: raw, jd_analysis: analysis, platform: $('#discover-platform')?.value || 'all', async: true }; const accepted = await api('/api/research/agent', { method: 'POST', body: JSON.stringify(payload) }); const data = await waitForTask(accepted.task, task => { if (task.status === 'queued') renderSearchMeta({ platform_label: '后台排队中', result_count: 0 }); if (task.status === 'running') renderSearchMeta({ platform_label: 'Agent 调研中', result_count: 0 }); }); app.researchCandidates = data.persisted || data.collected || []; renderSearchMeta(data.search_meta); renderAgentTrace(data.trace, data.stop_reason, data.found_enough); renderJdResearch({ ...data, candidates: app.researchCandidates }); renderDiscovery(app.researchCandidates); await refreshResearch(); }
async function extractJd() { const raw = field('job_description').value.trim(); if (raw.length < 30) { toast('请先粘贴一段足够完整的 JD。'); return; } const button = $('#extract-jd'); busy(button, true, '正在解析并搜索...'); try { app.jdAnalysis = (await api('/api/extract-jd', { method: 'POST', body: JSON.stringify({ job_description: raw }) })).analysis; if (!field('role').value && app.jdAnalysis.role_title) field('role').value = app.jdAnalysis.role_title; renderJd(); setSaveState('JD 已解析'); try { await autoSearchFromJd(raw, app.jdAnalysis); toast('已按 JD 自动识别并收录面经候选；问题生成会引用这些线索。'); } catch (error) { renderJdResearch({ candidates: [] }); toast(`JD 已解析，但自动搜索未完成：${error.message}`); } } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function transcribe() { if (!app.selectedAudio) { toast('请先选择一段录音。'); return; } if (!$('#consent-check').checked) { toast('转写前，请确认你有权使用这段录音。'); return; } const button = $('#transcribe-audio'); const data = new FormData(); data.append('audio', app.selectedAudio); data.append('consent', 'true'); data.append('async', 'true'); busy(button, true, '正在提交转写任务...'); $('#audio-state').textContent = '正在上传，后台转写时间取决于录音长度...'; try { const response = await fetch('/api/transcribe', { method: 'POST', body: data, headers: accessHeaders() }); const result = await response.json(); if (!response.ok || !result.ok) throw Error(result.error || '转写失败'); const output = await waitForTask(result.task, task => { $('#audio-state').textContent = task.status === 'queued' ? `转写任务排队中 · 第 ${task.attempt || 0} 次` : `正在转写音频 · 第 ${task.attempt || 1} 次`; }); const transcription = output.transcription; field('transcript').value = transcription.transcript; updateSensitiveWarning(); $('#audio-state').textContent = `已转写${transcription.language ? ' · ' + transcription.language : ''}${transcription.notes ? ' · ' + transcription.notes : ''}`; setSaveState('有未保存修改'); } catch (error) { $('#audio-state').textContent = '转写失败'; toast(error.message); } finally { busy(button, false, ''); } }
async function reviewInterview() {
  if (!$('#consent-check').checked) {
    toast('生成复盘前，请确认你有权使用这份面试材料。');
    return;
  }
  const button = $('#review-button');
  let targetId = app.selectedId;
  busy(button, true, '正在生成复盘...');
  setReviewState('正在分析证据', 'running');
  try {
    const record = await saveInterview();
    targetId = record.id;
    const accepted = await api(`/api/interviews/${targetId}/review`, { method: 'POST', body: JSON.stringify({ async: true }) });
    const result = await waitForTask(accepted.task, task => {
      if (app.selectedId === targetId) setReviewState(task.status === 'queued' ? '排队中' : '正在分析证据', 'running');
    });
    if (app.selectedId === targetId && app.current?.transcript === result.interview.transcript) {
      // The response updates the review. The user may still be editing the form.
      app.current = result.interview;
      renderValidationHint(app.current);
      renderReview(app.current.review);
      setReviewState(field('transcript').value.trim() === legacyTranscript(app.current)
        ? '已生成' : '已复盘上次保存的转写，当前编辑尚未保存', 'ready');
    }
    await refreshInterviews();
  } catch (error) {
    if (app.selectedId === targetId) setReviewState(app.current?.review_stale ? '转写已改，待复盘' : '生成失败');
    toast(error.message);
  } finally {
    busy(button, false, '');
  }
}

const NOTE_TYPE_CLASS = { '命中': 'hit', '补刀': 'gap', '通用': 'common' };
async function ensureJdResearchForQuestions() { const raw = field('job_description').value.trim(); if (raw.length < 30) return; if (!app.jdAnalysis) { await extractJd(); return; } if (!app.researchCandidates.length) await autoSearchFromJd(raw, app.jdAnalysis); }
async function generateNoteQuestions() { const button = $('#note-questions'); busy(button, true, '正在出题...'); try { await ensureJdResearchForQuestions(); const payload = { company: field('company').value, role: field('role').value, job_description: field('job_description').value, resume_context: field('resume_context').value, jd_analysis: app.jdAnalysis, research_context: app.researchCandidates, interview_id: app.selectedId || '' }; const data = await api('/api/note-questions', { method: 'POST', body: JSON.stringify(payload) }); app.noteQuestions = data.questions || []; renderNoteQuestions(app.noteQuestions, data.research_meta); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
function renderNoteQuestions(questions, researchMeta = null) { const panel = $('#note-questions-panel'); panel.replaceChildren(); panel.hidden = !questions.length; if (!questions.length) return; const meta = document.createElement('p'); meta.className = 'note-research-meta'; const count = Number(researchMeta?.provided_count || 0); const approved = Number(researchMeta?.approved_count || 0); meta.textContent = count ? `研究上下文：已参考 ${count} 条公开线索，其中 ${approved} 条人工确认可引用。${researchMeta?.note || '公开线索只影响追问方向，不进入本场表现证据。'}` : (researchMeta?.note || '未获取到公开研究线索，本次问题仅基于 JD 与简历。'); panel.append(meta); const skillLabels = { product_sense: '产品判断', story_ownership: '项目主导力', metrics_experiment: '指标与实验', execution_collaboration: '推进与协作', structured_communication: '结构化表达', business_context: '业务与岗位理解' }; questions.forEach(q => { const card = document.createElement('article'); card.className = 'note-question'; card.dataset.id = q.id; card.innerHTML = '<div class="note-question-head"><span class="note-badge"></span><span class="note-question-skill"></span><strong></strong></div><p class="note-why"></p><textarea rows="2" placeholder="趁记忆新鲜，简短记下..."></textarea>'; const badge = card.querySelector('.note-badge'); badge.textContent = q.type || '问题'; badge.classList.add(NOTE_TYPE_CLASS[q.type] || 'common'); card.querySelector('.note-question-skill').textContent = q.skill_id ? `能力：${skillLabels[q.skill_id] || q.skill_id}` : ''; card.querySelector('strong').textContent = q.question; const basis = q.research_basis?.length ? ` · 公开线索：${q.research_basis.join('、')}` : ''; card.querySelector('.note-why').textContent = q.why_asked ? `为什么问：${q.why_asked}${basis}` : basis; panel.append(card); }); const actions = document.createElement('div'); actions.className = 'note-questions-actions'; const merge = document.createElement('button'); merge.type = 'button'; merge.className = 'secondary-button compact-button'; merge.textContent = '把问答整理进转写'; merge.onclick = collectNoteAnswersIntoTranscript; actions.append(merge); panel.append(actions); }
function collectNoteAnswersIntoTranscript() { const blocks = []; $$('#note-questions-panel .note-question').forEach(card => { const answer = card.querySelector('textarea').value.trim(); if (!answer) return; const question = card.querySelector('strong').textContent; blocks.push(`Q: ${question}\nA: ${answer}`); }); if (!blocks.length) { toast('先填写至少一个回答，再并入转写。'); return; } const transcript = field('transcript'); const addition = `【面后速记】\n${blocks.join('\n\n')}`; transcript.value = transcript.value.trim() ? `${transcript.value.trim()}\n\n${addition}` : addition; updateSensitiveWarning(); setSaveState('有未保存修改'); toast('已并入转写，可继续补充或生成复盘。'); }


function renderResumeList() { const list = $('#resume-list'); list.replaceChildren(); if (!app.resumes.length) { list.innerHTML = '<p class="empty-copy">还没有简历版本。</p>'; return; } app.resumes.forEach(item => { const button = document.createElement('button'); button.type = 'button'; button.className = `interview-item ${item.id === app.editingResumeId ? 'active' : ''}`; button.innerHTML = '<strong></strong><span></span>'; button.querySelector('strong').textContent = item.name; button.querySelector('span').textContent = item.target_role || '未填写目标岗位'; button.onclick = () => loadResume(item.id); list.append(button); }); }
function resetResume() { app.editingResumeId = null; app.selectedResumeFile = null; ['resume-name', 'resume-target', 'resume-content'].forEach(id => $(`#${id}`).value = ''); $('#resume-file').value = ''; $('#resume-file-consent').checked = false; $('#resume-file-state').textContent = '尚未选择文件'; renderResumeList(); }
async function loadResume(id) { try { const resume = (await api(`/api/resumes/${id}`)).resume; app.editingResumeId = id; $('#resume-name').value = resume.name; $('#resume-target').value = resume.target_role; $('#resume-content').value = resume.content; renderResumeList(); setView('resume-view'); } catch (error) { toast(error.message); } }
async function saveResume() { const button = $('#save-resume'); busy(button, true, '正在保存...'); try { const payload = { name: $('#resume-name').value, target_role: $('#resume-target').value, content: $('#resume-content').value }; const data = app.editingResumeId ? await api(`/api/resumes/${app.editingResumeId}`, { method: 'PUT', body: JSON.stringify(payload) }) : await api('/api/resumes', { method: 'POST', body: JSON.stringify(payload) }); app.editingResumeId = data.resume.id; await refreshResumes(); app.resumeId = data.resume.id; $('#resume-select').value = app.resumeId; $('#resume-preview').textContent = `已关联：${data.resume.name}。保存面试时会记录当时的内容快照。`; renderResumeList(); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function selectResume() { app.resumeId = $('#resume-select').value; if (!app.resumeId) { field('resume_context').value = ''; updateSensitiveWarning(); $('#resume-preview').textContent = '暂未关联简历。'; return; } try { const resume = (await api(`/api/resumes/${app.resumeId}`)).resume; field('resume_context').value = resume.content; updateSensitiveWarning(); $('#resume-preview').textContent = `已关联：${resume.name}。保存面试时会记录当时的内容快照。`; setSaveState('有未保存修改'); } catch (error) { toast(error.message); } }
async function parseResumeFile() { if (!app.selectedResumeFile) { toast('请先选择 PDF 或图片简历。'); return; } if (!$('#resume-file-consent').checked) { toast('解析前，请确认同意将文件发送给 Gemini。'); return; } const button = $('#parse-resume-file'); const data = new FormData(); data.append('resume', app.selectedResumeFile); data.append('consent', 'true'); busy(button, true, 'Gemini 正在解析...'); $('#resume-file-state').textContent = '正在上传并解析简历文件...'; try { const response = await fetch('/api/resumes/parse', { method: 'POST', body: data, headers: accessHeaders() }); const result = await response.json(); if (!response.ok || !result.ok) throw Error(result.error || '简历解析失败'); $('#resume-name').value = result.resume.name; $('#resume-target').value = result.resume.target_role; $('#resume-content').value = result.resume.content; $('#resume-file-state').textContent = '解析完成，请检查并保存为新版本。'; } catch (error) { $('#resume-file-state').textContent = '解析失败'; toast(error.message); } finally { busy(button, false, ''); } }

function researchPayload() { return { title: $('#research-title').value, url: $('#research-url').value, platform: $('#research-platform').value, company: $('#research-company').value, role: $('#research-role').value, round_name: $('#research-round').value, published_date: $('#research-date').value, tags: $('#research-tags').value, source_text: $('#research-source').value, comments_text: $('#research-comments').value, notes: $('#research-notes').value, ...(app.pendingResearchMeta || {}) }; }
function setResearchState(text, kind = '') { $('#research-state').textContent = text; $('#research-state').className = `save-state ${kind}`; }
function resetResearch() { app.editingResearchId = null; app.pendingResearchMeta = null; ['research-title', 'research-url', 'research-company', 'research-round', 'research-date', 'research-tags', 'research-source', 'research-comments', 'research-notes'].forEach(id => $(`#${id}`).value = ''); $('#research-platform').value = '牛客'; $('#research-role').value = '产品经理'; setResearchState('新资料'); renderResearchList(); }
function fillResearch(record) { app.editingResearchId = record.id; app.pendingResearchMeta = { platform_id: record.platform_id || '', search_query: record.search_query || '', query_source: record.query_source || '', source_kind: record.source_kind || '', provenance_status: record.provenance_status || '', retrieved_at: record.retrieved_at || '' }; $('#research-title').value = record.title || ''; $('#research-url').value = record.url || ''; $('#research-platform').value = record.platform || '其他'; $('#research-company').value = record.company || ''; $('#research-role').value = record.role || ''; $('#research-round').value = record.round_name || ''; $('#research-date').value = record.published_date || ''; $('#research-tags').value = record.tags || ''; $('#research-source').value = record.source_text || ''; $('#research-comments').value = record.comments_text || ''; $('#research-notes').value = record.notes || ''; setResearchState(record.status === 'candidate' ? '待摘录原文' : '已入库', record.status === 'candidate' ? '' : 'saved'); }
function statusLabel(status) { return ({ candidate: '候选 · 待预审', auto_approved: 'AI 预审 · 待确认', needs_review: '待人工确认', approved: '人工确认 · 可引用', dismissed: '不使用' })[status] || '未知'; }
function renderResearchList() { const list = $('#research-list'); list.replaceChildren(); if (!app.research.length) { list.innerHTML = '<p class="empty-copy">还没有公开资料。先搜索，再由 AI 生成出题线索并确认原帖。</p>'; return; } app.research.forEach(record => { const card = document.createElement('article'); card.className = 'research-item'; const assessment = record.assessment || {}; const screening = record.screening || {}; const breakdown = Object.entries(screening.relevance_breakdown || {}).map(([key, value]) => `${key} ${value}`).join(' · '); const leadText = (assessment.question_leads || []).filter(item => item && item.question).slice(0, 2).map(item => item.question).join('；'); card.innerHTML = '<div class="research-top"><div><a target="_blank" rel="noreferrer"></a><p></p></div><div class="badge-row"><span class="status-badge"></span><span class="confidence"></span></div></div><p class="research-summary"></p><p class="research-screening"></p><div class="research-meta"></div><div class="research-actions"></div>'; const link = card.querySelector('a'); link.href = record.url; link.textContent = record.title; card.querySelector('.research-top p').textContent = [record.platform, record.company, record.role, record.round_name, record.published_date].filter(Boolean).join(' · '); const badge = card.querySelector('.status-badge'); badge.textContent = statusLabel(record.status); badge.classList.add(record.status); card.querySelector('.confidence').textContent = record.assessment ? `AI 置信度 ${record.confidence}%` : '尚未预审'; card.querySelector('.research-summary').textContent = assessment.summary || (record.source_text || '').slice(0, 240) || '未填写摘要'; card.querySelector('.research-screening').textContent = screening.relevance != null ? `相关度提示 ${screening.relevance}/100${breakdown ? ` · ${breakdown}` : ''}` : '相关度尚未计算'; card.querySelector('.research-meta').textContent = assessment.concerns?.length ? `限制：${assessment.concerns.join('；')}${leadText ? ` · 出题线索：${leadText}` : ''}` : `资料仅作为公开经验参考，复盘中会保留原链接与日期。${leadText ? ` 出题线索：${leadText}` : ''}`; const actions = card.querySelector('.research-actions'); const edit = document.createElement('button'); edit.className = 'secondary-button compact-button'; edit.textContent = '查看/编辑'; edit.onclick = () => { fillResearch(record); setView('research-view'); window.scrollTo({ top: 0, behavior: 'smooth' }); }; actions.append(edit); if (['needs_review', 'auto_approved'].includes(record.status)) { const approve = document.createElement('button'); approve.className = 'secondary-button compact-button'; approve.textContent = '确认可引用'; approve.onclick = () => updateResearchStatus(record.id, 'approved'); actions.append(approve); } if (record.status !== 'dismissed') { const dismiss = document.createElement('button'); dismiss.className = 'text-button'; dismiss.textContent = '不使用'; dismiss.onclick = () => updateResearchStatus(record.id, 'dismissed'); actions.append(dismiss); } list.append(card); }); }
async function saveAndAssessResearch() { const button = $('#research-assess'); busy(button, true, '正在入库...'); try { const payload = researchPayload(); const stored = app.editingResearchId ? await api(`/api/research/${app.editingResearchId}`, { method: 'PUT', body: JSON.stringify(payload) }) : await api('/api/research', { method: 'POST', body: JSON.stringify(payload) }); app.editingResearchId = stored.research.id; setResearchState('AI 正在预审...'); const assessed = await api(`/api/research/${stored.research.id}/assess`, { method: 'POST', body: '{}' }); fillResearch(assessed.research); await refreshResearch(); toast(`资料已预审：${statusLabel(assessed.research.status)}`); } catch (error) { setResearchState('预审失败'); toast(error.message); } finally { busy(button, false, ''); } }
async function updateResearchStatus(id, status) { try { await api(`/api/research/${id}/status`, { method: 'POST', body: JSON.stringify({ status }) }); await refreshResearch(); } catch (error) { toast(error.message); } }
function renderSearchMeta(meta) {
  const root = $('#search-meta');
  root.replaceChildren();
  root.hidden = !meta;
  if (!meta) return;
  const title = document.createElement('strong'); title.textContent = `${meta.platform_label || '全网'} · 已尝试 ${meta.queries_tried?.length || 0} 条查询 · 候选 ${meta.result_count || 0}`; root.append(title);
  if (meta.relevance_method) { const item = document.createElement('span'); item.textContent = '相关度：规则匹配，不是模型主观评分'; root.append(item); }
  (meta.queries_tried || []).slice(0, 3).forEach(query => { const item = document.createElement('span'); item.textContent = query; root.append(item); });
  const statuses = Object.entries(meta.fetch_status_counts || {}).map(([status, count]) => `${status} ${count}`).join(' · ');
  if (statuses) { const item = document.createElement('span'); item.textContent = `公开页读取：${statuses}`; root.append(item); }
  if (meta.failure_reasons?.length) { const item = document.createElement('p'); item.textContent = `失败说明：${meta.failure_reasons.join('；')}`; root.append(item); }
  if (meta.mode === 'public_discovery_with_bounded_fetch') { const item = document.createElement('p'); item.textContent = '已尝试读取白名单公开页；自动读取不等于人工确认，脚本壳或正文不足的资料仍需核对原帖。'; root.append(item); }
  if (meta.cache_hit) { const item = document.createElement('p'); item.textContent = `已命中本地研究缓存（${Math.round((meta.cache_ttl_seconds || 0) / 60)} 分钟内），未重复调用联网搜索；缓存不会改变来源可信度。`; root.append(item); }
  if (meta.empty_reason) { const reason = document.createElement('p'); reason.textContent = `${meta.empty_reason} 可以换同义词，或手动粘贴小红书原帖链接。`; root.append(reason); }
}

function renderDiscovery(candidates) {
  const root = $('#discovery-results'); root.replaceChildren();
  if (!candidates?.length) { root.innerHTML = '<p class="empty-copy">没有发现通过规则筛选的候选。问题仍可仅基于 JD 与简历生成；建议换公司别名、岗位同义词或轮次。</p>'; return; }
  candidates.forEach(candidate => {
    const card = document.createElement('article'); card.className = 'discovery-item'; card.innerHTML = '<a target="_blank" rel="noreferrer"></a><p></p><div><span></span><button class="secondary-button compact-button" type="button">带入资料库</button></div>';
    const screening = candidate.screening || {};
    card.querySelector('a').href = candidate.url; card.querySelector('a').textContent = candidate.title;
    card.querySelector('p').textContent = `${candidate.summary || '候选公开资料'}${screening.reason ? ` · 初筛：${screening.reason}` : ''}`;
    const fetchLabel = candidate.fetch_status === 'fetched_metadata' ? '已自动读取公开页' : candidate.fetch_status === 'shell_only' ? '页面仅返回脚本壳' : candidate.fetch_status === 'blocked' ? '页面拒绝读取' : '需人工确认';
    const score = Number(screening.relevance);
    const relevance = Number.isFinite(score) ? (score >= 75 ? '高度相关' : score >= 45 ? '部分相关' : '低相关') : '相关度未计算';
    card.querySelector('span').textContent = [candidate.platform, candidate.published_date, candidate.platform_id ? `来源 ${candidate.platform_id}` : '', relevance, fetchLabel].filter(Boolean).join(' · ') || '公开搜索结果';
    const details = document.createElement('details'); const summary = document.createElement('summary'); summary.textContent = '查看匹配理由'; const body = document.createElement('p');
    const reasons = screening.match_reasons?.length ? screening.match_reasons.join('；') : (screening.reason || '暂无明确匹配理由'); const missing = screening.not_applicable_dimensions?.length ? `；未填写：${screening.not_applicable_dimensions.join('、')}` : '';
    body.textContent = `规则匹配：${reasons}${missing}`; details.append(summary, body); card.append(details);
    card.querySelector('button').onclick = () => importResearchCandidate(candidate);
    root.append(card);
  });
}
const renderResearchListWithReasons = renderResearchList;
renderResearchList = () => {
  renderResearchListWithReasons();
  $$('#research-list .research-item').forEach((card, index) => {
    const screening = app.research[index]?.screening || {};
    const score = Number(screening.relevance);
    const label = Number.isFinite(score) ? (score >= 75 ? '高度相关' : score >= 45 ? '部分相关' : '低相关') : '相关度未计算';
    const line = card.querySelector('.research-screening');
    if (line) line.textContent = `${label} · 规则匹配${screening.reason ? ` · ${screening.reason}` : ''}`;
  });
};
async function importResearchCandidate(candidate) { try { const data = await api('/api/research/candidate', { method: 'POST', body: JSON.stringify({ candidate }) }); const research = data.research || {}; const excerptReady = (research.source_text || '').trim().length >= 80; fillResearch(research); await refreshResearch(); setView('research-view'); $('#research-source').focus(); if (data.existing) { toast('候选已存在，已自动回填。'); } else if (excerptReady) { toast('候选已自动收录，标题、链接、正文和查询元数据已回填；请检查原帖后进行 AI 预审。'); } else { toast('候选已自动收录，标题、链接和平台已回填；公开页正文不足，请补充原帖摘录。'); } } catch (error) { toast(error.message); } }

 async function discoverResearch(event) { event.preventDefault(); const button = $('#discover-button'); busy(button, true, 'Gemini 正在搜索...'); try { const payload = { company: $('#discover-company').value, role: $('#discover-role').value, round_name: $('#discover-round').value, topic: $('#discover-topic').value, platform: $('#discover-platform').value, job_description: field('job_description').value, jd_analysis: app.jdAnalysis }; const data = await api('/api/research/discover', { method: 'POST', body: JSON.stringify(payload) }); app.researchCandidates = data.candidates || []; renderSearchMeta(data.search_meta); renderDiscovery(data.candidates); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
 async function runResearchAgent() { const button = $('#agent-button'); busy(button, true, 'Agent 正在自主调研...'); try { const payload = { company: $('#discover-company').value, role: $('#discover-role').value, round_name: $('#discover-round').value, topic: $('#discover-topic').value, platform: $('#discover-platform').value, job_description: field('job_description').value, jd_analysis: app.jdAnalysis, async: true }; const accepted = await api('/api/research/agent', { method: 'POST', body: JSON.stringify(payload) }); const data = await waitForTask(accepted.task, task => { if (task.status === 'queued') renderSearchMeta({ platform_label: '后台排队中', result_count: 0 }); if (task.status === 'running') renderSearchMeta({ platform_label: 'Agent 调研中', result_count: 0 }); }); app.researchCandidates = data.persisted || data.collected || []; renderSearchMeta(data.search_meta); renderAgentTrace(data.trace, data.stop_reason, data.found_enough); renderDiscovery(app.researchCandidates); await refreshResearch(); if (data.skipped?.length) toast(`已收录 ${app.researchCandidates.length} 条，跳过 ${data.skipped.length} 条不合规候选。`); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
function renderAgentTrace(trace, stopReason, foundEnough) { const root = $('#agent-trace'); root.replaceChildren(); root.hidden = !(trace && trace.length); if (!trace || !trace.length) return; trace.forEach(step => { const card = document.createElement('div'); card.className = 'agent-round'; card.innerHTML = '<strong></strong><p></p><p class="agent-query"></p>'; const label = step.action === 'stop' ? '停止' : step.action === 'fetch' ? '读取公开页' : step.action === 'cache' ? '命中缓存' : '搜索'; card.querySelector('strong').textContent = `第 ${step.round} 轮 · ${label}${step.action === 'search' ? ` · 新增 ${step.added || 0}` : ''}${step.action === 'fetch' ? ` · 读取 ${step.fetched || 0}` : ''}${step.action === 'cache' ? ` · 候选 ${step.added || 0}` : ''}`; card.querySelector('p').textContent = step.reasoning || ''; const q = card.querySelector('.agent-query'); if (step.query) q.textContent = `${step.action === 'fetch' ? '动作' : '查询词'}：${step.query}`; else q.remove(); root.append(card); }); const stop = document.createElement('p'); stop.className = 'agent-stop'; stop.textContent = `${foundEnough ? '已找够待确认资料' : '未达目标数量'} · ${stopReason || '结束'}`; root.append(stop); }

const TREND_LABELS = { improving: '↑ 改进中', declining: '↓ 下滑', stable: '→ 持平', insufficient_data: '样本不足' };
function memoryGapLabel(item) {
  const counts = `${item.interview_count} 场、${item.occurrences} 处`;
  const labels = {
    single: '单场记录', compare: '同标签，值得比较',
    insufficient_evidence: '原话不足', recurring: '含反复出现的问题',
  };
  const verified = item.verified_occurrences === item.occurrences ? '' : `，已核对 ${item.verified_occurrences} 处`;
  return `${item.title} · ${counts}${verified} · ${labels[item.status] || '待比较'}`;
}

function renderMemory(memory) {
  const root = $('#memory-summary');
  root.replaceChildren();
  const gaps = memory.recurring_gaps || [];
  const items = [
    { label: '已复盘面试', value: memory.reviewed_interviews || 0 },
    { label: '待完成行动', value: memory.open_action_count ?? memory.open_actions?.length ?? 0 },
    { label: '单场复盘时已确认的重复问题', value: gaps.filter(gap => gap.status === 'recurring').length },
  ];
  items.forEach(item => {
    const block = document.createElement('div');
    block.innerHTML = '<span></span><strong></strong>';
    block.querySelector('span').textContent = item.label;
    block.querySelector('strong').textContent = item.value;
    root.append(block);
  });
  const patterns = document.createElement('div');
  patterns.className = 'memory-patterns';
  const generated = document.createElement('span');
  generated.textContent = `记忆快照：${memory.generated_at || '刚刚计算'}`;
  patterns.append(generated);
  if (memory.demo_duplicate_count) {
    const note = document.createElement('span');
    note.textContent = `${memory.demo_duplicate_count} 份内置示例副本保留在档案中，成长报告只计入一场示例。`;
    patterns.append(note);
  }
  const audit = memory.audit || {};
  const auditTag = document.createElement('span');
  auditTag.textContent = audit.replayable ? `可回放聚合：${audit.input_count || 0} 场 · ${audit.algorithm_version || 'deterministic'}` : '聚合来源未提供';
  patterns.append(auditTag);
  const comparability = document.createElement('span');
  comparability.className = memory.comparability === 'comparable' ? 'memory-ok' : 'memory-warning';
  comparability.textContent = memory.comparability === 'comparable' ? '同一评分版本可比较' : `评分可比性：${memory.comparability || '未知'}`;
  patterns.append(comparability);
  if (memory.stage === 'cold_start') {
    const hint = document.createElement('span');
    hint.className = 'cold-start-hint';
    hint.textContent = `再完成 ${memory.interviews_to_unlock_trend || 1} 场复盘即可比较跨场变化`;
    patterns.append(hint);
  }
  const trends = (memory.skill_summary || []).filter(s => s.trend && s.trend !== 'insufficient_data');
  if (trends.length) {
    const trendBox = document.createElement('div');
    trendBox.className = 'memory-trends';
    trendBox.innerHTML = '<p>能力趋势</p>';
    trends.slice(0, 6).forEach(s => {
      const tag = document.createElement('span');
      tag.className = `trend-${s.trend}`;
      tag.textContent = `${s.skill_id} · ${TREND_LABELS[s.trend] || s.trend}${s.trend_comparable === false ? ' · 谨慎比较' : ''}`;
      trendBox.append(tag);
    });
    patterns.append(trendBox);
  }
  const outcome = memory.outcome_signal || {};
  const outcomeTag = document.createElement('span');
  outcomeTag.textContent = `结果反馈：${outcome.sample_count || 0} 场 · 通过 ${outcome.passed?.count || 0} / 未通过 ${outcome.failed?.count || 0} · ${outcome.status || '样本不足'}`;
  patterns.append(outcomeTag);
  const outcomeNote = document.createElement('span');
  outcomeNote.textContent = outcome.interpretation || '结果为自报训练反馈，不是招聘预测。';
  patterns.append(outcomeNote);
  root.append(patterns);
}
function saveMemoryOverride(gapKey, title, ignored) { return api(`/api/memory/gaps/${encodeURIComponent(gapKey)}`, { method: 'PUT', body: JSON.stringify({ title, ignored }) }).then(() => refreshGrowthMemory()); }
function resetMemoryOverride(gapKey) { return api(`/api/memory/gaps/${encodeURIComponent(gapKey)}`, { method: 'DELETE' }).then(() => refreshGrowthMemory()); }
function appendMemoryGovernance(memory) {
  const gaps = memory.recurring_gaps || [];
  if (!gaps.length) return;
  const section = document.createElement('section');
  section.className = 'memory-governance';
  const heading = document.createElement('p');
  heading.textContent = '问题记录与原话';
  section.append(heading);
  const overrides = Object.fromEntries((memory.gap_overrides || []).map(item => [item.gap_key, item]));
  gaps.forEach(item => {
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = memoryGapLabel(item);
    const sources = document.createElement('div');
    sources.className = 'memory-sources';
    (item.comparisons || []).forEach(match => {
      const reason = document.createElement('p');
      const numbers = match.sources.map(source => source.source_number).join('、');
      reason.textContent = `第 ${numbers} 处反复出现：${match.reason}`;
      sources.append(reason);
    });
    (item.sources || []).forEach(source => {
      const line = document.createElement('p');
      const origin = `${source.source_number}. ${source.company || '未命名公司'} · ${source.role || '岗位'} · ${source.round_name || '面试'} · ${source.date || '未填日期'}`;
      let quote = '本处缺少可核对原话';
      if (source.evidence) quote = `候选人（第 ${source.line} 行）：“${source.evidence}”`;
      else if (source.unverified_excerpt) quote = `待核实摘录：“${source.unverified_excerpt}”`;
      line.textContent = `${origin} · ${quote}`;
      sources.append(line);
    });
    const controls = document.createElement('div');
    controls.className = 'memory-controls';
    const input = document.createElement('input');
    input.value = overrides[item.gap_key]?.title || item.title;
    input.maxLength = 160;
    input.placeholder = '修改缺口名称';
    const rename = document.createElement('button');
    rename.type = 'button';
    rename.className = 'secondary-button compact-button';
    rename.textContent = '保存名称';
    rename.onclick = () => saveMemoryOverride(item.gap_key, input.value.trim(), false).catch(error => toast(error.message));
    const ignore = document.createElement('button');
    ignore.type = 'button';
    ignore.className = 'text-button';
    ignore.textContent = '忽略此缺口';
    ignore.onclick = () => {
      if (window.confirm('忽略后，长期记忆会从聚合结果中移除它。继续吗？')) {
        saveMemoryOverride(item.gap_key, input.value.trim(), true).catch(error => toast(error.message));
      }
    };
    controls.append(input, rename, ignore);
    if (overrides[item.gap_key]) {
      const reset = document.createElement('button');
      reset.type = 'button';
      reset.className = 'text-button';
      reset.textContent = '恢复默认';
      reset.onclick = () => resetMemoryOverride(item.gap_key).catch(error => toast(error.message));
      controls.append(reset);
    }
    details.append(summary, sources, controls);
    section.append(details);
  });
  $('#memory-summary').append(section);
}
function validationCounts(summary) {
  const row = document.createElement('div');
  for (const [key, label] of Object.entries(validationLabels)) {
    const badge = document.createElement('span');
    badge.className = `validation-badge validation-${key}`;
    badge.textContent = `${label} ${summary?.[key] || 0}`;
    row.append(badge);
  }
  return row;
}
function appendValidationSummary(memory) {
  const section = document.createElement('section');
  section.className = 'validation-summary';
  const heading = document.createElement('p');
  heading.textContent = '训练验证';
  section.append(heading, validationCounts(memory.validation_summary));
  $('#memory-summary').append(section);
}
const renderMemoryWithGovernance = renderMemory;
function appendMemoryAudit(memory) { const events = memory.override_events || []; if (!events.length) return; const root = $('#memory-summary'); const section = document.createElement('section'); section.className = 'memory-governance'; const heading = document.createElement('p'); heading.textContent = '最近治理记录'; section.append(heading); const labels = { upsert: '修改标签', delete: '删除标签', revert: '撤销操作' }; events.slice(0, 8).forEach(event => { const row = document.createElement('div'); row.className = 'memory-audit-row'; const line = document.createElement('p'); line.textContent = `${labels[event.action] || event.action} · ${event.title || event.gap_key || '未命名缺口'} · ${event.created_at || '时间未知'}`; const button = document.createElement('button'); button.type = 'button'; button.className = 'text-button'; button.textContent = '撤销'; button.title = '撤销这次治理操作'; button.disabled = event.action === 'revert'; button.onclick = () => { if (!window.confirm('撤销后会恢复这次治理操作之前的标签状态。继续吗？')) return; api(`/api/memory/overrides/audit/${encodeURIComponent(event.id)}/revert`, { method: 'POST', body: JSON.stringify({ confirm: true }) }).then(() => refreshGrowthMemory()).catch(error => toast(error.message)); }; row.append(line, button); section.append(row); }); root.append(section); }
renderMemory = memory => { renderMemoryWithGovernance(memory); appendValidationSummary(memory); appendMemoryGovernance(memory); appendMemoryAudit(memory); };
function renderSkillList(skills) { const root = $('#skill-list'); root.replaceChildren(); skills.forEach(skill => { const item = document.createElement('div'); item.className = 'skill-definition'; item.innerHTML = '<strong></strong><span></span>'; item.querySelector('strong').textContent = skill.name; const anchors = skill.score_anchors || {}; item.querySelector('span').textContent = `${skill.focus} 评分锚点：1 ${anchors['1'] || '未展示'}；3 ${anchors['3'] || '合格'}；5 ${anchors['5'] || '优秀'}`; root.append(item); }); }
function renderValidationReport(report, root) {
  const section = reviewSection('训练验证');
  section.append(validationCounts(report.validation_summary));
  const list = document.createElement('div');
  list.className = 'pattern-list';
  for (const item of report.recent_validations || []) {
    const card = document.createElement('article');
    const title = document.createElement('strong');
    title.textContent = item.action || '训练行动';
    const status = document.createElement('span');
    status.className = `validation-badge validation-${item.status}`;
    status.textContent = validationLabels[item.status] || '等待后续原话';
    card.append(title, status);
    const lines = [
      [item.source_label && `训练来源 · ${item.source_label}`, item.target_label && `验证场 · ${item.target_label}`].filter(Boolean).join(' → '),
      item.match_reason, validationScoreChange(item),
      item.source_evidence && `来源场原话 · ${item.source_evidence}`,
      item.evidence && `验证场原话 · ${item.evidence}`,
    ];
    for (const line of lines.filter(Boolean)) {
      const detail = document.createElement('p');
      detail.textContent = line;
      card.append(detail);
    }
    list.append(card);
  }
  section.append(list);
  root.append(section);
}
function appendReportPractice(parent, source) {
  if (!source.question_id || !source.interview_id) return;
  const open = document.createElement('button');
  open.type = 'button';
  open.className = 'secondary-button compact-button';
  open.textContent = open.dataset.label = '用这道原题练首答';
  open.onclick = async () => {
    busy(open, true, '正在打开原题...');
    try {
      const {interview} = await api(`/api/interviews/${encodeURIComponent(source.interview_id)}`);
      const question = interview.review?.questions?.find(item => item.question_id === source.question_id);
      if (interview.review_stale || !question?.advice_id) {
        await refreshGrowthMemory();
        throw Error('这道原题已更新，请重新生成报告。');
      }
      const practice = document.createElement('div');
      const title = document.createElement('p');
      title.textContent = [source.date, source.company, source.round_name, question.question].filter(Boolean).join(' · ');
      practice.append(title);
      appendQuestionPractice(practice, interview.id, question);
      open.replaceWith(practice);
      practice.querySelector('textarea').focus();
    } catch (error) { toast(error.message); } finally { busy(open, false, ''); }
  };
  parent.append(open);
}

function renderAnswerComparisons(root, comparisons, coverage) {
  const section = reviewSection('同类问题的回答变化');
  if (!comparisons?.length) {
    if (!coverage) return;
    const hint = document.createElement('p');
    hint.className = 'body-copy';
    hint.textContent = coverage.with_exchanges < 2
      ? `本次比较的 ${coverage.reviewed} 场复盘中，${coverage.with_exchanges} 场能定位到面试官原问和候选人回答。补充另一场同类题的问答原文并标明说话人，重新复盘后即可再做对照。`
      : '本次没有得到两场原话共同支持的同类题对照。可以查看单场复盘，核对两家公司具体问了什么。';
    section.append(hint);
    root.append(section);
    return;
  }
  const list = document.createElement('div');
  list.className = 'training-list';
  const stageNames = {question: '原问', first_answer: '首答', follow_up: '追问', supplement: '补答'};
  comparisons.forEach(item => {
    const card = document.createElement('article');
    const title = document.createElement('strong');
    title.textContent = item.title;
    const reading = document.createElement('p');
    reading.textContent = item.interpretation;
    const action = document.createElement('p');
    action.className = 'next';
    action.textContent = `下次首答 · ${item.next_step}`;
    card.append(title, reading, action);
    item.sources.forEach(source => {
      const details = document.createElement('details');
      const label = document.createElement('summary');
      label.textContent = [source.date, source.company, source.round_name, '查看原话'].filter(Boolean).join(' · ');
      details.append(label);
      source.turns.forEach(turn => {
        const line = document.createElement('p');
        const speaker = turn.role === 'interviewer' ? '面试官' : '候选人';
        line.textContent = `第 ${turn.line} 行 · ${speaker}${stageNames[turn.stage]}　${turn.text}`;
        if (turn.line === source.cited_line) line.className = 'evidence';
        details.append(line);
      });
      if (!item.chronological) appendReportPractice(details, source);
      card.append(details);
    });
    if (item.chronological) appendReportPractice(card, item.sources[item.sources.length - 1]);
    list.append(card);
  });
  section.append(list);
  root.append(section);
}

function renderGrowthReport(report) {
  const root = $('#growth-content');
  root.replaceChildren();
  root.hidden = !report;
  $('#growth-empty').hidden = !!report;
  if (!report) return;
  const summary = document.createElement('div');
  summary.className = 'review-summary';
  summary.textContent = report.summary;
  root.append(summary);
  const assessment = reviewSection('阶段判断');
  const assessmentText = document.createElement('p');
  assessmentText.className = 'body-copy';
  assessmentText.textContent = report.stage_assessment;
  assessment.append(assessmentText);
  root.append(assessment);
  renderAnswerComparisons(root, report.answer_comparisons, report.question_evidence_coverage);
  renderCoachItems(root, '能力评分趋势', report.growth_signals, 'interpretation');
  if (report.recurring_patterns?.length) {
    const section = reviewSection('反复出现的问题');
    const list = document.createElement('div');
    list.className = 'pattern-list';
    report.recurring_patterns.forEach(pattern => {
      const row = document.createElement('article');
      row.innerHTML = '<strong></strong><span></span><details><summary>查看原话</summary></details><p class="next"></p>';
      row.querySelector('strong').textContent = pattern.reason || pattern.skill;
      const origin = pattern.confirmation_source === 'report_comparison' ? '本次报告确认' : '单场复盘时已确认';
      row.querySelector('span').textContent = `${pattern.interview_count} 场、${pattern.occurrences} 处 · ${origin}`;
      const details = row.querySelector('details');
      (pattern.sources || []).forEach(source => {
        const quote = document.createElement('p');
        quote.textContent = [source.date, source.company, source.round_name, source.evidence].filter(Boolean).join(' · ');
        details.append(quote);
      });
      row.querySelector('.next').textContent = pattern.recommendation || '';
      list.append(row);
    });
    section.append(list);
    root.append(section);
  }
  if (report.priority_training?.length) {
    const section = reviewSection('下一场先练什么');
    const list = document.createElement('div');
    list.className = 'training-list';
    const others = document.createElement('details');
    const toggle = document.createElement('summary');
    toggle.textContent = `查看其余 ${report.priority_training.length - 1} 条建议`;
    others.append(toggle);
    report.priority_training.forEach((item, index) => {
      const row = document.createElement('article');
      const title = document.createElement('strong');
      title.textContent = item.action;
      row.append(title);
      for (const text of [
        [item.priority && `${item.priority}优先级`, item.is_primary && '本场主行动', item.source].filter(Boolean).join(' · '),
        item.why_now,
        item.success_criterion && `验收标准：${item.success_criterion}`,
      ]) {
        if (!text) continue;
        const line = document.createElement('p');
        line.textContent = text;
        row.append(line);
      }
      (index ? others : list).append(row);
    });
    if (report.priority_training.length > 1) list.append(others);
    section.append(list);
    root.append(section);
  }
  renderValidationReport(report, root); if (report.report_grounding) { const section = reviewSection('报告来源'); const sourceText = document.createElement('p'); sourceText.className = 'body-copy'; sourceText.textContent = report.report_grounding.note || '结构化报告字段由确定性长期记忆提供。'; section.append(sourceText); root.append(section); } const quality = reviewSection('数据边界'); const qualityText = document.createElement('p'); qualityText.className = 'body-copy'; qualityText.textContent = report.data_quality; quality.append(qualityText); root.append(quality); }
let growthMemory = null;
let growthReportVersion = '';
let growthReportOutdated = false;
let generatingGrowth = false;
let memoryRequestId = 0;

function showGrowthState() {
  const button = $('#generate-growth');
  const reviewed = growthMemory?.reviewed_interviews || 0;
  const needed = Math.max(0, 2 - reviewed);
  button.disabled = generatingGrowth || needed > 0;
  const actionLabel = growthReportVersion || growthReportOutdated ? '重新生成报告' : '生成阶段报告';
  button.textContent = generatingGrowth ? '正在生成…' : actionLabel;
  const state = $('#growth-state');
  const empty = $('#growth-empty p');
  if (generatingGrowth) {
    state.textContent = '正在生成';
  } else if (!growthMemory) {
    state.textContent = '等待读取复盘';
  } else if (needed) {
    state.textContent = '还需 ' + needed + ' 场复盘';
    empty.textContent = growthMemory.stale_review_count
      ? '转写有更新。请打开对应档案重新复盘，或补充新的面试复盘。'
      : '已完成 ' + reviewed + ' 场复盘，再完成 ' + needed + ' 场即可比较回答。';
  } else if (growthReportVersion) {
    state.textContent = '已生成';
  } else {
    state.textContent = growthReportOutdated ? '待重新生成' : '可以生成';
    empty.textContent = growthReportOutdated ? '复盘资料已更新，请重新生成报告。' : '已有 ' + reviewed + ' 场复盘，可生成报告查看变化和下一次的练习。';
  }
}

function applyGrowthSnapshot(data) {
  growthMemory = data.memory;
  growthMemory.override_events = data.override_events || [];
  if (growthReportVersion && growthReportVersion !== growthMemory.report_version) {
    renderGrowthReport(null);
    growthReportVersion = '';
    growthReportOutdated = true;
  }
  renderMemory(growthMemory);
  showGrowthState();
}

async function refreshGrowthMemory() {
  const requestId = ++memoryRequestId;
  try {
    const data = await api('/api/growth-memory');
    if (requestId === memoryRequestId) applyGrowthSnapshot(data);
  } catch (error) {
    if (requestId === memoryRequestId) {
      $('#growth-state').textContent = '资料同步失败';
      toast(error.message);
    }
  }
}

async function generateGrowth() {
  if (generatingGrowth || !growthMemory || growthMemory.reviewed_interviews < 2) return;
  generatingGrowth = true;
  showGrowthState();
  let failed = false;
  try {
    const data = await api('/api/growth-report', { method: 'POST', body: '{}' });
    const current = await api('/api/growth-memory');
    ++memoryRequestId;
    applyGrowthSnapshot(current);
    if (current.memory.report_version !== data.memory.report_version) {
      growthReportOutdated = true;
      return;
    }
    growthReportOutdated = false;
    growthReportVersion = data.memory.report_version;
    renderGrowthReport(data.report);
  } catch (error) {
    await refreshGrowthMemory();
    failed = true;
    toast(error.message);
  } finally {
    generatingGrowth = false;
    showGrowthState();
    if (failed && !growthReportOutdated) $('#growth-state').textContent = growthReportVersion ? '本次更新失败，显示上份报告' : '生成失败';
  }
}
async function refreshBackups() { try { const data = await api('/api/backups'); const select = $('#backup-select'); const current = select.value; select.replaceChildren(new Option('选择本地备份', '')); (data.backups || []).forEach(item => { const integrity = item.integrity_status === 'verified' ? '完整性已验证' : item.integrity_status === 'legacy_unverified' ? '旧备份未验证' : '备份需检查'; select.add(new Option(`${item.created_at} · ${item.counts.interviews} 场面试 · ${integrity}`, item.backup_id)); }); select.value = current; } catch (error) { toast(error.message); } }
async function exportData() { try { const data = await api('/api/export'); const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }); const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = `autumn-pm-coach-export-${new Date().toISOString().slice(0, 10)}.json`; link.click(); URL.revokeObjectURL(link.href); $('#data-state').textContent = '已导出'; } catch (error) { toast(error.message); } }
async function createBackup() { try { const data = await api('/api/backup', { method: 'POST', body: '{}' }); $('#data-state').textContent = `备份已创建 · ${data.backup.backup_id}`; await refreshBackups(); toast('本地备份已创建。请将备份目录纳入你自己的安全备份策略。'); } catch (error) { toast(error.message); } }
async function restoreBackup() { const backupId = $('#backup-select').value; if (!backupId) { toast('先选择一个本地备份。'); return; } if (!window.confirm('恢复备份会覆盖当前面试、简历、资料和记忆标签。确定继续吗？')) return; try { await api(`/api/backup/restore/${encodeURIComponent(backupId)}`, { method: 'POST', body: JSON.stringify({ confirm: true }) }); $('#data-state').textContent = '已恢复备份'; await refreshInterviews(); await refreshResumes(); await refreshResearch(); await refreshGrowthMemory(); toast('备份已恢复。'); } catch (error) { toast(error.message); } }
async function cleanupData(target, label) { if (!window.confirm(`${label}会清除原始正文，但保留结构化结果。确定继续吗？`)) return; try { const data = await api('/api/data/cleanup', { method: 'POST', body: JSON.stringify({ target, confirm: true }) }); $('#data-state').textContent = `已清理 ${data.cleared.transcripts + data.cleared.research_excerpts} 条`; await refreshInterviews(); await refreshResearch(); await refreshGrowthMemory(); } catch (error) { toast(error.message); } }
async function previewRetention() { try { const data = await api('/api/data/retention'); const policy = data.policy; $('#data-state').textContent = `预计清理 ${policy.total_eligible_records} 条原始正文`; toast(`保留 ${policy.retention_days} 天：转写 ${policy.eligible_records.transcripts} 条，面经正文 ${policy.eligible_records.research_excerpts} 条。`); } catch (error) { toast(error.message); } }
async function applyRetention() { const days = Number($('#retention-days').value); if (!Number.isInteger(days) || days < 1) { toast('请填写大于 0 的保留天数。'); return; } await previewRetention(); if (!window.confirm(`将清除早于 ${days} 天的原始转写和面经正文，并保留结构化结果。建议先备份，确定继续吗？`)) return; try { const data = await api('/api/data/retention', { method: 'POST', body: JSON.stringify({ retention_days: days, target: 'all_transient', confirm: true }) }); const cleared = data.retention.cleared; $('#data-state').textContent = `保留策略已执行 · ${cleared.transcripts + cleared.research_excerpts} 条`; await refreshInterviews(); await refreshResearch(); await refreshGrowthMemory(); } catch (error) { toast(error.message); } }

interviewForm.onsubmit = async event => { event.preventDefault(); try { await saveInterview(); } catch (error) { toast(error.message); } };
$('#new-interview').onclick = () => { resetInterview(); field('company').focus(); };
$('#archive-filter').onchange = renderInterviewList;
window.addEventListener('hashchange', () => { if (workspaceReady) openWorkspaceLocation().catch(error => toast(error.message)); });
$('#load-demo').onclick = async () => { try { const data = await api('/api/interviews/demo', { method: 'POST', body: '{}' }); await refreshInterviews(); await loadInterview(data.interview.id); if (data.reused) toast('已打开本地已有的演示档案。'); } catch (error) { toast(error.message); } };
$('#review-button').onclick = reviewInterview; $('#extract-jd').onclick = extractJd; $('#transcribe-audio').onclick = transcribe; $('#resume-select').onchange = selectResume; $('#note-questions').onclick = generateNoteQuestions; $('#delete-interview').onclick = deleteInterview;
$('#cancel-task').onclick = cancelActiveTask;
$('#audio-file').onchange = event => { app.selectedAudio = event.target.files?.[0] || null; $('#audio-state').textContent = app.selectedAudio ? `${app.selectedAudio.name} · ${(app.selectedAudio.size / 1024 / 1024).toFixed(1)} MB` : '尚未选择录音'; };
$('#transcript-file').onchange = async event => { const file = event.target.files?.[0]; if (!file) return; if (file.size > 32000) { toast('文本文件超过 32 KB，请只导入本轮相关片段。'); return; } field('transcript').value = await file.text(); updateSensitiveWarning(); setSaveState('有未保存修改'); };
interviewFields.forEach(name => field(name).addEventListener('input', () => { if (name === 'job_description') app.jdAnalysis = null; updateSensitiveWarning(); setSaveState('有未保存修改'); }));
field('outcome').addEventListener('change', () => { renderOutcomeFeedback(); setSaveState('有未保存修改'); });
$('#new-resume').onclick = resetResume; $('#resume-form').onsubmit = event => { event.preventDefault(); saveResume(); }; $('#resume-file').onchange = event => { app.selectedResumeFile = event.target.files?.[0] || null; $('#resume-file-state').textContent = app.selectedResumeFile ? `${app.selectedResumeFile.name} · ${(app.selectedResumeFile.size / 1024 / 1024).toFixed(1)} MB` : '尚未选择文件'; }; $('#parse-resume-file').onclick = parseResumeFile;
$('#research-new').onclick = resetResearch; $('#research-form').onsubmit = event => { event.preventDefault(); saveAndAssessResearch(); }; $('#discover-form').onsubmit = discoverResearch; $('#agent-button').onclick = runResearchAgent; $('#generate-growth').onclick = generateGrowth; $('#open-jd-research').onclick = () => setView('research-view'); $('#export-data').onclick = exportData; $('#create-backup').onclick = createBackup; $('#restore-backup').onclick = restoreBackup; $('#clear-transcripts').onclick = () => cleanupData('transcripts', '清除历史转写'); $('#clear-research').onclick = () => cleanupData('research_excerpts', '清除面经正文'); $('#retention-preview').onclick = previewRetention; $('#retention-apply').onclick = applyRetention;
$('#discover-button').textContent = '仅搜索候选预览'; $('#agent-button').textContent = 'Agent 自动调研并收录';
$$('[data-view]').forEach(button => {
  button.onclick = () => {
    setView(button.dataset.view);
    if (button.dataset.view === 'growth-view') refreshGrowthMemory();
  };
});
$$('button').forEach(button => button.dataset.label = button.textContent);
async function initializeApp() { workspaceReady = false; resetInterview(); const recovery = await api('/api/recovery'); if (recovery.recovery?.recovery_required) { $('#model-status').textContent = '需要恢复本地数据'; $('#data-state').textContent = '数据需要恢复'; $('.status-dot').className = 'status-dot error'; toast('本地数据需要恢复：请先检查备份，再继续使用。'); return; } await Promise.all([refreshResumes(), refreshInterviews(), refreshResearch(), refreshGrowthMemory(), refreshBackups(), api('/api/skills').then(data => renderSkillList(data.skills))]); workspaceReady = true; await openWorkspaceLocation(); try { const data = await api('/api/health'); const backup = Math.max(0, (data.providers || []).length - 1); const demoTag = data.demo_mode && !data.can_write ? ' · 只读演示' : ''; $('#model-status').textContent = `${data.active_provider || 'gemini'} · ${data.model}${backup ? ` · ${backup} 个备用` : ''}${demoTag}`; $('.status-dot').className = 'status-dot ready'; } catch (error) { $('#model-status').textContent = error.status === 503 && error.message.includes('模型') ? '模型未配置' : '服务需要检查'; $('.status-dot').className = 'status-dot error'; } }
function showLogin(message = '') { $('#login-gate').hidden = false; $('#login-error').hidden = !message; $('#login-error').textContent = message; $('#access-token').focus(); }
$('#login-form').onsubmit = async event => { event.preventDefault(); const button = $('#login-button'); busy(button, true, '正在验证...'); sessionStorage.setItem(ACCESS_TOKEN_KEY, $('#access-token').value); try { await initializeApp(); $('#login-gate').hidden = true; $('#login-error').hidden = true; } catch (error) { sessionStorage.removeItem(ACCESS_TOKEN_KEY); showLogin(error.message); } finally { busy(button, false, ''); } };
(async () => { try { await initializeApp(); } catch (error) { if (error.message === '需要访问口令。') showLogin(); else toast(error.message); } })();
