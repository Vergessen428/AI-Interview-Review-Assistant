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
    console.log('Desktop and narrow-screen navigation, material saves, demo reuse, and draft recovery passed.');
  } finally {
    await browser.close();
  }
}

checkMaterialEditor().catch(error => { console.error(error); process.exitCode = 1; });
