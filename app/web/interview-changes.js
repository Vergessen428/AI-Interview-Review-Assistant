// Single-round and home views read the same dated, evidence-checked observations.
const changeLabels = {
  first_answer: '这次首答已说出',
  prompted: '这次在追问后补齐',
  recurring: '同一问题再次出现',
  partial: '这次只说出一部分',
  unverified: '本场未验证',
};
const turnLabels = {
  question: '面试官原问', first_answer: '候选人首答',
  follow_up: '面试官追问', supplement: '候选人补答',
};

function changeSourceLabel(source) {
  return [source.date, source.company, source.role, source.round_name].filter(Boolean).join(' · ');
}

function renderChangeSource(source, label, sourceButton) {
  const column = textElement('section', '', 'change-source');
  column.append(textElement('strong', label), textElement('small', changeSourceLabel(source)));
  const later = document.createElement('details');
  later.className = 'source-probes';
  later.append(textElement('summary', '展开追问与补答'));
  for (const turn of source.turns || []) {
    const quote = textElement('blockquote', '', turn.line === source.line ? 'change-citation' : '');
    quote.append(textElement('small', [turnLabels[turn.stage] || turn.role, '第 ' + turn.line + ' 行'].join(' · ')),
      textElement('p', turn.text));
    if (turn.stage === 'follow_up' || turn.stage === 'supplement') {
      later.append(quote);
      if (turn.line === source.line) later.open = true;
    } else column.append(quote);
  }
  if (later.childElementCount > 1) column.append(later);
  if (source.question_id) {
    column.append(sourceButton
      ? sourceButton('打开本场原题', source.interview_id, source.question_id)
      : homeButton('打开本场原题', () => openRevisitQuestion(source.interview_id, source.question_id)));
  }
  return column;
}

function renderChangeItem(item, expanded = false) {
  const card = textElement('article', '', 'change-item');
  card.dataset.status = item.status;
  card.dataset.target = item.target_key;
  const lead = textElement('div', '', 'change-heading');
  lead.append(textElement('span', changeLabels[item.status] || '待核对', 'change-status'),
    textElement('strong', item.title));
  card.append(lead, textElement('p', item.explanation, 'change-reading'));
  const details = document.createElement('details');
  const previous = item.before;
  const past = item.past_sources || [];
  const earlier = past.filter(source => ![previous, item.after].some(shown => shown &&
    source.interview_id === shown.interview_id && source.line === shown.line));
  const repeatLabel = window.AnswerComparison.repeatLabel(item);
  if (repeatLabel) card.append(textElement('small', repeatLabel, 'change-count'));
  details.className = 'change-evidence';
  details.open = expanded;
  details.append(textElement('summary', item.after ? '对照原问与回答' : '查看先前原话'));
  const pair = textElement('div', '', 'change-pair');
  if (previous) pair.append(renderChangeSource(previous, '此前'));
  if (item.after) pair.append(renderChangeSource(item.after, '本场'));
  details.append(pair);
  if (earlier.length) {
    const history = textElement('details', '', 'change-history');
    history.append(textElement('summary', '更早的 ' + earlier.length + ' 处原话'));
    for (const source of earlier) history.append(renderChangeSource(source, '此前'));
    details.append(history);
  }
  if (previous || item.after) card.append(details);
  if (item.target_key === 'user-conversion:报名' && item.status === 'first_answer' && item.after) {
    const next = textElement('div', '', 'transfer-prompt');
    next.append(textElement('span', '如果先随机分组，再让用户访问活动页，分母还一样吗？'));
    const link = textElement('a', '换个条件再答 ↗');
    link.href = '/demo/#review/transfer';
    link.target = '_blank';
    link.rel = 'noopener';
    link.title = '打开合成练习，不上传本场材料，不计入评分';
    next.append(link);
    card.append(next);
  }
  if (item.after?.question_id && ['prompted','partial','recurring'].includes(item.status)) {
    const source = item.after;
    const practice = homeButton('练这道题', () => openHomePractice(source.interview_id, source.question_id, practice));
    practice.dataset.sourceInterview = source.interview_id;
    practice.dataset.sourceQuestion = source.question_id;
    practice.classList.add('change-practice');
    card.append(practice);
  }
  return card;
}

function roundChangeItems(id, memory = growthMemory) {
  const items = memory?.interview_changes?.[id] || [];
  return items.filter(item => item.status !== 'unverified').concat(items.filter(item => item.status === 'unverified'));
}

let roundChangeRequest = 0;
async function renderRoundChanges() {
  const request = ++roundChangeRequest;
  const section = $('#round-changes');
  const record = app.current;
  section.hidden = true;
  section.replaceChildren();
  if (!record?.review || record.review_stale || evidenceNeeded(record) || !growthMemory) return;
  const summary = app.interviews.find(row => row.id === record.id);
  const scope = record.material_source === 'practice' || record.practice_case_id || summary?.material_source === 'practice' ? 'practice' : 'personal';
  let memory = growthMemory;
  if (memory.scope !== scope) {
    try {
      memory = (await api(growthMemoryUrl(scope))).memory;
    } catch (error) {
      if (request === roundChangeRequest && app.current === record) {
        section.hidden = false;
        section.append(textElement('p', '本场的跨场对照暂时无法读取。', 'home-note'));
      }
      return;
    }
  }
  if (request !== roundChangeRequest || app.current !== record || !Object.hasOwn(memory.interview_changes || {}, record.id)) return;
  section.hidden = false;
  const items = roundChangeItems(record.id, memory);
  if (!items.length) {
    section.append(textElement('h3', '本场尚未找到可对照的回答'),
      textElement('p', '可以先看下面的逐题复盘。后续遇到同类问题，再用两场原话核对变化。', 'home-note'));
    return;
  }
  section.append(textElement('h3', '和以前相比，这场有什么变化'), renderChangeItem(items[0], items[0].status !== 'unverified'));
  if (items.length > 1) {
    const rest = textElement('details', '', 'change-more');
    rest.append(textElement('summary', '查看另外 ' + (items.length - 1) + ' 项对照'));
    for (const item of items.slice(1)) rest.append(renderChangeItem(item));
    section.append(rest);
  }
}

function appendHomeChange(root, reviewed) {
  const latest = reviewed[0];
  if (!latest) return false;
  // An unrelated new round must not bury the last verified comparison.
  const supported = window.AnswerComparison.latest(growthMemory);
  const item = supported[0] || roundChangeItems(latest.id)[0];
  const round = reviewed.find(row => row.id === item?.after?.interview_id) || latest;
  if (!item) {
    if (!Object.hasOwn(growthMemory?.interview_changes || {}, latest.id)) return false;
    root.append(textElement('small', changeSourceLabel(latest), 'change-round'),
      textElement('p', '这场尚未找到可对照的回答', 'home-growth-title'),
      homeButton('查看本场复盘', () => openHomeRound(latest)));
    return true;
  }
  if (round.id !== latest.id) {
    root.append(textElement('p', '最近一场没有新的可比原话。以下是上次能核对的变化。', 'home-note'));
  }
  root.append(textElement('small', changeSourceLabel(round), 'change-round'), renderChangeItem(item));
  if (roundChangeItems(round.id).length > 1) {
    root.append(homeButton('查看本场其他对照', async () => {
      await openHomeRound(round);
      const section = $('#round-changes');
      if (app.selectedId === round.id && !section.hidden) {
        const more = section.querySelector('.change-more');
        if (more) more.open = true;
        section.scrollIntoView({block:'start'});
      }
    }));
  }
  return true;
}

// These questions already have independently verified turns in the local
// archive. Keep them accessible if the optional model report fails.
function renderLocalChanges(memory) {
  const root = $('#local-changes');
  const choices = $('#change-choices');
  const body = $('#selected-change');
  const {latest, pair, status} = window.AnswerComparison;
  const items = latest(memory);
  // Avoid losing the active comparison, expanded turns and keyboard focus
  // on the trip back from the original question.
  const version = memory?.report_version ? memory.scope + '/' + memory.report_version : '';
  if (version && root.dataset.version === version) return;
  root.dataset.version = version;
  root.hidden = !items.length;
  choices.replaceChildren();
  body.replaceChildren();
  if (!items.length) return;
  const select = item => {
    for (const button of choices.children) {
      button.setAttribute('aria-pressed', String(button.dataset.target === item.target_key));
    }
    const row = textElement('div', '', 'change-heading');
    row.dataset.status = item.status;
    row.append(textElement('span', status(item), 'change-status'), textElement('strong', item.title));
    const repeatLabel = window.AnswerComparison.repeatLabel(item);
    if (repeatLabel) row.append(textElement('small', repeatLabel, 'local-repeat'));
    const source = item.after;
    if (source.question_id && item.status !== 'first_answer') {
      const practice = homeButton('练这道题', () => openHomePractice(source.interview_id, source.question_id, practice));
      practice.dataset.sourceInterview = source.interview_id;
      practice.dataset.sourceQuestion = source.question_id;
      row.append(practice);
    }
    body.replaceChildren(row, textElement('p', item.explanation, 'change-reading'), pair(item, {
      questionButton: openGrowthPracticeButton,
      roundName: source => {
        const team = app.interviews.find(round => round.id === source.interview_id)?.application_team;
        return [source.company, team || source.role, source.round_name].filter(Boolean).join(' · ');
      },
    }));
    const earlier = window.AnswerComparison.history(memory).filter(change =>
      change.target_key === item.target_key && change.after.date < item.after.date).reverse();
    if (earlier.length) {
      const details = textElement('details', '', 'change-more');
      details.append(textElement('summary', '回看此前 ' + earlier.length + ' 次对照'));
      for (const change of earlier) details.append(renderChangeItem(change, false));
      body.append(details);
    }
  };
  choices.hidden = items.length < 2;
  for (const item of items) {
    const button = homeButton(item.title, () => select(item));
    button.dataset.target = item.target_key;
    choices.append(button);
  }
  select(items.find(item => item.status !== 'first_answer') || items[0]);
}

// In the separate practice workspace the first visit starts on a historical
// exercise that can be checked against a later interview. Drafts, a pinned
// question and the last open round always take precedence.
function showPracticeStart(reviewed, button) {
  if (growthMemory?.scope !== 'practice') return;
  const history = window.AnswerComparison.history(growthMemory);
  const example = history.find(item => item.status === 'recurring' && item.after.question_id &&
    reviewed.some(r => r.practice_case_id && r.id === item.after.interview_id) &&
    history.some(later => later.target_key === item.target_key && later.before.interview_id === item.after.interview_id &&
      later.status === 'first_answer'));
  if (!example) return;
  const source = example.after;
  $('#home-kicker').textContent = '试答练习 · ' + source.company + ' · ' + source.round_name;
  $('#home-headline').textContent = source.question;
  $('#home-context').textContent = '这道题连续两场都卡在同一步。先自己答一遍，再对照后来那场的首答。';
  button.textContent = '试答这道题';
  button.onclick = () => openHomePractice(source.interview_id, source.question_id, button);
}
