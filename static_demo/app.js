'use strict';
const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
const {rounds, memory, algorithm, research} = window.AUTUMN_CASEBOOK;
const {chapters, resume, researchLead, agentResult, noteQuestions} = window.AUTUMN_DEMO_DATA;
const {stages, history: observations, latest, pair, status: statusLabel} = window.AnswerComparison;
const byID = new Map(rounds.map(round => [round.id, round]));
const roundFor = source => byID.get(source.interview_id);
const questionFor = source => roundFor(source).questions.find(q => q.question_id === source.question_id);
const titleOf = round => [round.company.replace(/^合成/, ''), round.team, round.round_name].join(' · ');
const pct = n => Math.round(n * 100) + '%';
const arrow = '<svg class="arrow" viewBox="0 0 20 20" aria-hidden="true"><path d="M2 10h15m-6-6 6 6-6 6"/></svg>';
const e = text => String(text ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
const number = i => String(i + 1).padStart(2, '0');
const linkFor = (record, q) => '#case/' + record.id + (q ? '/' + q.question_id : '');
const chapterLink = chapter => '#review/' + chapter;
const visibleSteps = observations(memory);
const content = $('#content');
const modal = $('#modal');

let timer;
function toast(text) {
  clearTimeout(timer);
  $('#toast').textContent = text;
  $('#toast').hidden = false;
  timer = setTimeout(() => { $('#toast').hidden = true; }, 3800);
}

function openPanel(title, html) {
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = html;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  $('#close').focus({preventScroll:true});
}
$('#close').onclick = () => modal.close();
modal.addEventListener('click', event => {
  if (event.target !== modal) return;
  const {top, bottom, left, right} = modal.getBoundingClientRect();
  if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) modal.close();
});
$('#about').onclick = () => openPanel('这份演示是怎么做的？', `
  <p>五场产品岗面试共 25 道原题。先听两家公司如何追问同一种选择，也可以换成运营、项目或开发岗位练一次。所有材料均为合成示例。</p>
  <ol class="process">
    <li><strong>模型读问答</strong><p>逐题评语来自仓库已保存的 Gemini 复盘。打开任意一场，能看到原问、候选人首答、追问和后续补答。</p></li>
    <li><strong>程序核对原文</strong><p>核对说话人、题目和行号后，按量表重算训练分。两场都有同一项能力标签，只能作为比较线索。</p></li>
    <li><strong>你来检验建议</strong><p>数字题按算例反馈。换岗练习根据你的自查结果展示预设追问，不会自动给文字评分。试答不会改写历史面试，也不能证明下一场一定答对。</p></li>
  </ol>
  <small>本页不调用模型，不发送输入。草稿和试答只在本页内存中保留，刷新即清空。对照版本 ${e(algorithm)}。</small>
  <div class="foot-row"><a class="text-link" href="#materials">体验单场手记录入 ${arrow}</a></div>`);

const archiveToggle = $('#archive-toggle');
function toggleArchive(open) {
  archiveToggle.setAttribute('aria-expanded', String(open));
  $('#archive').classList.toggle('is-open', open);
}
archiveToggle.onclick = () => toggleArchive(archiveToggle.getAttribute('aria-expanded') !== 'true');
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !modal.open && $('#archive').classList.contains('is-open')) {
    toggleArchive(false);
    archiveToggle.focus();
  }
});

function renderArchive() {
  const jobs = new Map();
  for (const round of rounds) {
    if (!jobs.has(round.application_id)) jobs.set(round.application_id, []);
    jobs.get(round.application_id).push(round);
  }
  $('#round-count').textContent = jobs.size + ' 岗 · ' + rounds.length + ' 场';
  $('#round-list').innerHTML = [...jobs.values()].map(rows => {
    const first = rows[0];
    return `<div class="job">
        <strong>${e(first.company.replace(/^合成/, ''))} · ${e(first.team)}</strong>
        ${rows.map(r => `<a data-round="${r.id}" href="${linkFor(r)}"><span>${e(r.round_name)}</span><time>${e(r.date.slice(5).replace('-', '.'))}</time></a>`).join('')}
      </div>`;
  }).join('');
}

function turnHTML(turn, selectedLine) {
  return `<div class="turn ${turn.role} ${turn.line === selectedLine ? 'cited' : ''}">
    <span>${e(stages[turn.stage])} · 第 ${turn.line} 行</span><p>${e(turn.text)}</p></div>`;
}

function openExchange(source) {
  const round = roundFor(source);
  const question = questionFor(source);
  openPanel('完整问答', `
    <p class="meta">${e(titleOf(round))} · ${e(round.date)} · 第 ${round.questions.indexOf(question) + 1} 题</p>
    <div class="dialogue">${question.turns.map(turn => turnHTML(turn, source.line)).join('')}</div>
    <div class="foot-row"><a class="primary" href="${linkFor(round, question)}">看本题复盘 ${arrow}</a></div>`);
}

function openTranscript(round, line) {
  openPanel('本场逐字稿', `<p class="meta">${e(titleOf(round))} · ${e(round.date)} · 合成材料</p>
    <div class="transcript">${round.transcript.split('\n').map((text, i) =>
      `<p ${line === i + 1 ? 'class="target"' : ''}><span>${i + 1}</span>${e(text)}</p>`).join('')}</div>`);
  if (byID.has(round.id)) {
    const download = document.createElement('a');
    download.className = 'text-link';
    download.textContent = '下载本场逐字稿 TXT';
    download.download = titleOf(round) + '.txt';
    download.href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(round.transcript);
    $('#modal-body').append(download);
  }
  const cited = $('#modal .target');
  if (cited) cited.scrollIntoView({block:'center'});
}

function quoteButton(ref, label = '查看原文') {
  if (!ref) return '';
  return `<button class="source" data-line="${ref.line}" type="button">${e(label)} · 第 ${ref.line} 行 ↗</button>`;
}

function chapterItem(chapter) {
  return visibleSteps.find(item => item.after.interview_id === chapter.round && item.target_key.startsWith(chapter.topic));
}

function transferSource() {
  const chapter = chapters.find(ch => ch.id === 'check');
  return chapter && chapterItem(chapter)?.after;
}

// These are two different questions, selected by an editor. They are not
// observations of progress. Derive the displayed wording from each transcript.
function showDecisions() {
  const examples = window.AUTUMN_DEMO_DATA.decisions.flatMap(item => {
    const round = byID.get(item.round);
    const question = round?.questions.find(q => q.question_id === item.question);
    const answer = question?.turns.find(t => t.stage === 'first_answer' && t.role === 'candidate');
    if (!answer) return [];
    const followup = question.turns.find(t => t.role === 'interviewer' && t.stage === 'follow_up');
    const supplement = question.turns.find(t => t.stage === 'supplement' && t.role === 'candidate');
    if (!followup || !supplement || !supplement.text.includes(item.proof)) return [];
    const start = answer.text.indexOf(item.from);
    const key = answer.text.indexOf(item.decision, start);
    if (start < 0 || key < start) return [];
    const quote = answer.text.slice(start, key) + item.decision;
    const lines = round.transcript.split('\n');
    if (!lines[answer.line-1]?.includes(quote) || !lines[supplement.line-1]?.includes(item.proof)) return [];
    return [{round, question, answer, supplement, item, context:answer.text.slice(start, key)}];
  });
  content.innerHTML = `
    <section class="cover decision-cover" aria-labelledby="headline">
      <div class="cover-copy">
        <div class="eyeline"><span></span>跨公司复盘 <i></i>合成案例</div>
        <h2 id="headline">讲项目，先说清你的取舍</h2>
        <p>一位问谁做了决定，另一位问你为什么改主意。<br>看两段首答，再用运营、项目交付或开发场景练一次。</p>
        <div class="row-links">
          <a href="#review/coach" class="primary">换个岗位试答 ${arrow}</a>
          <a href="#review/opening" class="text-link">看三轮面试回放 ${arrow}</a>
        </div>
      </div>
    </section>
    ${examples.length === 2 ? `
    <div class="decision-label"><h3>两道不同的项目题</h3>
      <small>选自两场产品岗面试，供练习对照</small></div>
    <section class="decision-pair" aria-label="两家公司的不同原问">
      ${examples.map(({round, question, answer, context, item}, i) => `
        <article class="paper">
          <div class="line-head">
            <span class="eyeline">${e(titleOf(round))}</span>
            <time>${e(round.date.slice(5).replace('-', '.'))}</time>
          </div>
          <h3>${e(question.question)}</h3>
          <blockquote>
            <small>候选人首答节选 · 第 ${answer.line} 行</small>
            <p>${e(context)}<mark>${e(item.decision)}</mark></p>
          </blockquote>
          <button type="button" class="text-link" data-exchange="${i}">看原问与后续追问 ↗</button>
        </article>`).join('')}
    </section>
    <section class="lesson decision-tip">
      <div><h3>下一次，把追问里的证据提前说</h3>
        <p>两次首答都交代了取舍，随后都被问到效果。讲到排班表时，可以提前说出补答里的这句「${e(examples[0].item.proof)}」。</p>
      </div>
      <button type="button" class="source" id="decision-proof">核对补答 ↗</button>
    </section>` : '<p class="paper">对照原话暂时无法核实。仍可进入换岗试答，或从面试档案查看单场问答。</p>'}
    <footer class="story-foot">
      <span>合成练习 · 试答刷新即清空</span>
      <a href="#growth" class="text-link">查看五场成长报告 ${arrow}</a>
    </footer>`;
  const show = ({round,question,answer}, turn=answer) =>
    openExchange({interview_id:round.id, question_id:question.question_id, line:turn.line});
  for (const button of $$('[data-exchange]')) button.onclick = () => show(examples[button.dataset.exchange]);
  const proof = $('#decision-proof');
  if (proof) proof.onclick = () => show(examples[0], examples[0].supplement);
}


function showStory(id) {
  const current = chapters.find(ch => ch.id === id) || chapters[0];
  const item = chapterItem(current);
  if (!item) {
    content.innerHTML = '<p>这组原话暂时无法核对，请从面试档案查看各场复盘。</p>';
    return;
  }
  const round = roundFor(item.after);
  const isRepeat = current.id === 'repeat';
  content.innerHTML = `
    <section class="cover" aria-labelledby="headline">
      <div class="cover-copy">
        <div class="eyeline mobile-label"><span></span>${e(round.company.replace(/^合成/, ''))} · ${e(round.team)}<i></i>${e(round.role)}</div>
        <h2 id="headline">${e(current.title)}</h2>
        <p>${e(current.caption)}</p>
      </div>
    </section>
    <nav class="chapters" aria-label="三轮面试回放">${chapters.map((ch,i) =>
      `<a href="${chapterLink(ch.id)}" ${ch === current ? 'aria-current="step"' : ''}><span>${number(i)}</span>${e(ch.nav)}</a>`).join('')}
      ${transferSource() ? `<a class="transfer-link" href="#review/transfer">换个条件再答 ${arrow}</a>` : ''}
    </nav>
    <section id="comparison" aria-label="两场问答对照"></section>
    <section class="lesson" id="lesson">
      <span class="lesson-icon"><svg viewBox="0 0 24 24"><path d="M9 18h6m-5 3h4M9 15c0-2-4-3-4-7a7 7 0 0 1 14 0c0 4-4 5-4 7M12 15v-5m-2-2 2 2 2-2"/></svg></span>
      <div><h3>${e(current.focus)}</h3><p>${e(current.insight)}</p></div>
      ${current.to ? `<a class="primary" href="${chapterLink(current.to)}">${e(current.next)} ${arrow}</a>` :
      `<button class="primary" id="try" type="button">${e(current.next)} ${arrow}</button>`}
    </section>
    <footer class="story-foot"><span>校园活动项目 · 合成练习</span>
      <a href="#growth" class="text-link">查看五场成长报告 ${arrow}</a></footer>`;
  const index = source => source === item.before ? 0 : 1;
  const board = pair(item, {
    openExchange, showRest: current.id === 'opening', roundName: source => source.round_name,
    badge: source => current.badges[index(source)], highlight: source => current.emphasis[index(source)]
  });
  if (isRepeat) {
    const count = document.createElement('small');
    count.textContent = window.AnswerComparison.repeatLabel(item);
    board.querySelector('.ac-question').append(count);
  }
  $('#comparison').append(board);
  if ($('#try')) $('#try').onclick = () => isRepeat
    ? startPractice(round, questionFor(item.after))
    : startPractice(round, questionFor(item.after), {probe:true});
}

function renderGrowth(asOf) {
  // Keep the cutoff explicit. A later interview on another topic cannot
  // upgrade a confirmed change into a general claim of mastery.
  const cutoff = asOf === '2' || asOf === '3' ? Number(asOf) : memory.timeline.length;
  const timeline = memory.timeline.slice(0, cutoff);
  const included = timeline.map(row => byID.get(row.id));
  const items = latest({...memory, timeline});
  const pending = included.filter(r => r.application_id !== rounds[0].application_id);
  const repeated = items.find(item => item.status === 'recurring');
  const last = byID.get(timeline.at(-1).id);
  const n = included.reduce((total, r) => total + r.questions.length, 0);
  const periods = [['2','截至二面'], ['3','截至三面'], ['','全部 5 场']];
  content.innerHTML = `
    <nav class="periods" aria-label="对照截止时间">
      ${periods.map(([id,label]) => `<a href="#growth${id ? '/' + id : ''}"
        ${(id || '5') === String(cutoff) ? 'aria-current="page"' : ''}>${label}</a>`).join('')}
    </nav>
    <section class="report-lead">
      <div class="eyeline">合成练习 · 截至 ${e(last.date)} · ${included.length} 场 · ${n} 道原题</div>
      <h2>${repeated ? '对照组能主动说了，报名率还在按次数算' : '两次进步，都发生在首答里'}</h2>
      <p>${repeated ? '一面和二面都把访问次数放进了分母。下一次，先交代统计周期、分子和分母按谁去重。'
        : '二面主动提到随机分组，三面说清了按用户计算报名率。' +
          (pending.length ? '此后两场换了问题，还不能确认这两步能稳定复现。' : '还需在新的业务情境里验证。')}</p>
    </section>
    <section class="lesson growth-lesson" aria-labelledby="practice-title"></section>
    <div id="observations"></div>
    ${pending.length ? `<section class="paper boundary">
      <h3>后两场换了问题，还能拿来练什么？</h3>
      <p>商业化组问月付方案，乙公司问次日留存。两场涉及的实验条件不同，无法直接判断前面的进步是否保持。两位面试官还分别问了项目取舍，可以对照回答，练习怎样说清个人决策。</p>
      <a class="text-link" href="#review">看两家公司如何问项目取舍 ${arrow}</a>
      <div class="row-links">${pending.map(r => `<a class="text-link" href="${linkFor(r,r.questions[1])}">${e(titleOf(r))} ↗</a>`).join('')}</div>
    </section>` : ''}`;
  for (const item of items) {
    const row = document.createElement('section');
    row.className = 'paper progress-item';
    const count = window.AnswerComparison.repeatLabel(item);
    const heading = item.status === 'recurring' && count ? count.replace('同一问题', '反复出现')
      : [statusLabel(item), count].filter(Boolean).join(' · ');
    row.innerHTML = `<div class="eyeline">${e(heading)}</div>`;
    const chapter = chapters.find(ch => chapterItem(ch) === item);
    row.append(pair(item, {openExchange, roundName: source => source.round_name,
      highlight: source => chapter?.emphasis[source === item.before ? 0 : 1]}));
    const note = document.createElement('p');
    note.className = 'reading';
    note.textContent = item.explanation;
    row.append(note);
    if (item.past_sources?.length && item.status !== 'recurring') {
      const link = document.createElement('a');
      link.className = 'text-link';
      link.href = chapterLink('repeat');
      link.textContent = '回看两次用错分母的原话 →';
      row.append(link);
    }
    if (chapter?.id === 'check') {
      const link = document.createElement('a');
      link.className = 'text-link';
      link.href = chapterLink('transfer');
      link.textContent = '换个条件再答 →';
      row.append(link);
    }
    $('#observations').append(row);
  }
  const r = repeated ? roundFor(repeated.after) : byID.get('a-growth-r3');
  const q = repeated ? questionFor(repeated.after) : r.questions.find(q => q.question_id === r.practice.question_id);
  $('.growth-lesson').innerHTML = `
    <div>
      <span class="eyeline">建议先练 · ${e(r.round_name)}第 ${r.questions.indexOf(q) + 1} 题</span>
      <h3 id="practice-title">${repeated ? '同一个人访问三次，分母算几人？' : '多了 80 人报名，也多了 15 人关闭通知。要扩大试点吗？'}</h3>
      <p>${repeated ? '先用一道算例检查，是否把访问人数和访问次数混在了一起。' : '候选人提出暂停扩量。再往下追一步，什么证据会让你改变这个决定？'}</p>
    </div>
    <div class="lesson-actions">
      <button class="primary" id="try">练这道题 ${arrow}</button>
      <button class="source" id="show-task-source">核对当时的回答 ↗</button>
    </div>`;
  $('#show-task-source').onclick = () => openExchange({interview_id:r.id, question_id:q.question_id,
    line:repeated ? repeated.after.line : r.practice.source.line});
  $('#try').onclick = () => startPractice(r, q, {action:!repeated});
}

function scoreCards(skills, priority) {
  const primary = skills.find(skill => skill.skill_id === priority && skill.score != null)
    || skills.find(skill => skill.score != null) || skills[0];
  const grade = skill => skill.score == null ? '未评分' : skill.score + '/5';
  const rated = skill => skill.dimensions.filter(d => d.status === 'observed' && d.evidence_source && d.score != null);
  return `<nav class="skill-index" aria-label="六项能力">
    ${skills.map(skill => `<button type="button" class="skill-choice" data-skill="${e(skill.skill_id)}"
        aria-pressed="${skill === primary}" aria-controls="basis-${e(skill.skill_id)}">
        <span><strong>${e(skill.skill_name)}</strong><small>${rated(skill).length} / ${skill.dimensions.length} 项有依据 · 覆盖 ${pct(skill.evidence_coverage)}</small></span>
        <b>${grade(skill)}</b></button>`).join('')}
    </nav>
    <div class="skill-evidence">
    ${skills.map(skill => {
      const observed = rated(skill);
      const missing = skill.dimensions.filter(d => !observed.includes(d));
      return `<article class="skill-score paper" id="basis-${e(skill.skill_id)}" ${skill === primary ? '' : 'hidden'}>
        <div class="line-head"><h3>${e(skill.skill_name)} · 评分依据</h3><b>${grade(skill)}</b></div>
        <p>${e(skill.diagnosis)}</p>
        ${observed.map(d => `<div class="dimension-row">
          <div><strong>${e(d.label)}</strong><small>权重 ${d.weight}%</small><b>${d.score}/5</b></div>
          <p>「${e(d.evidence_source.quote)}」</p>
          ${d.rationale ? `<p class="meta">${e(d.rationale)}</p>` : ''}
          ${quoteButton(d.evidence_source)}</div>`).join('')}
        ${missing.length ? `<div class="missing-dimensions"><strong>以下子项未计分</strong>
          ${missing.map(d => `<p>${e(d.label)} · ${e(d.rationale || (d.status === 'missing' ? '本场没有可引用的回答' : '原话仍待核对'))}</p>`).join('')}</div>` : ''}
      </article>`;
    }).join('')}</div>`;
}

function bindScores() {
  const buttons = $$('.skill-choice');
  for (const button of buttons) button.onclick = () => {
    for (const other of buttons) {
      other.setAttribute('aria-pressed', String(button === other));
      document.getElementById(other.getAttribute('aria-controls')).hidden = button !== other;
    }
    if (matchMedia('(max-width:720px)').matches) $('.skill-evidence').scrollIntoView({block:'nearest'});
  };
}

function showScores(round) {
  const {score_summary: score, review_quality: quality, scored_by: model} = round;
  const observations = (heading, items) => `<div class="paper"><h3>${heading}</h3>
    ${items.map(item => `<div class="dimension-row">
      <strong>${e(item.title)}</strong>
      <p>${e(item.why_it_worked || item.improvement)}</p>
      ${quoteButton(item.evidence_source, '核对依据')}</div>`).join('')}</div>`;
  return `<section class="paper score-summary">
      <div><small>本场训练分</small><strong>${score.coach_score == null ? '未评分' : score.coach_score + '/100'}</strong></div>
      <p>${e(round.summary)}</p>
      <div><small>加权证据覆盖</small><strong>${pct(quality.evidence_coverage)}</strong></div>
    </section>
    <p class="meta">历史评语 · ${e(model.model)} · 提示词 ${e(model.prompt_version)} · 量表 ${e(model.rubric_version)}。按已核对的子项权重重算，缺少依据的子项不计分。</p>
    <div class="score-grid">${scoreCards(round.skills, score.priority_skills?.[0])}</div>
    <div class="review-notes">
      ${observations("答得好的地方", round.strengths)}
      ${observations("还可以怎么改", round.gaps)}
    </div>
    <section class="paper jd"><h3>岗位 JD 覆盖</h3><p class="meta">${e(round.job_description)}</p>
      ${round.jd_coverage.map(j =>
      `<div class="dimension-row"><strong>${e(j.requirement)}</strong>
        <p>${e(({covered:'已覆盖',partial:'部分覆盖'})[j.status] || '待核对')} · ${e(j.rationale)}</p>
        ${quoteButton(j.evidence_source, '核对回答')}</div>`).join('')}</section>`;
}

function showQuestion(round, active) {
  const q = round.questions.find(question => question.question_id === active) || round.questions[0];
  const index = round.questions.indexOf(q);
  const ref = q.evidence_source;
  const model = q.assessment_scored_by || round.scored_by;
  return `<section class="questions">
    <nav class="question-list paper" aria-label="本场问题">
      ${round.questions.map((question,i) => `<a href="${linkFor(round, question)}" ${q === question ? 'aria-current="true"' : ''}>
        <span>${number(i)}</span><span>${e(question.question)}</span></a>`).join('')}
    </nav>
    <article class="paper answer">
      <div class="eyeline">第 ${index + 1} 题 · 共 ${round.questions.length} 题</div>
      <h2>${e(q.question)}</h2>
      ${q.turns.slice(1).map(turn => turnHTML(turn, ref.line)).join('')}
      <section class="assessment"><div><strong>本题评语</strong><b>${q.score}/5</b></div>
        <p>${e(q.assessment)}</p>
        ${quoteButton(ref, '评语依据')}<small>${e(model.model)} · 提示词 ${e(model.prompt_version)}</small>
      </section>
      <section class="practice-bar"><div><strong>下一次怎么答</strong><p>${e(q.next_practice)}</p></div>
      <button class="primary" id="try">练这道题 ${arrow}</button></section>
    </article>
  </section>`;
}

function renderCase(round, active) {
  const score = active === 'scores';
  const current = round.questions.find(q => q.question_id === active) || round.questions[0];
  content.innerHTML = `<div class="case-info"><p>${e(round.role)} · ${e(round.date)} · 合成练习</p>
      <button id="full-text" class="text-link">查看逐字稿 ↗</button></div>
    <nav class="tabs" aria-label="本场内容">
      <a href="${linkFor(round)}" ${score ? '' : 'aria-current="page"'}>逐题复盘 · ${round.questions.length}</a>
      <a href="${linkFor(round)}/scores" ${score ? 'aria-current="page"' : ''}>能力评分与 JD 依据</a>
    </nav>
    ${score ? showScores(round) : showQuestion(round, active)}`;
  $('#full-text').onclick = () => openTranscript(round);
  if (score) bindScores();
  else {
    $('#try').onclick = () => startPractice(round, current);
    $('.question-list a[aria-current]').scrollIntoView({block:'nearest',inline:'nearest'});
  }
  bindLines(round);
}

function bindLines(round) {
  for (const button of $$('[data-line]')) button.onclick = () => openTranscript(round, Number(button.dataset.line));
}

function render(route, restoring = false) {
  if (modal.open) modal.close();
  $('#toast').hidden = true;
  toggleArchive(false);
  const [page, id, part] = route.split('/');
  const pages = {review: '面试复盘', research: '面经资料库', growth: '成长报告', resume: '简历库'};
  const round = page === 'case' && byID.get(id);
  const transfer = page === 'review' && id === 'transfer' && transferSource();
  const coach = page === 'review' && id === 'coach';
  const chapter = page === 'review' && chapters.find(ch => ch.id === id);
  const view = Object.hasOwn(pages, page) ? page : 'review';
  const title = round ? titleOf(round) : transfer ? '换个条件再答' : coach ? '换个岗位试答'
    : chapter ? '三轮面试回放' : page === 'materials' ? '单场手记' : pages[view];
  const workbench = $('#return-app');
  if (!workbench.hidden) {
    workbench.href = round ? '../#practice/' + round.id : '../';
    workbench.textContent = round ? '带入工作台' : '打开工作台';
  }
  $('#page-title').textContent = title;
  document.title = title + ' · 面试教练';
  for (const el of $$('.nav a, #round-list a')) {
    if (el.dataset.view === view || (round && el.dataset.round === round.id)) el.setAttribute('aria-current', 'page');
    else el.removeAttribute('aria-current');
  }
  const back = $('#back');
  back.hidden = !round && view === 'review' && page !== 'materials' && !chapter && !transfer && !coach;
  back.textContent = '← ' + (history.state?.fromLabel || (transfer ? '返回三面的验证' : '返回面试复盘'));
  back.onclick = () => history.state?.from ? history.back() : go(transfer ? 'review/check' : 'review', true);
  if (round) renderCase(round, part);
  else if (transfer) showTransfer(transfer);
  else if (page === 'growth') renderGrowth(id);
  else if (page === 'research') renderResearch();
  else if (page === 'resume') renderResume();
  else if (page === 'materials') renderMaterials();
  else if (chapter) showStory(id);
  else if (coach) showCoach();
  else showDecisions();
  if (!restoring) $('#page-title').focus({preventScroll:true});
  window.scrollTo({top: restoring ? history.state?.y || 0 : 0, behavior:'instant'});
}

function routeNow() {
  return location.hash.slice(1) || 'review';
}

function go(to, replace = false) {
  const from = routeNow();
  const sameCase = from.startsWith('case/') && from.split('/')[1] === to.split('/')[1] && to.startsWith('case/');
  const sameReport = from.split('/')[0] === 'growth' && to.split('/')[0] === 'growth';
  if (replace || sameCase || sameReport || from === to) {
    history.replaceState({...history.state, y:0}, '', '#' + to);
  } else {
    history.replaceState({...history.state, y:window.scrollY}, '', '#' + from);
    const previousChapter = chapters.find(ch => chapterLink(ch.id) === '#' + from);
    const fromLabel = previousChapter ? '返回' + previousChapter.nav : from === 'review/transfer' ? '返回换题练习'
      : from === 'review/coach' ? '返回换岗试答' : from.startsWith('review') ? '返回面试复盘'
      : from.startsWith('case/') ? '返回单场复盘' : '返回' + $('#page-title').textContent;
    history.pushState({from, fromLabel}, '', '#' + to);
  }
  render(to);
}
document.addEventListener('click', event => {
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (link.hash === '#content') {
    content.focus();
    return;
  }
  go(link.hash.slice(1));
});
window.addEventListener('popstate', () => render(routeNow(), true));
document.addEventListener('DOMContentLoaded', () => {
  history.scrollRestoration = 'manual';
  renderArchive();
  render(routeNow());
});
