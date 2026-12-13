// Material edits belong to one browser tab and one interview. Keeping them
// separate from the server archive also keeps them out of reports and counts.
const materialDraftStorage = 'autumn-material-drafts-v1';
const audioDrafts = new Map();
let intakeCreationId = '';
let materialDrafts = new Map();
try {
  const entries = JSON.parse(sessionStorage.getItem(materialDraftStorage) || '[]');
  materialDrafts = new Map(entries);
} catch (_) { /* The form still works with in-memory drafts. */ }

function persistMaterialDrafts() {
  try {
    if (materialDrafts.size) sessionStorage.setItem(materialDraftStorage, JSON.stringify([...materialDrafts]));
    else sessionStorage.removeItem(materialDraftStorage);
  } catch (_) {
    toast('浏览器暂存空间不足。草稿仍在当前页面，刷新前请保存档案。');
  }
}

function forgetMaterialDraft(key) {
  audioDrafts.delete(key);
  if (materialDrafts.delete(key)) persistMaterialDrafts();
}

function hasNewMaterialDraft() {
  return (!app.selectedId && hasInterviewDraft()) || materialDrafts.has('new');
}

function parkMaterialDraft() {
  if (!workspaceReady || !hasInterviewDraft()) return;
  const key = app.selectedId || 'new';
  const data = interviewPayload();
  const edits = Object.fromEntries(interviewFields.filter(name =>
    !materialBaseline || data[name] !== materialBaseline[name]).map(name => [name, data[name]]));
  const base = materialBaseline && {
    application_id: materialBaseline.application_id,
    resume_id: materialBaseline.resume_id,
    jd_analysis: materialBaseline.jd_analysis,
    research_context: materialBaseline.research_context,
  };
  const draft = {
    key, edits, label: [data.company, data.role, data.round_name].filter(Boolean).join(' · '),
    applicationId: app.applicationId, caseDraft: app.caseDraft, resumeId: app.resumeId, resumeName: app.resumeName,
    creationId: key === 'new' ? intakeCreationId : '', base,
    jdAnalysis: app.jdAnalysis, researchCandidates: app.researchCandidates,
    questions: app.noteQuestions, researchMeta: app.noteResearchMeta, answers: $$('#note-questions-panel textarea').map(el => el.value),
    audioName: app.selectedAudio?.name || '', clearedAt: app.current?.transcript_cleared_at || '',
  };
  if (app.selectedAudio) audioDrafts.set(key, app.selectedAudio);
  else audioDrafts.delete(key);
  materialDrafts.delete(key);
  materialDrafts.set(key, draft);
  persistMaterialDrafts();
}

function homeMaterialDraft() {
  if (hasInterviewDraft()) {
    return {key: app.selectedId || 'new', label: ['company','role','round_name'].map(k => field(k).value).filter(Boolean).join(' · ')};
  }
  return [...materialDrafts.values()].reverse().find(d => d.key === 'new' ||
    app.interviews.some(row => row.id === d.key));
}

function restoreMaterialDraft(key) {
  const draft = materialDrafts.get(key);
  if (!draft) return;
  if (draft.clearedAt !== (app.current?.transcript_cleared_at || '')) {
    forgetMaterialDraft(key);
    return;
  }
  for (const [name, value] of Object.entries(draft.edits)) field(name).value = value;
  if (key === 'new') intakeCreationId = draft.creationId || '';
  if (!app.current || !draft.base || draft.applicationId !== draft.base.application_id) app.applicationId = draft.applicationId;
  if (!app.current || !draft.base || draft.resumeId !== draft.base.resume_id || 'resume_context' in draft.edits) {
    app.resumeId = draft.resumeId;
    app.resumeName = draft.resumeName;
  }
  app.caseDraft = draft.caseDraft;
  if (!app.current || !draft.base || 'job_description' in draft.edits ||
      JSON.stringify(draft.jdAnalysis) !== JSON.stringify(draft.base.jd_analysis)) app.jdAnalysis = draft.jdAnalysis;
  if (!app.current || !draft.base ||
      JSON.stringify(draft.researchCandidates) !== JSON.stringify(draft.base.research_context)) {
    app.researchCandidates = draft.researchCandidates || [];
  }
  $('#resume-select').value = app.resumeId || '';
  $('#resume-preview').textContent = app.resumeName ? '本轮简历：' + app.resumeName : '暂未关联简历。';
  renderJd();
  renderJdResearch({candidates: app.researchCandidates});
  renderApplicationPicker();
  app.noteQuestions = draft.questions || [];
  if (draft.edits?.personal_notes || draft.edits?.note_rehearsal || app.noteQuestions.length) $('#after-notes').open = true;
  renderNoteQuestions(app.noteQuestions, draft.researchMeta);
  $$('#note-questions-panel textarea').forEach((answer, i) => { answer.value = draft.answers[i] || ''; });
  app.selectedAudio = audioDrafts.get(key) || null;
  if (draft.audioName) {
    $('#audio-state').textContent = app.selectedAudio ? draft.audioName : '重新选择录音：' + draft.audioName;
  }
  renderOutcomeFeedback();
  updateSensitiveWarning();
  setSaveState('有未保存修改');
  setReviewPane('material');
}

function openMaterialDraft(key) {
  if (key !== 'new' && key !== app.selectedId) return loadInterview(key);
  if (key === 'new' && app.selectedId) {
    parkMaterialDraft();
    resetInterview();
  }
  if (!hasInterviewDraft()) restoreMaterialDraft(key);
  resumeMaterialDraft();
}

function replaceNewDraft() {
  if (!materialDrafts.has('new')) return true;
  if (!window.confirm('已有一份未保存的新面试材料。放弃这份草稿并录入新面试？')) return false;
  forgetMaterialDraft('new');
  return true;
}

function finishMaterialDraftSave(key, id, saved, creationId, sameEditor) {
  const draft = materialDrafts.get(key);
  if (!draft || (key === 'new' && draft.creationId && draft.creationId !== creationId)) return;
  // The user can edit or leave the form while its save request is in flight.
  const pending = Object.fromEntries(Object.entries(draft.edits).filter(([name, value]) => value !== saved[name]));
  if (!sameEditor && (Object.keys(pending).length || draft.answers.some(Boolean) || draft.audioName)) {
    if (audioDrafts.has(key)) audioDrafts.set(id, audioDrafts.get(key));
    materialDrafts.delete(key);
    materialDrafts.set(id, {...draft, key: id, edits: pending});
    if (id !== key) audioDrafts.delete(key);
    persistMaterialDrafts();
  } else {
    forgetMaterialDraft(key);
  }
}

window.addEventListener('pagehide', parkMaterialDraft);
