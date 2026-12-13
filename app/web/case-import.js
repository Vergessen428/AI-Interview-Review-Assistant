// The downloadable originals and the form use the same case catalog.
function setupCaseImport() {
  const picker = $('#case-materials');
  const select = $('#case-select');
  const fill = $('#case-fill');
  const download = $('#case-download');
  const exampleReview = $('#case-review-download');
  const hint = $('#case-hint');
  let cases = [];
  let loading = false;

  function existingRounds(item, rows) {
    return rows.filter(row => !row.demo_duplicate && row.company === item.company &&
      row.practice_case_id === item.id && row.role === item.role && row.application_team === item.team &&
      row.round_name === item.round_name && row.date === item.date);
  }

  function refreshChoice() {
    const item = cases.find(row => row.id === select.value);
    fill.disabled = !item || loading;
    download.hidden = exampleReview.hidden = !item;
    if (!item) return;
    const existing = existingRounds(item, app.interviews);
    download.href = '/cases/' + encodeURIComponent(item.id) + '.txt';
    download.download = [item.company, item.team, item.round_name, item.date].join('-') + '.txt';
    exampleReview.href = '/cases/reviews/' + encodeURIComponent(item.id) + '.md';
    exampleReview.download = download.download.replace(/\.txt$/, '-示例复盘.md');
    fill.textContent = existing.length ? '打开已录入档案' : '带入这场档案';
    hint.textContent = existing.length ? '这场练习已录入，可以查看原档或下载示例原文。'
      : '原稿保存后会带入示例复盘，无需调用模型。修改材料后请重新复盘。';
  }

  async function loadCatalog() {
    if (!picker.open || loading) return;
    if (cases.length) { refreshChoice(); return; }
    loading = true;
    try {
      const response = await fetch('/cases/catalog.json');
      if (!response.ok) throw Error('练习档案暂时无法读取，请收起后再展开。');
      cases = await response.json();
      select.replaceChildren(...cases.map(item => new Option(
        [item.company, item.role, item.team, item.round_name, item.date].filter(Boolean).join(' · '), item.id)));
    } catch (error) {
      hint.textContent = error.message;
    } finally {
      loading = false;
      refreshChoice();
    }
  }
  picker.addEventListener('toggle', loadCatalog);
  select.addEventListener('change', refreshChoice);

  async function fillFromSelection() {
    const item = cases.find(row => row.id === select.value);
    if (!item || app.selectedId || loading) return;
    const version = navigationVersion;
    const active = () => version === navigationVersion && !app.selectedId && picker.open;
    loading = true;
    select.disabled = fill.disabled = true;
    try {
      // Refresh before deciding whether to resume a round saved in another tab.
      await refreshInterviews();
      if (!active()) return;
      const matches = existingRounds(item, app.interviews);
      if (matches.length > 1) throw Error('有多场档案与此案例同日同轮，请从左侧档案选择要打开的一场。');
      let transcript;
      if (!matches.length) {
        const response = await fetch(download.href);
        if (!response.ok) throw Error('逐字稿未能读取，请重新选择这场练习。');
        transcript = (await response.text()).trim();
        if (!transcript) throw Error('这份练习缺少逐字稿。');
      }
      if (!active()) return;
      const hasDraft = interviewFields.some(name => name === 'coaching_mode' ? field(name).value !== 'auto' : name === 'status'
        ? field(name).value !== '待复盘' : Boolean(field(name).value.trim())) ||
        app.selectedAudio || app.noteQuestions.length || app.applicationId || app.resumeId;
      if (hasDraft && !window.confirm('当前页已有草稿。放下这份草稿，打开所选练习档案？')) return;
      if (matches.length) {
        await loadInterview(matches[0].id);
        if (app.selectedId === matches[0].id && !app.reviewHome && $('.view.active')?.id === 'review-view' &&
            (!app.current?.review || app.current.review_stale)) editRoundTranscript();
        return;
      }
      resetInterview();
      const positions = app.applications.filter(row => row.company === item.company &&
        row.role === item.role && row.team === item.team);
      app.caseDraft = {...item, transcript};
      app.applicationId = positions.length === 1 ? positions[0].id : positions.length ? '' : 'new';
      // A catalog key identifies a source, never a saved interview.
      const {id, ...material} = item;
      fillInterview({...material, transcript, status: '待复盘'});
      renderApplicationPicker();
      setSaveState('有未保存修改');
      const editor = field('transcript');
      editor.setSelectionRange(0, 0);
      editor.focus();
      editor.scrollTop = 0;
    } catch (error) {
      hint.textContent = error.message;
      toast(error.message);
    } finally {
      loading = false;
      select.disabled = false;
      refreshChoice();
    }
  }
  fill.addEventListener('click', fillFromSelection);

  // A link from the walkthrough uses exactly the picker flow. Visiting a URL
  // never saves a record or calls a model. Never replace an existing draft.
  return async function openCatalogCase(id) {
    const version = navigationVersion;
    picker.open = true;
    await loadCatalog();
    if (version !== navigationVersion || !picker.open || !cases.length) return;
    if (!cases.some(item => item.id === id)) {
      toast('未找到这份合成练习，请从列表中选择。');
      return;
    }
    select.value = id;
    refreshChoice();
    if (hasInterviewDraft()) {
      hint.textContent = '已保留当前草稿。下方操作前可以先保存草稿。';
      toast('你有未保存的草稿，已为你选中练习，尚未替换材料。');
      return;
    }
    await fillFromSelection();
  };
}
