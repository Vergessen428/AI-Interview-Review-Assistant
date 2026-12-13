// Practice is local, separate from both the assessed interview and the training stages.
const workshopDrafts = new Map();

function drillFor(record, action) {
  const check = action.coaching_check;
  const practice = hasRefinedPractice(check) ? check.practice : action.action;
  const drill = window.CoachDrills.suggest({
    action: practice, question: action.source_question, role: record.role,
    criteria: hasRefinedPractice(check) ? check.success_criteria : action.success_criteria,
  });
  return {...drill, practice, key: JSON.stringify([record.id, action.id, practice, drill.id])};
}

function focusTraining(id) {
  const row = $$('#review-content .action-item').find(item => item.dataset.actionId === id);
  if (!row) return;
  const target = row.querySelector('textarea');
  if (!target) return;
  for (let p = target.parentElement; p && p !== row; p = p.parentElement) {
    if (p.tagName === 'DETAILS') p.open = true;
  }
  row.scrollIntoView({block:'center'});
  target.focus({preventScroll:true});
}

function sceneAttempts(record, action, drill) {
  return (record.scenario_attempts || []).filter(item =>
    item.action_id === action.id && item.practice === drill.practice && item.scenario_id === drill.id);
}

function scenarioButton(record, action) {
  const drill = drillFor(record, action);
  const button = smallButton('', () => startWorkshop(app.current?.id === record.id ? app.current : record, action, drill));
  button.classList.add('scenario-start');
  button.dataset.workshopKey = drill.key;
  button.textContent = sceneAttempts(record, action, drill).length ? '回看情境试答' : '换个场景练';
  return button;
}

// Only show a goal the user can trace to this round. Archive and growth
// scope may differ. Never borrow a practice-case quote for a personal round.
function showTodayCoach(next, draft, main) {
  const card = $('#coach-today');
  card.hidden = true;
  card.replaceChildren();
  if (draft || app.revisit) return false;
  const options = (growthMemory?.open_actions || []).filter(item =>
    item.source_interview_id === next?.id && item.coaching_check?.source?.quote &&
    item.validation?.status !== 'supported' && item.acceptance_status !== 'passed');
  const goal = options.find(item => item.is_primary) || options[0];
  if (!next || !reviewIsUsable(next) || !goal) {
    if (next && growthMemory?.reviewed_interviews > 1) return false;
    card.hidden = false;
    card.append(textElement('small', '先试一道　·　无需上传', 'today-caption'));
    const title = textElement('h3', '讲一次你做过的取舍');
    title.id = 'coach-today-title';
    const link = textElement('a', '选一个岗位试答 →', 'today-try');
    link.href = '/demo/#review/coach';
    link.target = '_blank';
    link.rel = 'noopener';
    card.append(title, textElement('p', '从运营、项目交付或后端开发里选一个场景。先说你会怎么做，再核对你给出的理由和被放弃的方案。'), link);
    return true;
  }
  const action = {...goal, id:goal.action_id};
  const drill = drillFor(next, action);
  const ref = goal.coaching_check.source;
  const byline = [next.company, next.role, next.round_name].filter(Boolean).join(' · ');
  $('#home-kicker').textContent = '这次先练　·　' + byline;
  const steps = goal.success_criteria || [];
  const focus = steps.slice(0, 2).join(' ');
  $('#home-headline').textContent = (focus.length <= 80 ? focus : steps[0]) || goal.action;
  $('#home-context').textContent = (ref.stage === 'supplement' ? '当时的补答' : '当时的回答') +
    '　“' + ref.quote + '”';
  main.textContent = '打开这场复盘';
  card.hidden = false;
  card.append(textElement('small', '换个场景练　·　合成新题', 'today-caption'));
  const title = textElement('h3', drill.skill);
  title.id = 'coach-today-title';
  card.append(title, textElement('p', drill.prompt, 'today-prompt'));
  const commands = textElement('div', '', 'today-commands');
  const tryIt = smallButton('开始试答', async () => {
    tryIt.disabled = true;
    try {
      const {interview} = await api('/api/interviews/' + encodeURIComponent(next.id));
      if (!tryIt.isConnected || !app.reviewHome || visibleRoute !== 'review') return;
      const stored = interview.review?.action_plan?.find(a => a.id === action.id);
      if (!stored || interview.review_stale || !interview.transcript || drillFor(interview, stored).practice !== goal.action) {
        await refreshGrowthMemory();
        throw Error('本场材料有更新，已刷新练习。');
      }
      startWorkshop(interview, stored, drill);
    } catch (error) { toast(error.message); } finally { tryIt.disabled = false; }
  });
  tryIt.className = 'today-try';
  const plan = homeButton('打开训练行动', async () => {
    await openHomeRound(next);
    if (app.selectedId !== next.id || app.reviewHome) return;
    setReviewPane('report');
    focusTraining(action.id);
  });
  commands.append(tryIt, plan);
  card.append(commands);
  return true;
}

function startWorkshop(record, action, drill) {
  const dialog = $('#workshop');
  const body = $('#workshop-body');
  const title = textElement('h2', drill.skill);
  const selector = document.createElement('select');
  selector.setAttribute('aria-label', '换个训练主题');
  selector.className = 'workshop-topics';
  const options = window.CoachDrills.choices();
  const auto = drillFor(record, action);
  const topics = [auto, ...options.filter(option => option.id !== auto.id)];
  for (const option of topics) {
    const count = sceneAttempts(record, action, {...option, practice:auto.practice}).length;
    const caption = (option === auto ? '推荐 · ' : '') + option.skill + (count ? '　已答 ' + count + ' 次' : '');
    selector.add(new Option(caption, option.id));
  }
  selector.insertBefore(new Option('换个训练主题', ''), selector.firstChild);
  selector.options[0].disabled = true;
  selector.value = '';
  selector.onchange = () => {
    const topic = topics.find(option => option.id === selector.value);
    if (!topic) return;
    startWorkshop(record, action, {...topic, practice:auto.practice,
      key:JSON.stringify([record.id, action.id, auto.practice, topic.id])});
  };
  const heading = textElement('header', '', 'workshop-heading');
  heading.append(title, selector);
  title.id = 'workshop-title';
  const ref = textElement('details', '', 'workshop-source');
  ref.append(textElement('summary', drill.id === auto.id ? '回看本场训练建议' : '自选练习 · 查看关联的面试'),
    textElement('small', [record.company, record.role, record.round_name].filter(Boolean).join(' · ')),
    textElement('p', drill.practice));
  const task = textElement('section', '', 'workshop-question');
  task.append(textElement('small', '合成情境　·　不计入面试评分'), textElement('p', drill.prompt));
  const editor = document.createElement('form');
  const label = textElement('label', '你准备怎么答？');
  const answer = document.createElement('textarea');
  answer.maxLength = 4000;
  answer.rows = 4;
  answer.required = true;
  answer.placeholder = '像在现场一样，写下你会说的话。';
  answer.value = workshopDrafts.get(drill.key)?.text || '';
  label.append(answer);
  const send = textElement('button', '保存并对照示范', 'primary-button');
  send.type = 'submit';
  const nav = textElement('div', '', 'workshop-nav');
  nav.append(send, textElement('small', '只保存到本场练习，不调用模型'));
  const error = textElement('p', '', 'workshop-error');
  error.setAttribute('role','alert');
  editor.append(label, nav, error);
  const feedback = document.createElement('div');
  const history = document.createElement('details');
  history.className = 'workshop-history';
  body.replaceChildren(heading, task, ref, feedback, editor, history);
  let previous = sceneAttempts(record, action, drill);
  function showAttempts() {
    feedback.replaceChildren();
    history.hidden = previous.length < 2;
    history.replaceChildren(textElement('summary', '更早的试答 · ' + (previous.length - 1) + ' 次'));
    for (const prior of previous.slice(0, -1).reverse()) {
      history.append(textElement('small', prior.created_at.slice(0, 10)), textElement('blockquote', prior.response));
    }
    if (!previous.length) return;
    const pair = textElement('div', '', 'workshop-pair');
    for (const [name, reply] of [['你的第 ' + previous.length + ' 次试答', previous.at(-1).response], ['一种答法 · 合成示范', drill.example]]) {
      const column = document.createElement('section');
      column.append(textElement('strong', name), textElement('p', reply));
      pair.append(column);
    }
    const checks = textElement('fieldset', '', 'workshop-checks');
    checks.append(textElement('legend', '对照自己的原话，勾出已经说清的部分'));
    const hint = textElement('p', '勾选只用于这次自查，不会更改成绩。');
    hint.setAttribute('role', 'status');
    const boxes = drill.criteria.map(point => {
      const box = document.createElement('input');
      box.type = 'checkbox';
      const item = document.createElement('label');
      item.append(box, document.createTextNode(point));
      checks.append(item);
      return box;
    });
    checks.onchange = () => {
      const gap = boxes.findIndex(box => !box.checked);
      hint.textContent = gap < 0 ? '你已逐项自查。试着不看示范，再用自己的话说一遍。' : '重答时，先补上这一步　' + drill.criteria[gap];
    };
    checks.append(hint);
    const retry = smallButton('再答一次', () => {
      editor.hidden = false;
      retry.hidden = true;
      answer.focus();
    });
    editor.hidden = !answer.value;
    retry.hidden = !editor.hidden;
    feedback.append(pair, checks, retry);
  }
  showAttempts();
  answer.oninput = () => {
    if (!answer.value) workshopDrafts.delete(drill.key);
    else workshopDrafts.set(drill.key, {text:answer.value, id:Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')});
  };
  editor.onsubmit = async event => {
    event.preventDefault();
    const response = answer.value.trim();
    if (!response || send.disabled) { error.textContent = '请先写下你的试答。'; return; }
    const id = workshopDrafts.get(drill.key)?.id || Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
    send.disabled = selector.disabled = true;
    answer.readOnly = true;
    error.textContent = '';
    try {
      const path = '/api/interviews/' + encodeURIComponent(record.id) + '/actions/' + encodeURIComponent(action.id) + '/scenarios';
      const data = await api(path, {method:'POST', body:JSON.stringify({
        id, response, scenario_id:drill.id, prompt:drill.prompt, expected_practice:drill.practice,
      })});
      record.scenario_attempts = data.attempts;
      if (app.current?.id === record.id) app.current.scenario_attempts = data.attempts;
      if (workshopDrafts.get(drill.key)?.id === id) workshopDrafts.delete(drill.key);
      for (const button of $$('.scenario-start')) {
        if (button.dataset.workshopKey === drill.key) button.textContent = '回看情境试答';
      }
      previous = sceneAttempts(record, action, drill);
      if (!body.contains(editor)) return;
      answer.value = '';
      showAttempts();
      feedback.tabIndex = -1;
      feedback.focus();
      feedback.scrollIntoView({block:'nearest'});
    } catch (e) { error.textContent = e.message; }
    finally { send.disabled = selector.disabled = false; answer.readOnly = false; }
  };
  $('#workshop-close').onclick = () => dialog.close();
  if (!dialog.open) dialog.showModal();
  if (!editor.hidden) answer.focus();
  else $('#workshop-close').focus();
  dialog.scrollTop = 0;
}
