const assert = require('node:assert/strict');
const {chromium} = require('playwright');

async function checkWorkbenchNavigation(browser, base, width, hasRounds) {
  const page = await browser.newPage({viewport: {width, height: 900}});
  try {
    const start = page.getByRole('button', {name: /^(?:＋\s*)?(?:新建面试|录入(?:新|第一场)?面试)$/});
    const back = page.locator('#workspace-back');
    const transcript = page.locator('#interview-form [name="transcript"]');
    const open = async hash => {
      await page.goto(base + '/#' + hash);
      await page.waitForFunction(() => document.querySelector('#model-status').textContent !== '正在检查 Gemini');
    };
    await open('review');
    assert.equal(await page.locator('.main-nav .nav-button:visible').count(), 4);
    assert.equal(await start.count(), 1, `One home entry at ${width}px, archived rounds: ${hasRounds}`);
    await start.click();
    await transcript.waitFor();
    assert.equal(new URL(page.url()).hash, '#new');
    assert.equal(await start.count(), 0);
    assert.equal(await page.locator('#review-picker').isVisible(), false);
    assert.equal(await page.locator('.metrics').isVisible(), false);
    assert.match(await back.innerText(), /工作台/);
    await back.click();
    await page.locator('#workspace-home').waitFor();
    assert.equal(new URL(page.url()).hash, '#review');
    if (!hasRounds) return;

    await page.locator('#home-rounds .home-round').first().click();
    await page.waitForURL('**/#interview/*');
    if (width === 1440) {
      const roundUrl = page.url();
      await page.locator('#review-panel').waitFor();
      const practice = page.locator('#review-content .question-item textarea').first();
      await practice.fill('离开前写了一半的试答');
      const diagnostics = page.locator('#round-diagnosis');
      await diagnostics.locator(':scope > summary').click();
      const readAt = await page.evaluate(() => {
        window.scrollTo({top: 1900, behavior: 'instant'});
        return window.scrollY;
      });
      assert.ok(readAt > 900, 'The reader has scrolled past the first screen');
      await page.locator('#new-interview').click();
      await transcript.waitFor();
      await back.click();
      await page.waitForURL(roundUrl);
      await page.locator('#review-panel').waitFor();
      assert.equal(await practice.inputValue(), '离开前写了一半的试答');
      assert.equal(await diagnostics.evaluate(details => details.open), true);
      const returnedTo = await page.evaluate(() => window.scrollY);
      assert.ok(Math.abs(returnedTo - readAt) <= 2,
        `Reading position should survive intake: ${readAt}px before, ${returnedTo}px after`);
    }
    await back.click();
    await page.locator('#workspace-home').waitFor();

    await page.locator('.main-nav [data-view="research-view"]').click();
    await start.click();
    const draft = '草稿：本场首答里提到了实验分组。';
    await transcript.fill(draft);
    assert.match(await back.innerText(), /面经/);
    await back.click();
    await page.locator('#research-view').waitFor();
    assert.equal(new URL(page.url()).hash, '#research');
    await page.locator('#new-interview').click();
    await transcript.waitFor();
    assert.equal(await transcript.inputValue(), draft);
    await page.goBack();
    await page.locator('#research-view').waitFor();
    await page.goForward();
    await transcript.waitFor();
    assert.equal(await transcript.inputValue(), draft);
    await page.reload();
    await page.waitForFunction(value => document.querySelector('[name="transcript"]').value === value, draft);
    assert.match(await back.innerText(), /面经/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      `No horizontal scrolling on the intake form at ${width}px`);
    await back.click();
    await page.locator('#research-view').waitFor();
    await page.locator('.main-nav [data-view="review-view"]').click();
    await page.getByRole('button', {name: '继续编辑', exact: true}).waitFor();
    assert.equal(await start.count(), 0, 'A new draft has one resume action');
  } finally {
    await page.close();
  }
}


async function checkPracticeImport(browser, base) {
  const page = await browser.newPage({viewport: {width:1440, height:920}});
  const errors = [];
  let modelRequests = 0;
  page.setDefaultTimeout(7500);
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/\/api\/(?:growth-report|interviews\/[^/]+\/review)$/, route => {
    modelRequests++;
    return route.fulfill({status:502, json:{ok:false, code:'model_service_error', error:'浏览器回归测试，模型不可用。'}});
  });
  const snap = async name => {
    if (process.env.WORKBENCH_SCREENSHOTS) {
      await page.screenshot({path: process.env.WORKBENCH_SCREENSHOTS + '/' + name + '.png'});
    }
  };
  try {
    const demo = await page.request.get(base + '/demo');
    assert.equal(demo.status(), 200);
    assert.equal(demo.url(), base + '/demo/');
    for (const asset of ['/demo/no.json', '/demo/README.md', '/demo/%2e%2e%2fapp%2fdata']) {
      assert.equal((await page.request.get(base + asset)).status(), 404);
    }
    await page.goto(base + '/demo/');
    await page.locator('#return-app').click();
    await page.locator('#workspace-home').waitFor();
    const ids = [];
    async function fillCase(item) {
      const entry = page.getByRole('button', {name: /^(?:＋\s*)?录入(?:新|第一场)?面试$/});
      await entry.click();
      await page.locator('#case-materials > summary').click();
      await page.locator('#case-select').selectOption(item);
      await page.locator('#case-fill').click();
    }
    for (const n of [1, 2, 3]) {
      if (n === 1) {
        await page.goto(base + '/demo/#case/a-growth-r1');
        await page.getByRole('link', {name:'带入工作台'}).click();
        await page.waitForURL('**/#new');
      } else await fillCase('a-growth-r' + n);
      await page.locator('#save-button.with-example').waitFor();
      assert.match(await page.locator('#case-review-note').innerText(), /不会调用模型/);
      assert.equal(await page.locator('#delete-interview').isVisible(), false);
      assert.equal(await page.locator('#interview-form [name=transcript]').evaluate(el => el.scrollTop), 0);
      if (n === 1) {
        const field = page.locator('#interview-form [name=transcript]');
        const raw = await field.inputValue();
        await field.fill(raw + '新的回答');
        assert.equal(await page.locator('#save-button').innerText(), '保存档案');
        assert.match(await page.locator('#case-review-note').innerText(), /不会套用/);
        await field.fill(raw);
        await page.locator('#save-button.with-example').waitFor();
        await snap('import');
      }
      const created = page.waitForResponse(r => r.url() === base + '/api/interviews' && r.request().method() === 'POST');
      await page.locator('#save-button').click();
      const response = await created;
      assert.equal(response.status(), 201);
      const {interview} = await response.json();
      ids.push(interview.id);
      assert.equal(interview.review.review_origin, 'practice_replay');
      await page.locator('#review-panel').waitFor();
      assert.equal(await page.locator('#review-state').innerText(), '历史示例复盘');
      assert.equal(await page.locator('#review-content .question-item').count(), 5);
      if (n === 3) {
        await page.locator('#memory-context > summary').click();
        const items = page.locator('#memory-body article');
        await items.first().waitFor();
        assert.equal(await items.count(), 2);
        assert.match(await page.locator('#memory-body').innerText(), /未调用模型/);
        assert.match(await items.first().innerText(), /我用报名人数除以页面访问次数/);
        assert.match(await items.first().innerText(), /一个人看十次页面也只进一次分母/);
        assert.equal(await items.first().locator('a').getAttribute('href'), '#interview/' + ids[0]);
        await page.locator('#memory-context > summary').click();
        const transfer = page.locator('#round-changes .transfer-prompt a');
        await transfer.waitFor();
        assert.equal(await transfer.getAttribute('href'), '/demo/#review/transfer');
        // The scenario is optional and should never replace the original, staged exercise.
        const scene = page.locator('#round-lead .scenario-start');
        const topics = page.locator('#workshop .workshop-topics');
        const answer = page.locator('#workshop textarea');
        await scene.click();
        await topics.selectOption('engineering-v1');
        await answer.fill('先验证接口调用的延迟，再决定是否加缓存。');
        await topics.selectOption('threshold-v1');
        assert.equal(await answer.inputValue(), '');
        await topics.selectOption('engineering-v1');
        assert.match(await answer.inputValue(), /加缓存/);
        await page.locator('#workshop button[type=submit]').click();
        const pair = page.locator('#workshop .workshop-pair');
        await pair.waitFor();
        assert.match(await pair.innerText(), /加缓存/);
        await page.locator('#workshop input[type=checkbox]').first().check();
        assert.match(await page.locator('.workshop-checks p').innerText(), /先补上/);
        await page.locator('#workshop-close').click();
        await scene.click();
        await topics.selectOption('engineering-v1');
        assert.match(await pair.innerText(), /加缓存/);
        await page.locator('#workshop-close').click();
        await page.locator('#round-lead .practice-history').click();
        assert.ok(await page.locator('.action-item textarea:focus').count());
        assert.equal(modelRequests, 0);
      }
      if (n === 2) {
        await snap('two');
        await page.locator('[data-view="growth-view"]').click();
        const scope = page.locator('#growth-population');
        await page.locator('#growth-scope:not(:empty)').waitFor();
        if (await scope.isVisible() && await scope.inputValue() === 'personal') {
          assert.ok(await page.locator('#local-changes').isHidden());
          await scope.selectOption('practice');
        }
        await page.locator('#local-changes [data-status="recurring"]').first().waitFor();
        assert.match(await page.locator('#selected-change').innerText(), /2 场、2 处/);
        await snap('growth2');
        await page.locator('#selected-change [data-source-question]').click();
        await page.locator('#home-practice textarea').waitFor();
        const exercise = page.locator('#home-practice .practice-count-inputs input');
        for (const denominator of ['3', '1']) {
          await exercise.first().fill('1');
          await exercise.last().fill(denominator);
          await page.locator('#home-practice .primary-button').click();
          const expected = denominator === '3' ? 'example_retry' : 'example_correct';
          await page.locator('#home-practice .practice-result [data-status=' + expected + ']').waitFor();
        }
        await page.keyboard.press('Escape');
        const after = await (await page.request.get(base + '/api/interviews/' + interview.id)).json();
        assert.deepEqual(after.interview.review.questions.map(q => q.attempts?.length || 0), [0,2,0,0,0]);
        const origin = page.locator('#selected-change .ac-after .ac-link');
        await origin.click();
        await page.waitForURL('**/#interview/' + interview.id);
        const original = page.locator('#review-content .question-item').nth(1);
        assert.match(await original.textContent(), /分子 1，分母 1/);
        await page.getByRole('button', {name:'返回刚才的两场对照'}).click();
        await page.waitForURL('**/#growth');
        await origin.waitFor();
        await page.waitForFunction(() => document.activeElement.matches('#selected-change .ac-after .ac-link'));
      }
    }
    assert.equal(modelRequests, 0);
    await page.locator('[data-view="growth-view"]').click();
    await page.locator('#local-changes [data-status="first_answer"]').first().waitFor();
    assert.equal(await page.locator('#change-choices button').count(), 2);
    assert.equal(await page.locator('#selected-change .ac-card').count(), 2);
    await page.locator('#selected-change .change-more > summary').click();
    assert.match(await page.locator('#selected-change .change-more').innerText(), /同一问题再次出现/);
    await page.locator('#selected-change .change-more > summary').click();
    await snap('growth3');
    await page.locator('#generate-growth').click();
    await page.waitForFunction(() => document.querySelector('#growth-state').textContent === '模型服务报错');
    assert.equal(modelRequests, 1);
    assert.match(await page.locator('#growth-error').innerText(), /仍可使用本地原话对照/);
    assert.equal(await page.locator('#selected-change .ac-card:visible').count(), 2);
    const scope = page.locator('#growth-population');
    if (await scope.isVisible()) {
      await scope.selectOption('personal');
      await page.locator('#growth-scope').filter({hasText:'个人面试'}).waitFor();
      assert.equal(await page.locator('#selected-change .ac-card').count(), 0);
      assert.equal(await page.locator('#growth-error').isVisible(), false);
      assert.ok(await page.locator('#generate-growth').isDisabled());
      await scope.selectOption('practice');
      await page.locator('#selected-change .ac-card').first().waitFor();
    }
    await fillCase('a-growth-r1');
    await page.waitForURL('**/#interview/' + ids[0]);
    await page.locator('#review-panel').waitFor();
    const saved = (await (await page.request.get(base + '/api/interviews')).json()).interviews
      .filter(row => ids.includes(row.id) || row.practice_case_id);
    assert.equal(saved.length, 3);
    assert.equal(new Set(saved.map(r => r.application_id)).size, 1);
    await page.locator('#brand-home').click();
    await page.locator('#workspace-home').waitFor();
    await snap('home');
    for (const id of ['support-r1', 'success-r1']) {
      await fillCase(id);
      await page.locator('#save-button.with-example').waitFor();
      assert.equal(await page.locator('#coach-mode').inputValue(), 'general');
      await page.locator('#coach-mode').selectOption('pm');
      assert.equal(await page.locator('#save-button').innerText(), '保存档案');
      await page.locator('#coach-mode').selectOption('general');
      await page.locator('#save-button.with-example').click();
      await page.locator('#review-panel').waitFor();
      assert.equal(await page.locator('#review-state').innerText(), '通用面试 · 合成示例');
      assert.equal(await page.locator('#review-content .question-item').count(), 2);
      assert.equal(await page.locator('#round-diagnosis .skill-score-grid').count(), 0);
      await page.locator('#round-lead .scenario-start').click();
      assert.match(await page.locator('#workshop-title').innerText(), id === 'support-r1' ? /排查异常/ : /影响范围/);
      await page.locator('#workshop-close').click();
      await page.locator('#brand-home').click();
      await page.locator('#workspace-home').waitFor();
    }
    assert.equal(modelRequests, 1);
    await page.locator('#home-new-interview').click();
    const draft = page.locator('#interview-form [name=transcript]');
    await draft.fill('先保留我的手记，再看示例。');
    await page.goto(base + '/demo/#case/b-growth-r1');
    await page.locator('#return-app').click();
    await page.locator('#case-fill:enabled').waitFor();
    assert.equal(await draft.inputValue(), '先保留我的手记，再看示例。');
    assert.equal(await page.locator('#case-select').inputValue(), 'b-growth-r1');
    assert.deepEqual(errors, []);
    console.log('Reviewed practice imports, local evidence, question return, and report failure fallback passed.');
  } catch (error) {
    await snap('problem');
    console.error('At', page.url(), errors, (await page.locator('body').innerText()).slice(0,400));
    throw error;
  } finally {
    await page.close();
  }
}

async function checkMaterialEditor() {
  const base = process.env.MATERIAL_TEST_URL;
  assert(base, 'Set MATERIAL_TEST_URL to a disposable workbench with an empty archive.');
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    const get = async path => (await page.request.get(base + path)).json();
    assert.equal((await get('/api/interviews')).interviews.length, 0, 'Use an empty test archive');
    for (const width of [1440, 600]) await checkWorkbenchNavigation(browser, base, width, false);
    const linked = await browser.newPage();
    await linked.goto(base + '/#new');
    await linked.locator('#workspace-back').click();
    await linked.locator('#workspace-home').waitFor();
    assert.equal(new URL(linked.url()).hash, '#review', 'Direct intake links return to the workbench');
    await linked.close();
    const demo = async () => (await page.request.post(base + '/api/interviews/demo', {data: {}})).json();
    const {interview} = await demo();
    for (const width of [1440, 600]) await checkWorkbenchNavigation(browser, base, width, true);
    const url = base + '/#interview/' + interview.id;
    const text = page.locator('textarea[name="transcript"]');
    const note = page.locator('textarea[name="personal_notes"]');
    const save = async () => {
      const result = page.waitForResponse(r => r.request().method() === 'PUT' && r.url().endsWith('/' + interview.id));
      await page.locator('#save-button').click();
      assert.equal((await result).status(), 200);
      await page.locator('#save-state.saved').waitFor();
      return (await get('/api/interviews/' + interview.id)).interview;
    };

    await page.goto(url);
    await page.locator('[data-review-pane="material"]').click();
    assert.equal(await text.inputValue(), interview.transcript);
    assert.equal(await note.inputValue(), interview.personal_notes);
    let record = await save();
    assert.equal(record.transcript, interview.transcript);
    assert.ok(!record.review_stale);
    await page.locator('.material-extras > summary').click();
    await page.locator('[name="outcome"]').selectOption('passed');
    record = await save();
    assert.equal(record.outcome, 'passed');
    assert.deepEqual(record.review.skill_diagnosis, interview.review.skill_diagnosis);
    assert.equal(record.personal_notes, interview.personal_notes);
    assert.ok(!record.review_stale);
    assert.equal((await demo()).interview.id, interview.id);
    assert.equal((await get('/api/interviews')).interviews.length, 1);

    // Two independent drafts, including a new interview without a server ID.
    const revised = interview.transcript + '\n这是旧档案的待核对内容。';
    await text.fill(revised);
    await page.locator('#new-interview').click();
    await page.locator('#interview-form [name="company"]').fill('草稿公司');
    await page.locator('#interview-form [name="role"]').fill('草稿岗位');
    await text.fill('这是刚粘贴的新一场面试材料。');
    await page.locator('#brand-home').click();
    await page.locator('#home-rounds .home-round').click();
    await text.waitFor();
    assert.equal(await text.inputValue(), revised);
    assert.equal((await get('/api/interviews/' + interview.id)).interview.transcript, interview.transcript);
    await page.reload();
    await page.waitForFunction(() => document.querySelector('#save-state').textContent === '有未保存修改');
    assert.equal(await text.inputValue(), revised);
    assert.ok((await save()).review_stale, 'A real transcript edit should invalidate the review');
    await page.locator('#brand-home').click();
    await page.getByRole('button', {name:'继续编辑', exact:true}).click();
    await text.waitFor();
    assert.equal(await text.inputValue(), '这是刚粘贴的新一场面试材料。');
    assert.equal(await page.locator('#interview-form [name="role"]').inputValue(), '草稿岗位');
    await page.reload();
    await page.waitForFunction(() => document.querySelector('[name="transcript"]').value.includes('刚粘贴'));
    assert.equal((await get('/api/interviews')).interviews.length, 1);
    const intake = await browser.newPage();
    await intake.goto(base + '/#research');
    await intake.locator('#research-view').waitFor();
    await intake.locator('#new-interview').click();
    await intake.locator('#interview-form [name="company"]').fill('仅用于动线测试的公司');
    await intake.locator('#interview-form [name="role"]').fill('产品岗');
    await intake.locator('#interview-form [name="transcript"]').fill('面试官：如何验证？\n候选人：比较实验组与对照组。');
    await intake.locator('#consent-check').check();
    let allowSave;
    const saveGate = new Promise(resolve => { allowSave = resolve; });
    let creates = 0;
    await intake.route(base + '/api/interviews', async route => {
      if (route.request().method() === 'POST') {
        creates++;
        await saveGate;
      }
      return route.continue();
    });
    await intake.route('**/api/interviews/*/review', route => route.fulfill({
      status:503, json:{ok:false, error:'浏览器回归测试，不调用模型'},
    }));
    const reviewRequest = intake.waitForRequest('**/api/interviews/*/review');
    await intake.locator('#save-button').click();
    await intake.locator('#review-button').click();
    allowSave();
    await intake.waitForURL('**/#interview/*');
    await intake.locator('#save-state.saved').waitFor();
    const generatedId = new URL((await reviewRequest).url()).pathname.split('/')[3];
    assert.equal(creates, 1);
    assert.equal(new URL(intake.url()).hash, '#interview/' + generatedId);
    assert.match(await intake.locator('#workspace-back').innerText(), /面经/);
    await intake.goBack();
    await intake.locator('#research-view').waitFor();
    assert.equal(new URL(intake.url()).hash, '#research', 'First save replaces the transient intake route');
    await intake.close();
    await checkPracticeImport(browser, base);
    const memo = await browser.newPage();
    await memo.goto(base + '/#new');
    await memo.locator('#interview-form [name="company"]').fill('面后回忆示例公司');
    await memo.locator('#interview-form [name="role"]').fill('练习专员');
    await memo.locator('#coach-mode').selectOption('general');
    await memo.locator('#after-notes > summary').click();
    await memo.locator('#note-questions').click();
    await memo.locator('#note-questions-panel textarea').first().fill('我事后才想起随机分组。');
    const rewrite = memo.locator('[name="note_rehearsal"]');
    await rewrite.fill('下一次先说明分组方法。');
    assert.equal(await memo.locator('#review-button').isVisible(), false);
    await memo.reload();
    await memo.locator('#note-questions-panel textarea').first().waitFor();
    assert.equal(await rewrite.inputValue(), '下一次先说明分组方法。');
    assert.equal(await memo.locator('#coach-mode').inputValue(), 'general');
    const created = memo.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/api/interviews'));
    await memo.locator('#save-button').click();
    const saved = (await (await created).json()).interview;
    assert.equal(saved.transcript, '');
    assert.equal(saved.coaching_mode, 'general');
    assert.equal(saved.review, null);
    assert.match(saved.personal_notes, /我事后才想起随机分组/);
    await memo.waitForURL('**/#interview/' + saved.id);
    await memo.reload();
    await rewrite.waitFor();
    assert.equal(await rewrite.inputValue(), saved.note_rehearsal);
    assert.equal(await memo.locator('#review-button').isVisible(), false);
    await memo.locator('[name="transcript"]').fill('面试官：如何验证？\n候选人：比较上线前后。\n【面后速记】\n改用对照组。');
    assert.equal(await memo.locator('[name="transcript"]').inputValue(), '面试官：如何验证？\n候选人：比较上线前后。');
    assert.match(await memo.locator('[name="personal_notes"]').inputValue(), /改用对照组/);
    assert.equal(await memo.locator('#review-button').isVisible(), true);
    await memo.close();
    console.log('Desktop and narrow-screen navigation, material saves, demo reuse, and draft recovery passed.');
  } finally {
    await browser.close();
  }
}

checkMaterialEditor().catch(error => { console.error(error); process.exitCode = 1; });
