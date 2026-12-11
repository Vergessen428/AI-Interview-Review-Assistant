// Resume a deliberately selected question. Reading and annotating use local records only.
function revisitRoundLabel(round) {
  return [round.practice || round.practice_case_id ? '练习案例' : '', round.company, round.role, round.application_team, round.round_name, round.date].filter(Boolean).join(' · ');
}

async function writeRevisit(action, interviewId, questionId, values = {}) {
  const result = await api('/api/question-revisit', {method:'POST', body: JSON.stringify({
    action, interview_id:interviewId, question_id:questionId, ...values,
  })});
  app.revisit = result.question_revisit;
  syncRevisitButtons();
  if (app.reviewHome) renderWorkspaceHome();
}

function revisitPinButton(interviewId, question) {
  const button = smallButton('', async () => {
    button.disabled = true;
    try {
      await writeRevisit('pin', interviewId, question.question_id);
      toast('首页已记住这道题。');
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
  });
  button.dataset.revisitPin = question.question_id;
  labelRevisitPin(button, interviewId);
  return button;
}

function labelRevisitPin(button, interviewId) {
  const selected = app.revisit?.interview.id === interviewId && app.revisit.question_id === button.dataset.revisitPin;
  button.textContent = selected ? '已放到首页' : '下次接着看';
  button.setAttribute('aria-pressed', String(selected));
}
function syncRevisitButtons() {
  for (const item of $$('[data-revisit-pin]')) labelRevisitPin(item, app.selectedId);
}
async function openRevisitQuestion(interviewId, questionId) {
  await loadInterview(interviewId);
  if (app.selectedId !== interviewId || app.current?.review_stale || app.reviewHome) return;
  const target = $$('.question-item').find(row => row.dataset.questionId === questionId);
  if (target) {
    target.focus({preventScroll:true});
    target.scrollIntoView({block:'start'});
  } else toast('这份复盘中已找不到原题，请重新选择。');
}

async function openHomePractice(interviewId, questionId, origin) {
  const dialog = $('#home-practice');
  const content = $('#home-practice-content');
  const status = $('#home-practice-state');
  if (dialog.open) return;
  content.replaceChildren();
  $('#home-practice-round').textContent = '';
  $('#home-practice-title').textContent = '练这道题';
  status.textContent = '正在读取原题…';
  const request = Symbol();
  dialog.practiceRequest = request;
  dialog.onclose = () => {
    dialog.practiceRequest = null;
    // Saving a pinned question redraws the home cards. Restore its original entry.
    const button = origin.isConnected ? origin : $$('[data-source-question]').find(item =>
      item.dataset.sourceInterview === interviewId && item.dataset.sourceQuestion === questionId);
    if (button?.closest('details')) button.closest('details').open = true;
    (button || $('#home-continue')).focus({preventScroll:true});
  };
  dialog.showModal();
  try {
    const {interview} = await api('/api/interviews/' + encodeURIComponent(interviewId));
    if (!dialog.open || dialog.practiceRequest !== request) return;
    const question = interview.review?.questions?.find(item => item.question_id === questionId);
    const source = question?.first_answer_source;
    if (interview.review_stale || !source || !question.advice_id) {
      status.textContent = '这道题的材料或练习建议已变化，请打开本场复盘核对。';
      content.append(homeButton('打开本场复盘', () => { dialog.close(); loadInterview(interviewId); }));
      return;
    }
    status.textContent = '';
    $('#home-practice-round').textContent = revisitRoundLabel(interview);
    $('#home-practice-title').textContent = question.question;
    const evidence = textElement('blockquote', '');
    evidence.append(textElement('small', '候选人首答 · 第 ' + source.line + ' 行'), textElement('p', source.quote));
    content.append(evidence);
    const advice = question.coaching_practice?.practice || question.next_practice;
    if (advice) content.append(textElement('p', advice, 'practice-dialog-advice'));
    appendQuestionPractice(content, interviewId, question, null, status);
    const history = content.querySelector('[data-practice-question]');
    const archive = document.createElement('details');
    archive.className = 'practice-dialog-history';
    archive.append(textElement('summary', '本题试答记录'), history);
    content.append(archive);
    archive.hidden = !history.childElementCount;
    const input = content.querySelector('textarea');
    input.rows = 4;
    const save = input.nextElementSibling;
    save.className = 'primary-button';
    const seeQuestion = smallButton('查看完整复盘', () => {
      dialog.close();
      openRevisitQuestion(interviewId, questionId);
    });
    seeQuestion.className = 'text-button';
    const commands = textElement('div', '', 'practice-dialog-actions');
    input.after(commands);
    commands.append(save, seeQuestion);
    input.focus();
  } catch (error) {
    if (dialog.open && dialog.practiceRequest === request) status.textContent = error.message;
  }
}

function renderQuestionRevisitHome(draft, reviewed) {
  const pick = $('#home-pick-question');
  const view = app.revisit;
  pick.hidden = Boolean(draft || !reviewed.length);
  pick.textContent = view ? '更换回看题目' : '选一道题回看';
  const panel = $('#home-revisit');
  panel.hidden = !view || Boolean(draft);
  if (panel.hidden) return;
  $('#home-kicker').textContent = '接着看上次那道题';
  $('#home-headline').textContent = view.question;
  $('#home-context').textContent = revisitRoundLabel(view.interview);
  const main = $('#home-continue');
  main.textContent = view.first_answer ? '练这道题' : '查看原题';
  main.onclick = view.first_answer
    ? () => openHomePractice(view.interview.id, view.question_id, main)
    : () => openRevisitQuestion(view.interview.id, view.question_id);
  const evidence = $('#revisit-evidence');
  evidence.replaceChildren();
  function entry(title, source, content) {
    const cell = textElement('div', '', 'revisit-entry');
    cell.append(textElement('h4', title), textElement('small', source), textElement('p', content));
    evidence.append(cell);
    return cell;
  }
  entry('当时的首答', view.first_answer ? '候选人 · 转写第 ' + view.first_answer.line + ' 行' : '原档案',
    view.first_answer?.quote || '原始首答当前无法核对。打开档案可检查材料。');
  const trial = typeof view.attempt === 'string' ? view.attempt : view.attempt?.response;
  const trialDate = view.attempt?.created_at?.slice(0,10);
  if (trial) entry('最近一次试答', ['我的练习记录', trialDate].filter(Boolean).join(' · '), trial);
  if (view.later) {
    const later = view.later;
    entry('后续场次的同题首答', revisitRoundLabel(later.interview) + ' · 候选人 · 转写第 ' + later.first_answer.line + ' 行',
      later.first_answer.quote).append(homeButton('查看后场原题', () => openRevisitQuestion(later.interview.id, later.question_id)));
  }
  const saved = $('#revisit-saved-note');
  saved.hidden = !view.note;
  saved.textContent = view.note ? '我的回看笔记 · ' + view.note : '';
  const form = $('#revisit-note-form');
  if (form.dataset.question !== view.interview.id + '/' + view.question_id) form.hidden = true;
  $('#revisit-edit-note').textContent = view.note ? '修改回看笔记' : '写回看笔记';
}

function bindQuestionRevisit() {
  $('#home-practice-close').onclick = () => $('#home-practice').close();
  const dialog = $('#revisit-picker');
  const rounds = $('#revisit-round');
  const questions = $('#revisit-question');
  const pick = $('#revisit-pick');
  const status = $('#revisit-picker-state');
  let request = 0;
  async function loadQuestions() {
    const version = ++request;
    pick.disabled = questions.disabled = true;
    questions.replaceChildren(); status.textContent = '正在读取原题…';
    try {
      const {interview} = await api('/api/interviews/' + encodeURIComponent(rounds.value));
      if (version !== request || !dialog.open) return;
      const rows = interview.review_stale ? [] : (interview.review?.questions || []).filter(q => q.question_id && q.first_answer_source);
      questions.replaceChildren(...rows.map(q => new Option(q.question,q.question_id)));
      if (interview.id === app.revisit?.interview.id && rows.some(q => q.question_id === app.revisit.question_id)) questions.value = app.revisit.question_id;
      pick.disabled = questions.disabled = !rows.length;
      status.textContent = rows.length ? '' : '此场暂无可定位首答的原题，请选择另一场。';
    } catch (error) { if (version === request) status.textContent = error.message; }
  }
  $('#home-pick-question').onclick = () => {
    const reviewed = app.interviews.filter(row => !row.demo_duplicate && reviewIsUsable(row));
    if (!reviewed.length) return;
    rounds.replaceChildren(...reviewed.map(r => new Option(revisitRoundLabel(r),r.id)));
    if (reviewed.some(r => r.id === app.revisit?.interview.id)) rounds.value = app.revisit.interview.id;
    dialog.showModal(); loadQuestions();
  };
  rounds.onchange = loadQuestions;
  $('#revisit-close-picker').onclick = () => dialog.close();
  $('#revisit-pick-form').onsubmit = async event => {
    event.preventDefault();
    if (pick.disabled || !questions.value) return;
    pick.disabled = rounds.disabled = true;
    try {
      await writeRevisit('pin',rounds.value,questions.value);
      dialog.close();
      $('#home-revisit-title').focus();
    } catch (error) { status.textContent = error.message; }
    finally { pick.disabled = rounds.disabled = false; }
  };
  $('#revisit-open').onclick = () => { if (app.revisit) openRevisitQuestion(app.revisit.interview.id, app.revisit.question_id); };
  $('#revisit-unpin').onclick = async () => {
    if (!app.revisit) return;
    try {
      await writeRevisit('unpin', app.revisit.interview.id, app.revisit.question_id);
      $('#revisit-note-form').hidden = true;
      $('#home-pick-question').focus();
    } catch (error) { toast(error.message); }
  };
  const noteForm = $('#revisit-note-form');
  const note = $('#revisit-note');
  $('#revisit-edit-note').onclick = () => {
    if (!app.revisit) return;
    if (noteForm.hidden) {
      note.value = noteForm.dataset.original = app.revisit.note || '';
      noteForm.dataset.question = app.revisit.interview.id + '/' + app.revisit.question_id;
    }
    noteForm.hidden = false; note.focus();
  };
  $('#revisit-cancel-note').onclick = () => { noteForm.hidden = true; $('#revisit-edit-note').focus(); };
  noteForm.onsubmit = async event => {
    event.preventDefault();
    const view = app.revisit;
    if (!view || noteForm.dataset.question !== view.interview.id + '/' + view.question_id) return;
    const save = noteForm.querySelector('button[type=submit]');
    save.disabled = true;
    const value = note.value;
    try {
      await writeRevisit('note',view.interview.id,view.question_id,{note:value,previous_note:noteForm.dataset.original});
      noteForm.dataset.original = value.trim();
      if (note.value === value) { noteForm.hidden = true; $('#revisit-edit-note').focus(); }
      toast('已保存你的回看笔记。');
    } catch (error) { toast(error.message); }
    finally { save.disabled = false; }
  };
  window.addEventListener('practice:saved', event => {
    const {interviewId, questionId, attempts, draftKey} = event.detail;
    const practice = $('#home-practice');
    const history = practice.querySelector('[data-practice-question]');
    if (practice.open && history?.dataset.practiceInterview === interviewId && history.dataset.practiceQuestion === questionId) {
      history.closest('details').hidden = false;
      const activeInput = practice.querySelector('textarea');
      if (draftKey && activeInput?.dataset.practiceDraft === draftKey) {
        const fields = [activeInput, ...practice.querySelectorAll('.practice-count-inputs input')];
        $('#home-practice-state').textContent = fields.some(field => field.value)
          ? '上一版试答已保存，当前修改还在草稿中。' : '本次试答已保存。';
      }
    }
    if (app.revisit?.interview.id === interviewId && app.revisit.question_id === questionId) {
      app.revisit.attempt = attempts[attempts.length-1];
      if (app.reviewHome) renderWorkspaceHome();
    }
  });
}
