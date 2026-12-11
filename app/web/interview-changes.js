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
  let repeats = past;
  if (item.status === 'recurring' && previous && item.after && item.prior_status === 'recurring') {
    repeats = [...(past.length ? past : [previous]), item.after];
  }
  if (repeats.length > 1) {
    const label = item.status === 'recurring' ? '同一问题' : '此前同一问题';
    card.append(textElement('small', label + ' · ' + new Set(repeats.map(s => s.interview_id)).size +
      ' 场、' + repeats.length + ' 处', 'change-count'));
  }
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
  let round = latest;
  let item = roundChangeItems(round.id)[0];
  if (!item && Object.hasOwn(growthMemory?.interview_changes || {}, latest.id)) {
    root.append(textElement('small', changeSourceLabel(latest), 'change-round'),
      textElement('p', '这场尚未找到可对照的回答', 'home-growth-title'),
      homeButton('查看本场复盘', () => openHomeRound(latest)));
    return true;
  }
  if (!item) {
    for (const older of reviewed.slice(1)) {
      const observed = roundChangeItems(older.id).find(change => change.status !== 'unverified');
      if (observed) { round = older; item = observed; break; }
    }
  }
  if (!item) return false;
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
