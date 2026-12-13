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
      const transfer = probe && transferSource();
      feedback.className = 'self-check';
      feedback.innerHTML = `<h3>对照这次试答</h3>
        <p class="your-answer">${e(draft.text)}</p>
        <strong>候选人当时的${candidate.stage === 'supplement' ? '补答' : '首答'} · 第 ${candidate.line} 行</strong>
        <p>${e(candidate.text)}</p>
        <strong>回读时检查</strong>
        <ul>${criteria.map(c => '<li>' + e(c) + '</li>').join('')}</ul>
        <div class="row-links">
          <a class="text-link" href="${linkFor(round,question)}">回看整道题 ${arrow}</a>
          ${round.id === transfer?.interview_id && question.question_id === transfer.question_id
            ? `<a class="text-link" href="#review/transfer">换个条件再答 ${arrow}</a>` : ''}
        </div>`;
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

// A hypothetical follow-up. Neither the numbers nor the visitor's choice are
// part of the historical interview, score or cross-round evidence.
function showTransfer(source) {
  const round = roundFor(source);
  const question = questionFor(source);
  const key = [round.id, question.question_id, question.advice_id, 'transfer'].join('/');
  const reminder = {assigned:1000, visitors:800, signups:120};
  const control = {assigned:1000, visitors:400, signups:100};
  const options = [['visitors','打开过活动页的用户'], ['assigned','最初随机分组的所有用户']];
  const format = value => value.toLocaleString('zh-CN');
  const timing = (title, steps) => `<p><b>${title}</b>${steps.join(arrow)}</p>`;
  content.innerHTML = `
    <section class="transfer-head" aria-labelledby="headline">
      <div>
        <div class="eyeline"><span></span>校园活动项目 · 三面加练</div>
        <h2 id="headline">提醒提前发，报名率怎么算？</h2>
        <p>这次在学生访问活动页之前就随机分组，只给提醒组发消息。</p>
      </div>
      <div class="transfer-order">
        ${timing('三面',['访问','分组','提醒'])}
        ${timing('这次',['分组','提醒','访问'])}
      </div>
    </section>
    <div class="story-foot">
      <span>合成新题 · 不计入面试场次和评分</span>
      <a href="${linkFor(round,question)}" class="text-link">查看三面原问 ${arrow}</a>
    </div>
    <div class="transfer-grid">
      <section class="paper transfer-data">
        <div class="line-head"><h3>七天内的报名情况</h3><small>按用户去重</small></div>
        <table aria-label="各组分配、访问和报名人数">
          <thead><tr><th scope="col">人数</th><th scope="col">提醒组</th><th scope="col">对照组</th></tr></thead>
          <tbody>${[['assigned','随机分组'],['visitors','访问活动页'],['signups','报名成功']].map(([field,name]) =>
            `<tr><th scope="row">${name}</th><td id="reminder-${field}">${format(reminder[field])}</td><td>${format(control[field])}</td></tr>`).join('')}
          </tbody>
        </table>
        <p class="meta">两组看到相同的活动内容，报名都需要打开活动页。</p>
        <div class="transfer-test" hidden>
          <label for="transfer-slider">只改提醒组的访问人数 <output id="transfer-visits" for="transfer-slider"></output></label>
          <input id="transfer-slider" type="range" min="${reminder.signups}" max="${reminder.assigned}" step="10">
          <small>保持报名人数不变，试着拖到 480 人。哪种算法的结论变了？</small>
        </div>
      </section>
      <section class="paper transfer-task" aria-label="选择分母与练习反馈"></section>
    </div>`;

  const task = $('.transfer-task');
  const slider = $('#transfer-slider');
  const counterfactual = $('.transfer-test');
  function choose() {
    counterfactual.hidden = true;
    $('#reminder-visitors').textContent = format(reminder.visitors);
    task.innerHTML = `<div class="eyeline">模拟追问</div>
      <h2>要判断给这批人发提醒能否增加报名，你会选谁做分母？</h2>
      <p>先想一句理由，再选一个算法看结果。</p>
      ${options.map(([id, label], i) => `<button type="button" data-denominator="${id}">
        <b>${i ? 'B' : 'A'}</b>${label} ${arrow}</button>`).join('')}`;
    for (const button of task.querySelectorAll('button')) button.onclick = () => {
      const draft = {choice:button.dataset.denominator, visits:reminder.visitors};
      attempts.set(key, draft);
      explain(draft);
      $('#transfer-result').focus({preventScroll:true});
      task.scrollIntoView({block:'nearest', behavior:'instant'});
    };
  }

  function explain(draft) {
    const correct = draft.choice === 'assigned';
    task.innerHTML = `<div class="eyeline">你选了${correct ? '最初分组的所有用户' : '打开过活动页的用户'}</div>
      <h2 id="transfer-result" tabindex="-1">${correct ? '选对了，保留最初分组' : '只看访客，会漏掉提醒带来的变化'}</h2>
      <p>三面在首次访问时才分组。这次提醒可能改变谁来访问。要判断整批人的效果，分母应保留所有随机分组的人。</p>
      <div class="transfer-results">${options.map(([id]) => `
        <div><strong>${id === 'visitors' ? '只看访客' : '按原分组'}</strong>
        <b id="${id}-difference"></b><small id="${id}-calculation"></small></div>`).join('')}</div>
      <small>差值为提醒组减对照组。是否扩大还要看不确定性和打扰成本。</small>
      <div class="foot-row">
        <button type="button" class="outline" id="transfer-retry">重新作答</button>
        <a class="text-link" href="#growth">查看成长报告 ${arrow}</a>
      </div>`;
    counterfactual.hidden = false;
    slider.value = draft.visits;
    slider.oninput = () => {
      draft.visits = slider.valueAsNumber;
      $('#transfer-visits').value = format(draft.visits) + ' 人';
      $('#reminder-visitors').textContent = format(draft.visits);
      for (const [id] of options) {
        const base = id === 'visitors' ? draft.visits : reminder.assigned;
        const rate = 100 * reminder.signups / base;
        const other = 100 * control.signups / control[id];
        const diff = rate - other;
        const sign = diff > 0 ? '+' : diff < 0 ? '−' : '';
        $('#' + id + '-difference').textContent = sign + Number(Math.abs(diff).toFixed(1)) + ' 个百分点';
        $('#' + id + '-calculation').textContent =
          `${reminder.signups} ÷ ${format(base)} = ${Number(rate.toFixed(1))}%　对照组 ${control.signups} ÷ ${format(control[id])} = ${other}%`;
      }
    };
    slider.oninput();
    $('#transfer-retry').onclick = () => {
      attempts.delete(key);
      choose();
      task.querySelector('button').focus();
    };
  }

  if (attempts.has(key)) explain(attempts.get(key));
  else choose();
}

// Open-ended drills use self-reported checks only. Keep this state separate from all
// recorded answers and attempts, keyed by the fictional scenario rather than a role.
const drills = window.AUTUMN_DEMO_DATA.drills;
const coachDrafts = new Map();
let activeDrill = drills[0].id;

function showCoach() {
  const drill = drills.find(item => item.id === activeDrill);
  const draft = coachDrafts.get(drill.id) || {text:'', first:'', checks:new Set(), reviewing:false};
  coachDrafts.set(drill.id, draft);
  const revised = draft.first && draft.first !== draft.text;
  const status = item => {
    const saved = coachDrafts.get(item.id);
    return saved?.reviewing ? '已试答' : saved?.text.trim() ? '有草稿' : '';
  };
  const quote = (title, text) => `<div class="coach-quote"><small>${title}</small><p>${e(text)}</p></div>`;
  content.innerHTML = `
    <div class="drill-options" role="group" aria-label="选择岗位练习">
      ${drills.map(item => `<button type="button" data-drill="${item.id}" aria-pressed="${item === drill}">
        ${e(item.role)}${status(item) ? `<small>${status(item)}</small>` : ''}
      </button>`).join('')}
    </div>
    <div class="coach-spread">
      <section class="paper coach-prompt" aria-labelledby="practice-prompt">
        <div class="eyeline"><span></span>${e(drill.topic)} · 合成练习</div>
        <h2 id="practice-prompt">${e(drill.question)}</h2>
        <ul>${drill.facts.map(line => `<li>${e(line)}</li>`).join('')}</ul>
        ${draft.reviewing ? quote(revised ? '你的改答' : '你的首答', draft.text) : ''}
        ${draft.first && (!draft.reviewing || revised) ? `
          <details class="prior-attempt"><summary>对照最初的回答</summary>${quote('初稿',draft.first)}</details>` : ''}
      </section>
      ${draft.reviewing ? `
      <section class="paper coach-check" aria-labelledby="self-review">
        <h3 id="self-review" tabindex="-1">哪几步已经说清楚了？</h3>
        <p class="meta">对照自己的原话勾选。追问随你的选择变化，不自动评分。</p>
        ${drill.checks.map(([label], i) => `<label>
          <input type="checkbox" value="${i}" ${draft.checks.has(i) ? 'checked' : ''}>${e(label)}</label>`).join('')}
        <div class="coach-probe" role="status" aria-live="polite"></div>
        <details id="example">
          <summary>对照反例与参考答法</summary>
          ${quote('反例',drill.weak)}<p class="why">${e(drill.why)}</p>
          ${quote('一种答法',drill.sample)}
        </details>
        <div class="foot-row">
          <button class="text-link" type="button" id="clear-coach">清空本题</button>
          <button class="primary" type="button" id="revise">再改一版 ${arrow}</button>
        </div>
      </section>` : `
      <form class="paper coach-draft" id="drill" autocomplete="off">
        <label for="reply">${draft.first ? '把刚才的追问补进回答' : '你会怎么答？'}</label>
        ${draft.first ? '<div class="coach-probe"></div>' :
          '<p>先讲选了什么、放下什么，再说哪条事实让你这样选。最后说清楚怎么验收。</p>'}
        <textarea id="reply" maxlength="1800" rows="6" placeholder="试着用三句话说清你的选择。" required></textarea>
        <div class="foot-row">
          ${draft.first ? '<button class="text-link" type="button" id="cancel-revision">取消修改</button>' :
            '<button class="text-link" type="button" id="weak-answer">用一段反例试试</button>'}
          <button class="primary" type="submit">${draft.first ? '对照两版' : '提交后自查'} ${arrow}</button>
        </div>
      </form>`}
    </div>
    <footer class="story-foot"><span>试答只保留到本次刷新，不计入面试记录</span>
      <a class="text-link" href="#review">看两家公司的原答 ${arrow}</a></footer>`;

  function focusRole() {
    const selected = $('.drill-options [aria-pressed=true]');
    selected.focus({preventScroll:true});
    selected.scrollIntoView({block:'nearest',behavior:'instant'});
  }
  for (const button of $$('[data-drill]')) button.onclick = () => {
    if (button.dataset.drill === activeDrill) return;
    activeDrill = button.dataset.drill;
    showCoach();
    focusRole();
  };
  function nextProbe() {
    const missing = drill.checks.find((_, i) => !draft.checks.has(i));
    $('.coach-probe').innerHTML = `<small>${missing ? '先补这一步' : '再换个条件'}</small>
      <p>${e(missing ? missing[1] : drill.probe)}</p>`;
  }
  function focusReply() {
    const reply = $('#reply');
    reply.focus({preventScroll:true});
    reply.setSelectionRange(reply.value.length,reply.value.length);
    reply.scrollIntoView({block:'center', behavior:'instant'});
  }
  function showChecks() {
    draft.reviewing = true;
    showCoach();
    $('#self-review').focus({preventScroll:true});
    // Keep the feedback above the fixed navigation on a narrow screen.
    const mobile = matchMedia('(max-width:900px)').matches;
    $('.coach-check').scrollIntoView({block:mobile ? 'start' : 'nearest', behavior:'instant'});
  }
  if (!draft.reviewing) {
    const reply = $('#reply');
    reply.value = draft.text;
    reply.oninput = () => {
      draft.text = reply.value;
      reply.setCustomValidity('');
      if ($('#weak-answer')) $('#weak-answer').hidden = Boolean(reply.value.trim());
    };
    if (draft.first) {
      nextProbe();
      $('#cancel-revision').onclick = () => {
        draft.text = draft.submitted;
        showChecks();
      };
    } else {
      $('#weak-answer').hidden = Boolean(reply.value.trim());
      $('#weak-answer').onclick = () => {
        reply.value = drill.weak;
        reply.oninput();
        focusReply();
      };
    }
    $('#drill').onsubmit = event => {
      event.preventDefault();
      if (!reply.value.trim() || reply.value.trim() === draft.submitted) {
        reply.setCustomValidity(draft.first ? '请先改写回答，或取消修改。' : '请先写一句你的选择。');
        reply.reportValidity();
        return;
      }
      draft.text = draft.submitted = reply.value.trim();
      draft.first ||= draft.text;
      draft.checks.clear();
      showChecks();
    };
    return;
  }
  nextProbe();
  for (const check of $$('.coach-check input')) check.onchange = () => {
    if (check.checked) draft.checks.add(Number(check.value));
    else draft.checks.delete(Number(check.value));
    nextProbe();
  };
  $('#revise').onclick = () => {
    draft.reviewing = false;
    showCoach();
    focusReply();
  };
  $('#clear-coach').onclick = () => {
    if (!confirm('清空本题的首答、改答和自查？其他岗位练习仍会保留。')) return;
    coachDrafts.delete(activeDrill);
    showCoach();
    focusReply();
  };
}
