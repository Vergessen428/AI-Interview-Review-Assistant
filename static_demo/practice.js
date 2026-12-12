// In-memory only. Never mix a visitor's draft with the archived candidate's words.
const attempts = new Map();

function startPractice(round, question, options = {}) {
  const action = options.action ? round.practice : null;
  const probe = options.probe && question.turns.find(t => t.stage === 'follow_up');
  const exercise = !probe && !action && question.exercise;
  const key = [round.id, question.question_id, question.advice_id,
    probe ? 'probe' : action ? 'action' : 'opening'].join('/');
  const draft = attempts.get(key) || {text:'', choice:'', checked:false};
  const prompt = probe?.text || action?.action || question.question;
  const candidate = question.turns.find(t => action ? t.line === action.source.line
    : t.stage === (probe ? 'supplement' : 'first_answer'));
  openPanel(probe ? '试答追问' : '重答这道题', `
    <p class="meta">${e(titleOf(round))} · 第 ${round.questions.indexOf(question)+1} 题 · 刷新即清空</p>
    <form id="attempt" autocomplete="off">
      <h3>${e(prompt)}</h3>
      ${probe ? `<p class="context">此前你已按随机分组计算七天报名率。现在要决定哪些人留在原来的组里。</p>` : ''}
      ${action ? `<p class="context">${e(question.question)}</p><p>${e(action.reason)}</p>` : ''}
      ${exercise ? `<fieldset><legend>${e(exercise.prompt)}</legend>
      <div class="choices">${exercise.choices.map((option, i) => `
        <label><input type="radio" name="choice" value="${i}" required ${String(i) === draft.choice ? 'checked' : ''}>
        <span>${option.numerator} ÷ ${option.denominator}</span></label>`).join('')}</div></fieldset>` : ''}
      <label class="write">用自己的话答一遍${exercise ? '（可选）' : ''}
        <textarea name="response" maxlength="2400" rows="3" placeholder="${exercise ? '说清统计周期、分子、分母和去重方式。' : '就当面试官在你面前，先说第一句。'}" ${exercise ? '' : 'required'}></textarea>
      </label>
      <small>${exercise ? '只核对算例，文字部分供你自己对照。' : '对照原话和检查点自查，不自动给文字打分。'}</small>
      <div class="foot-row">
        <button type="button" class="text-link" id="reset-attempt">清空重答</button>
        <button type="submit" class="primary">${exercise ? '核对答案' : '对照原答'} ${arrow}</button>
      </div>
      <div id="feedback" role="status" tabindex="-1"></div>
    </form>`);
  const form = $('#attempt');
  const input = form.elements.response;
  const feedback = $('#feedback');
  input.value = draft.text;
  function focusAnswer() {
    const choice = form.querySelector('input:checked') || form.querySelector('input[type=radio]');
    const field = choice || input;
    field.focus({preventScroll:true});
    // Native focus can leave a radio underneath the dialog's sticky title.
    (choice ? choice.closest('.choices') : field).scrollIntoView({block:'center', behavior:'instant'});
  }
  function showFeedback() {
    if (exercise) {
      const outcome = exercise.choices[draft.choice];
      const correct = outcome.status === 'example_correct';
      feedback.className = correct ? 'right' : 'retry';
      feedback.innerHTML = `<h3>${correct ? '算对了，按用户算是 100%' : '再试一次，先看有几个人'}</h3>
        <p>${e(outcome.message)}</p><p>${e(exercise.criterion)}</p>
        <div class="counterexample">
          <label>如果这个人访问了 <output id="visits">3</output> 次呢？
            <input id="visit-slider" type="range" min="1" max="10" step="1" value="3" aria-label="访问次数">
          </label>
          <div><span>用次数作分母</span> <output id="per-view">1 ÷ 3 ≈ 33.3%</output></div>
          <div><span>按用户去重</span> <strong>1 ÷ 1 = 100%</strong></div>
        </div>
        ${correct ? `<a class="text-link" href="#review/check">对照三面的首答 ${arrow}</a>` :
          '<button type="button" class="text-link" id="retry">重新选择 ↑</button>'}`;
      $('#visit-slider').oninput = event => {
        event.stopPropagation();
        const visits = event.target.valueAsNumber;
        $('#visits').value = String(visits);
        const exact = Number.isInteger(100 / visits);
        $('#per-view').value = '1 ÷ ' + visits + (exact ? ' = ' + 100 / visits : ' ≈ ' + (100 / visits).toFixed(1)) + '%';
      };
      if (!correct) $('#retry').onclick = focusAnswer;
    } else {
      const criteria = probe ? ['有没有明确说他仍进原组的分母？', '有没有解释只保留收到通知的人，会筛掉哪一类用户？']
        : action?.success_criteria?.length ? action.success_criteria : [question.next_practice];
      feedback.className = 'self-check';
      feedback.innerHTML = `<h3>对照这次试答</h3>
        <p class="your-answer">${e(draft.text)}</p>
        <strong>候选人当时的${candidate.stage === 'supplement' ? '补答' : '首答'} · 第 ${candidate.line} 行</strong>
        <p>${e(candidate.text)}</p>
        <strong>回读时检查</strong>
        <ul>${criteria.map(c => '<li>' + e(c) + '</li>').join('')}</ul>
        <a class="text-link" href="${linkFor(round,question)}">回看整道题 ${arrow}</a>`;
    }
  }
  function remember() {
    input.setCustomValidity('');
    draft.text = input.value;
    draft.choice = form.elements.choice?.value || '';
    draft.checked = false;
    attempts.set(key, draft);
    feedback.className = '';
    feedback.replaceChildren();
  }
  form.oninput = remember;
  form.onsubmit = event => {
    event.preventDefault();
    remember();
    if (!exercise && !input.value.trim()) {
      input.setCustomValidity('请先写一句自己的回答。');
      input.reportValidity();
      return;
    }
    draft.checked = true;
    showFeedback();
    feedback.focus();
    feedback.scrollIntoView({block:'nearest'});
  };
  $('#reset-attempt').onclick = () => {
    for (const radio of form.querySelectorAll('input')) radio.checked = false;
    input.value = '';
    remember();
    attempts.delete(key);
    focusAnswer();
  };
  if (draft.checked) showFeedback();
}
