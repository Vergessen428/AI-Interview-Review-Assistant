const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const interviewForm = $('#interview-form');
const interviewFields = ['company', 'role', 'round_name', 'date', 'status', 'outcome', 'job_description', 'resume_context', 'transcript', 'personal_notes', 'note_rehearsal', 'coaching_mode'];
const app = { reviewHome: true, applications: [], applicationId: '', resumeName: '', selectedId: null, current: null, interviews: [], resumes: [], research: [], researchCandidates: [], resumeId: '', jdAnalysis: null, selectedAudio: null, selectedResumeFile: null, editingResumeId: null, editingResearchId: null, pendingResearchMeta: null, noteQuestions: [], activeTask: null };
const ACCESS_TOKEN_KEY = 'autumn-assistant-access-token';
function provenanceLabel(value) { return ({ auto_fetched_unverified: '自动读取 · 未人工确认', manual_check_required: '需人工打开 / 摘录', citation_verified: '搜索引用已核对' })[value] || '来源状态未知'; }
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
  const material = ['job_description', 'resume_context', 'transcript', 'personal_notes', 'note_rehearsal']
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
let materialVersion = 0;
let materialBaseline = null;
let materialBaseRecord = null;
const pendingMaterialSaves = new Map();
function workspaceRoute(viewId) {
  if (viewId !== 'review-view') return viewId.replace('-view', '');
  if (app.reviewHome) return 'review';
  return app.selectedId ? 'interview/' + encodeURIComponent(app.selectedId) : 'new';
}
let visibleRoute = '';
const readingPositions = new Map();
history.scrollRestoration = 'manual';

function switchWorkspacePanels(viewId, previousScroll) {
  const route = workspaceRoute(viewId);
  const previousView = $('.view.active');
  const leavingContent = previousView?.contains(document.activeElement) || document.activeElement === $('#workspace-back');
  if (visibleRoute && route !== visibleRoute) readingPositions.set(visibleRoute, previousScroll);
  $('#review-view').dataset.home = String(Boolean(app.reviewHome));
  $$('.view').forEach(view => view.classList.toggle('active', view.id === viewId));
  if (viewId === 'research-view') renderResearchTools();
  if (route !== visibleRoute) {
    visibleRoute = route;
    if (leavingContent) $('#page-title').focus({preventScroll:true});
    return readingPositions.get(route) || 0;
  }
  return null;
}
function syncWorkspaceUrl(viewId, replace = false) {
  if (!workspaceReady) return;
  const route = workspaceRoute(viewId);
  if (location.hash === `#${route}`) return;
  // A newly saved interview replaces the form in the same browser history entry.
  const state = replace ? history.state : {workspaceFrom: location.hash.slice(1)};
  history[replace ? 'replaceState' : 'pushState'](state, '', `#${route}`);
}
function returnDestination(route) {
  if (route === 'review') return '工作台';
  if (route === 'new') return '录入页';
  if (Object.hasOwn(viewTitles, route + '-view')) return viewTitles[route + '-view'];
  if (!route?.startsWith('interview/')) return '';
  const round = app.interviews.find(row => 'interview/' + row.id === route);
  return round ? round.round_name || '面试档案' : '';
}
function returnToWorkspaceOrigin() {
  if (returnDestination(history.state?.workspaceFrom)) {
    history.back();
  } else {
    // A shared link has no in-app predecessor.
    history.replaceState(null, '', '#review');
    showReviewHome();
  }
}
function setView(viewId, previousScroll = window.scrollY) {
  navigationVersion++;
  const scrollTop = switchWorkspacePanels(viewId, previousScroll);
  $$('.nav-button').forEach(button => {
    const active = button.dataset.view === viewId;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  const reviewPage = viewId === 'review-view';
  const onHome = reviewPage && app.reviewHome;
  if (!onHome) $('#home-new-interview').hidden = true;
  const newDraft = hasNewMaterialDraft();
  for (const label of $$('.intake-label')) label.textContent = newDraft ? '继续录入' : '录入新面试';
  const record = reviewPage && !onHome ? app.current : null;
  const position = record && app.applications.find(item => item.id === record.application_id);
  $('#page-title').textContent = record ? (record.round_name || '本场面试')
    : onHome ? '面试工作台' : reviewPage ? '录入面试' : viewTitles[viewId];
  $('#top-eyebrow').textContent = record
    ? [record.company, position ? positionTitle(position) : record.role].filter(Boolean).join(' / ')
    : onHome ? new Date().toLocaleDateString('zh-CN', {month:'long', day:'numeric', weekday:'long'}) : '面试教练';
  const byline = $('#round-byline');
  byline.textContent = record?.date || '';
  byline.hidden = !byline.textContent;
  document.body.classList.toggle('reading-interview', Boolean(record));
  document.body.classList.toggle('entering-interview', reviewPage && !onHome && !record);
  syncWorkspaceUrl(viewId);
  const back = $('#workspace-back');
  back.hidden = !workspaceReady || onHome;
  back.textContent = '返回' + (returnDestination(history.state?.workspaceFrom) || '工作台');
  if (scrollTop !== null) window.scrollTo({top: scrollTop, behavior: 'instant'});
}
async function openWorkspaceLocation() {
  const route = location.hash.slice(1);
  const interview = /^interview\/([a-zA-Z0-9_-]+)$/.exec(route);
  if (interview) {
    const pane = history.state?.reviewPane;
    if (app.selectedId === interview[1]) {
      setHomeMode(false);
      if (pane) setReviewPane(pane);
      setView('review-view');
    } else if (app.interviews.some(item => item.id === interview[1])) {
      await loadInterview(interview[1], pane);
    } else {
      history.replaceState(null, '', '#review');
      showReviewHome();
      toast('这场面试已移除，或保存在另一份本地档案中。');
    }
    return;
  }
  const catalog = /^practice\/([a-zA-Z0-9_-]+)$/.exec(route);
  if (route === 'new' || catalog) {
    if (catalog) history.replaceState(null, '', '#new');
    openMaterialDraft('new');
    if (catalog) await openCatalogCase(catalog[1]);
    return;
  }
  const viewId = route + '-view';
  if (viewId === 'review-view' || !Object.hasOwn(viewTitles, viewId)) {
    if (route !== 'review') history.replaceState(null, '', '#review');
    showReviewHome();
  } else {
    const growthOrigin = growthReturnContext?.version === navigationVersion ? growthReturnContext.origin : null;
    setView(viewId);
    if (viewId === 'growth-view') {
      const version = navigationVersion;
      await refreshGrowthMemory();
      if (version === navigationVersion && growthOrigin?.isConnected) {
        growthOrigin.focus({preventScroll:true});
        growthOrigin.scrollIntoView({block:'nearest'});
      }
    }
  }
}
function interviewPayload() {
  const data = Object.fromEntries(interviewFields.map(name => [name, field(name).value]));
  const position = app.applications.find(item => item.id === app.applicationId);
  const draft = app.caseDraft;
  const team = !app.selectedId && !position && draft?.company === data.company && draft.role === data.role ? draft.team : '';
  const importCase = !app.selectedId && draft && draft.company === data.company && draft.role === data.role &&
    draft.team === (position?.team || team) && draft.date === data.date && draft.round_name === data.round_name;
  return {...data, ...(importCase && {practice_case_id: draft.id}), ...(team && {team}), ...(position && {application_id: position.id}), outcome_source: data.outcome ? 'self_reported' : '',
    resume_id: app.resumeId, resume_name: app.resumeName, jd_analysis: app.jdAnalysis,
    jd_profile: app.jdAnalysis?.jd_profile || null, research_context: app.researchCandidates};
}
function outcomeDisplay(value) { return ({ '': '暂未填写', pending: '等待结果', passed: '已通过（自报）', failed: '未通过（自报）' })[value] || '未识别状态'; }
function renderOutcomeFeedback() { const value = field('outcome')?.value || ''; const status = $('#outcome-feedback-status'); const note = $('#outcome-feedback-note'); if (!status || !note) return; status.textContent = outcomeDisplay(value); status.className = value ? `outcome-${value}` : ''; note.textContent = value ? '这是你主动回填的训练反馈，只用于长期记忆的样本统计，不用于推断录用概率，也不会改变本场评分。' : '面试结束后可以回来补填。它只作为你的训练反馈，不代表录用结果，也不会改变本场评分。'; }

function positionTitle(item) {
  const peers = app.applications.filter(other => other.company === item.company && other.role === item.role && other.team === item.team);
  const parts = [item.role, item.team];
  if (peers.length > 1) {
    const latest = app.interviews.find(round => round.application_id === item.id && round.date);
    if (latest) parts.push(latest.date);
    parts.push('档案 ' + item.id.slice(-6));
  }
  return parts.filter(Boolean).join(' · ');
}
function applicationLabel(item) {
  return item.company + ' · ' + positionTitle(item);
}
function textElement(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}
function smallButton(title, callback) {
  const button = textElement('button', title, 'secondary-button compact-button');
  button.type = 'button';
  button.onclick = callback;
  return button;
}
function evidenceNeeded(record) {
  if (typeof record?.needs_review_evidence === 'boolean') return record.needs_review_evidence;
  if (!record?.id || record.review_stale) return false;
  return app.interviews.find(row => row.id === record.id)?.needs_review_evidence === true;
}
function reviewIsUsable(row) {
  return Boolean(row?.has_review && !row.review_stale && !evidenceNeeded(row));
}
function archiveReviewLabel(row) {
  if (row.notes_only) return '面后速记';
  if (row.review_stale) return '材料已更新，待复盘';
  if (evidenceNeeded(row)) return '待补材料';
  return row.has_review ? '已复盘' : '待复盘';
}
function renderRound(item) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'interview-item';
  if (item.id === app.selectedId) {
    button.classList.add('active');
    button.setAttribute('aria-current', 'true');
  }
  const status = archiveReviewLabel(item);
  button.setAttribute('aria-label', [item.company, item.role, item.round_name, item.date, status].filter(Boolean).join(' · '));
  button.append(textElement('strong', item.round_name || '面试（未填轮次）', 'archive-title'),
    textElement('span', [item.date || '未填日期', status].join(' · '), 'archive-date'));
  button.onclick = () => loadInterview(item.id);
  return button;
}
function renderInterviewList() {
  const list = $('#interview-list');
  const filter = $('#archive-filter');
  const collapsed = new Set([...list.querySelectorAll('details[data-application]:not([open])')].map(el => el.dataset.application));
  const byId = new Map(app.applications.map(item => [item.id, []]));
  for (const interview of app.interviews) byId.get(interview.application_id)?.push(interview);
  const companies = new Map();
  const latest = id => (byId.get(id) || []).reduce((date, row) => row.date > date ? row.date : date, '');
  const ordered = [...app.applications].sort((a,b) => latest(b.id).localeCompare(latest(a.id)));
  for (const position of ordered) {
    if (!companies.has(position.company)) companies.set(position.company, []);
    companies.get(position.company).push(position);
  }
  const selected = companies.has(filter.value) ? filter.value : '';
  filter.replaceChildren(new Option('全部公司', ''));
  companies.forEach((positions, company) => filter.add(new Option(company, company)));
  filter.value = selected;
  $('#archive-filter-wrap').hidden = companies.size < 2;
  const visible = ordered.filter(item => !selected || item.company === selected);
  const count = visible.reduce((sum, item) => sum + item.round_count, 0);
  $('#interview-total').textContent = `${visible.length} 岗 · ${count} 场`;
  list.replaceChildren();
  if (!ordered.length) list.append(textElement('p', '还没有岗位申请。', 'empty-copy'));
  for (const [company, positions] of companies) {
    if (selected && selected !== company) continue;
    list.append(textElement('h3', company, 'archive-company-heading'));
    for (const position of positions) {
      const rounds = byId.get(position.id) || [];
      const group = document.createElement('details');
      group.className = 'archive-application';
      group.dataset.application = position.id;
      group.open = !collapsed.has(position.id) || app.applicationId === position.id;
      const heading = document.createElement('summary');
      heading.className = 'application-heading';
      heading.append(textElement('strong', positionTitle(position)),
        textElement('span', `${position.round_count} 场`));
      const actions = document.createElement('div');
      actions.className = 'application-actions';
      actions.append(smallButton('新增一轮', () => startRound(position)), smallButton('岗位资料', () => openApplicationDialog(position)));
      group.append(heading);
      const body = document.createElement('div');
      body.className = 'archive-rounds';
      const duplicates = rounds.filter(item => item.demo_duplicate);
      rounds.filter(item => !item.demo_duplicate).sort((a,b) => (a.date || '').localeCompare(b.date || '')).forEach(item => body.append(renderRound(item)));
      group.append(body);
      if (duplicates.length) {
        const history = document.createElement('details');
        history.className = 'archive-duplicates';
        history.open = duplicates.some(item => item.id === app.selectedId);
        history.append(textElement('summary', `历史示例副本（${duplicates.length}）`));
        duplicates.forEach(item => history.append(renderRound(item)));
        group.append(history);
      }
      group.append(actions);
      list.append(group);
    }
  }
}
function renderApplicationPicker() {
  const select = $('#application-picker');
  select.replaceChildren();
  if (!app.selectedId) select.add(new Option('选择已有岗位，或按下方资料新建', ''));
  for (const position of app.applications) select.add(new Option(applicationLabel(position), position.id));
  if (!app.selectedId) {
    const team = app.caseDraft?.company === field('company').value && app.caseDraft?.role === field('role').value ? app.caseDraft.team : '';
    select.add(new Option(team ? '新建岗位申请 · ' + team : '作为一次新的岗位申请保存', 'new'));
  }
  select.value = app.applicationId || '';
  field('company').readOnly = field('role').readOnly = Boolean(app.applicationId && app.applicationId !== 'new');
  updateApplicationMatch();
}
function suggestedApplications() {
  const clean = value => String(value || '').replace(/\s+/g, '').toLowerCase();
  const company = clean(field('company').value);
  const role = clean(field('role').value);
  const jd = clean(field('job_description').value);
  if (!company || (!role && !jd)) return [];
  return app.applications.filter(item => clean(item.company) === company &&
    ((role && clean(item.role) === role) || (jd && clean(item.job_description) === jd)));
}
function updateApplicationMatch() {
  const hint = $('#application-match');
  hint.replaceChildren();
  const matches = app.applicationId || app.selectedId ? [] : suggestedApplications();
  hint.hidden = !matches.length;
  if (!matches.length) return;
  hint.append(document.createTextNode('可能属于已有岗位。请选择归属，或选择另存为新申请。 '));
  for (const position of matches) hint.append(smallButton(applicationLabel(position), () => chooseApplication(position.id)));
}
function chooseApplication(id) {
  const previous = app.applications.find(item => item.id === app.applicationId);
  const position = app.applications.find(item => item.id === id);
  app.applicationId = id;
  if (position) {
    field('company').value = position.company;
    field('role').value = position.role;
    // A reassigned historical round keeps the materials actually used at that time.
    if (!app.selectedId) {
      const jd = field('job_description');
      if (!jd.value.trim() || (previous && jd.value === previous.job_description)) {
        if (jd.value !== (position.job_description || '')) {
          app.jdAnalysis = null;
          app.researchCandidates = [];
          renderJd();
          renderJdResearch({candidates: []});
        }
        jd.value = position.job_description || '';
      }
      const currentResume = field('resume_context').value;
      if ((!app.resumeId && !currentResume) || (previous && app.resumeId === previous.resume_id && currentResume === previous.resume_context)) {
        app.resumeId = position.resume_id || '';
        app.resumeName = position.resume_name || '';
        field('resume_context').value = position.resume_context || '';
        $('#resume-select').value = app.resumeId;
        $('#resume-preview').textContent = app.resumeName ? '本轮简历：' + app.resumeName : '暂未关联简历。';
      }
    }
  }
  renderApplicationPicker();
  setSaveState('有未保存修改');
}
function startRound(position) {
  parkMaterialDraft();
  if (!replaceNewDraft()) return;
  resetInterview();
  chooseApplication(position.id);
  renderInterviewList();
  if (smallScreen.matches) $('.archive-drawer').open = false;
  field('round_name').focus();
}
function openApplicationDialog(position = null) {
  const form = $('#application-form');
  form.reset();
  form.dataset.id = position?.id || '';
  $('#delete-application').hidden = !position || position.round_count !== 0;
  $('#application-dialog-title').textContent = position ? '岗位资料' : '新增岗位';
  for (const key of ['company','role','team','job_description']) form.elements[key].value = position?.[key] || '';
  const resumes = form.elements.resume_id;
  resumes.replaceChildren(new Option('暂不关联简历',''));
  for (const row of app.resumes) resumes.add(new Option(row.name, row.id));
  if (position?.resume_id && !app.resumes.some(r => r.id === position.resume_id)) {
    resumes.add(new Option(position.resume_name || '历史简历', position.resume_id));
  }
  resumes.value = position?.resume_id || '';
  $('#application-dialog').showModal();
}
async function saveApplication(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const id = form.dataset.id;
  const payload = Object.fromEntries(new FormData(form));
  const prior = app.applications.find(item => item.id === id);
  const button = $('#save-application');
  busy(button, true, '正在保存…');
  try {
    if (payload.resume_id && payload.resume_id !== prior?.resume_id) {
      const {resume} = await api('/api/resumes/' + encodeURIComponent(payload.resume_id));
      Object.assign(payload, {resume_name: resume.name, resume_context: resume.content});
    } else if (prior && payload.resume_id === prior.resume_id) {
      delete payload.resume_id;
    } else if (!payload.resume_id) {
      Object.assign(payload, {resume_name:'',resume_context:''});
    }
    const {application} = await api(id ? '/api/applications/' + encodeURIComponent(id) : '/api/applications',
      {method: id ? 'PATCH' : 'POST', body: JSON.stringify(payload)});
    await refreshInterviews();
    $('#application-dialog').close();
    if (!id && !hasNewMaterialDraft()) {
      startRound(application);
    } else {
      toast(!id ? '岗位已新增，原录入草稿已保留。' : '已保存岗位资料。');
    }
  } catch (error) { toast(error.message); } finally { busy(button,false,''); }
}
async function deleteEmptyApplication() {
  const id = $('#application-form').dataset.id;
  if (!id || !window.confirm('删除这个没有面试记录的岗位申请？')) return;
  try {
    await api('/api/applications/' + encodeURIComponent(id), {method: 'DELETE'});
    if (app.applicationId === id) app.applicationId = '';
    await refreshInterviews();
    $('#application-dialog').close();
    toast('已删除空岗位。');
  } catch (error) { toast(error.message); }
}
let homeExpanded = false;
const lastInterviewKey = 'autumn-workspace-last-interview';

function setHomeMode(onHome) {
  app.reviewHome = onHome;
}
function showReviewHome() {
  setHomeMode(true);
  setView('review-view');
  renderWorkspaceHome();
  if (workspaceReady) refreshGrowthMemory();
}
function resumeMaterialDraft() {
  setHomeMode(false);
  setReviewPane('material');
  setView('review-view');
}
async function openHomeRound(record) {
  if (app.selectedId === record.id && app.current) {
    setHomeMode(false);
    setView('review-view');
  } else {
    await loadInterview(record.id);
  }
}
function homeButton(label, action) {
  const button = textElement('button', label, 'home-link');
  button.type = 'button';
  button.onclick = action;
  return button;
}
function hasInterviewDraft() {
  if ($$('#note-questions-panel textarea').some(answer => answer.value.trim())) return true;
  if ($('#save-state').classList.contains('saved')) return false;
  return Boolean(app.selectedId || app.applicationId || app.selectedAudio ||
    interviewFields.some(name => name === 'coaching_mode' ? field(name).value !== 'auto' : name === 'status'
      ? field(name).value && field(name).value !== '待复盘'
      : field(name).value.trim()) ||
    app.resumeId);
}

function openNewInterview() {
  openMaterialDraft('new');
  window.scrollTo({top:0, behavior:'instant'});
  $('#page-title').focus({preventScroll:true});
}

function renderWorkspaceHome() {
  const rounds = app.interviews.filter(row => !row.demo_duplicate).sort((a, b) =>
    (b.date || '').localeCompare(a.date || '') || (b.updated_at || '').localeCompare(a.updated_at || ''));
  const reviewed = rounds.filter(reviewIsUsable);
  const lastId = app.selectedId || sessionStorage.getItem(lastInterviewKey);
  const last = rounds.find(row => row.id === lastId);
  const next = last || reviewed[0] || rounds[0];
  const draft = homeMaterialDraft();
  $('#home-new-interview').hidden = visibleRoute !== 'review' || !next || draft?.key === 'new';
  const resume = reviewIsUsable(next);
  $('#home-kicker').textContent = draft ? '尚未保存的材料' : next ? (last ? '上次打开' : resume ? '最近的复盘' : '待复盘') : '第一次使用';
  $('#home-headline').textContent = draft ? '继续整理面试材料' : next
    ? (resume && next.preview_question || [next.company, next.round_name || '面试'].filter(Boolean).join(' · '))
    : '从第一场面试开始';
  $('#home-context').textContent = draft ? draft.label || '本标签页保留了你刚才输入的内容。'
    : next ? [next.company, next.role, next.application_team, next.round_name, next.date].filter(Boolean).join(' · ')
    : '把面试官的问题和你的回答放在一起。从一次面试开始，练习怎样把经历讲清楚。';
  const main = $('#home-continue');
  main.textContent = draft ? '继续编辑' : next ? (resume ? '打开这场复盘' : next.notes_only ? '继续面后练习' : evidenceNeeded(next) ? '补录本场材料' : '打开面试材料') : '录入第一场面试';
  main.onclick = async () => {
    if (draft && draft.key !== 'new') return openMaterialDraft(draft.key);
    if (draft || !next) return openNewInterview();
    await openHomeRound(next);
    if (resume && app.selectedId === next.id && !app.reviewHome) setReviewPane('report');
    if (!resume && app.selectedId === next.id) {
      if (next.notes_only) field('note_rehearsal').focus();
      else editRoundTranscript();
    }
  };
  const secondary = $('#home-secondary');
  secondary.hidden = Boolean(draft || next);

  renderQuestionRevisitHome(Boolean(draft), reviewed);
  const list = $('#home-rounds');
  list.replaceChildren();
  $('#home-count').textContent = rounds.length ? rounds.length + ' 场' : '';
  $('#home-recent-heading').textContent = rounds.length ? '近期面试' : '准备岗位资料';
  if (!rounds.length) {
    list.append(textElement('p', app.applications.length ? '选择已建岗位，直接录入第一轮。' : '把目标岗位的 JD 和简历放在一起，以后新增轮次时可以直接带入。', 'home-note'));
    if (app.applications.length) {
      for (const position of app.applications) list.append(homeButton(applicationLabel(position), () => startRound(position)));
    } else {
      list.append(homeButton('新增岗位申请', () => openApplicationDialog()));
    }
  }
  const previewLimit = 5;
  for (const row of rounds.slice(0, homeExpanded ? undefined : previewLimit)) {
    const button = homeButton('', () => openHomeRound(row));
    button.className = 'home-round';
    const info = textElement('span', '', 'home-round-info');
    info.append(textElement('strong', [row.company || '面试', row.application_team].filter(Boolean).join(' · ')),
      textElement('small', row.role || '岗位待补'));
    const status = archiveReviewLabel(row);
    button.append(textElement('time', row.date ? row.date.slice(5).replace('-', '.') : '日期待补'), info,
      textElement('span', row.round_name || '面试', 'home-round-stage'),
      textElement('span', status, 'home-status' + (status === '已复盘' ? ' reviewed' : '')), textElement('span','›','home-arrow'));
    list.append(button);
  }
  $('#home-expand').hidden = rounds.length <= previewLimit;
  $('#home-expand').textContent = homeExpanded ? '收起列表' : '查看全部 ' + rounds.length + ' 场';
  $('#home-expand').setAttribute('aria-expanded', String(homeExpanded));
  const coaching = showTodayCoach(next, draft, main);
  if (coaching) secondary.hidden = true;
  $('#home-growth').hidden = coaching;
  if (!coaching) renderHomeGrowth(reviewed);
}
function renderHomeGrowth(reviewed) {
  const inScope = new Set((growthMemory?.timeline || []).map(row => row.id));
  reviewed = reviewed.filter(row => inScope.has(row.id));
  const growth = $('#home-growth-content');
  const previous = growth.querySelector('.home-evidence');
  const expanded = previous?.open;
  growth.replaceChildren();
  if (growthMemory) growth.append(textElement('small', growthPopulationLabel(growthMemory.scope), 'change-round'));
  const reportButton = $('#home-open-growth');
  reportButton.hidden = reviewed.length < 2;
  reportButton.onclick = () => { setView('growth-view'); refreshGrowthMemory(); };
  if (reviewed.length >= 2) {
    if (appendHomeChange(growth, reviewed)) return;
    const ids = new Set(reviewed.map(row => row.id));
    const repeated = growthMemory?.recurring_gaps?.find(gap => {
      const refs = gap.repeated_sources || [];
      return gap.status === 'recurring' && gap.repeat_reason && refs.every(ref => ids.has(ref.interview_id)) &&
        new Set(refs.map(ref => ref.interview_id)).size >= 2;
    });
    if (repeated) {
      const refs = repeated.repeated_sources;
      const count = new Set(refs.map(ref => ref.interview_id)).size;
      const reason = repeated.repeat_reason;
      const stop = reason.indexOf('。');
      const split = stop >= 8 && stop < reason.length - 1;
      growth.append(textElement('p', '反复出现 · ' + count + ' 场、' + refs.length + ' 处', 'home-finding'),
        textElement('p', split ? reason.slice(0,stop + 1) : reason, 'home-growth-title'));
      if (split) growth.append(textElement('p', reason.slice(stop + 1), 'home-reason-detail'));
      const details = document.createElement('details');
      details.className = 'home-evidence';
      details.open = expanded ?? refs.length <= 2;
      details.append(textElement('summary', '核对原话'));
      for (const [index, ref] of refs.entries()) {
        const quote = document.createElement('blockquote');
        const byline = textElement('small', [ref.date, ref.company, ref.round_name, ref.line && '候选人 · 第 ' + ref.line + ' 行'].filter(Boolean).join(' · '));
        byline.id = 'home-source-' + index;
        quote.append(textElement('p', ref.evidence), byline);
        if (ref.question_id) {
          const edit = homeButton('练这道题', () => openHomePractice(ref.interview_id, ref.question_id, edit));
          edit.dataset.sourceInterview = ref.interview_id;
          edit.dataset.sourceQuestion = ref.question_id;
          edit.setAttribute('aria-describedby', byline.id);
          quote.append(edit);
        }
        details.append(quote);
      }
      growth.append(details);
    } else {
      growth.append(textElement('p', '可对照 ' + reviewed.length + ' 场复盘', 'home-growth-title'));
      for (const row of reviewed.slice(0, 2)) {
        const item = textElement('p', '', 'home-source');
        item.append(textElement('small', row.date || '未填写日期'), textElement('span', [row.company,row.application_team,row.round_name].filter(Boolean).join(' · ')));
        growth.append(item);
      }
    }
  } else {
    growth.append(textElement('p', reviewed.length ? '再完成一场复盘' : '从两场同类问题看变化', 'home-growth-title'),
      textElement('p', '两场复盘积累后，可对照原问、首答和追问，看看上次靠提示的内容，这次有没有主动说出。', 'home-note'));
  }
}
function renderMetrics() {
  const independent = app.interviews.filter(item => !item.demo_duplicate);
  $('#metric-total').textContent = independent.length;
  const reviewed = independent.filter(reviewIsUsable);
  $('#metric-actions').textContent = reviewed.reduce((sum, item) => sum + item.open_actions, 0);
  $('#metric-reviews').textContent = reviewed.length;
  const usable = app.research.filter(item => item.usable).length;
  $('#metric-research').textContent = usable;
  $('#research-nav-count').textContent = usable;
  $('#research-nav-count').hidden = !usable;
}
async function refreshInterviews() {
  const snapshot = await api('/api/interviews');
  app.practiceWorkspace = Boolean(snapshot.practice_workspace);
  if (app.practiceWorkspace) {
    $('#workspace-kind').textContent = 'INTERVIEW COACH';
    $('#brand-home').setAttribute('aria-label', '面试教练 · 返回练习工作台');
    $('.local-note p').textContent = '练习与个人档案分开保存。转写、生成报告和搜索会调用配置的服务。';
  }
  app.interviews = snapshot.interviews;
  app.revisit = snapshot.question_revisit || null;
  syncRevisitButtons();
  app.applications = snapshot.applications || [];
  renderInterviewList();
  renderApplicationPicker();
  renderMetrics();
  renderResumeLinks();
  if (app.reviewHome) renderWorkspaceHome();
}
async function refreshResumes() { app.resumes = (await api('/api/resumes')).resumes; const select = $('#resume-select'); const old = app.resumeId; select.replaceChildren(new Option('暂不关联简历', '')); app.resumes.forEach(item => select.add(new Option(`${item.name}${item.target_role ? ' · ' + item.target_role : ''}`, item.id))); select.value = old; renderResumeList(); }
async function refreshResearch() { const data = await api('/api/research'); app.research = data.research; updateLibraryFilters(); $('#research-total').textContent = data.stats.total; $('#research-usable').textContent = data.stats.usable; $('#research-review').textContent = data.stats.needs_review; renderResearchList(); renderMetrics(); }

const validationLabels = {
  supported: '首答已展示训练行为', recurring: '同一缺口再现', inconclusive: '改善尚未确认', pending: '等待后续原话',
};
function validationScoreChange(value) {
  return value.delta == null ? '' : `能力分 ${value.before_score} → ${value.after_score}（${value.delta > 0 ? '+' : ''}${value.delta}）`;
}
function renderValidationHint(record = app.current) { const root = $('#validation-hint'); if (!root) return;
  if (hasRefinedPractice(record?.review?.coaching_check) && !record.review_stale) {
    root.hidden = false;
    root.textContent = '下次先练 · ' + record.review.coaching_check.practice;
    return;
  }
  const action = record?.review?.action_plan?.find(item => item.is_primary) || record?.review?.action_plan?.[0]; root.hidden = !action || Boolean(record?.review_stale); root.textContent = action ? `训练行动：${action.action} · 验证状态：${validationLabels[action.validation?.status] || '等待后续原话'}` : ''; }
function resetInterview() {
  // Clearing a long report can immediately clamp the document scroll position.
  const previousScroll = window.scrollY;
  ++materialVersion;
  intakeCreationId = '';
  materialBaseline = materialBaseRecord = null;
  setHomeMode(false);
  app.caseDraft = null;
  app.applicationId = '';
  app.resumeName = '';
  app.selectedId = null;
  app.current = null;
  app.resumeId = '';
  app.jdAnalysis = null;
  app.researchCandidates = [];
  renderResumeSnapshot(null);
  clearRoundInputs();
  interviewFields.forEach(name => field(name).value = name === 'status' ? '待复盘' : name === 'coaching_mode' ? 'auto' : '');
  field('transcript').required = true;
  $('#after-notes').open = false;
  $('#case-materials').open = false;
  $('#resume-select').value = '';
  $('#resume-preview').textContent = '选择一份简历；保存面试时会记录当时的内容快照。';
  $('#jd-analysis').hidden = true;
  $('#jd-research-handoff').hidden = true;
  $('#consent-check').checked = false;
  $('#delete-interview').hidden = true;
  renderValidationHint(null);
  renderOutcomeFeedback();
  updateSensitiveWarning();
  setSaveState('未保存');
  setReviewState('等待资料');
  renderReview(null);
  renderApplicationPicker();
  setReviewPane('material');
  $('.material-extras').open = false;
  renderInterviewList();
  setView('review-view', previousScroll);
}
function isExampleReview(review) {
  return ['practice_replay', 'general_example'].includes(review?.review_origin);
}
function canReplayCase(payload) {
  const mode = app.caseDraft?.coaching_mode || 'pm';
  return ['auto', mode].includes(payload.coaching_mode) && payload.practice_case_id && app.caseDraft?.transcript === payload.transcript.trim() &&
    app.caseDraft.job_description === payload.job_description.trim() && !payload.resume_id &&
    !payload.resume_context && !payload.personal_notes && !payload.note_rehearsal && !payload.jd_analysis && !payload.research_context?.length;
}

function updateCaseSaveState() {
  const available = !app.selectedId && app.caseDraft && canReplayCase(interviewPayload());
  const note = $('#case-review-note');
  note.hidden = Boolean(app.selectedId || !app.caseDraft);
  note.textContent = available ? '保存时会带入该场的示例复盘，不会调用模型。'
    : '材料已改动。保存后不会套用示例评分，可以按新材料生成复盘。';
  const save = $('#save-button');
  save.dataset.label = available ? '保存并查看示例复盘' : '保存档案';
  if (!save.disabled) save.textContent = save.dataset.label;
  save.classList.toggle('with-example', Boolean(available));
  const generate = $('#review-button');
  generate.dataset.label = available || isExampleReview(app.current?.review)
    ? '用模型重新复盘' : '生成面试复盘';
  if (!generate.disabled) generate.textContent = generate.dataset.label;
  refreshSourceControls();
}

function setSaveState(text, kind = '') {
  updateCaseSaveState();
  $('#save-state').textContent = text;
  $('#save-state').className = `save-state ${kind}`;
  $('#discard-intake').hidden = Boolean(app.selectedId) || !hasInterviewDraft();
}
function setReviewState(text, kind = '') { $('#review-state').textContent = text; $('#review-state').className = `review-state ${kind}`; }
function renderResumeSnapshot(record) {
  const details = $('#resume-snapshot');
  details.hidden = !record?.resume_context;
  details.open = false;
  details.querySelector('pre').textContent = record?.resume_context || '';
}
function clearRoundInputs() {
  app.selectedAudio = null;
  for (const selector of ['#audio-file', '#transcript-file']) $(selector).value = '';
  $('#audio-state').textContent = '尚未选择录音';
  app.noteQuestions = [];
  renderNoteQuestions([]);
}
function fillInterview(record) { field('transcript').required = !record?.id || Boolean(record.transcript); $('#after-notes').open = Boolean(record?.personal_notes || record?.note_rehearsal); renderResumeSnapshot(record); interviewFields.forEach(name => field(name).value = record?.[name] || (name === 'coaching_mode' ? 'auto' : '')); app.resumeId = record?.resume_id || ''; app.researchCandidates = record?.research_context || []; $('#resume-select').value = app.resumeId; $('#delete-interview').hidden = !record?.id; app.jdAnalysis = record?.jd_analysis || (record?.jd_profile ? { role_title: record.role, jd_profile: record.jd_profile } : null); if (app.jdAnalysis && record?.jd_profile) app.jdAnalysis.jd_profile = record.jd_profile; renderValidationHint(record); renderOutcomeFeedback(); updateSensitiveWarning(); renderJd(); renderJdResearch({ candidates: app.researchCandidates, search_meta: app.researchCandidates.length ? { result_count: app.researchCandidates.length, platform_label: '已保存线索' } : null }); $('#resume-preview').textContent = record?.resume_name ? `已关联：${record.resume_name}。此场面试已保存当时的简历快照。` : '暂未关联简历。'; }
async function loadInterview(id, pane) {
  const version = ++navigationVersion;
  try {
    const record = (await api(`/api/interviews/${encodeURIComponent(id)}`)).interview;
    if (version !== navigationVersion) return;
    const previousScroll = window.scrollY;
    parkMaterialDraft();
    ++materialVersion;
    clearRoundInputs();
    setHomeMode(false);
    app.current = record;
    app.selectedId = id;
    sessionStorage.setItem(lastInterviewKey, id);
    const filter = $('#archive-filter');
    if (filter.value && filter.value !== record.company) filter.value = '';
    app.applicationId = record.application_id || '';
    app.resumeName = record.resume_name || '';
    materialBaseRecord = structuredClone(record);
    fillInterview(record);
    renderApplicationPicker();
    materialBaseline = interviewPayload();
    setReviewPane(record.review && !record.review_stale ? 'report' : 'material');
    if (smallScreen.matches) $('.archive-drawer').open = false;
    $('.material-extras').open = false;
    $('#consent-check').checked = false;
    setSaveState('已保存', 'saved');
    restoreMaterialDraft(id);
    if (pane) setReviewPane(pane);
    renderSavedReviewState(record);
    renderReview(record.review);
    renderInterviewList();
    setView('review-view', previousScroll);
  } catch (error) { if (version === navigationVersion) toast(error.message); }
}
function saveInterview() {
  const version = materialVersion;
  if (pendingMaterialSaves.has(version)) return pendingMaterialSaves.get(version);
  const save = persistInterview(version).finally(() => pendingMaterialSaves.delete(version));
  pendingMaterialSaves.set(version, save);
  return save;
}

function changedMaterial(values, base) {
  return Object.fromEntries(Object.entries(values).filter(([name, value]) =>
    JSON.stringify(value) !== JSON.stringify(base[name])));
}

async function persistInterview(version) {
  const button = $('#save-button');
  const selectedId = app.selectedId;
  if (!selectedId && !intakeCreationId && !app.applicationId && suggestedApplications().length) {
    $('#application-picker').focus();
    throw Error('找到相似岗位，请选定本轮归属，或选择作为新的岗位申请保存。');
  }
  if (!collectNoteAnswers()) throw Error('请缩短面后速记后再保存。');
  const payload = interviewPayload();
  const update = selectedId ? changedMaterial(payload, materialBaseline) : {...payload};
  if (selectedId) {
    const resumeFields = ['resume_id', 'resume_name', 'resume_context'];
    if (resumeFields.some(name => name in update)) {
      for (const name of resumeFields) update[name] = payload[name];
    }
    update.expected_fields = Object.fromEntries(Object.keys(update).map(name => [name, materialBaseRecord[name] ?? null]));
  } else {
    intakeCreationId ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), value =>
      value.toString(16).padStart(2, '0')).join('');
    update.client_creation_id = intakeCreationId;
    if (canReplayCase(payload)) update.include_practice_review = true;
  }
  busy(button, true, '正在保存...');
  try {
    const data = await api(selectedId ? `/api/interviews/${selectedId}` : '/api/interviews', {
      method: selectedId ? 'PUT' : 'POST',
      body: JSON.stringify(update),
    });
    const record = data.interview;
    const sameEditor = app.selectedId === selectedId && materialVersion === version;
    finishMaterialDraftSave(selectedId || 'new', record.id, data.reused ? record : payload, update.client_creation_id, sameEditor);
    if (sameEditor) {
      const latest = interviewPayload();
      const localEdits = changedMaterial(latest, payload);
      const previousReview = app.current?.review;
      const wasStale = app.current?.review_stale;
      app.selectedId = record.id;
      sessionStorage.setItem(lastInterviewKey, record.id);
      app.current = record;
      intakeCreationId = '';
      app.applicationId = record.application_id || '';
      app.resumeName = record.resume_name || '';
      materialBaseRecord = structuredClone(record);
      fillInterview(record);
      renderApplicationPicker();
      materialBaseline = interviewPayload();
      if (data.reused) {
        // The original POST succeeded before its response was lost. Keep any
        // edits made before retrying as changes to that same saved interview.
        for (const name of interviewFields) {
          if (latest[name].trim() !== materialBaseline[name].trim()) localEdits[name] = latest[name];
        }
        if (!latest.application_id) delete localEdits.application_id;
        delete localEdits.practice_case_id;
        delete localEdits.team;
      }
      for (const name of interviewFields) if (Object.hasOwn(localEdits, name)) field(name).value = localEdits[name];
      if ('application_id' in localEdits) app.applicationId = localEdits.application_id;
      if ('resume_id' in localEdits) {
        app.resumeId = localEdits.resume_id;
        app.resumeName = latest.resume_name;
        $('#resume-select').value = app.resumeId;
        $('#resume-preview').textContent = app.resumeName || '暂未关联简历。';
      }
      if ('jd_analysis' in localEdits) {
        app.jdAnalysis = localEdits.jd_analysis;
        renderJd();
      }
      if ('research_context' in localEdits) {
        app.researchCandidates = localEdits.research_context;
        renderJdResearch({candidates: app.researchCandidates});
      }
      renderApplicationPicker();
      renderOutcomeFeedback();
      updateSensitiveWarning();
      renderRoundMaterial();
      const filter = $('#archive-filter');
      if (filter.value && filter.value !== record.company) filter.value = '';
      if (wasStale !== record.review_stale || JSON.stringify(previousReview) !== JSON.stringify(record.review)) {
        renderSavedReviewState(record);
        renderReview(record.review);
      }
      if ($('#review-view').classList.contains('active')) {
        syncWorkspaceUrl('review-view', !selectedId);
        setView('review-view');
      }
      if (Object.keys(localEdits).length) setSaveState('有未保存修改');
      else setSaveState('已保存', 'saved');
      if ((record.personal_notes || record.note_rehearsal) && !record.transcript) renderSavedReviewState(record);
    }
    await refreshInterviews();
    return record;
  } catch (error) {
    if (error.payload?.code === 'practice_case_exists') await refreshInterviews();
    throw error;
  } finally {
    busy(button, false, '');
  }
}

function editRoundTranscript() {
  setReviewPane('material');
  field('transcript').focus();
}
function downloadRoundTranscript() {
  const record = app.current;
  const transcript = (record?.transcript || '');
  if (!record?.id || !transcript) return;
  const file = new Blob([transcript], {type: 'text/plain;charset=utf-8'});
  const url = URL.createObjectURL(file);
  const a = document.createElement('a');
  const name = [record.date, record.company, record.role, record.round_name, record.id.slice(-6)].filter(Boolean).join('-');
  a.download = name.replace(/[\\/:*?"<>|]/g, '-') + '-面试转写.txt';
  a.href = url;
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function renderRoundMaterial() {
  const record = app.current;
  const transcript = (record?.transcript || '');
  const box = $('#round-material');
  const preview = $('#round-material-preview');
  $('#editor-download-transcript').hidden = !record?.id || !transcript;
  box.hidden = !record?.id || !record.review;
  const toggle = $('#round-transcript-toggle');
  if (preview.dataset.round !== record?.id || preview.querySelector('pre').textContent !== transcript) {
    preview.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
  }
  preview.dataset.round = record?.id || '';
  preview.querySelector('pre').textContent = transcript;
  if (box.hidden) return;
  const missing = evidenceNeeded(record) && !record.review_stale;
  const showLinks = !missing && !record.review_stale;
  box.classList.toggle('round-material-needed', missing || !transcript);
  box.querySelector('.round-material-heading').hidden = Boolean(transcript) && !missing;
  $('#round-material-title').textContent = missing ? '本场档案待补材料' : '暂无已保存的转写';
  $('#round-material-info').textContent = missing
    ? '上次复盘没有可核对的回答。请打开材料检查原问和你的回答。' : '';
  const questionCount = record.review.questions?.length || 0;
  const questions = box.querySelector('[data-report-section="round-questions"]');
  questions.textContent = '逐题复盘' + (questionCount ? ' · ' + questionCount : '');
  questions.hidden = !questionCount;
  box.querySelector('[data-report-section="round-actions"]').hidden = !record.review.action_plan?.length;
  box.querySelector('.report-jumps').hidden = !showLinks;
  box.querySelector('.report-tools').hidden = !showLinks && !transcript;
  toggle.hidden = !transcript;
  toggle.textContent = '查看转写' + (transcript ? ' · ' + transcript.length.toLocaleString('zh-CN') + ' 字' : '');
}
function renderSavedReviewState(record) {
  const needsEvidence = evidenceNeeded(record);
  const label = (record.personal_notes || record.note_rehearsal) && !record.transcript ? '仅速记 · 未评分' : record.review_stale ? '材料已更新，待复盘' : needsEvidence ? '待补材料'
    : record.review?.review_origin === 'general_example' ? '通用面试 · 合成示例' : record.review?.review_origin === 'practice_replay' ? '历史示例复盘' : record.review?.coaching_mode === 'general' ? '通用面试' : record.review?.coaching_mode === 'pm' ? '产品经理专项' : record.review ? '已生成' : '等待复盘';
  setReviewState(label, record.review && !record.review_stale && !needsEvidence ? 'ready' : '');
}
function setReviewPane(pane) {
  renderRoundMaterial();
  const hasReport = Boolean(app.current?.review);
  const showReport = pane === 'report' && hasReport;
  if (workspaceReady && app.selectedId && location.hash === '#interview/' + encodeURIComponent(app.selectedId)) {
    const reviewPane = showReport ? 'report' : 'material';
    if (history.state?.reviewPane !== reviewPane) history.replaceState({...history.state, reviewPane}, '');
  }
  $('#interview-form').hidden = showReport;
  $('#review-panel').hidden = !showReport;
  for (const button of $$('[data-review-pane]')) {
    const reportButton = button.dataset.reviewPane === 'report';
    button.disabled = reportButton && !hasReport;
    button.setAttribute('aria-pressed', String(reportButton === showReport));
  }
}
function reviewSection(title) { const section = document.createElement('section'); section.className = 'review-section'; const heading = document.createElement('h4'); heading.textContent = title; section.append(heading); return section; }
function renderCoachItems(root, title, items, detailKey) {
  if (!items?.length) return;
  const section = reviewSection(title);
  const grid = textElement('div', '', 'coach-grid');
  for (const item of items) {
    const card = textElement('article', '', 'coach-item');
    card.append(textElement('strong', item.title || '观察项'),
      renderDiagnosticEvidence(item) || textElement('p', '缺少本场引文，待核对。', 'evidence'),
      textElement('p', item[detailKey] || '', 'detail'));
    grid.append(card);
  }
  section.append(grid);
  root.append(section);
}
const confidenceLabels = {high: '高', medium: '中', low: '低'};
const diagnosisStatuses = {observed: '已计分', contradicted: '回答有冲突', missing: '缺少依据', unverified: '引文待核对', not_applicable: '本场不适用'};

function hasDimensionScore(dimension) {
  return Number.isFinite(dimension.score) && ['observed', 'contradicted'].includes(dimension.status);
}

function coverageLabel(value) {
  return Number.isFinite(value) ? Math.round(value * 100) + '%' : '未记录';
}

function archivedDiagnosis() {
  return app.current?.review_stale || app.current?.transcript_cleared || !app.current?.transcript;
}

function renderDiagnosticEvidence(item) {
  const quote = typeof item.evidence === 'string' ? item.evidence.trim() : '';
  if (!quote || quote === '（无转写原文可佐证）') return null;
  const source = item.evidence_source;
  const archived = archivedDiagnosis();
  const rawLine = !archived && Number.isInteger(source?.line) && app.current.transcript.split(/\r?\n/)[source.line - 1];
  const speaker = {candidate:'候选人', note:'面后手记'}[source?.role];
  // Source lines may retain quotation marks and timestamps ignored by the backend matcher.
  const normalise = text => text.replace(/\[\d{1,2}:\d{2}(?::\d{2})?\]/g, '').replace(/["'“”‘’《》「」\s]/g, '');
  const needle = normalise(quote);
  const cited = typeof source?.quote === 'string' ? normalise(source.quote) : '';
  if (!rawLine || !speaker || !needle || !cited.includes(needle) || !normalise(rawLine).includes(cited)) {
    return textElement('p', (archived ? '原报告摘录 · ' : '报告摘录（来源待核对） · ') + quote, 'diagnosis-excerpt');
  }
  const details = textElement('details', '', 'diagnosis-source');
  const summary = textElement('summary', '');
  summary.append(textElement('span', '“' + quote + '”', 'diagnosis-quote'),
    textElement('small', speaker + ' · 第 ' + source.line + ' 行　查看原文'));
  details.append(summary, textElement('blockquote', rawLine));
  return details;
}

function renderScoreSummary(review) {
  const summary = review.score_summary || {};
  const quality = review.review_quality || {};
  const skills = review.skill_diagnosis || [];
  const rated = skills.filter(skill => Number.isFinite(skill.score));
  const withDetail = rated.filter(skill => skill.dimensions?.some(hasDimensionScore));
  const hasScore = Number.isFinite(summary.coach_score) && summary.coach_score > 0;
  const includesOldScores = hasScore && (rated.length === 0 || withDetail.length < rated.length);
  const archived = archivedDiagnosis();
  const card = textElement('section', '', 'score-summary');
  card.innerHTML = '<div class="score-summary-main"><span class="eyebrow">本场训练分</span><strong></strong><span></span></div><div class="score-summary-stats"></div>';
  if (archived) {
    card.querySelector('.score-summary-main .eyebrow').textContent = '原报告训练分';
  } else if (includesOldScores) {
    card.querySelector('.score-summary-main .eyebrow').textContent = withDetail.length ? '训练分（含历史评分）' : '历史训练分';
  }
  card.querySelector('.score-summary-main strong').textContent = hasScore ? summary.coach_score + '/100' : '未评分';
  const band = card.querySelector('.score-summary-main span:last-child');
  if (archived) band.textContent = '以下分数与依据均取自当时保存的报告，当前无法核对原稿。';
  else if (includesOldScores) band.textContent = withDetail.length ? '部分能力只保存了历史总评。' : '旧档案保存的原分数，缺少分项评分明细。';
  else band.textContent = hasScore ? summary.training_band || '' : (rated.length ? '本报告未记录综合训练分' : '当前诊断缺少可计分的能力依据');
  if (summary.score_scope === 'dimensions_only') {
    const dimensions = withDetail.flatMap(skill => skill.dimensions.filter(hasDimensionScore));
    card.querySelector('.eyebrow').textContent = '本场已观察到的分项';
    card.querySelector('.score-summary-main strong').textContent = dimensions.length === 1
      ? dimensions[0].label + ' ' + dimensions[0].score + '/5' : dimensions.length + ' 项有评分';
    band.textContent = '评分证据覆盖 ' + coverageLabel(quality.evidence_coverage) + '，仅展示分项表现。';
    if (Number.isFinite(summary.historical_coach_score)) {
      const history = textElement('details', '');
      history.append(textElement('summary', '查看原报告记载的分数'), textElement('p',
        '原报告记录了 ' + summary.historical_coach_score + '/100。现有材料能够支持的分项列在下方。'));
      card.append(history);
    }
  }
  const stats = card.querySelector('.score-summary-stats');
  for (const [label, value] of [['分项证据覆盖', coverageLabel(quality.evidence_coverage)],
    ['诊断置信度', confidenceLabels[quality.confidence] || '未记录'],
    ['有分项评分的能力', skills.length ? withDetail.length + ' / ' + skills.length + ' 项' : '未记录']]) {
    const stat = textElement('div', '');
    stat.append(textElement('span', label), textElement('strong', value));
    stats.append(stat);
  }
  const priorities = (summary.priority_skills || []).map(id => skills.find(skill => skill.skill_id === id)?.skill_name).filter(Boolean);
  if (priorities.length) card.append(textElement('p', '优先练习 · ' + priorities.join('、'), 'score-summary-note'));
  const check = review.coaching_check;
  const fromAction = hasRefinedPractice(check) && (review.questions || []).find(q => q.question_id === check.question_id);
  const practice = !archived && (fromAction || (review.questions || [])
    .filter(q => q.question_id && hasQuestionAssessment(q) && q.evidence_quality === 'verified' &&
      q.evidence_source?.role === 'candidate' && q.evidence_source.quote && q.next_practice?.trim() &&
      Number.isFinite(q.score) && q.score >= 1 && q.score <= 3)
    .sort((a, b) => a.score - b.score)[0]);
  if (practice) {
    const block = textElement('div', '', 'diagnosis-practice');
    const jump = smallButton('打开这道原题', () => {
      const target = $$('.question-item').find(row => row.dataset.questionId === practice.question_id);
      target?.focus({preventScroll: true});
      target?.scrollIntoView({block: 'start'});
    });
    const source = fromAction ? check.source : practice.evidence_source;
    const score = Number.isFinite(practice.score) ? ' · ' + practice.score + '/5' : '';
    block.append(textElement('strong', '下次练这道题'), textElement('p', practice.question + score),
      renderDiagnosticEvidence({evidence: source.quote, evidence_source: source}),
      textElement('p', fromAction ? check.practice : practice.next_practice), jump);
    card.append(block);
  }
  if (quality.data_quality) {
    const note = ['高', '中', '低'].includes(quality.data_quality) ? '材料质量 · ' + quality.data_quality : quality.data_quality;
    const details = textElement('details', '', 'score-summary-note');
    details.append(textElement('summary', '材料质量说明'), textElement('p', note));
    card.append(details);
  }
  const outcome = app.current?.outcome;
  card.append(textElement('p', outcome ? '本场结果（自报） · ' + outcomeDisplay(outcome) : '面试结果 · 可在面试材料中自愿填写', 'score-summary-outcome'));
  const by = review.scored_by || {};
  const timestamp = new Date(by.scored_at);
  const origin = by.provider === 'demo_fixture' ? '内置合成示例 · 预设评分'
    : [by.provider, by.model, by.prompt_version && by.prompt_version !== 'legacy_unknown' && '提示词 ' + by.prompt_version,
      Number.isFinite(timestamp.getTime()) && by.scored_at && timestamp.toLocaleString('zh-CN', {hour12:false})]
      .filter(part => part && part !== 'legacy_unknown').join(' · ');
  const provenance = review.review_origin === 'practice_replay' ? '历史示例复盘 · ' : '评分记录 · ';
  if (origin) card.append(textElement('p', provenance + origin, 'score-summary-provenance'));
  return card;
}

function hasRefinedPractice(check) {
  return ['counterevidence', 'practice_refined'].includes(check?.status);
}

function renderPracticeLead(review) {
  const card = textElement('section', '', 'practice-lead');
  const actions = review.action_plan || [];
  const action = actions.find(item => item.is_primary) || actions[0];
  const check = review.coaching_check || action?.coaching_check;
  const questions = review.questions || [];
  const question = questions.find(item => item.question_id && item.question_id === check?.question_id)
    || questions.find(item => item.evidence_source && item.next_practice);
  const correction = hasRefinedPractice(check) ? check : null;
  const citedAction = check?.status === 'cited' && action?.id;
  const source = correction?.source || (citedAction ? check.source : question?.evidence_source);
  const practice = correction?.practice || (citedAction && action.action) || question?.next_practice || action?.action;
  if (!practice) return null;
  const main = textElement('div', '', 'practice-main');
  const evidence = textElement('div', '', 'practice-evidence');
  const instruction = practice.match(/^(.{6,36})[：:]\s*(.{4,})$/u);
  main.append(textElement('p', '这一场，先练这一步', 'practice-lead-label'), textElement('h4', instruction?.[1] || practice));
  if (instruction) main.append(textElement('p', instruction[2], 'practice-step'));
  if (question?.question) {
    evidence.append(textElement('p', '面试官原题', 'practice-evidence-label'),
      textElement('p', question.question, 'practice-question-text'));
  }
  if (source) {
    const stages = {first_answer: '首答', supplement: '补答'};
    const stage = stages[source.stage] || '回答';
    evidence.append(textElement('p', `你的${stage} · 转写第 ${source.line} 行`, 'practice-evidence-label'),
      textElement('blockquote', source.quote, 'evidence'));
  } else {
    evidence.append(textElement('p', '这条练习建议还缺少可核对的本题原话。', 'practice-step'));
  }
  if (correction) main.append(textElement('p', [correction.finding, ...(correction.success_criteria || [])].join(' '), 'practice-step'));
  if (!correction && citedAction && action.success_criteria?.length) {
    main.append(textElement('p', action.success_criteria.slice(0, 2).join(' '), 'practice-step'));
  }
  card.append(main, evidence);
  if (!citedAction && question?.advice_id) {
    const controls = textElement('div', '', 'practice-commands');
    const editor = textElement('div', '', 'lead-editor');
    editor.id = 'lead-editor';
    editor.hidden = true;
    appendQuestionPractice(editor, app.selectedId, question);
    const edit = smallButton('重练这道题', () => {
      editor.hidden = !editor.hidden;
      edit.setAttribute('aria-expanded', String(!editor.hidden));
      edit.textContent = editor.hidden ? '重练这道题' : '收起试答';
      if (!editor.hidden) editor.querySelector('textarea')?.focus();
    });
    edit.setAttribute('aria-expanded','false');
    edit.setAttribute('aria-controls',editor.id);
    const history = smallButton('', () => {
      const open = editor.hidden;
      if (open) edit.click();
      const records = editor.querySelector('[data-practice-question]');
      records?.setAttribute('tabindex', '-1');
      records?.focus();
    });
    history.className = 'practice-history';
    history.dataset.advice = question.coaching_practice?.advice_id || question.advice_id;
    card.dataset.interviewId = app.selectedId || '';
    card.dataset.questionId = question.question_id || '';
    updatePracticeCount(history, question.attempts);
    controls.append(edit, history);
    main.append(controls);
    card.append(editor);
  }
  if (action?.id) {
    const group = textElement('div', '', 'practice-commands');
    if (citedAction || correction) group.append(scenarioButton(app.current, action));
    const jump = smallButton('打开训练行动', () => focusTraining(action.id));
    jump.classList.add('practice-history');
    group.append(jump);
    main.append(group);
  }
  return card;
}

function updatePracticeCount(button, attempts) {
  const total = attempts?.length || 0;
  const count = (attempts || []).filter(row => row.advice_id === button.dataset.advice).length;
  button.hidden = !total;
  button.textContent = count ? `本项建议已练 ${count} 次 · 查看试答` : '查看本题过往试答';
}

window.addEventListener('practice:saved', event => {
  const {interviewId, questionId, attempts} = event.detail;
  const lead = $('#round-lead .practice-lead');
  if (lead?.dataset.interviewId !== interviewId || lead.dataset.questionId !== questionId) return;
  updatePracticeCount(lead.querySelector('.practice-history'), attempts);
});

function renderSkillCard(skill) {
  const card = document.createElement('article');
  card.className = 'skill-score';
  card.innerHTML = '<div class="skill-score-head"><div><strong></strong><small></small></div><span></span></div><div class="skill-evidence"></div><p class="skill-diagnosis-copy"></p><details class="skill-basis"><summary>展开评分依据</summary><div class="dimension-list"></div><div class="evidence-profile" hidden></div><div class="skill-gap-list"></div><div class="practice-plan"></div></details>';
  const parts = skill.dimensions || [];
  const scored = parts.filter(hasDimensionScore);
  const legacy = Number.isFinite(skill.score) && !scored.length;
  card.querySelector('.skill-score-head strong').textContent = skill.skill_name || 'PM 能力';
  const subtitle = card.querySelector('.skill-score-head small');
  subtitle.textContent = legacy ? '旧档案只保存了能力总评' : [
    parts.length ? scored.length + ' / ' + parts.length + ' 项已计分' : '',
    scored.length ? '加权证据覆盖 ' + coverageLabel(skill.evidence_coverage) : '',
    scored.length ? '置信度' + (confidenceLabels[skill.confidence] || '未记录') : '',
  ].filter(Boolean).join(' · ');
  const badge = card.querySelector('.skill-score-head > span');
  const prefix = legacy ? '历史评分 ' : archivedDiagnosis() ? '原报告 ' : '';
  badge.textContent = skill.score == null ? '未评分' : prefix + skill.score + '/5';
  if (legacy || skill.score == null) badge.className = 'score-archived';
  const basis = card.querySelector('.skill-basis');
  basis.querySelector('summary').textContent = legacy ? '查看历史评分说明' : scored.length ? '展开评分依据' : '查看未评分项';
  const evidence = renderDiagnosticEvidence(skill);
  if (evidence) card.querySelector('.skill-evidence').append(evidence);
  card.querySelector('.skill-diagnosis-copy').textContent = skill.score == null && !evidence
    ? '这份报告未提供本项可核对的评分依据。' : skill.diagnosis || '';
  if (skill.score_rationale && skill.score_rationale !== skill.diagnosis) {
    basis.querySelector('.dimension-list').before(textElement('p', skill.score_rationale, 'skill-score-rationale'));
  }
  const profileLabels = {specificity:'具体性', ownership:'个人归因', causality:'因果验证', result_quality:'结果质量', reflection:'复盘迁移', probe_resilience:'追问韧性'};
  const profile = Object.entries(profileLabels).filter(([key]) => Number.isFinite(skill.evidence_profile?.[key]));
  if (profile.some(([key]) => skill.evidence_profile[key] > 0)) {
    const box = card.querySelector('.evidence-profile');
    box.hidden = false;
    box.textContent = '证据特征 · ' + profile.map(([key, label]) => label + ' ' + skill.evidence_profile[key] + '/3').join(' · ');
  }
  const dimensions = card.querySelector('.dimension-list');
  for (const dimension of scored) {
    const row = textElement('div', '', 'dimension-row');
    const head = textElement('div', '');
    const label = dimension.label || dimension.id;
    const cited = renderDiagnosticEvidence(dimension);
    const canInspect = cited?.matches('details.diagnosis-source');
    head.append(textElement('strong', label),
      textElement('small', Number.isFinite(dimension.weight) ? '权重 ' + dimension.weight + '%' : ''),
      textElement('span', (canInspect ? '' : '原报告 ') + dimension.score + '/5'));
    row.append(head);
    if (dimension.status === 'contradicted') row.append(textElement('p', '回答有冲突', 'dimension-conflict'));
    row.append(textElement('p', dimension.rationale || '原报告未说明这个分数的理由。'));
    if (cited) row.append(cited);
    else row.append(textElement('small', '原报告未留存本项引文。'));
    dimensions.append(row);
  }
  const pending = parts.filter(part => !hasDimensionScore(part));
  if (pending.length) {
    const groups = new Map();
    for (const part of pending) {
      const label = part.status === 'observed' ? '尚未计分' : diagnosisStatuses[part.status] || '状态未记录';
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(part.label || part.id);
    }
    for (const [status, labels] of groups) {
      dimensions.append(textElement('p', status + ' · ' + labels.join('、'), 'dimension-pending'));
    }
    const notes = pending.filter(part =>
      (part.rationale && part.rationale !== '本次记录没有提供该子维度的可核对证据。') ||
      (part.evidence && part.evidence !== '（无转写原文可佐证）'));
    if (notes.length) {
      const detail = textElement('details', '', 'dimension-notes');
      detail.append(textElement('summary', '未计分项的原报告说明'));
      for (const part of notes) {
        detail.append(textElement('strong', part.label || part.id));
        if (part.rationale) detail.append(textElement('p', part.rationale));
        const cited = renderDiagnosticEvidence(part);
        if (cited) detail.append(cited);
      }
      dimensions.append(detail);
    }
  } else if (!scored.length && !skill.score_rationale) {
    dimensions.append(textElement('p', '这份档案没有保存分项评分明细。', 'dimension-pending'));
  }
  const gaps = card.querySelector('.skill-gap-list');
  for (const gap of skill.gaps || []) {
    gaps.append(textElement('p', (confidenceLabels[gap.severity] || '未标注') + '严重度 · ' + (gap.impact || gap.gap_id)));
    const cited = renderDiagnosticEvidence(gap);
    if (cited) gaps.append(cited);
  }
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
  const section = reviewSection('JD 要求覆盖');
  const historical = app.current?.review_stale;
  const jd = !historical && app.current?.job_description;
  if (jd) {
    const original = textElement('details', '', 'jd-original');
    original.append(textElement('summary', '查看本场保存的岗位 JD'), textElement('p', jd));
    section.append(original);
  }
  if (!review.jd_coverage?.length) {
    const status = historical ? '这份旧报告未记录逐项 JD 对照。'
      : jd ? '这份报告没有逐项对照 JD，可用本场材料重新生成。' : '本场未录入岗位 JD，暂时无法核对要求。';
    section.append(textElement('p', status, 'subtle'));
    return section;
  }
  const list = textElement('div', '', 'jd-coverage-list');
  const labels = {not_asked:'本场未见相关问答', covered:'已覆盖', partial:'部分覆盖', contradicted:'回答存在冲突', unverified:'依据待核对'};
  for (const item of review.jd_coverage) {
    const row = textElement('article', '', 'jd-coverage-item');
    const heading = textElement('div', '');
    const evidence = renderDiagnosticEvidence(item);
    const needsQuote = ['covered', 'partial', 'contradicted'].includes(item.status) &&
      (!evidence?.matches('details.diagnosis-source') || item.evidence_status === 'unverified' || item.evidence_status === 'missing');
    heading.append(textElement('strong', item.requirement || item.skill_id),
      textElement('span', needsQuote ? '覆盖情况待核对' : labels[item.status] || '未判断'));
    row.append(heading);
    if (item.rationale) row.append(textElement('p', (needsQuote || item.status === 'unverified' ? '待核对的说明 · ' : '') + item.rationale));
    if (evidence) row.append(evidence);
    if (needsQuote) row.append(textElement('small', '报告缺少已核实的回答引文。'));
    list.append(row);
  }
  section.append(list);
  return section;
}

function renderReview(review) {
  const lead = $('#round-lead');
  lead.replaceChildren();
  lead.hidden = true;
  renderMemoryContext(app.current, review);
  renderRoundChanges();
  const root = $('#review-content'); root.replaceChildren(); root.hidden = !review; $('#review-empty').hidden = !!review; if (!review) return;
  const practice = !app.current?.review_stale && !evidenceNeeded(app.current) && renderPracticeLead(review);
  if (practice) { lead.append(practice); lead.hidden = false; }
  const general = review.coaching_mode === 'general';
  $('[data-report-section="round-diagnosis"]').textContent = general ? '回答与岗位要求' : '评分与 JD 覆盖';
  if (review.questions?.length) {
    const section = reviewSection('逐题复盘');
    section.classList.add('review-questions');
    section.id = 'round-questions';
    const heading = section.querySelector('h4');
    heading.append(textElement('span', `${review.questions.length} 道原题`, 'question-count'));
    const layout = textElement('div', '', 'question-workspace');
    const list = textElement('div', '', 'question-list');
    const directory = textElement('nav', '', 'question-directory');
    directory.setAttribute('aria-label', '本场题目索引');
    directory.append(textElement('strong', '本场题目'));
    const picker = document.createElement('select');
    picker.className = 'question-jump-picker';
    picker.setAttribute('aria-label', '跳到本场原题');
    picker.add(new Option('跳到指定原题…', ''));
    picker.onchange = () => {
      if (!picker.value) return;
      directory.querySelectorAll('button')[Number(picker.value) - 1]?.click();
      picker.value = '';
    };
    review.questions.forEach((question, index) => {
      const item = renderQuestion(question, review.skill_diagnosis || []);
      item.tabIndex = -1;
      item.querySelector('.question-top').prepend(textElement('span', String(index + 1), 'question-position'));
      list.append(item);
      const jump = smallButton('', () => {
        item.focus({preventScroll: true});
        item.scrollIntoView({block:'start'});
      });
      jump.append(textElement('span', String(index + 1)), textElement('span', question.question || '未记录原题'));
      directory.append(jump);
      picker.add(new Option((index + 1) + '. ' + question.question, String(index + 1)));
    });
    if (review.questions.length > 1) section.append(picker);
    layout.append(list);
    if (review.questions.length > 1) layout.append(directory);
    section.append(layout);
    if (!app.current?.review_stale && review.questions.some(q =>
        q.first_answer_source && (q.assessment_status === 'needs_explanation' ||
          (q.assessment && !q.evidence_source && ['missing', 'unverified'].includes(q.evidence_quality))))) {
      const round = app.selectedId;
      const repair = smallButton('补全评分理由和引文', async () => {
        if (!$('#consent-check').checked && !window.confirm('将把待核题目的原问和回答发送给已配置的模型。确认有权使用这些材料并开始校对？')) return;
        repair.disabled = true;
        try {
          const result = await api('/api/interviews/' + encodeURIComponent(round) + '/review', {
            method: 'POST', body: JSON.stringify({scope:'question_evidence'})});
          if (app.selectedId === round) {
            app.current = result.interview;
            renderReview(app.current.review);
            await refreshGrowthMemory();
            toast(result.corrected_questions ? '已按本场回答校对 ' + result.corrected_questions + ' 道题评。' : '本次没有得到可核验的新题评，仍可查看原题和首答。');
          }
        } catch (error) { toast(error.message); }
        finally { repair.disabled = false; }
      });
      repair.title = '将待核题目的问答发送给已配置的模型';
      section.append(repair);
    }
    root.append(section);
  }
  const diagnostics = document.createElement('details');
  diagnostics.className = 'review-section';
  diagnostics.id = 'round-diagnosis';
  diagnostics.append(textElement('summary', general ? '查看回答反馈与岗位要求' : '查看本场能力诊断、评分与 JD 覆盖'));
  if (general) {
    const count = (review.questions || []).filter(q => q.evidence_source).length;
    diagnostics.append(textElement('p', '通用面试 · ' + count + ' 道题有可核对的回答。逐题反馈仅针对本场表达。', 'home-note'));
  } else diagnostics.append(renderScoreSummary(review));
  const summary = document.createElement('div'); summary.className = 'review-summary'; summary.textContent = review.summary || ''; diagnostics.append(summary);
  renderCoachItems(diagnostics, '表现亮点', review.strengths, 'why_it_worked'); renderCoachItems(diagnostics, '需要补强', review.gaps, 'improvement');
  diagnostics.append(renderJdCoverage(review));
  if (!general && review.skill_diagnosis?.length) { const section = reviewSection('产品经理专项诊断'); const grid = document.createElement('div'); grid.className = 'skill-score-grid'; review.skill_diagnosis.forEach(skill => grid.append(renderSkillCard(skill))); section.append(grid); diagnostics.append(section); }
  root.append(diagnostics);
  if (review.unmatched_practice?.length) {
    const section = reviewSection('旧版练习记录');
    review.unmatched_practice.forEach(item => {
      const heading = document.createElement('strong');
      heading.textContent = item.question || item.action || '历史练习';
      section.append(heading);
      if (item.source_question) section.append(textElement('p', '原题 · ' + item.source_question));
      if (item.success_criteria?.length) section.append(textElement('p', '当时的验收目标 · ' + item.success_criteria.join('、')));
      if (item.acceptance_status === 'passed') section.append(textElement('p', '当时验收已通过'));
      appendAttempts(section, item.attempts);
      if (item.acceptance_note) {
        const note = document.createElement('p');
        note.textContent = item.acceptance_note;
        section.append(note);
      }
    });
    root.append(section);
  }
  if (review.action_plan?.length) { const section = reviewSection('下一步行动'); section.id = 'round-actions'; const list = document.createElement('div'); list.className = 'action-list'; review.action_plan.forEach(action => { const row = document.createElement('article'); row.dataset.actionId = action.id; row.className = `action-item ${action.done ? 'done' : ''} ${action.is_primary ? 'primary-action' : ''}`; row.innerHTML = '<input type="checkbox" /><div><strong></strong><span></span></div><b></b>'; const checkbox = row.querySelector('input'); checkbox.setAttribute('aria-label', '完成行动 · ' + action.action); checkbox.checked = !!action.done; checkbox.onchange = () => toggleAction(action.id, checkbox.checked); row.querySelector('strong').textContent = `${action.is_primary ? '主要训练 · ' : ''}${action.action}`; row.querySelector('span').textContent = action.reason; row.querySelector('b').textContent = action.priority || '中'; list.append(row); }); section.append(list); root.append(section); }
  if (review.follow_up) { const section = reviewSection(review.coaching_check ? '原报告的后续建议（需结合原话核对）' : '后续建议'); const text = document.createElement('div'); text.className = 'follow-up'; text.textContent = review.follow_up; section.append(text); root.append(section); }
}

function practiceSourceLabel(source) {
  return [source.company, source.role, source.round_name, source.date,
    source.cited_line && '第 ' + source.cited_line + ' 行'].filter(Boolean).join(' · ');
}

function renderAttemptFeedback(feedback) {
  const labels = {example_correct: '算例核对 · 两项计数正确', example_retry: '算例核对 · 再看一次计数', self_check: '对照这次试答'};
  const block = textElement('div', '', 'attempt-feedback');
  block.dataset.status = feedback.status;
  block.append(textElement('strong', labels[feedback.status] || '试答反馈'));
  if (feedback.example) {
    block.append(textElement('p', feedback.example.prompt));
    if (Number.isInteger(feedback.numerator)) {
      block.append(textElement('p', `你填的是 ${feedback.numerator} ÷ ${feedback.denominator}`, 'example-counts'));
    }
  }
  block.append(textElement('p', feedback.message));
  if (feedback.example) block.append(textElement('p', feedback.example.criterion));
  if (feedback.criteria?.length) {
    const criteria = document.createElement('ul');
    feedback.criteria.forEach(item => criteria.append(textElement('li', item)));
    block.append(criteria);
  }
  return block;
}

function appendAttempts(parent, attempts, currentAdviceId) {
  for (const attempt of attempts || []) {
    if (attempt.practice_source === 'growth_comparison') {
      const entry = textElement('div', '', 'comparison-attempt');
      entry.append(textElement('strong', '成长报告试答'), textElement('p', '本次练习 · ' + attempt.advice),
        textElement('p', attempt.response));
      const sources = document.createElement('details');
      sources.append(textElement('summary', '查看原题与两场来源'), textElement('p', attempt.question));
      for (const source of attempt.sources || []) sources.append(textElement('p', practiceSourceLabel(source)));
      entry.append(sources);
      parent.append(entry);
    } else {
      const prior = currentAdviceId && attempt.advice_id !== currentAdviceId;
      const goal = attempt.practice_criterion && '当时的练习目标 · ' + attempt.practice_criterion;
      parent.append(textElement('p', [prior && '本题过往试答', attempt.advice, goal, attempt.response || attempt].filter(Boolean).join(' · ')));
    }
    if (attempt.feedback) {
      const details = document.createElement('details');
      details.append(textElement('summary', '回看这次试答的反馈'), renderAttemptFeedback(attempt.feedback));
      parent.append(details);
    }
  }
}

function hasQuestionAssessment(question) {
  return question.question_origin !== 'transcript' || question.assessment_scored_by?.stage === 'question_citation_review';
}

function renderQuestion(question, skills = []) {
  const card = document.createElement('article');
  card.className = 'question-item';
  card.dataset.questionId = question.question_id || '';
  card.innerHTML = '<div class="question-top"><strong></strong><span class="score"></span></div><p class="answer"></p><p class="evidence"></p><p class="assessment"></p><p class="question-meta"></p><p class="next"></p>';
  card.querySelector('strong').textContent = question.question;
  const source = question.evidence_source;
  const first = question.first_answer_source;
  const isModel = hasQuestionAssessment(question);
  card.querySelector('.score').textContent = isModel && source && !question.scope_feedback && question.score != null ? `${question.score}/5` : '';
  card.querySelector('.answer').textContent = question.answer_summary || '';
  if ([first, source].some(s => s?.quote && question.answer_summary?.trim() === s.quote.trim())) card.querySelector('.answer').hidden = true;
  const evidence = card.querySelector('.evidence');
  if (first) evidence.append(textElement('span', `候选人首答 · 转写第 ${first.line} 行：${first.quote}`));
  if (source && (!first || source.line !== first.line || source.quote !== first.quote)) {
    if (first) evidence.append(document.createElement('br'));
    evidence.append(textElement('span', `本题引文 · 转写第 ${source.line} 行：${source.quote}`));
  } else if (!source && !first && question.evidence && question.evidence !== '（无转写原文可佐证）') {
    evidence.textContent = '原报告摘录（待核对） · ' + question.evidence;
  }
  card.querySelector('.assessment').textContent = question.scope_feedback?.assessment || (question.assessment_status === 'needs_explanation'
    ? '这道题还缺评分理由，可在逐题复盘下方补全。' : question.assessment || '');
  const evidenceLabel = !isModel ? '首答已从原稿定位' : source ? '本题候选人原话已核对'
    : question.evidence_quality === 'missing' ? '评语缺少引用' : '模型评语引用未核验';
  const skillNames = (question.skills || []).map(id => skills.find(skill => skill.skill_id === id)?.skill_name || id);
  if (question.question_origin === 'transcript') skillNames.push(isModel ? '原题从转写补录 · 题评已核对' : '原转写补录，本题暂无模型评语');
  card.querySelector('.question-meta').textContent = [evidenceLabel, ...skillNames].join(' · ');
  if (question.follow_up_scope?.length) {
    const scope = textElement('details', '', 'question-scope');
    scope.append(textElement('summary', '这次追问在问什么'));
    for (const probe of question.follow_up_scope) {
      const label = probe.kind === 'new_condition' ? '追问新增条件' : '追问原题已提的要求';
      scope.append(textElement('strong', label),
        textElement('p', '原问 · 第 ' + probe.opening_line + ' 行　' + probe.opening),
        textElement('p', '追问 · 第 ' + probe.line + ' 行　' + probe.probe));
    }
    card.querySelector('.assessment').after(scope);
  }
  card.querySelector('.next').textContent = question.coaching_practice?.practice || question.next_practice || '';
  if (app.selectedId && first && !app.current?.review_stale) card.append(revisitPinButton(app.selectedId, question));
  appendQuestionPractice(card, app.selectedId, question);
  return card;
}

const practiceDrafts = new Map();
const practiceEditors = new WeakMap();
function appendQuestionPractice(parent, interviewId, question, comparison = null, localStatus = null) {
  const history = document.createElement('div');
  history.dataset.practiceInterview = interviewId || '';
  history.dataset.practiceQuestion = question.question_id || '';
  history.dataset.advice = comparison?.advice_id || question.coaching_practice?.advice_id || question.advice_id || '';
  appendAttempts(history, question.attempts, history.dataset.advice);
  parent.append(history);
  if (!interviewId || !question.question_id || !question.advice_id) return;

  if (comparison) parent.append(textElement('p', '本次跨场练习 · ' + comparison.advice, 'next'));
  const originalAdvice = !comparison && !question.coaching_practice;
  if (originalAdvice && question.practice_criterion) {
    parent.append(textElement('p', '练习目标 · ' + question.practice_criterion, 'practice-step'));
  }
  const example = originalAdvice && question.practice_example;
  let countInputs = [];
  if (example) {
    const group = textElement('fieldset', '', 'practice-example');
    group.append(textElement('legend', '换个数算一遍（选填）'), textElement('p', example.prompt));
    const fields = textElement('div', '', 'practice-count-inputs');
    countInputs = ['分子', '分母'].map(title => {
      const label = textElement('label', title);
      const input = document.createElement('input');
      input.type = 'number';
      input.inputMode = 'numeric';
      input.min = '0';
      input.max = '9999';
      input.step = '1';
      label.append(input);
      fields.append(label);
      return input;
    });
    group.append(fields);
    parent.append(group);
  }
  const answer = document.createElement('textarea');
  answer.rows = 2;
  answer.maxLength = 4000;
  answer.placeholder = '写下这道题的新回答';
  answer.setAttribute('aria-label', `试答 · ${question.question}`);
  const fields = [answer, ...countInputs];
  const draftKey = JSON.stringify([interviewId, question.question_id, history.dataset.advice, example?.id, comparison?.signature]);
  answer.dataset.practiceDraft = draftKey;
  practiceEditors.set(answer, fields);
  const draft = practiceDrafts.get(draftKey);
  if (draft) {
    fields.forEach((field, index) => { field.value = draft[index] || ''; });
    if (localStatus) localStatus.textContent = '已找回本页未提交的试答。';
  }
  fields.forEach(field => field.addEventListener('input', () => {
    const values = fields.map(item => item.value);
    if (values.some(Boolean)) practiceDrafts.set(draftKey, values);
    else practiceDrafts.delete(draftKey);
    for (const editor of $$('textarea[data-practice-draft]')) {
      if (editor !== answer && editor.dataset.practiceDraft === draftKey) {
        practiceEditors.get(editor).forEach((item, index) => { item.value = values[index]; });
      }
    }
    if (localStatus) localStatus.textContent = '';
  }));
  const save = document.createElement('button');
  save.type = 'button';
  save.className = 'secondary-button compact-button';
  save.textContent = save.dataset.label = '保存本题试答';
  const result = textElement('div', '', 'practice-result');
  result.setAttribute('aria-live', 'polite');
  save.onclick = async () => {
    const response = answer.value;
    const submittedValues = fields.map(field => field.value);
    let counts;
    if (countInputs.some(input => input.value !== '' || input.validity.badInput)) {
      const incomplete = countInputs.find(input => !input.value || !input.validity.valid);
      if (incomplete) {
        incomplete.setCustomValidity('请把分子和分母都填为 0 到 9999 的整数。');
        incomplete.reportValidity();
        incomplete.setCustomValidity('');
        return;
      }
      counts = {id: example.id, numerator: countInputs[0].valueAsNumber, denominator: countInputs[1].valueAsNumber};
    }
    if (!response.trim() && !counts) {
      if (localStatus) localStatus.textContent = '请先填写试答。';
      else toast('请先填写试答。');
      answer.focus();
      return;
    }
    if (localStatus) localStatus.textContent = '';
    busy(save, true, '保存中...');
    try {
      const {interview} = await api(`/api/interviews/${encodeURIComponent(interviewId)}/questions/${encodeURIComponent(question.question_id)}/attempts`, {
        method: 'POST', body: JSON.stringify(comparison
          ? {comparison, response}
          : {advice_id: question.coaching_practice?.advice_id || question.advice_id, response, example_counts: counts}),
      });
      if (app.selectedId === interviewId) app.current = interview;
      const updated = interview.review.questions.find(item => item.question_id === question.question_id);
      if (updated) {
        $$('[data-practice-question]').forEach(view => {
          if (view.dataset.practiceInterview !== interviewId || view.dataset.practiceQuestion !== question.question_id) return;
          view.replaceChildren();
          appendAttempts(view, updated.attempts, view.dataset.advice);
        });
        const latest = updated.attempts?.at(-1);
        if (latest?.feedback) result.replaceChildren(renderAttemptFeedback(latest.feedback));
        const savedDraft = practiceDrafts.get(draftKey);
        if (savedDraft?.every((value, index) => value === submittedValues[index])) {
          practiceDrafts.delete(draftKey);
          for (const editor of $$('textarea[data-practice-draft]')) {
            if (editor.dataset.practiceDraft === draftKey) practiceEditors.get(editor).forEach(item => { item.value = ''; });
          }
        }
        window.dispatchEvent(new CustomEvent('practice:saved', {
          detail: {interviewId, questionId: question.question_id, attempts: updated.attempts, draftKey},
        }));
      }
      toast(comparison ? '已保存跨场建议、两场来源和本次试答。' : '试答已保存到这道原题。');
    } catch (error) {
      if (localStatus && parent.contains(answer)) localStatus.textContent = error.message;
      else toast(error.message);
    } finally { busy(save, false, ''); }
  };
  parent.append(answer, save, result);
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
    nextValidation.hidden = !action.next_validation;
    nextValidation.textContent = action.next_validation ? `下一场验证：${action.next_validation}` : '下一场验证：尚未填写。';
    const validation = action.validation || {};
    const validationBadge = document.createElement('span');
    validationBadge.className = `validation-badge validation-${validation.status || 'pending'}`;
    validationBadge.textContent = `验证 · ${validationLabels[validation.status] || '等待后续原话'}`;
    const validationDetail = document.createElement('small');
    validationDetail.textContent = validation.interview_id
      ? `自动匹配：${validation.match_reason || '已找到后续面试'}${validationScoreChange(validation) ? ` · ${validationScoreChange(validation)}` : ''}${validation.evidence ? ` · 证据：${validation.evidence}` : ''}`
      : (validation.match_reason || '后续面试问到这项具体训练时，可用作答核对。');
    const select = document.createElement('select');
    select.innerHTML = '<option value="pending">待验收</option><option value="passed">已通过</option><option value="needs_retry">需重练</option>';
    select.setAttribute('aria-label', '本行动的验收状态');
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
    progressLabel.textContent = progress.post_test ? '已练完三步，可回看或继续练' :
      !progress.pre_test ? '第 1 步　先凭记忆答一次' : !progress.rewrite ? '第 2 步　对照标准改答' : '第 3 步　不看原稿再说一遍';
    const attempts = document.createElement('div');
    attempts.className = 'training-attempts';
    (action.attempts || []).slice(-3).forEach(attempt => {
      const item = document.createElement('small');
      item.textContent = `${({ pre_test: '前测', rewrite: '重写', post_test: '后测' })[attempt.phase] || attempt.phase}：${attempt.response}`;
      attempts.append(item);
    });
    const phase = document.createElement('select');
    phase.innerHTML = '<option value="pre_test">记录前测</option><option value="rewrite">记录重写</option><option value="post_test">记录后测</option>';
    phase.setAttribute('aria-label', '训练阶段');
    phase.value = !progress.pre_test ? 'pre_test' : !progress.rewrite ? 'rewrite' : 'post_test';
    phase.options[1].disabled = !progress.pre_test;
    phase.options[2].disabled = !progress.rewrite;
    const response = document.createElement('textarea');
    response.rows = 3; response.maxLength = 4000;
    response.setAttribute('aria-label', '本次训练回答');
    phase.onchange = () => {
      response.placeholder = ({pre_test:'就像在面试现场，先说一遍。', rewrite:'对照上方要点，补上刚才漏掉的那一步。', post_test:'先把参考收起来，独立答一次。'})[phase.value];
    };
    phase.onchange();
    const addAttempt = document.createElement('button');
    addAttempt.type = 'button'; addAttempt.className = 'secondary-button compact-button'; addAttempt.textContent = addAttempt.dataset.label = '保存训练记录';
    addAttempt.onclick = () => recordTrainingAttempt(action.id, phase.value, response.value, addAttempt);
    const completion = document.createElement('small');
    completion.textContent = action.completed_at ? `完成时间：${action.completed_at}` : '完成时间：尚未完成';
    const actions = textElement('div', '', 'training-save-row');
    actions.append(phase, addAttempt);
    const status = document.createElement('details');
    status.className = 'coach-status';
    status.append(textElement('summary', '回看记录与自评' + (progress.attempt_count ? ' · ' + progress.attempt_count + ' 次' : '')), attempts, select, note);
    if (action.completed_at) status.append(completion);
    verification.append(criteria, nextValidation, progressLabel, response, actions, status);
    if (validation.interview_id) status.append(validationBadge, validationDetail);
    const check = action.coaching_check;
    if (hasRefinedPractice(check)) {
      const original = document.createElement('details');
      original.append(textElement('summary', check.status === 'counterevidence' ? '原建议与本题原话有出入 · 查看旧训练记录' : '查看原建议和已有训练记录'), ...content.childNodes, verification);
      content.append(textElement('strong', check.finding), textElement('p', check.practice), original);
    } else {
      if (check?.status === 'unverified') content.append(textElement('small', '原建议的依据待核对'));
      content.append(verification);
    }
    if (app.current?.transcript && !app.current.review_stale && check?.source?.quote) {
      const shift = textElement('div', '', 'training-next-scene');
      const drill = drillFor(app.current, action);
      shift.append(textElement('span', '换题自测 · ' + drill.skill), scenarioButton(app.current, action));
      content.append(shift);
    }
  });
}
let growthReturnContext = null;
const reviewOpenDetails = new Map();
$('#review-content').addEventListener('toggle', event => {
  const details = event.target;
  const key = details.dataset?.reviewDetail;
  if (!key || !details.isConnected) return;
  const opened = reviewOpenDetails.get(app.selectedId) || new Set();
  if (details.open) opened.add(key);
  else opened.delete(key);
  if (opened.size) reviewOpenDetails.set(app.selectedId, opened);
  else reviewOpenDetails.delete(app.selectedId);
}, true);
const renderReviewWithActions = renderReview;
renderReview = review => {
  renderReviewWithActions(review);
  if (!review) return;
  enhanceActionItems(review);
  // Saving an action phase rebuilds the single-review DOM. Keep its return path.
  if (growthReturnContext?.version === navigationVersion && !app.current?.review_stale) {
    growthReturnContext.findTarget()?.prepend(growthReturnContext.back);
  } else {
    growthReturnContext = null;
  }
  if (evidenceNeeded(app.current) && !app.current?.review_stale) {
    const root = $('#review-content');
    const history = document.createElement('details');
    history.className = 'review-section';
    history.append(textElement('summary', '查看上次生成的诊断和试答'), ...Array.from(root.children));
    root.replaceChildren(history);
  }
  if (app.current?.review_stale) {
    const root = $('#review-content');
    const history = document.createElement('details');
    const label = document.createElement('summary');
    label.textContent = '查看上次复盘与试答';
    history.append(label, ...Array.from(root.children));
    const notice = document.createElement('p');
    notice.className = 'body-copy';
    notice.textContent = app.current?.notes_separated ? '旧档案中的面后速记已分开保存。旧评分和试答保留在下方，暂不计入成长。请核对现场问答后重新复盘。' : '材料已更新。请用当前材料重新生成复盘，完成后这场面试会重新计入成长报告。';
    root.replaceChildren(notice, history);
  }
  const occurrences = new Map();
  for (const details of $$('#review-content details')) {
    const owner = details.closest('[data-question-id], [data-action-id], .review-section');
    const group = owner?.dataset.questionId || owner?.dataset.actionId || owner?.id || '';
    const title = details.querySelector(':scope > summary')?.textContent;
    const prefix = JSON.stringify([group, title]);
    const index = occurrences.get(prefix) || 0;
    occurrences.set(prefix, index + 1);
    const key = prefix + ':' + index;
    details.dataset.reviewDetail = key;
    if (reviewOpenDetails.get(app.selectedId)?.has(key)) details.open = true;
  }
};
async function toggleAction(id, done, acceptanceStatus = 'pending', acceptanceNote = '') { const interviewId = app.selectedId; const action = app.current?.review?.action_plan?.find(item => item.id === id); if (acceptanceStatus === 'passed' && !action?.training_progress?.post_test) { toast('请先完成前测、重写和后测，再标记训练为已通过。'); renderReview(app.current.review); return; } try { const {interview} = await api(`/api/interviews/${interviewId}/actions/${id}`, { method: 'PATCH', body: JSON.stringify({ done, acceptance_status: acceptanceStatus, acceptance_note: acceptanceNote }) }); if (app.selectedId === interviewId) { app.current = interview; renderReview(interview.review); } await refreshInterviews(); } catch (error) { toast(error.message); } }
async function recordTrainingAttempt(actionId, phase, response, button) { const interviewId = app.selectedId; if (!response.trim()) { toast('请先填写这一阶段的回答。'); return; } busy(button, true, '保存中...'); try { const {interview} = await api(`/api/interviews/${interviewId}/actions/${actionId}/attempts`, { method: 'POST', body: JSON.stringify({ phase, response }) }); if (app.selectedId === interviewId) { app.current = interview; renderReview(interview.review); } await refreshInterviews();
    if (app.selectedId === interviewId && !app.reviewHome) {
      focusTraining(actionId);
      toast(phase === 'post_test' ? '本次训练已保存，可展开记录自评。' : '已保存，下一步可以接着答。');
    }
  } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function deleteInterview() { if (!app.selectedId || !window.confirm('删除后会同时移除这场复盘及其长期记忆来源，确定继续吗？')) return; try { await api(`/api/interviews/${app.selectedId}`, { method: 'DELETE' }); toast('已删除这场记录，长期记忆会在下次读取时重新计算。'); forgetMaterialDraft(app.selectedId); resetInterview(); await refreshInterviews(); await refreshGrowthMemory(); } catch (error) { toast(error.message); } }
function renderJd() { const root = $('#jd-analysis'); root.replaceChildren(); if (!app.jdAnalysis) { root.hidden = true; return; } root.hidden = false; const title = document.createElement('strong'); title.textContent = app.jdAnalysis.role_title || '岗位画像'; root.append(title); [['职责', 'responsibilities'], ['要求', 'requirements'], ['关键词', 'keywords'], ['可能追问', 'interview_focus'], ['搜索主题', 'search_topics']].forEach(([label, key]) => { if (!app.jdAnalysis[key]?.length) return; const group = document.createElement('div'); group.innerHTML = '<span></span><ul></ul>'; group.querySelector('span').textContent = label; app.jdAnalysis[key].forEach(item => { const li = document.createElement('li'); li.textContent = item; group.querySelector('ul').append(li); }); root.append(group); }); const profile = app.jdAnalysis.jd_profile; if (profile?.core_capabilities?.length) { const group = document.createElement('div'); group.innerHTML = '<span></span><ul></ul>'; group.querySelector('span').textContent = '核心能力'; profile.core_capabilities.forEach(item => { const li = document.createElement('li'); li.textContent = `${item.skill_id} · ${item.importance === 'must_have' ? '重点' : '相关'} · ${(item.evidence_expected || []).join('、')}`; group.querySelector('ul').append(li); }); root.append(group); } }
function renderJdResearch(data) { const root = $('#jd-research-handoff'); if (!root) return; const candidates = data?.candidates || []; root.hidden = !candidates.length; if (!candidates.length) return; root.querySelector('strong').textContent = `已按 JD 自动发现 ${candidates.length} 条面经线索`; root.querySelector('span').textContent = 'Agent 已自动规划查询、读取公开页面并由后端收录；自动读取结果仍需来源确认后才可作为证据。'; }
async function autoSearchFromJd(raw, analysis) { const version = materialVersion; const topic = [...(analysis.search_topics || []), ...(analysis.search_synonyms || []), ...(analysis.interview_focus || []), ...(analysis.keywords || [])].slice(0, 10).join(' '); const payload = { company: field('company').value, role: field('role').value || analysis.role_title || '', round_name: field('round_name').value, topic, job_description: raw, jd_analysis: analysis, platform: $('#discover-platform')?.value || 'all', async: true }; const accepted = await api('/api/research/agent', { method: 'POST', body: JSON.stringify(payload) }); const data = await waitForTask(accepted.task, task => { if (task.status === 'queued') renderSearchMeta({ platform_label: '后台排队中', result_count: 0 }); if (task.status === 'running') renderSearchMeta({ platform_label: 'Agent 调研中', result_count: 0 }); }); if (version !== materialVersion || raw !== field('job_description').value.trim()) { await refreshResearch(); return; } app.researchCandidates = data.persisted || data.collected || []; renderSearchMeta(data.search_meta); renderAgentTrace(data.trace, data.stop_reason, data.found_enough); renderJdResearch({ ...data, candidates: app.researchCandidates }); renderDiscovery(app.researchCandidates); await refreshResearch(); }
async function extractJd() { const version = materialVersion; const raw = field('job_description').value.trim(); if (raw.length < 30) { toast('请先粘贴一段足够完整的 JD。'); return; } const button = $('#extract-jd'); busy(button, true, '正在解析并搜索...'); try { const analysis = (await api('/api/extract-jd', { method: 'POST', body: JSON.stringify({ job_description: raw, role: field('role').value, coaching_mode: field('coaching_mode').value }) })).analysis; if (materialVersion !== version || raw !== field('job_description').value.trim()) return; app.jdAnalysis = analysis; if (!field('role').value && app.jdAnalysis.role_title) field('role').value = app.jdAnalysis.role_title; renderJd(); setSaveState('JD 已解析'); try { await autoSearchFromJd(raw, app.jdAnalysis); toast('已按 JD 自动识别并收录面经候选；问题生成会引用这些线索。'); } catch (error) { renderJdResearch({ candidates: [] }); toast(`JD 已解析，但自动搜索未完成：${error.message}`); } } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function transcribe() { const version = materialVersion; const original = field('transcript').value; if (!app.selectedAudio) { toast('请先选择一段录音。'); return; } if (!$('#consent-check').checked) { toast('转写前，请确认你有权使用这段录音。'); return; } const button = $('#transcribe-audio'); const data = new FormData(); data.append('audio', app.selectedAudio); data.append('consent', 'true'); data.append('async', 'true'); busy(button, true, '正在提交转写任务...'); $('#audio-state').textContent = '正在上传，后台转写时间取决于录音长度...'; try { const response = await fetch('/api/transcribe', { method: 'POST', body: data, headers: accessHeaders() }); const result = await response.json(); if (!response.ok || !result.ok) throw Error(result.error || '转写失败'); const output = await waitForTask(result.task, task => { if (materialVersion !== version) return; $('#audio-state').textContent = task.status === 'queued' ? `转写任务排队中 · 第 ${task.attempt || 0} 次` : `正在转写音频 · 第 ${task.attempt || 1} 次`; }); const transcription = output.transcription;
    if (materialVersion !== version) return;
    if (field('transcript').value !== original && !window.confirm('转写期间这场材料有修改。要用录音转写替换当前文本吗？')) {
      $('#audio-state').textContent = '已保留编辑中的文本';
      return;
    }
    field('transcript').value = transcription.transcript; updateSensitiveWarning(); $('#audio-state').textContent = `已转写${transcription.language ? ' · ' + transcription.language : ''}${transcription.notes ? ' · ' + transcription.notes : ''}`; setSaveState('有未保存修改'); } catch (error) { if (version !== materialVersion) return; $('#audio-state').textContent = '转写失败'; toast(error.message); } finally { busy(button, false, ''); } }
async function reviewInterview() {
  if (!$('#consent-check').checked) {
    toast('生成复盘前，请确认你有权使用这份面试材料。');
    return;
  }
  if (!field('transcript').value.trim()) { toast('请先补充现场问答。只有面后回忆时，可以直接保存速记。'); return; }
  const button = $('#review-button');
  let targetId = app.selectedId;
  busy(button, true, '正在生成复盘...');
  setReviewState('正在分析证据', 'running');
  try {
    const record = await saveInterview();
    targetId = record.id;
    if (app.selectedId === targetId && hasInterviewDraft() && Object.keys(changedMaterial(interviewPayload(), materialBaseline)).length) {
      toast('保存期间材料有更新。请核对后再生成复盘。');
      return;
    }
    const accepted = await api(`/api/interviews/${targetId}/review`, { method: 'POST', body: JSON.stringify({ async: true }) });
    const result = await waitForTask(accepted.task, task => {
      if (app.selectedId === targetId) setReviewState(task.status === 'queued' ? '排队中' : '正在分析证据', 'running');
    });
    if (app.selectedId === targetId && app.current?.transcript === result.interview.transcript) {
      // The response updates the review. The user may still be editing the form.
      app.current = result.interview;
      renderValidationHint(app.current);
      renderReview(app.current.review);
      if (field('transcript').value.trim() === (app.current?.transcript || '')) {
        setReviewPane('report');
        renderSavedReviewState(app.current);
      } else {
        setReviewState('已复盘上次保存的转写，当前编辑尚未保存');
      }
    }
    await Promise.all([refreshInterviews(), refreshGrowthMemory()]);
  } catch (error) {
    if (app.selectedId === targetId) setReviewState(app.current?.review_stale ? '材料已更新，待复盘' : '生成失败');
    toast(error.message);
  } finally {
    busy(button, false, '');
  }
}

const NOTE_TYPE_CLASS = { '命中': 'hit', '补刀': 'gap', '通用': 'common' };
async function ensureJdResearchForQuestions() { const raw = field('job_description').value.trim(); if (raw.length < 30) return; if (!app.jdAnalysis) { await extractJd(); return; } if (!app.researchCandidates.length) await autoSearchFromJd(raw, app.jdAnalysis); }
async function generateNoteQuestions() { if (!collectNoteAnswers()) return; const version = materialVersion; const button = $('#note-questions'); busy(button, true, '正在出题...'); try { if (field('resume_context').value.trim()) await ensureJdResearchForQuestions(); if (version !== materialVersion) return; const payload = { coaching_mode: field('coaching_mode').value, company: field('company').value, role: field('role').value, job_description: field('job_description').value, resume_context: field('resume_context').value, jd_analysis: app.jdAnalysis, research_context: app.researchCandidates, interview_id: app.selectedId || '' }; const data = await api('/api/note-questions', { method: 'POST', body: JSON.stringify(payload) }); if (version !== materialVersion) return; app.noteQuestions = data.questions || []; renderNoteQuestions(app.noteQuestions, data.research_meta); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
function renderNoteQuestions(questions, researchMeta = null) { app.noteResearchMeta = researchMeta; const panel = $('#note-questions-panel'); panel.replaceChildren(); panel.hidden = !questions.length; if (!questions.length) return; const meta = document.createElement('p'); meta.className = 'note-research-meta'; const count = Number(researchMeta?.provided_count || 0); const approved = Number(researchMeta?.approved_count || 0); meta.textContent = count ? `研究上下文：已参考 ${count} 条公开线索，其中 ${approved} 条人工确认可引用。${researchMeta?.note || '公开线索只影响追问方向，不进入本场表现证据。'}` : (researchMeta?.note || '未获取到公开研究线索，本次问题仅基于 JD 与简历。'); panel.append(meta); const skillLabels = { product_sense: '产品判断', story_ownership: '项目主导力', metrics_experiment: '指标与实验', execution_collaboration: '推进与协作', structured_communication: '结构化表达', business_context: '业务与岗位理解' }; questions.forEach(q => { const card = document.createElement('article'); card.className = 'note-question'; card.dataset.id = q.id; card.innerHTML = '<div class="note-question-head"><span class="note-badge"></span><span class="note-question-skill"></span><strong></strong></div><p class="note-why"></p><textarea rows="2" placeholder="趁记忆新鲜，简短记下..."></textarea>'; const badge = card.querySelector('.note-badge'); badge.textContent = q.type || '问题'; badge.classList.add(NOTE_TYPE_CLASS[q.type] || 'common'); card.querySelector('.note-question-skill').textContent = q.skill_id ? `能力：${skillLabels[q.skill_id] || q.skill_id}` : ''; card.querySelector('strong').textContent = q.question; const basis = q.research_basis?.length ? ` · 公开线索：${q.research_basis.join('、')}` : ''; card.querySelector('.note-why').textContent = q.why_asked ? `为什么问：${q.why_asked}${basis}` : basis; panel.append(card); }); const actions = document.createElement('div'); actions.className = 'note-questions-actions'; const merge = document.createElement('button'); merge.type = 'button'; merge.className = 'secondary-button compact-button'; merge.textContent = '整理到面后速记'; merge.onclick = () => { if (collectNoteAnswers()) field('personal_notes').focus(); }; actions.append(merge); panel.append(actions); }
function renderResumeLinks() {
  const root = $('#resume-links');
  root.replaceChildren();
  root.hidden = !app.editingResumeId;
  if (root.hidden) return;
  const related = app.interviews.filter(item => !item.demo_duplicate && item.resume_id === app.editingResumeId);
  root.append(textElement('strong', '使用过此版本的面试'));
  if (!related.length) root.append(textElement('p', '暂无关联面试。', 'subtle'));
  for (const item of related) {
    root.append(smallButton([item.date,item.company,item.role,item.round_name].filter(Boolean).join(' · '), async () => {
      await loadInterview(item.id);
      if (app.selectedId !== item.id) return;
      setReviewPane('material');
      $('.material-extras').open = true;
      $('#resume-snapshot').open = true;
      $('#resume-preview').scrollIntoView({block:'center'});
    }));
  }
}
function renderResumeList() { renderResumeLinks(); const list = $('#resume-list'); list.replaceChildren(); if (!app.resumes.length) { list.innerHTML = '<p class="empty-copy">还没有简历版本。</p>'; return; } app.resumes.forEach(item => { const button = document.createElement('button'); button.type = 'button'; button.className = `interview-item ${item.id === app.editingResumeId ? 'active' : ''}`; button.innerHTML = '<strong></strong><span></span>'; button.querySelector('strong').textContent = item.name; button.querySelector('span').textContent = item.target_role || '未填写目标岗位'; button.onclick = () => loadResume(item.id); list.append(button); }); }
function resetResume() { app.editingResumeId = null; app.selectedResumeFile = null; ['resume-name', 'resume-target', 'resume-content'].forEach(id => $(`#${id}`).value = ''); $('#resume-file').value = ''; $('#resume-file-consent').checked = false; $('#resume-file-state').textContent = '尚未选择文件'; renderResumeList(); }
async function loadResume(id) { try { const resume = (await api(`/api/resumes/${id}`)).resume; app.editingResumeId = id; $('#resume-name').value = resume.name; $('#resume-target').value = resume.target_role; $('#resume-content').value = resume.content; renderResumeList(); setView('resume-view'); } catch (error) { toast(error.message); } }
async function saveResume() { const button = $('#save-resume'); busy(button, true, '正在保存...'); try { const payload = { name: $('#resume-name').value, target_role: $('#resume-target').value, content: $('#resume-content').value }; const data = app.editingResumeId ? await api(`/api/resumes/${app.editingResumeId}`, { method: 'PUT', body: JSON.stringify(payload) }) : await api('/api/resumes', { method: 'POST', body: JSON.stringify(payload) }); app.editingResumeId = data.resume.id; await refreshResumes(); renderResumeList(); } catch (error) { toast(error.message); } finally { busy(button, false, ''); } }
async function selectResume() { const version = materialVersion; const chosen = $('#resume-select').value; if (!chosen) { app.resumeId = ''; app.resumeName = ''; setSaveState('有未保存修改'); field('resume_context').value = ''; updateSensitiveWarning(); $('#resume-preview').textContent = '暂未关联简历。'; return; } try { const resume = (await api(`/api/resumes/${chosen}`)).resume; if (version !== materialVersion || $('#resume-select').value !== chosen) return; app.resumeId = chosen; app.resumeName = resume.name; field('resume_context').value = resume.content; updateSensitiveWarning(); $('#resume-preview').textContent = `已关联：${resume.name}。保存面试时会记录当时的内容快照。`; setSaveState('有未保存修改'); } catch (error) { toast(error.message); } }
async function parseResumeFile() {
  const file = app.selectedResumeFile;
  const editingId = app.editingResumeId;
  if (!file) { toast('请先选择 PDF 或图片简历。'); return; }
  if (!$('#resume-file-consent').checked) { toast('解析前，请确认同意将文件发送给 Gemini。'); return; }
  const button = $('#parse-resume-file');
  const save = $('#save-resume');
  if (save.disabled) return;
  const state = $('#resume-file-state');
  const data = new FormData();
  data.append('resume', file);
  data.append('consent', 'true');
  busy(button, true, 'Gemini 正在解析...');
  save.disabled = true;
  state.textContent = '正在上传并解析简历文件...';
  try {
    const response = await fetch('/api/resumes/parse', {method:'POST', body:data, headers:accessHeaders()});
    const result = await response.json();
    if (!response.ok || !result.ok) throw Error(result.error || '简历解析失败');
    if (app.selectedResumeFile !== file || app.editingResumeId !== editingId) return;
    app.editingResumeId = null;
    $('#resume-name').value = result.resume.name;
    $('#resume-target').value = result.resume.target_role;
    $('#resume-content').value = result.resume.content;
    renderResumeList();
    state.textContent = '解析完成，请检查并保存为新版本。';
  } catch (error) {
    if (app.selectedResumeFile === file) state.textContent = '解析失败';
    toast(error.message);
  } finally {
    busy(button, false, '');
    save.disabled = false;
  }
}

function researchPayload() { return { title: $('#research-title').value, url: $('#research-url').value, platform: $('#research-platform').value, company: $('#research-company').value, role: $('#research-role').value, round_name: $('#research-round').value, published_date: $('#research-date').value, tags: $('#research-tags').value, source_text: $('#research-source').value, comments_text: $('#research-comments').value, notes: $('#research-notes').value, ...(app.pendingResearchMeta || {}) }; }
function setResearchState(text, kind = '') { $('#research-state').textContent = text; $('#research-state').className = `save-state ${kind}`; }
function resetResearch() { app.editingResearchId = null; app.pendingResearchMeta = null; ['research-title', 'research-url', 'research-company', 'research-round', 'research-date', 'research-tags', 'research-source', 'research-comments', 'research-notes'].forEach(id => $(`#${id}`).value = ''); $('#research-platform').value = '牛客'; $('#research-role').value = ''; setResearchState('新资料'); renderResearchList(); }
function fillResearch(record) { app.editingResearchId = record.id; app.pendingResearchMeta = { platform_id: record.platform_id || '', search_query: record.search_query || '', query_source: record.query_source || '', source_kind: record.source_kind || '', provenance_status: record.provenance_status || '', retrieved_at: record.retrieved_at || '' }; $('#research-title').value = record.title || ''; $('#research-url').value = record.url || ''; $('#research-platform').value = record.platform || '其他'; $('#research-company').value = record.company || ''; $('#research-role').value = record.role || ''; $('#research-round').value = record.round_name || ''; $('#research-date').value = record.published_date || ''; $('#research-tags').value = record.tags || ''; $('#research-source').value = record.source_text || ''; $('#research-comments').value = record.comments_text || ''; $('#research-notes').value = record.notes || ''; setResearchState(record.status === 'candidate' ? '待摘录原文' : '已入库', record.status === 'candidate' ? '' : 'saved'); }
function statusLabel(status) { return ({ candidate: '候选 · 待预审', auto_approved: 'AI 预审 · 待确认', needs_review: '待人工确认', approved: '人工确认 · 可引用', dismissed: '不使用' })[status] || '未知'; }
function updateLibraryFilters() {
  for (const key of ['company','role']) {
    const select = $('#library-' + key);
    const options = [...new Set(app.research.map(r => r[key]).filter(Boolean))].sort();
    const old = select.value;
    select.replaceChildren(new Option(key === 'company' ? '全部公司' : '全部岗位',''));
    options.forEach(v => select.add(new Option(v,v)));
    if (options.includes(old)) select.value = old;
  }
}
let emptyLibraryTool = '';
function libraryPosition() {
  return app.reviewHome ? null : app.applications.find(position => position.id === app.applicationId);
}

function renderResearchTools() {
  const empty = app.research.length === 0;
  $('#research-empty').hidden = !empty;
  $('#research-header').hidden = empty;
  $('#library-list-heading').hidden = empty;
  $('.library-filters').hidden = empty;
  $('#research-list').hidden = empty;
  $('#research-tools').hidden = empty && !emptyLibraryTool;
  $('#research-tools').classList.toggle('research-single', empty);
  $('#library-search-panel').hidden = empty && emptyLibraryTool !== 'search';
  $('#research-form').hidden = empty && emptyLibraryTool !== 'entry';
  $('#library-start-search').setAttribute('aria-expanded', String(emptyLibraryTool === 'search'));
  $('#library-start-entry').setAttribute('aria-expanded', String(emptyLibraryTool === 'entry'));
  if (empty) {
    const position = libraryPosition();
    $('#library-start-search').textContent = position ? '按当前岗位找面经' : '按岗位找面经';
    $('#research-empty-context').textContent = position
      ? '当前岗位 · ' + applicationLabel(position)
      : '可以按公司和岗位查找公开面经，也可以保存你已读过的原帖。';
  }
  const select = $('#library-target');
  const previous = select.value;
  select.replaceChildren(new Option('独立填写公司和岗位', ''));
  for (const position of app.applications) select.add(new Option(applicationLabel(position), position.id));
  select.value = app.applications.some(position => position.id === previous) ? previous : '';
  $('#library-target-field').hidden = !app.applications.length;
}

function fillLibraryTarget(position) {
  $('#library-target').value = position?.id || '';
  $('#discover-company').value = position?.company || '';
  $('#discover-role').value = position?.role || '';
  $('#discover-round').value = position && position.id === app.applicationId ? field('round_name').value : '';
}

function openLibraryTool(tool) {
  emptyLibraryTool = tool;
  renderResearchTools();
  if (tool === 'search') {
    const position = libraryPosition();
    if (position) fillLibraryTarget(position);
    $('#discover-company').focus();
  } else {
    $('#research-title').focus();
  }
}
function renderResearchList() {
  renderResearchTools();
  const list = $('#research-list');
  list.replaceChildren();
  if (!app.research.length) return;
  const company = $('#library-company').value;
  const role = $('#library-role').value;
  const status = $('#library-status').value;
  const visible = app.research.filter(record => (!company || record.company === company) &&
    (!role || record.role === role) && (!status || (status === 'approved' ? record.usable : !record.usable && record.status !== 'dismissed')));
  if (!visible.length) {
    list.append(textElement('p', '当前筛选下没有资料。', 'empty-copy'));
  }
  for (const record of visible) {
    const card = textElement('article', '', 'research-item');
    const assessment = record.assessment || {};
    const top = textElement('div', '', 'research-top');
    const heading = document.createElement('div');
    const link = textElement('a', record.title || '原帖');
    link.href = record.url;
    link.target = '_blank';
    link.rel = 'noreferrer';
    heading.append(link, textElement('p', [record.platform, record.company, record.role, record.round_name, record.published_date].filter(Boolean).join(' · ')));
    const badges = textElement('div', '', 'badge-row');
    const label = record.status === 'approved' && !record.usable ? '已确认 · 原文待补' : statusLabel(record.status);
    badges.append(textElement('span', label, 'status-badge ' + record.status),
      textElement('span', provenanceLabel(record.provenance_status), 'provenance-badge'));
    top.append(heading, badges);
    card.append(top, textElement('p', assessment.summary || (record.source_text || '').slice(0, 180) || '等待补充原帖。', 'research-summary'));
    const detail = document.createElement('details');
    detail.append(textElement('summary', '查看摘录与出题线索'),
      textElement('blockquote', record.source_text || '尚无可核对的正文摘录。', 'snapshot-text'));
    for (const lead of assessment.question_leads || []) {
      if (lead?.question) detail.append(textElement('p', '可练习 · ' + lead.question));
    }
    if (assessment.concerns?.length) detail.append(textElement('p', assessment.concerns.join('；')));
    if (record.screening?.relevance != null) {
      const reason = record.screening.reason ? ' · ' + record.screening.reason : '';
      detail.append(textElement('small', '相关度提示 ' + record.screening.relevance + '/100' + reason, 'research-screening'));
    }
    const actions = textElement('div', '', 'research-actions');
    actions.append(smallButton('查看/编辑', () => { fillResearch(record); $('#research-title').focus(); }));
    if (['needs_review', 'auto_approved'].includes(record.status)) actions.append(smallButton('确认可引用', () => updateResearchStatus(record.id, 'approved')));
    if (record.status !== 'dismissed') actions.append(smallButton('不使用', () => updateResearchStatus(record.id, 'dismissed')));
    card.append(detail, actions);
    list.append(card);
  }
}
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
async function importResearchCandidate(candidate) { try { const data = await api('/api/research/candidate', { method: 'POST', body: JSON.stringify({ candidate }) }); const research = data.research || {}; const excerptReady = (research.source_text || '').trim().length >= 80; fillResearch(research); await refreshResearch(); setView('research-view'); $('#research-source').focus(); if (data.existing) { toast('候选已存在，已自动回填。'); } else if (excerptReady) { toast('候选已自动收录，标题、链接、正文和查询元数据已回填；请检查原帖后进行 AI 预审。'); } else { toast('候选已自动收录，标题、链接和平台已回填；公开页正文不足，请补充原帖摘录。'); } } catch (error) { toast(error.message); } }

function librarySearchPayload() {
  return {
    company: $('#discover-company').value, role: $('#discover-role').value,
    round_name: $('#discover-round').value, topic: $('#discover-topic').value, platform: $('#discover-platform').value,
  };
}
async function discoverResearch(event) {
  event.preventDefault();
  const button = $('#discover-button');
  busy(button, true, '正在搜索...');
  try {
    const data = await api('/api/research/discover', {method: 'POST', body: JSON.stringify(librarySearchPayload())});
    renderSearchMeta(data.search_meta);
    renderDiscovery(data.candidates || []);
  } catch (error) { toast(error.message); } finally { busy(button, false, ''); }
}
async function runResearchAgent() {
  const button = $('#agent-button');
  busy(button, true, 'Agent 正在自主调研...');
  try {
    const accepted = await api('/api/research/agent', {method: 'POST', body: JSON.stringify({...librarySearchPayload(), async: true})});
    const data = await waitForTask(accepted.task, task => {
      if (['queued', 'running'].includes(task.status)) renderSearchMeta({
        platform_label: task.status === 'queued' ? '后台排队中' : 'Agent 调研中', result_count: 0,
      });
    });
    const candidates = data.persisted || data.collected || [];
    renderSearchMeta(data.search_meta);
    renderAgentTrace(data.trace, data.stop_reason, data.found_enough);
    renderDiscovery(candidates);
    await refreshResearch();
    if (data.skipped?.length) toast(`已收录 ${candidates.length} 条，跳过 ${data.skipped.length} 条不合规候选。`);
  } catch (error) { toast(error.message); } finally { busy(button, false, ''); }
}
function renderAgentTrace(trace, stopReason, foundEnough) { const root = $('#agent-trace'); root.replaceChildren(); root.hidden = !(trace && trace.length); if (!trace || !trace.length) return; trace.forEach(step => { const card = document.createElement('div'); card.className = 'agent-round'; card.innerHTML = '<strong></strong><p></p><p class="agent-query"></p>'; const label = step.action === 'stop' ? '停止' : step.action === 'fetch' ? '读取公开页' : step.action === 'cache' ? '命中缓存' : '搜索'; card.querySelector('strong').textContent = `第 ${step.round} 轮 · ${label}${step.action === 'search' ? ` · 新增 ${step.added || 0}` : ''}${step.action === 'fetch' ? ` · 读取 ${step.fetched || 0}` : ''}${step.action === 'cache' ? ` · 候选 ${step.added || 0}` : ''}`; card.querySelector('p').textContent = step.reasoning || ''; const q = card.querySelector('.agent-query'); if (step.query) q.textContent = `${step.action === 'fetch' ? '动作' : '查询词'}：${step.query}`; else q.remove(); root.append(card); }); const stop = document.createElement('p'); stop.className = 'agent-stop'; stop.textContent = `${foundEnough ? '已找够待确认资料' : '未达目标数量'} · ${stopReason || '结束'}`; root.append(stop); }

function scoreComparisonDetails(skill) {
  const box = textElement('details', '', 'source-probes');
  const pairs = skill.compared_dimensions;
  box.append(textElement('summary', (skill.skill_name || skill.title) + ' · ' + pairs.map(p =>
    p.label + ' ' + p.before.score + '→' + p.after.score).join('、')));
  const rounds = skill.sources.slice(-2);
  for (const p of pairs) {
    box.append(textElement('strong', p.label));
    [p.before, p.after].forEach((source, i) => box.append(memorySourceDetails(rounds[i], source, '候选人')));
  }
  return box;
}

function memorySourceDetails(round, source, speaker) {
  const details = textElement('details', '', 'diagnosis-source');
  const quote = source.evidence || source.unverified_excerpt;
  const label = changeSourceLabel(round);
  details.append(textElement('summary', [round.source_number ? round.source_number + '. ' + label : label,
    speaker + ' · 第 ' + source.line + ' 行', quote].join(' · ')));
  const original = textElement('blockquote', '');
  details.append(original);
  details.ontoggle = async () => {
    if (!details.open) return;
    try {
      const {interview} = await api('/api/interviews/' + encodeURIComponent(round.interview_id));
      const line = (interview.transcript || '').split(/\r?\n/)[source.line - 1];
      original.textContent = line?.includes(quote) && !interview.review_stale && !interview.transcript_cleared
        ? line : '当前原稿已变更，这条摘录需要重新核对。';
    } catch (error) { original.textContent = error.message; }
  };
  return details;
}
function memoryGapLabel(item) {
  const counts = `${item.interview_count} 场、${item.occurrences} 处`;
  const labels = {
    single: '单场记录', compare: '同标签，值得比较',
    insufficient_evidence: '原话不足', recurring: '含反复出现的问题',
  };
  const notes = (item.sources || []).filter(s => s.evidence_status === 'located_note').length;
  const verified = item.verified_occurrences === item.occurrences ? '' : `，逐字回答已核对 ${item.verified_occurrences} 处`;
  const status = notes && item.status === 'insufficient_evidence' ? '待逐字回答核对' : labels[item.status] || '待比较';
  return `${item.title} · ${counts}${verified}${notes ? '，已定位手记 ' + notes + ' 处' : ''} · ${status}`;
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
  const scoringVersions = {comparable: '评分版本一致', mixed_model: '包含不同评分版本',
    legacy_unknown: '部分旧档缺少评分版本', no_data: '暂无评分记录'};
  comparability.textContent = scoringVersions[memory.comparability] || '评分版本待核对';
  patterns.append(comparability);
  if (memory.stage === 'cold_start') {
    const hint = document.createElement('span');
    hint.className = 'cold-start-hint';
    hint.textContent = `再完成 ${memory.interviews_to_unlock_trend || 1} 场复盘即可比较跨场变化`;
    patterns.append(hint);
  }
  const trends = (memory.skill_summary || []).filter(s => s.observations >= 2);
  if (trends.length) {
    const trendBox = document.createElement('div');
    trendBox.className = 'memory-trends';
    trendBox.innerHTML = '<p>最近两次的同项评分对照</p>';
    trends.slice(0, 6).forEach(s => {
      trendBox.append(s.trend_comparable && s.compared_dimensions?.length ? scoreComparisonDetails(s)
        : textElement('span', (s.skill_name || s.skill_id) + ' · 暂无可比的分项评分'));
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
function saveMemoryOverride(gapKey, title, ignored) { return api(`/api/memory/gaps/${encodeURIComponent(gapKey)}?scope=${growthMemory.scope}`, { method: 'PUT', body: JSON.stringify({ title, ignored }) }).then(() => refreshGrowthMemory()); }
function resetMemoryOverride(gapKey) { return api(`/api/memory/gaps/${encodeURIComponent(gapKey)}?scope=${growthMemory.scope}`, { method: 'DELETE' }).then(() => refreshGrowthMemory()); }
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
      if (source.line && ['located_note', 'verified'].includes(source.evidence_status)) {
        sources.append(memorySourceDetails(source, source, source.evidence_status === 'located_note' ? '面后手记' : '候选人'));
        return;
      }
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
      if (window.confirm('忽略后，长期记忆会移除这项缺口，后续匹配会跳过只关联这项缺口的练习。原复盘仍保留。继续吗？')) {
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
function appendMemoryAudit(memory) { const events = memory.override_events || []; if (!events.length) return; const root = $('#memory-summary'); const section = document.createElement('section'); section.className = 'memory-governance'; const heading = document.createElement('p'); heading.textContent = '最近治理记录'; section.append(heading); const labels = { upsert: '修改标签', delete: '删除标签', revert: '撤销操作' }; events.slice(0, 8).forEach(event => { const row = document.createElement('div'); row.className = 'memory-audit-row'; const line = document.createElement('p'); line.textContent = `${labels[event.action] || event.action} · ${event.title || event.gap_key || '未命名缺口'} · ${event.created_at || '时间未知'}`; const button = document.createElement('button'); button.type = 'button'; button.className = 'text-button'; button.textContent = '撤销'; button.title = '撤销这次治理操作'; button.disabled = event.can_revert !== true; if (button.disabled) button.title = '仅能撤销此标签最近一次生效的修改'; button.onclick = () => { if (!window.confirm('撤销后会恢复这次治理操作之前的标签状态。继续吗？')) return; api(`/api/memory/overrides/audit/${encodeURIComponent(event.id)}/revert`, { method: 'POST', body: JSON.stringify({ confirm: true }) }).then(() => refreshGrowthMemory()).catch(error => toast(error.message)); }; row.append(line, button); section.append(row); }); root.append(section); }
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
      item.source_evidence && `来源场原话${item.source_line ? " · 第 " + item.source_line + " 行" : ""} · ${item.source_evidence}`,
      item.evidence && `验证场原话${item.line ? " · 第 " + item.line + " 行" : ""} · ${item.evidence}`,
    ];
    for (const line of lines.filter(Boolean)) {
      const detail = document.createElement('p');
      detail.textContent = line;
      card.append(detail);
    }
    if (item.interview_id && item.question_id) {
      card.append(openGrowthPracticeButton('核对这次作答', item.interview_id, item.question_id));
    }
    list.append(card);
  }
  section.append(list);
  root.append(section);
}
function appendReportPractice(parent, source, item) {
  if (!source.question_id || !source.interview_id || !source.practice_signature) return;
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
      const comparison = {
        advice: item.next_step, signature: source.practice_signature,
        sources: item.sources.map(({interview_id, question_id, cited_line}) => ({interview_id, question_id, cited_line})),
      };
      appendQuestionPractice(practice, interview.id, question, comparison);
      open.replaceWith(practice);
      practice.querySelector('textarea').focus();
    } catch (error) { toast(error.message); } finally { busy(open, false, ''); }
  };
  parent.append(open);
}

function openGrowthPracticeButton(label, interviewId, questionId, actionId) {
  const origin = smallButton(label, async () => {
    await loadInterview(interviewId);
    if (visibleRoute !== 'interview/' + encodeURIComponent(interviewId) || app.current?.review_stale) return;
    const findTarget = () => questionId
      ? $$('.question-item').find(el => el.dataset.questionId === questionId)
      : $$('.action-item').find(el => el.dataset.actionId === actionId);
    const target = findTarget();
    if (!target) { toast('原题或行动已更新，请重新生成报告。'); return; }
    setReviewPane('report');
    const back = smallButton(questionId && !actionId ? '返回刚才的两场对照' : '返回成长报告的训练建议', returnToWorkspaceOrigin);
    growthReturnContext = {version: navigationVersion, findTarget, back, origin};
    target.prepend(back);
    const input = target.querySelector('textarea');
    if (input) {
      const group = input.closest('details');
      if (group) group.open = true;
      input.focus();
    } else {
      back.focus();
    }
  });
  return origin;
}

function renderAnswerComparisons(root, comparisons, coverage) {
  const section = reviewSection('同类问题的回答变化');
  section.id = 'growth-comparisons';
  section.tabIndex = -1;
  if (!comparisons?.length) {
    if (!coverage) { section.append(textElement('p', '本次报告没有可定位的跨场原话。')); root.append(section); return; }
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
    const details = document.createElement('details');
    details.append(textElement('summary', '查看两场原话'));
    const pair = textElement('div', '', 'comparison-pair');
    item.sources.forEach((source, index) => {
      const column = document.createElement('section');
      const label = item.chronological ? (index ? '本次' : '上次') : '材料' + (index + 1);
      column.append(textElement('strong', [label, source.date, source.company, source.round_name].filter(Boolean).join(' · ')));
      for (const turn of source.turns) {
        const speaker = turn.role === 'interviewer' ? '面试官' : '候选人';
        const line = textElement('p', '', turn.line === source.cited_line ? 'evidence' : '');
        line.append(textElement('small', [stageNames[turn.stage], speaker, '转写第 ' + turn.line + ' 行'].join(' · ')),
          document.createElement('br'), document.createTextNode(turn.text));
        column.append(line);
      }
      if (!source.turns.some(turn => turn.stage === 'follow_up')) column.append(textElement('small', '此段材料未记录追问。'));
      if (source.question_id) column.append(openGrowthPracticeButton('查看本场原题', source.interview_id, source.question_id));
      if (!item.chronological) appendReportPractice(column, source, item);
      pair.append(column);
    });
    details.append(pair);
    card.append(details);
    if (item.chronological) appendReportPractice(card, item.sources[item.sources.length - 1], item);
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
  $('#local-changes').open = !report;
  if (!report) return;
  const overview = textElement('div', '', 'growth-overview');
  const jump = (label, title, id) => {
    const button = smallButton('', () => document.getElementById(id)?.focus());
    button.append(textElement('small', label), textElement('strong', title));
    overview.append(button);
  };
  jump('回答变化', report.answer_comparisons?.[0]?.interpretation || '尚缺两场可对照的原话', 'growth-comparisons');
  const patternLead = report.recurring_patterns?.[0];
  jump(patternLead?.latest_observation ? '曾反复出现 · 后来首答已改' : '反复出现', patternLead?.reason || '暂无两场共同确认的原因', 'growth-patterns');
  jump('下一场先练', report.priority_training?.[0]?.action || '补充一次同类题的完整问答', 'growth-training');
  root.append(overview);
  const summary = document.createElement('div');
  summary.className = 'review-summary';
  summary.textContent = report.summary;
  const assessment = reviewSection('阶段判断');
  const assessmentText = document.createElement('p');
  assessmentText.className = 'body-copy';
  assessmentText.textContent = report.stage_assessment;
  assessment.append(assessmentText);
  renderAnswerComparisons(root, report.answer_comparisons, report.question_evidence_coverage);
  {
    const section = reviewSection('反复出现的问题');
    section.id = 'growth-patterns';
    section.tabIndex = -1;
    if (!report.recurring_patterns?.length) section.append(textElement('p', '本次没有两场原话能共同确认同一个问题。相同标签的记录仍可在长期记忆中比较。'));
    const list = document.createElement('div');
    list.className = 'pattern-list';
    (report.recurring_patterns || []).forEach(pattern => {
      const row = document.createElement('article');
      row.innerHTML = '<strong></strong><span></span><details><summary>查看原话</summary></details><p class="next"></p>';
      row.querySelector('strong').textContent = pattern.reason || pattern.skill;
      const origin = {report_comparison:'本次报告确认', checked_formula:'已核对两场首答的公式'}[pattern.confirmation_source] || '单场复盘时已确认';
      row.querySelector('span').textContent = `${pattern.interview_count} 场、${pattern.occurrences} 处 · ${origin}`;
      const details = row.querySelector('details');
      (pattern.sources || []).forEach(source => {
        const quote = document.createElement('p');
        quote.textContent = [source.date, source.company, source.round_name, source.line && '候选人 · 第 ' + source.line + ' 行', source.evidence].filter(Boolean).join(' · ');
        details.append(quote);
        if (source.question_id) details.append(openGrowthPracticeButton('查看这道原题', source.interview_id, source.question_id));
      });
      const latest = pattern.latest_observation;
      if (latest?.source) {
        const follow = renderChangeSource(latest.source, '后来一次的首答', openGrowthPracticeButton);
        details.append(follow);
        row.querySelector('.next').textContent = changeSourceLabel(latest.source) + ' · ' + latest.explanation;
      } else row.querySelector('.next').textContent = pattern.recommendation || '';
      list.append(row);
    });
    section.append(list);
    root.append(section);
  }
  if (report.priority_training?.length) {
    const section = reviewSection('下一场先练什么');
    section.id = 'growth-training';
    section.tabIndex = -1;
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
      const checked = item.coaching_check;
      if (checked?.source) {
        const cite = textElement('details', '');
        cite.append(textElement('summary', '查看训练依据'), textElement('blockquote',
          '候选人 · 转写第 ' + checked.source.line + ' 行　' + checked.source.quote));
        row.append(cite);
      } else if (checked?.status === 'unverified') {
        row.append(textElement('small', '可选练习 · 本题依据待核对'));
      }
      if (item.action_id && item.source_interview_id) {
        row.append(openGrowthPracticeButton('回到这场练习', item.source_interview_id,
          hasRefinedPractice(checked) ? checked.question_id : null, item.action_id));
      }
      (index ? others : list).append(row);
    });
    if (report.priority_training.length > 1) list.append(others);
    section.append(list);
    root.append(section);
  }
  if (!report.priority_training?.length) {
    const section = reviewSection('下一场先练什么');
    section.id = 'growth-training';
    section.tabIndex = -1;
    section.append(textElement('p', '收集下一次同类题的首答和追问，再选择具体练习。'));
    root.append(section);
  }
  root.append(summary, assessment);
  const signals = (report.growth_signals || []).filter(s => s.compared_dimensions?.length && s.sources?.length >= 2);
  if (signals.length) {
    const section = reviewSection('同一评分子项的变化');
    for (const signal of signals) section.append(scoreComparisonDetails(signal));
    root.append(section);
  }
  renderValidationReport(report, root); if (report.report_grounding) { const section = reviewSection('报告来源'); const sourceText = document.createElement('p'); sourceText.className = 'body-copy'; sourceText.textContent = report.report_grounding.note || '结构化报告字段由确定性长期记忆提供。'; section.append(sourceText); root.append(section); } const quality = reviewSection('数据边界'); const qualityText = document.createElement('p'); qualityText.className = 'body-copy'; qualityText.textContent = report.data_quality; quality.append(qualityText); root.append(quality); }
let growthMemory = null;
let selectedGrowthScope = '';
let growthReportVersion = '';
let growthReportOutdated = false;
let generatingGrowth = false;
let memoryRequestId = 0;

function growthPopulationLabel(scope) {
  return scope === 'practice' ? '练习案例' : '个人面试';
}
function growthMemoryUrl(scope) {
  return '/api/growth-memory' + (scope ? '?scope=' + encodeURIComponent(scope) : '');
}

function showGrowthState() {
  const button = $('#generate-growth');
  const reviewed = growthMemory?.reviewed_interviews || 0;
  const needed = Math.max(0, 2 - reviewed);
  button.disabled = generatingGrowth || needed > 0;
  const actionLabel = growthReportVersion || growthReportOutdated ? '重新生成报告' : '生成阶段报告';
  button.textContent = generatingGrowth ? '正在生成…' : actionLabel;
  const state = $('#growth-state');
  const empty = $('#growth-empty p');
  const counts = growthMemory?.scope_counts;
  const picker = $('#growth-population');
  picker.disabled = generatingGrowth;
  if (growthMemory) {
    $('#growth-scope-picker').hidden = !counts?.personal || !counts?.practice;
    picker.value = growthMemory.scope;
    for (const option of picker.options) option.textContent = growthPopulationLabel(option.value) + ' · ' + (counts?.[option.value] || 0) + ' 场';
  }
  $('#growth-scope').textContent = !growthMemory ? '正在读取已复盘的面试'
    : growthPopulationLabel(growthMemory.scope) + ' · 已复盘 ' + reviewed + ' 场';
  const recent = $('#growth-recent-rounds');
  recent.replaceChildren();
  const rounds = (growthMemory?.timeline || []).slice(-3).reverse();
  recent.hidden = !rounds.length;
  if (rounds.length) {
    recent.append(textElement('strong', '最近复盘'));
    for (const round of rounds) {
      const position = app.interviews.find(item => item.id === round.id);
      const label = [round.company, round.role, position?.application_team, round.round_name, round.date].filter(Boolean).join(' · ');
      if (round.id) recent.append(smallButton(label || '打开面试', () => loadInterview(round.id)));
    }
  }
  if (generatingGrowth) {
    state.textContent = '正在生成';
  } else if (!growthMemory) {
    state.textContent = '等待读取复盘';
  } else if (needed) {
    state.textContent = '还需 ' + needed + ' 场复盘';
    empty.textContent = growthMemory.stale_review_count
      ? '材料已更新。请打开对应档案重新复盘，或补充新的面试复盘。'
      : '已完成 ' + reviewed + ' 场复盘，再完成 ' + needed + ' 场即可比较回答。';
    if (growthMemory.scope === 'personal' && counts?.practice) {
      empty.textContent += '练习档案单独统计，可在上方切换到「练习案例」。';
    }
  } else if (growthReportVersion) {
    state.textContent = '已生成';
  } else {
    state.textContent = growthReportOutdated ? '待重新生成' : '可以生成';
    empty.textContent = growthReportOutdated ? '复盘资料已更新，请重新生成报告。'
      : !$('#local-changes').hidden ? '想看其他问题和训练建议，可以再生成阶段报告。'
      : '暂未找到两场能直接核对的同类回答。生成阶段报告可以进一步整理复盘和训练建议。';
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
  $('#specialist-skills').hidden = !growthMemory.coaching_modes?.pm;
  renderMemory(growthMemory);
  renderLocalChanges(growthMemory);
  renderRoundChanges();
  if (app.reviewHome && $('#review-view').classList.contains('active')) {
    renderWorkspaceHome();
  }
  showGrowthState();
}

async function refreshGrowthMemory() {
  const requestId = ++memoryRequestId;
  try {
    const data = await api(growthMemoryUrl(selectedGrowthScope));
    if (requestId !== memoryRequestId) return;
    if (selectedGrowthScope && !data.memory.scope_counts[selectedGrowthScope]) {
      selectedGrowthScope = '';
      await refreshGrowthMemory();
    } else applyGrowthSnapshot(data);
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
  const errorPanel = $('#growth-error');
  errorPanel.hidden = true;
  showGrowthState();
  let failure = '';
  try {
    const data = await api('/api/growth-report', { method: 'POST', body: JSON.stringify({scope: growthMemory.scope}) });
    const current = await api(growthMemoryUrl(selectedGrowthScope));
    ++memoryRequestId;
    applyGrowthSnapshot(current);
    if (current.memory.scope !== data.memory.scope || current.memory.report_version !== data.memory.report_version) {
      growthReportOutdated = true;
      return;
    }
    growthReportOutdated = false;
    growthReportVersion = data.memory.report_version;
    renderGrowthReport(data.report);
  } catch (error) {
    await refreshGrowthMemory();
    failure = ({model_not_configured: '模型未配置', model_service_error: '模型服务报错',
      internal_error: '报告处理出错'})[error.payload?.code] || '生成失败';
    errorPanel.textContent = error.message + ($('#local-changes').hidden ? '' : ' 仍可使用本地原话对照。');
    errorPanel.hidden = false;
  } finally {
    generatingGrowth = false;
    showGrowthState();
    if (failure && !growthReportOutdated) $('#growth-state').textContent = growthReportVersion
      ? failure + '，显示上份报告' : failure;
  }
}
$('#growth-population').onchange = event => {
  selectedGrowthScope = event.target.value;
  $('#growth-error').hidden = true;
  growthMemory = null;
  growthReportVersion = '';
  growthReportOutdated = false;
  renderGrowthReport(null);
  $('#memory-summary').replaceChildren();
  renderLocalChanges(null);
  showGrowthState();
  refreshGrowthMemory();
};
async function refreshBackups() { try { const data = await api('/api/backups'); const select = $('#backup-select'); const current = select.value; select.replaceChildren(new Option('选择本地备份', '')); (data.backups || []).forEach(item => { const integrity = item.integrity_status === 'verified' ? '完整性已验证' : item.integrity_status === 'legacy_unverified' ? '旧备份未验证' : '备份需检查'; select.add(new Option(`${item.created_at} · ${item.counts.interviews} 场面试 · ${integrity}`, item.backup_id)); }); select.value = current; } catch (error) { toast(error.message); } }
async function exportData() { try { const data = await api('/api/export'); const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }); const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = `interview-coach-export-${new Date().toISOString().slice(0, 10)}.json`; link.click(); URL.revokeObjectURL(link.href); $('#data-state').textContent = '已导出'; } catch (error) { toast(error.message); } }
async function createBackup() { try { const data = await api('/api/backup', { method: 'POST', body: '{}' }); $('#data-state').textContent = `备份已创建 · ${data.backup.backup_id}`; await refreshBackups(); toast('本地备份已创建。请将备份目录纳入你自己的安全备份策略。'); } catch (error) { toast(error.message); } }
async function restoreBackup() { const backupId = $('#backup-select').value; if (!backupId) { toast('先选择一个本地备份。'); return; } if (!window.confirm('恢复备份会覆盖当前面试、简历、资料和记忆标签。确定继续吗？')) return; try { await api(`/api/backup/restore/${encodeURIComponent(backupId)}`, { method: 'POST', body: JSON.stringify({ confirm: true }) }); $('#data-state').textContent = '已恢复备份'; await refreshInterviews(); await refreshResumes(); await refreshResearch(); await refreshGrowthMemory(); toast('备份已恢复。'); } catch (error) { toast(error.message); } }
async function cleanupData(target, label) { if (!window.confirm(`${label}会清除原始正文，但保留结构化结果。确定继续吗？`)) return; try { const data = await api('/api/data/cleanup', { method: 'POST', body: JSON.stringify({ target, confirm: true }) }); $('#data-state').textContent = `已清理 ${data.cleared.transcripts + data.cleared.research_excerpts} 条`; await refreshInterviews(); await refreshResearch(); await refreshGrowthMemory(); } catch (error) { toast(error.message); } }
async function previewRetention() {
  const input = $('#retention-days');
  if (!input.value || !input.reportValidity()) {
    toast('请填写 1 到 3650 天。');
    return null;
  }
  const {policy} = await api('/api/data/retention?retention_days=' + input.valueAsNumber);
  const {transcripts, research_excerpts: excerpts} = policy.eligible_records;
  const summary = `保留 ${policy.retention_days} 天，预计清理 ${transcripts} 场转写、${excerpts} 份面经正文。`;
  $('#data-state').textContent = summary;
  return {policy, summary};
}
async function applyRetention() {
  try {
    const preview = await previewRetention();
    if (!preview || !preview.policy.total_eligible_records ||
        !window.confirm(preview.summary + '\n结构化复盘将保留，确认清理正文？')) return;
    const {retention} = await api('/api/data/retention', {method:'POST', body:JSON.stringify({
      retention_days: preview.policy.retention_days, target:'all_transient', confirm:true,
      expected_records: preview.policy.eligible_records,
    })});
    $('#data-state').textContent = `已清理 ${retention.cleared.transcripts} 场转写、${retention.cleared.research_excerpts} 份面经正文。`;
    await refreshInterviews();
    await refreshResearch();
    await refreshGrowthMemory();
  } catch (error) { toast(error.message); }
}

setupSourceControls();
interviewForm.onsubmit = async event => {
  event.preventDefault();
  const replay = canReplayCase(interviewPayload());
  const version = materialVersion;
  try {
    const record = await saveInterview();
    if (replay && version === materialVersion && app.selectedId === record.id &&
        isExampleReview(record.review) && !hasInterviewDraft() &&
        !app.reviewHome && $('#review-view').classList.contains('active')) {
      setReviewPane('report');
      window.scrollTo({top:0, behavior:'instant'});
      await refreshGrowthMemory();
    }
  } catch (error) { toast(error.message); }
};
const smallScreen = window.matchMedia('(max-width:720px)');
smallScreen.addEventListener('change', () => {
  if (smallScreen.matches) $('.archive-drawer').open = false;
});
$$('[data-review-pane]').forEach(button => { button.onclick = () => setReviewPane(button.dataset.reviewPane); });
$('#revise-round-transcript').onclick = editRoundTranscript;
$('#round-transcript-toggle').onclick = event => {
  const preview = $('#round-material-preview');
  preview.hidden = !preview.hidden;
  event.currentTarget.setAttribute('aria-expanded', String(!preview.hidden));
};
for (const link of $$('.report-jumps button')) {
  link.onclick = () => {
    const section = document.getElementById(link.dataset.reportSection);
    if (!section) return;
    const disclosure = section.tagName === 'DETAILS';
    if (disclosure) section.open = true;
    const heading = section.querySelector(disclosure ? 'summary' : 'h4');
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
    }
    section.scrollIntoView({block:'start'});
  };
}
$('#review-download-transcript').onclick = downloadRoundTranscript;
$('#editor-download-transcript').onclick = downloadRoundTranscript;
bindQuestionRevisit();
$('#application-form').onsubmit = saveApplication;
$('#delete-application').onclick = deleteEmptyApplication;
$('#close-application').onclick = () => $('#application-dialog').close();
$('#new-application').onclick = () => openApplicationDialog();
$('#application-picker').onchange = event => chooseApplication(event.target.value);
for (const name of ['company','role','job_description']) field(name).addEventListener('input', updateApplicationMatch);
$('#brand-home').onclick = event => { event.preventDefault(); showReviewHome(); };
$('#workspace-back').onclick = returnToWorkspaceOrigin;
$('#discard-intake').onclick = () => {
  if (app.selectedId || $('#save-button').disabled || !window.confirm('舍弃这份尚未保存的面试材料？')) return;
  forgetMaterialDraft('new');
  resetInterview();
  window.scrollTo({top:0, behavior:'instant'});
  $('#page-title').focus({preventScroll:true});
};
$('#home-expand').onclick = () => { homeExpanded = !homeExpanded; renderWorkspaceHome(); };
$('#new-interview').onclick = openNewInterview;
$('#home-new-interview').onclick = openNewInterview;
$('#archive-filter').onchange = renderInterviewList;
window.addEventListener('hashchange', () => { if (workspaceReady) openWorkspaceLocation().catch(error => toast(error.message)); });
$('#load-demo').onclick = async () => { try { const data = await api('/api/interviews/demo', { method: 'POST', body: '{}' }); await refreshInterviews(); await loadInterview(data.interview.id); if (data.reused) toast('已打开本地已有的演示档案。'); } catch (error) { toast(error.message); } };
$('#review-button').onclick = reviewInterview; $('#extract-jd').onclick = extractJd; $('#transcribe-audio').onclick = transcribe; $('#resume-select').onchange = selectResume; $('#note-questions').onclick = generateNoteQuestions; $('#delete-interview').onclick = deleteInterview;
$('#cancel-task').onclick = cancelActiveTask;
$('#retention-preview').onclick = () => previewRetention().catch(error => toast(error.message));
$('#audio-file').onchange = event => { app.selectedAudio = event.target.files?.[0] || null; setSaveState('有未保存修改'); $('#audio-state').textContent = app.selectedAudio ? `${app.selectedAudio.name} · ${(app.selectedAudio.size / 1024 / 1024).toFixed(1)} MB` : '尚未选择录音'; };
$('#transcript-file').onchange = async event => {
  const version = materialVersion;
  const input = event.target;
  const file = input.files?.[0];
  if (!file) return;
  const transcript = field('transcript');
  const limit = transcript.maxLength;
  try {
    if (file.size > 4 * limit + 3) throw Error('文本超出本场可保存的 32,000 字，请选择相关片段。');
    const imported = (await file.text()).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
    if (version !== materialVersion || input.files?.[0] !== file) return;
    if (imported.length > limit) throw Error('文本超出本场可保存的 32,000 字，请选择相关片段。');
    if (!imported.trim()) throw Error('文件中没有文字，请选择包含面试记录的文件。');
    if (transcript.value && transcript.value !== (app.current?.transcript || '') && transcript.value !== imported &&
        !window.confirm('用导入的文本替换尚未保存的转写？')) return;
    transcript.value = imported;
    transcript.dispatchEvent(new Event('input', {bubbles: true}));
  } catch (error) {
    if (version === materialVersion && input.files?.[0] === file) toast(error.message || '无法读取文本文件。');
  } finally {
    if (input.files?.[0] === file) input.value = '';
  }
};
interviewFields.forEach(name => field(name).addEventListener('input', () => {
  if (['job_description', 'coaching_mode', 'role'].includes(name)) {
    app.jdAnalysis = null;
    renderJd();
  }
  updateSensitiveWarning();
  setSaveState('有未保存修改');
  if (!app.selectedId && !hasInterviewDraft() && !pendingMaterialSaves.has(materialVersion)) forgetMaterialDraft('new');
}));
field('outcome').addEventListener('change', () => { renderOutcomeFeedback(); setSaveState('有未保存修改'); });
$('#new-resume').onclick = resetResume; $('#resume-form').onsubmit = event => { event.preventDefault(); saveResume(); }; $('#resume-file').onchange = event => { app.selectedResumeFile = event.target.files?.[0] || null; $('#resume-file-state').textContent = app.selectedResumeFile ? `${app.selectedResumeFile.name} · ${(app.selectedResumeFile.size / 1024 / 1024).toFixed(1)} MB` : '尚未选择文件'; }; $('#parse-resume-file').onclick = parseResumeFile;
$('#library-start-search').onclick = () => openLibraryTool('search');
$('#library-start-entry').onclick = () => openLibraryTool('entry');
$('#library-target').onchange = event => fillLibraryTarget(app.applications.find(position => position.id === event.target.value));
for (const selector of ['#discover-company', '#discover-role']) {
  $(selector).addEventListener('input', () => { $('#library-target').value = ''; });
}
$$('.library-filters select').forEach(select => { select.onchange = renderResearchList; });
$('#research-new').onclick = resetResearch; $('#research-form').onsubmit = event => { event.preventDefault(); saveAndAssessResearch(); }; $('#discover-form').onsubmit = discoverResearch; $('#agent-button').onclick = runResearchAgent; $('#generate-growth').onclick = generateGrowth; $('#open-jd-research').onclick = () => setView('research-view'); $('#export-data').onclick = exportData; $('#create-backup').onclick = createBackup; $('#restore-backup').onclick = restoreBackup; $('#clear-transcripts').onclick = () => cleanupData('transcripts', '清除历史转写'); $('#clear-research').onclick = () => cleanupData('research_excerpts', '清除面经正文'); $('#retention-apply').onclick = applyRetention;
$('#discover-button').textContent = '仅搜索候选预览'; $('#agent-button').textContent = 'Agent 自动调研并收录';
$$('[data-view]').forEach(button => {
  button.onclick = () => {
    if (button.dataset.view === 'review-view' && button.classList.contains('nav-button')) showReviewHome();
    else setView(button.dataset.view);
    if (button.dataset.view === 'growth-view') refreshGrowthMemory();
  };
});
$$('button').forEach(button => button.dataset.label = button.textContent);
const openCatalogCase = setupCaseImport();
async function initializeApp() {
  const shell = $('.app-shell');
  shell.inert = true;
  shell.setAttribute('aria-busy', 'true');
  workspaceReady = false;
  try {
    resetInterview();
    const recovery = await api('/api/recovery');
    if (recovery.recovery?.recovery_required) {
      $('#model-status').textContent = '需要恢复本地数据';
      $('#data-state').textContent = '数据需要恢复';
      $('.status-dot').className = 'status-dot error';
      toast('请先检查本地备份，再继续使用。');
      return;
    }
    await Promise.all([refreshResumes(), refreshInterviews(), refreshResearch(),
      refreshGrowthMemory(), refreshBackups(), api('/api/skills').then(data => renderSkillList(data.skills))]);
    workspaceReady = true;
    await openWorkspaceLocation();
  } finally {
    shell.inert = false;
    shell.removeAttribute('aria-busy');
  }
  const status = $('#model-status');
  try {
    const data = await api('/api/health');
    const backup = Math.max(0, (data.providers || []).length - 1);
    const demoTag = data.demo_mode && !data.can_write ? ' · 只读演示' : '';
    status.title = '只检查了模型配置。生成时才会连接服务。';
    status.textContent = '已配置 · ' + (data.model || data.active_provider || 'Gemini') +
      (backup ? ' · ' + backup + ' 个备用' : '') + demoTag;
    $('.status-dot').className = 'status-dot ready';
  } catch (error) {
    status.textContent = error.status === 503 && error.message.includes('模型') ? '模型未配置' : '服务需要检查';
    $('.status-dot').className = 'status-dot error';
  }
}
function showLogin(message = '') { $('#login-gate').hidden = false; $('#login-error').hidden = !message; $('#login-error').textContent = message; $('#access-token').focus(); }
$('#login-form').onsubmit = async event => { event.preventDefault(); const button = $('#login-button'); busy(button, true, '正在验证...'); sessionStorage.setItem(ACCESS_TOKEN_KEY, $('#access-token').value); try { await initializeApp(); $('#login-gate').hidden = true; $('#login-error').hidden = true; } catch (error) { sessionStorage.removeItem(ACCESS_TOKEN_KEY); showLogin(error.message); } finally { busy(button, false, ''); } };
(async () => { try { await initializeApp(); } catch (error) { if (error.message === '需要访问口令。') showLogin(); else toast(error.message); } })();
