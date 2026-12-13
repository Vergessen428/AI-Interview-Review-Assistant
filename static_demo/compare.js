// A shared renderer for the workbench and the offline casebook. Interpretations,
// dates and speaker/line references come from the same server-side evidence checks.
window.AnswerComparison = (() => {
  'use strict';
  const stages = {question: '面试官原问', first_answer: '候选人首答', follow_up: '面试官追问', supplement: '候选人补答'};
  const labels = {
    recurring: '同一问题再次出现', prompted: '追问后补齐', partial: '只答到一部分',
    first_answer: '首答已说出',
  };

  function node(tag, cls, text) {
    const element = document.createElement(tag);
    element.className = cls;
    if (text != null) element.textContent = text;
    return element;
  }

  function cited(source) {
    return source?.turns?.find(turn => turn.role === 'candidate' && turn.line === source.line &&
      turn.stage === source.stage && source.evidence && turn.text.includes(source.evidence));
  }

  function supported(change) {
    return change.target_key && Object.hasOwn(labels, change.status) && cited(change.before) && cited(change.after) &&
      change.before.interview_id && change.after.interview_id && change.before.interview_id !== change.after.interview_id &&
      change.before.date && change.after.date && change.before.date < change.after.date;
  }

  function history(memory) {
    const changes = memory?.interview_changes || {};
    const scope = new Set((memory?.timeline || []).map(row => row.id));
    return [...scope].flatMap(id => (changes[id] || []).filter(item =>
      item.after?.interview_id === id && scope.has(item.before?.interview_id) && supported(item)));
  }

  // An unrelated later interview is not a new observation. Keep the prior
  // dated result. If two rounds tie for latest, don't choose between them.
  function latest(memory) {
    const byTarget = new Map();
    for (const item of history(memory)) {
      const entry = byTarget.get(item.target_key);
      const date = item.after.date;
      if (!entry || date > entry.date) byTarget.set(item.target_key, {date, item});
      else if (date === entry.date) entry.item = null;
    }
    return [...byTarget.values()].filter(entry => entry.item)
      .sort((a,b) => b.date.localeCompare(a.date)).map(entry => entry.item);
  }

  function status(item) {
    if (item.status === 'first_answer' && item.prior_status === 'prompted') return '从补答到首答';
    if (item.status === 'first_answer' && item.prior_status === 'first_answer') return '两次首答都说出';
    if (item.status === 'prompted' && item.prior_status === 'prompted') return '两次都在追问后说出';
    return labels[item.status];
  }

  function repeatLabel(item) {
    const sources = [...(item.past_sources || [])];
    if (item.status === 'recurring' && item.prior_status === 'recurring') {
      sources.push(item.before, item.after);
    }
    const lines = new Set(), ids = new Set();
    for (const ref of sources.filter(cited)) {
      lines.add(ref.interview_id + '/' + ref.line);
      ids.add(ref.interview_id);
    }
    if (ids.size < 2) return '';
    const when = item.status === 'recurring' ? '同一问题' : '此前同一问题';
    return when + ' · ' + ids.size + ' 场、' + lines.size + ' 处';
  }

  function marked(text, phrase) {
    const result = node('p', 'ac-words');
    const start = phrase ? text.indexOf(phrase) : -1;
    if (start < 0) result.textContent = text;
    else result.append(text.slice(0, start), node('mark', '', phrase), text.slice(start + phrase.length));
    return result;
  }

  function quote(source, turn, emphasis) {
    const row = node('div', 'ac-turn' + (turn.line === source.line ? ' is-key' : ''));
    row.append(node('span', 'ac-turn-label', stages[turn.stage] + ' · 第 ' + turn.line + ' 行'),
      marked(turn.text, turn.line === source.line ? emphasis : ''));
    return row;
  }

  function column(source, side, settings) {
    const selected = cited(source);
    const card = node('article', 'ac-card ac-' + side);
    card.dataset.round = source.interview_id;
    const top = node('div', 'ac-meta');
    const round = node('div', 'ac-round');
    round.append(node('strong', '', settings.roundName?.(source) || [source.company, source.round_name].filter(Boolean).join(' · ')),
      node('time', '', source.date.replaceAll('-', '.')));
    top.append(round);
    const tag = selected.stage === 'first_answer' ? '首答' : '追问后';
    top.append(node('span', 'ac-tag', settings.badge?.(source) || tag));
    card.append(top);
    if (!settings.common) card.append(node('h4', 'ac-opening', source.question));
    const earlier = source.turns.filter(t => t.stage !== 'question' && t.line < selected.line);
    const following = source.turns.filter(t => t.line > selected.line);
    const focus = settings.highlight?.(source) || (source.evidence !== selected.text ? source.evidence : '');
    for (const turn of [...earlier, selected]) card.append(quote(source, turn, focus));
    const footer = node('div', 'ac-footer');
    if (following.length && settings.showRest) {
      for (const turn of following) card.append(quote(source, turn));
    } else if (following.length && !settings.openExchange) {
      const extra = node('details', 'ac-extra');
      extra.append(node('summary', '', '展开后续问答'));
      for (const turn of following) extra.append(quote(source, turn));
      card.append(extra);
    }
    if (settings.questionButton && source.question_id) {
      const button = settings.questionButton('打开本场原题', source.interview_id, source.question_id);
      button.className = 'ac-link';
      footer.append(button);
    } else if (settings.openExchange && source.question_id) {
      const button = node('button', 'ac-link', '查看完整问答');
      button.type = 'button';
      button.append(node('span', '', ' ↗'));
      button.addEventListener('click', () => settings.openExchange(source, button));
      footer.append(button);
    }
    if (footer.childElementCount) card.append(footer);
    return card;
  }

  function pair(item, options = {}) {
    const section = node('section', 'answer-pair');
    if (!supported(item)) return section;
    section.dataset.status = item.status;
    const common = item.before.question === item.after.question;
    if (common) section.append(node('h3', 'ac-question', item.after.question));
    const grid = node('div', 'ac-grid');
    for (const side of ['before', 'after']) grid.append(column(item[side], side, {...options, common}));
    section.append(grid);
    return section;
  }
  return {stages, history, latest, pair, status, repeatLabel};
})();
