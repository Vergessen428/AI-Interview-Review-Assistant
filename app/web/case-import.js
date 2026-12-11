// The downloadable originals and the form use the same case catalog.
(() => {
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
      : '将岗位 JD 和逐字问答填入草稿后，可编辑并保存。';
  }

  picker.addEventListener('toggle', async () => {
    if (!picker.open || loading) return;
    if (cases.length) { refreshChoice(); return; }
    loading = true;
    try {
      const response = await fetch('/cases/catalog.json');
      if (!response.ok) throw Error('练习档案暂时无法读取，请收起后再展开。');
      cases = await response.json();
      select.replaceChildren(...cases.map(item => new Option(
        [item.company, item.team, item.round_name, item.date].join(' · '), item.id)));
    } catch (error) {
      hint.textContent = error.message;
    } finally {
      loading = false;
      refreshChoice();
    }
  });
  select.addEventListener('change', refreshChoice);

  fill.addEventListener('click', async () => {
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
      const hasDraft = interviewFields.some(name => name === 'status'
        ? field(name).value !== '待复盘' : Boolean(field(name).value.trim())) ||
        app.selectedAudio || app.noteQuestions.length || app.applicationId || app.resumeId;
      if (hasDraft && !window.confirm('当前页已有草稿。放下这份草稿，打开所选练习档案？')) return;
      if (matches.length) {
        await loadInterview(matches[0].id);
        if (app.selectedId === matches[0].id && !app.reviewHome && $('.view.active')?.id === 'review-view') editRoundTranscript();
        return;
      }
      resetInterview();
      const positions = app.applications.filter(row => row.company === item.company &&
        row.role === item.role && row.team === item.team);
      app.caseDraft = item;
      app.applicationId = positions.length === 1 ? positions[0].id : positions.length ? '' : 'new';
      fillInterview({...item, transcript, status: '待复盘'});
      renderApplicationPicker();
      setSaveState('有未保存修改');
      field('transcript').focus();
    } catch (error) {
      hint.textContent = error.message;
      toast(error.message);
    } finally {
      loading = false;
      select.disabled = false;
      refreshChoice();
    }
  });
})();
