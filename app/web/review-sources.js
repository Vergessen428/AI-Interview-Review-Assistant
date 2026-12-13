// Separate retrospective writing from the material used as performance evidence.
function pendingNotes() {
  return $$('#note-questions-panel .note-question').map(card => {
    const answer = card.querySelector('textarea').value.trim();
    return answer ? card.querySelector('strong').textContent + '\n' + answer : '';
  }).filter(Boolean);
}

function appendReflection(text) {
  const notes = field('personal_notes');
  const combined = [notes.value.trim(), text.trim()].filter(Boolean).join('\n\n');
  if (combined.length > notes.maxLength) {
    toast('速记内容过长，请缩短后再整理。原文已保留。');
    return false;
  }
  notes.value = combined;
  $('#after-notes').open = true;
  notes.dispatchEvent(new Event('input', {bubbles: true}));
  return true;
}

function collectNoteAnswers() {
  const blocks = pendingNotes();
  if (!blocks.length) return true;
  if (!appendReflection(blocks.join('\n\n'))) return false;
  app.noteQuestions = [];
  renderNoteQuestions([]);
  refreshSourceControls();
  return true;
}

function refreshSourceControls() {
  const notes = field('personal_notes').value.trim() || field('note_rehearsal').value.trim() || pendingNotes().length;
  const text = field('transcript');
  const onlyNotes = notes && !text.value.trim();
  text.required = !notes && (!app.current?.id || Boolean(app.current.transcript));
  const saved = $('#save-button');
  const state = $('#source-state');
  $('#review-button').hidden = Boolean(onlyNotes);
  $('#notes-label').textContent = notes ? '单独保存 · 不评分' : '没有转写也能记';
  if (onlyNotes) {
    saved.dataset.label = '保存面后练习';
    if (!saved.disabled) saved.textContent = saved.dataset.label;
    saved.classList.add('with-example');
  }
  const separated = app.current?.notes_separated && app.current?.review_stale;
  state.hidden = !onlyNotes && !separated;
  state.textContent = separated
    ? '已把历史速记移到面后回忆，保留原试答。请核对现场问答后重新复盘，旧结论暂不参与成长报告。'
    : onlyNotes ? '当前只保存回忆和改答。以后补录现场问答，就可以生成本场复盘。' : '';
}

function setupSourceControls() {
  $('#historical-notes').hidden = false;
  $('#note-questions-panel').addEventListener('input', () => setSaveState('有未保存修改'));
  // A pasted legacy file has the same boundary as old archives. The server repeats
  // this separation for API uploads and restored backups.
  field('transcript').addEventListener('input', () => {
    const text = field('transcript');
    const marker = /^[ \t\uFEFF]*【面后速记】[ \t\r]*$/m.exec(text.value);
    if (!marker || !appendReflection(text.value.slice(marker.index + marker[0].length))) return;
    text.value = text.value.slice(0, marker.index).trimEnd();
    setSaveState('有未保存修改');
    toast('已把标记后的内容移至面后回忆。');
  });
}

const matchReasons = {
  exact_question: '与本场原问一致',
  question_overlap: '题目用词相关',
  answer_overlap: '回答用词相关',
  recent: '近期参考 · 未命中同题',
};

function memoryReference(item) {
  const row = document.createElement('article');
  const label = [item.date, item.company, item.role, item.round_name].filter(Boolean).join(' · ');
  row.append(textElement('small', label), textElement('strong', item.action));
  const pair = textElement('div', '', 'memory-pair');
  const prior = textElement('div', '', 'memory-earlier');
  prior.append(textElement('small', '此前回答 · 第 ' + item.source.line + ' 行'),
    textElement('p', item.question), textElement('blockquote', item.source.quote));
  const later = document.createElement('div');
  const reason = matchReasons[item.reason] || '历史参考';
  if (item.match) {
    const turns = [item.match, item.adjacent].filter(Boolean);
    const question = turns.find(turn => turn.role === 'interviewer');
    const answer = turns.find(turn => turn.role === 'candidate');
    const label = question?.speaker.includes('追问') ? '本场追问' : '本场提问';
    later.append(textElement('small', reason + ' · ' + (answer ? '本场回答' : label) +
      '第 ' + (answer || question).line + ' 行'));
    if (question) later.append(textElement('p', question.text));
    if (answer) later.append(textElement('blockquote', answer.text));
  } else later.append(textElement('small', reason), textElement('p', '没有足够接近的原话。仅供查看，不能据此判断表现。'));
  pair.append(prior, later);
  row.append(pair);
  if (item.criteria?.length) row.append(textElement('p', '核对要点 · ' + item.criteria.join(' / '), 'memory-criteria'));
  const link = textElement('a', '打开此前复盘 →');
  link.href = '#interview/' + encodeURIComponent(item.interview_id);
  row.append(link);
  return row;
}

function renderMemoryContext(record, review) {
  const panel = $('#memory-context');
  panel.ontoggle = null;
  panel.hidden = !review || !record?.id || record.review_stale || !record.transcript || evidenceNeeded(record);
  panel.open = false;
  const body = $('#memory-body');
  body.replaceChildren();
  if (panel.hidden) return;
  const trace = review.memory_retrieval;
  $('#memory-title').textContent = trace ? '生成时参考了哪些旧练习？' : '查看与本场相关的旧练习';
  $('#memory-count').textContent = trace ? '选中 ' + trace.selected_count + ' / ' + trace.candidate_count + ' 项' : '本地匹配';
  let revision = 0;
  panel.ontoggle = async function onToggle() {
    const request = ++revision;
    if (!panel.open) return;
    const active = () => app.current?.id === record.id && panel.ontoggle === onToggle && panel.open && request === revision && !panel.hidden;
    body.replaceChildren(textElement('p', '正在核对来源…'));
    try {
      const {context} = await api('/api/interviews/' + encodeURIComponent(record.id) + '/memory-context');
      if (!active()) return;
      const preview = context.mode === 'preview';
      const caption = preview ? '按现有档案重新匹配，未调用模型。' : '以下是生成时发送给模型的训练目标。';
      $('#memory-count').textContent = (preview ? '本地匹配 ' : '生成时选中 ') +
        context.selected_count + ' / ' + context.candidate_count + ' 项';
      body.replaceChildren(textElement('p', caption + '相关性只决定参考哪些旧题，不能证明进步或复发。', 'subtle'));
      if (context.unavailable) body.append(textElement('p', context.unavailable + ' 项来源已变更或移除，不再展示。'));
      if (!context.selected_count) body.append(textElement('p', !record.date ?
        '补充日期后才能确定先后顺序。' : '暂无可匹配的旧练习。只看日期更早、同属个人档案或同属合成练习的已复盘记录。'));
      for (const item of context.items) body.append(memoryReference(item));
    } catch (error) {
      if (active()) body.replaceChildren(textElement('p', error.message + ' 收起后可重试。'));
    }
  };
}
