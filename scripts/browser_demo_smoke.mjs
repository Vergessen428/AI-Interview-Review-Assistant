// Exercise what a visitor actually sees. The same interactions must work
// without the Python app, without credentials and with HTTP fully disabled.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdir, readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import path from 'node:path';

const {chromium} = createRequire(import.meta.url)('playwright');
const base = process.env.STATIC_DEMO_URL || 'http://127.0.0.1:8766/';
const out = process.env.ARTIFACTS || 'artifacts';
await mkdir(out, {recursive:true});
const standalone = path.resolve(out, 'Interview-Coach.html');
execFileSync('python3', ['-B', 'scripts/bundle_static_demo.py', standalone, '--kit']);
const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH});
const errors = [];
const badRequests = [];

async function visit(url, width, height) {
  const offline = url.startsWith('file:');
  const page = await browser.newPage({viewport:{width,height}, offline});
  page.setDefaultTimeout(6000);
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', event => { if (event.type() === 'error') errors.push(event.text()); });
  page.on('response', response => {
    // A recently edited asset may be revalidated on the reload below.
    if (!response.ok() && response.status() !== 304) errors.push(response.status() + ' ' + response.url());
  });
  page.on('request', request => {
    const target = new URL(request.url());
    if (['file:', 'data:'].includes(target.protocol)) return;
    if (offline || target.origin !== new URL(url).origin || request.method() !== 'GET' ||
        target.pathname.startsWith('/api/') || ['xhr','fetch'].includes(request.resourceType())) {
      badRequests.push(request.url());
    }
  });
  await page.goto(url);
  await page.locator('.decision-pair article').first().waitFor();
  assert.equal(await page.locator('#return-app').isVisible(), false, 'Standalone demos must not offer a workbench');
  return page;
}

const shot = (page, name, fullPage=false) => page.screenshot({path:path.join(out,name+'.png'), fullPage});
const visible = (page, selector, text) => page.locator(selector).filter({hasText:text}).first().waitFor();
async function fits(page) {
  const layout = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
  assert.ok(layout[0] <= layout[1], page.url() + ' overflow ' + layout);
}
async function choicesInView(page) {
  // Click auto-scrolls an obscured element. Check what a person sees *before* that happens.
  const positions = await page.locator('#attempt .choices').evaluate(el => {
    const box = el.getBoundingClientRect();
    const modal = el.closest('dialog');
    return [modal.querySelector('header').getBoundingClientRect().bottom, box.top, box.bottom,
      modal.getBoundingClientRect().bottom];
  });
  const [header,top,bottom,end] = positions;
  assert.ok(header <= top && bottom <= end, 'Retry choices obscured: ' + positions.join(', '));
  assert.ok(await page.locator('.choices input:focus').count());
}
async function verifyCoach(page) {
  assert.equal(await page.locator('.nav a').count(),4);
  assert.equal(await page.locator('.brand b').textContent(), '面试教练');
  assert.equal(await page.locator('.decision-pair article').count(),2);
  await visible(page, '.decision-pair', '欢迎券推迟一周');
  await visible(page, '.decision-pair', '把重做排序移出了');
  const cards = page.locator('.decision-pair article');
  for (let i=0; i<2; i++) {
    const excerpt = await cards.nth(i).locator('blockquote p').innerText();
    await cards.nth(i).locator('[data-exchange]').click();
    await visible(page, '#modal .cited',excerpt);
    assert.equal(await page.locator('#modal .turn').count(),4);
    await page.keyboard.press('Escape');
  }
  await page.locator('#decision-proof').click();
  await visible(page,'#modal .cited','八家原先导入失败的店');
  await page.keyboard.press('Escape');
  await fits(page);
  await page.locator('a[href="#review/coach"]').click();
  const role = name => page.locator('[data-drill=' + name + ']');
  const reply = page.locator('#reply');
  const submit = page.locator('#drill [type=submit]');
  assert.equal(await page.locator('.drill-options button').count(),3);
  assert.equal(await page.locator('.nav [aria-current=page]').getAttribute('data-view'), 'review');
  await visible(page,'#practice-prompt','签新店');
  await reply.fill(' ');
  await submit.click();
  assert.ok(!(await reply.evaluate(el => el.checkValidity())));
  await page.locator('#weak-answer').click();
  const initial = await reply.inputValue();
  await submit.click();
  await visible(page,'.coach-probe', '去哪三家');
  await page.locator('.coach-check input').first().check();
  await visible(page,'.coach-probe', '当天就能完成审核');
  await page.locator('#example summary').click();
  await visible(page,'#example', '上架卡住');
  await visible(page,'#example', '听不出');
  await fits(page);
  await page.locator('#revise').click();
  await visible(page,'.coach-probe','当天就能完成审核');
  assert.equal(await reply.inputValue(),initial);
  const next = '明天先帮上架卡住的三家店，新签审核至少一周。';
  await reply.fill(next);
  await role('delivery').click();
  await visible(page,'#practice-prompt','周五');
  assert.equal(await reply.inputValue(),'');
  const draft = '推迟项目交付，保留旧系统写入。';
  await reply.fill(draft);
  await role('engineering').click();
  await visible(page,'#practice-prompt','加缓存');
  assert.equal(await reply.inputValue(),'');
  const raw = '<b>先改批量读取</b>，避免数据不一致。';
  await reply.fill(raw);
  await submit.click();
  await visible(page,'.coach-quote', raw);
  assert.equal(await page.locator('.coach-quote b').count(),0);
  for (const checkbox of await page.locator('.coach-check input').all()) await checkbox.check();
  await visible(page,'.coach-probe','延迟反而升高');
  await page.locator('#back').click();
  await page.locator('.decision-pair').waitFor();
  await page.locator('a[href="#review/coach"]').click();
  await visible(page,'.coach-probe','延迟反而升高');
  await role('delivery').click();
  assert.equal(await reply.inputValue(),draft);
  await role('operations').click();
  assert.equal(await reply.inputValue(),next);
  await submit.click();
  assert.equal(await page.locator('.coach-check :checked').count(),0);
  await page.locator('.prior-attempt summary').click();
  await visible(page,'.prior-attempt', initial);
  await visible(page,'.coach-prompt > .coach-quote',next);
  await page.locator('#revise').click();
  await page.locator('#cancel-revision').click();
  await visible(page,'.coach-prompt > .coach-quote',next);
  await fits(page);
  if (page.viewportSize().width === 1440) await shot(page,'coach-revision');
  page.once('dialog', d => d.accept());
  await page.locator('#clear-coach').click();
  assert.equal(await reply.inputValue(),'');
  await role('delivery').click();
  assert.equal(await reply.inputValue(),draft);
  await page.reload();
  await role('delivery').click();
  assert.equal(await reply.inputValue(),'');
  await page.locator('#back').click();
  await page.locator('.decision-pair').waitFor();
  await page.locator('a[href="#review/opening"]').click();
  await page.locator('#comparison .ac-before').waitFor();
}


async function compareAndPractice(page) {
  assert.equal(await page.locator('.nav a:visible').count(), 4);
  assert.equal(await page.locator('.job').count(), 3);
  assert.equal(await page.locator('#round-list a').count(), 5);
  assert.equal(await page.locator('.job').first().locator('a').count(), 3);
  await visible(page, '.ac-before .is-key', '补答 · 第 4 行');
  await visible(page, '.ac-after .is-key', '首答 · 第 2 行');
  await page.locator('.ac-before .ac-link').click();
  await visible(page, '#modal .cited', '随机分组');
  assert.equal(await page.locator('#modal .turn').count(),4);
  await page.locator('#modal a.primary').click();
  await visible(page, '#page-title', '一面');
  await page.locator('#back').click();
  await page.locator('#lesson a').click();
  await visible(page, '.ac-question', '2 场、2 处');
  await page.locator('#try').click();
  await page.locator('.choices label').first().click();
  await page.locator('#attempt [type=submit]').click();
  await visible(page, '#feedback.retry', '分母应为 1');
  await page.locator('#visit-slider').press('End');
  await visible(page, '#per-view', '10%');
  await visible(page, '.counterexample strong', '100%');
  await page.locator('#retry').click();
  await choicesInView(page);
  await page.locator('.choices label').nth(1).click();
  await page.locator('#attempt [type=submit]').click();
  await visible(page, '#feedback.right', '同一人重复访问只计一次');
  await page.locator('#feedback a').click();
  await visible(page, '.ac-after .is-key', '去重用户数');
  await page.locator('#try').click();
  await page.locator('#attempt textarea').fill('保留原分组，送达另算。');
  await page.locator('#attempt [type=submit]').click();
  await visible(page, '#feedback', '补答 · 第 6 行');
  await visible(page, '#feedback a[href="#review/transfer"]', '换个条件再答');
  await page.keyboard.press('Escape');
  await page.locator('#back').click();
  await page.locator('#try').click();
  await visible(page, '#feedback.right', '按用户算');
  await page.locator('#close').click();
  await page.reload();
  await page.locator('#try').click();
  assert.equal(await page.locator('#attempt :checked').count(),0);
  await page.keyboard.press('Escape');
  await fits(page);
}

async function verifyTransfer(page) {
  await page.locator('.transfer-link').click();
  await visible(page, '#page-title', '换个条件再答');
  assert.equal(await page.locator('.nav [aria-current=page]').getAttribute('data-view'), 'review');
  assert.equal(await page.locator('.transfer-results').count(), 0);
  assert.ok(await page.locator('#transfer-slider').isHidden());
  await page.locator('[data-denominator=visitors]').click();
  await visible(page, '#transfer-result', '只看访客');
  await visible(page, '#visitors-difference', '−10 个百分点');
  await visible(page, '#assigned-difference', '+2 个百分点');
  await visible(page, '#visitors-calculation', '15%');
  await visible(page, '#visitors-calculation', '25%');
  await visible(page, '#assigned-calculation', '12%');
  await visible(page, '#assigned-calculation', '10%');
  await fits(page);
  await page.locator('#transfer-slider').fill('480');
  assert.equal(await page.locator('#visitors-difference').innerText(), '0 个百分点');
  await visible(page, '#assigned-difference', '+2 个百分点');
  await page.locator('.story-foot .text-link').click();
  await visible(page, '#page-title', '业务三面');
  await visible(page, '.answer .turn.candidate', '第一次打开');
  await page.locator('#back').click();
  await visible(page, '#reminder-visitors', '480');
  await page.locator('#transfer-retry').click();
  assert.ok(await page.locator('[data-denominator=visitors]:focus').count());
  await visible(page, '#reminder-visitors', '800');
  await page.locator('[data-denominator=assigned]').click();
  await visible(page, '#transfer-result', '保留最初分组');
  await fits(page);
  if (page.viewportSize().width === 1440) await shot(page, 'changed-condition');
  await page.reload();
  await page.locator('[data-denominator=assigned]').waitFor();
  assert.equal(await page.locator('.transfer-results').count(), 0);
  assert.equal(await page.locator('#round-list a').count(), 5);
}

async function verifyCasebook(page) {
  const primary = page.locator('#round-list a');
  for (let i = 0; i < 5; i++) {
    await primary.nth(i).click();
    assert.equal(await page.locator('.question-list a').count(), 5);
    for (let q=0; q<5; q++) {
      await page.locator('.question-list a').nth(q).click();
      await visible(page, '.answer .eyeline', '第 ' + (q+1) + ' 题');
      const line = await page.locator('.answer .cited p').textContent();
      await page.locator('.assessment .source').click();
      await visible(page, '#modal .target', line);
      await page.locator('#close').click();
    }
    await page.locator('.tabs a').last().click();
    assert.equal(await page.locator('.skill-choice').count(), 6);
    assert.equal(await page.locator('.jd .source').count(),2);
    for (let k=0; k<6; k++) {
      await page.locator('.skill-choice').nth(k).click();
      const current = page.locator('.skill-score:visible');
      assert.ok(await current.locator('.dimension-row').count() > 0);
      assert.equal(await current.locator('.dimension-row .source').count(), await current.locator('.dimension-row').count());
    }
    await fits(page);
  }
  await primary.nth(1).click();
  const list = page.locator('.question-list a');
  await list.nth(1).click();
  await page.locator('#try').click();
  await page.locator('#attempt textarea').fill('只属于二面的第二题');
  await page.keyboard.press('Escape');
  await list.nth(0).click();
  await page.locator('#try').click();
  assert.equal(await page.locator('#attempt textarea').inputValue(), '');
  await page.keyboard.press('Escape');
  await list.nth(1).click();
  await page.locator('#try').click();
  assert.equal(await page.locator('#attempt textarea').inputValue(), '只属于二面的第二题');
  await page.keyboard.press('Escape');
  await page.locator('.tabs a').last().click();
  await visible(page, '.skill-score:visible', '总浏览量');
  await shot(page, 'score-evidence');
  await page.locator('#full-text').click();
  const download = page.waitForEvent('download');
  await page.locator('#modal a[download]').click();
  const downloaded = await readFile(await (await download).path(),'utf8');
  assert.equal(downloaded, (await readFile('app/web/cases/a-growth-r2.txt','utf8')).trim());
  await page.keyboard.press('Escape');
}

async function verifyGrowth(page) {
  await page.locator('[data-view=growth]').click();
  const periods = page.locator('.periods a');
  await periods.first().click();
  await visible(page, '#observations .eyeline', '反复出现 · 2 场、2 处');
  assert.equal(await page.locator('#observations a[href="#review/transfer"]').count(), 0);
  assert.equal(await page.locator('#content [data-round=a-growth-r3]').count(),0);
  assert.doesNotMatch(await page.locator('#observations').innerText(), /每组都用七天|11\.15/);
  await shot(page, 'growth-before');
  await periods.nth(1).click();
  await visible(page, '#observations .eyeline', '此前同一问题');
  await visible(page, '#observations a[href="#review/transfer"]', '换个条件再答');
  assert.equal(await page.locator('#observations [data-status=first_answer]').count(), 2);
  assert.equal(await page.locator('.boundary').count(),0);
  const after = await page.locator('#observations').innerText();
  await periods.last().click();
  assert.equal(await page.locator('#observations').innerText(),after);
  assert.equal(await page.locator('.boundary .row-links a').count(),2);
  await visible(page, '.boundary', '次日留存');
  await page.locator('#show-task-source').click();
  await visible(page, '#modal .cited', '补答 · 第 11 行');
  await page.keyboard.press('Escape');
  await page.locator('#try').click();
  await page.locator('#attempt textarea').fill('先比较可比的试点人群，再按退订损失区间判断。');
  await page.locator('#attempt [type=submit]').click();
  await visible(page, '#feedback', '补答 · 第 11 行');
  await page.keyboard.press('Escape');
  await page.locator('.boundary a').last().click();
  await visible(page,'.answer h2','次日留存');
  await page.locator('#back').click();
  await page.locator('.boundary').waitFor();
  await fits(page);
}

async function verifyAdjacentTabs(page) {
  await page.locator('[data-view=resume]').click();
  await page.locator('[data-claim=hypothesis]').click();
  await visible(page, '#resume-feedback', '假设');
  assert.equal(await page.locator('.resume-draft').isVisible(), false);
  await page.locator('[data-claim=evidence]').click();
  await visible(page, '.resume-draft', '运营');
  await page.locator('#open-scenario').click();
  await visible(page,'#modal .target','面试官');
  await page.keyboard.press('Escape');
  await page.locator('[data-view=research]').click();
  await visible(page,'#search-meta','site:xiaohongshu.com');
  await page.locator('#discover-button').click();
  assert.equal(await page.locator('#agent-trace').isVisible(),false);
  await page.locator('#agent-button').click();
  await visible(page, '#agent-trace', '停止收录');
  await visible(page, '.flag', '待确认');
  await visible(page, '.research-screening', '未知');
}

async function verifyNotes(page) {
  await page.locator('#about').click();
  await page.locator('#modal a[href="#materials"]').click();
  const transcript = page.locator('[name=transcript]');
  const notes = page.locator('[name=personal_notes]');
  const original = await transcript.inputValue();
  const initialNotes = await notes.inputValue();
  await page.locator('#review-button').click();
  await visible(page, '#notes-result', '还需 1 场');
  await page.locator('[data-skill=execution_collaboration]').click();
  await visible(page, '.skill-score:visible','缺少双方确认范围的过程');
  await page.locator('.skill-score:visible .source').first().click();
  await visible(page,'#modal .target','运营想多做活动入口');
  await page.keyboard.press('Escape');
  const before = await page.locator('#notes-result').innerText();
  await notes.fill('面后才想到要看访问人数。');
  await page.locator('#note-questions').click();
  assert.equal(await page.locator('#note-questions-panel .note-question').count(), 3);
  await page.locator('[data-note="1"]').fill('示例联系 test@example.org');
  await visible(page, '#sensitive-warning', '邮箱');
  await page.locator('#collect').click();
  const combined = await notes.inputValue();
  assert.match(combined, /^面后才想到要看访问人数。\n\n哪项取舍.*\n示例联系 test@example.org$/);
  assert.equal(await page.locator('[data-note="1"]').inputValue(), '');
  assert.equal(await transcript.inputValue(), original);
  await visible(page, '#sensitive-warning', '邮箱');
  assert.ok(await page.locator('#review-button').isEnabled());
  assert.ok(await page.locator('#notes-result').isVisible());
  assert.equal(await page.locator('#notes-result').innerText(), before);
  await page.locator('.skill-score:visible .source').first().click();
  assert.ok(!(await page.locator('#modal').innerText()).includes('test@example.org'));
  await page.keyboard.press('Escape');
  await page.locator('[data-view=research]').click();
  await page.locator('#back').click();
  assert.equal(await notes.inputValue(), combined);
  await transcript.fill('');
  await visible(page, '#review-button', '速记不评分');
  assert.ok(await page.locator('#review-button').isDisabled());
  await transcript.fill(original + '\n【面后速记】\n要补问口径');
  assert.equal(await transcript.inputValue(), original);
  assert.equal(await notes.inputValue(), combined + '\n\n要补问口径');
  page.once('dialog', dialog => dialog.accept());
  await page.locator('#reset-note').click();
  assert.equal(await notes.inputValue(), initialNotes);
  assert.ok(await page.locator('#sensitive-warning').isHidden());
  assert.ok(await page.locator('#review-button').isEnabled());
  await page.locator('#review-button').click();
  await page.locator('#transcript-file').setInputFiles({
    name:'transcript.txt', mimeType:'text/plain', buffer:Buffer.from('我的合成练习内容\n【面后速记】\n下一次练习')
  });
  await page.waitForFunction(() => document.querySelector('textarea[name=transcript]').value === '我的合成练习内容');
  assert.ok((await notes.inputValue()).endsWith('下一次练习'));
  assert.ok(await page.locator('#review-button').isDisabled());
  assert.ok(await page.locator('#notes-result').isHidden());
  await fits(page);
}

try {
  const desktop = await visit(base,1440,950);
  await shot(desktop,'static-demo-desktop',true);
  await verifyCoach(desktop);
  await compareAndPractice(desktop);
  await verifyTransfer(desktop);
  await verifyCasebook(desktop);
  await verifyGrowth(desktop);
  await verifyAdjacentTabs(desktop);
  await verifyNotes(desktop);
  await desktop.close();

  const file = await visit(pathToFileURL(standalone).href,1280,720);
  await verifyCoach(file);
  assert.ok(await file.locator('#lesson .primary').evaluate(el => el.getBoundingClientRect().bottom <= innerHeight));
  await compareAndPractice(file);
  await verifyTransfer(file);
  await verifyNotes(file);
  await file.goto(pathToFileURL(standalone).href+'#review/coach');
  await file.reload();
  await visible(file,'#practice-prompt','签新店');
  await file.locator('#back').click();
  await file.locator('.decision-pair').waitFor();
  await file.close();

  const mobile = await visit(base,390,844);
  await shot(mobile,'static-demo-mobile',true);
  await verifyCoach(mobile);
  await mobile.locator('#lesson a').click();
  await mobile.locator('#try').click();
  await mobile.locator('.choices label').first().click();
  await mobile.locator('#attempt [type=submit]').click();
  await mobile.locator('#retry').click();
  await choicesInView(mobile);
  await mobile.locator('#reset-attempt').click();
  await choicesInView(mobile);
  await mobile.keyboard.press('Escape');
  await verifyTransfer(mobile);
  for (const width of [390,320,768,1024]) {
    await mobile.setViewportSize({width,height:844});
    await mobile.locator('.brand').click();
    await fits(mobile);
    await mobile.locator('a[href="#review/coach"]').click();
    await fits(mobile);
    await mobile.locator('[data-drill=engineering]').click();
    await fits(mobile);
    if (width <= 900) await mobile.locator('#archive-toggle').click();
    await mobile.locator('#round-list [data-round=a-growth-r2]').click();
    await fits(mobile);
    await mobile.locator('.tabs a').last().click();
    await fits(mobile);
    for (const tab of ['growth','research','resume']) {
      await mobile.locator('[data-view=' + tab + ']').click();
      await fits(mobile);
    }
    if (width === 320) await verifyNotes(mobile);
  }
  await mobile.close();
  assert.deepEqual(badRequests, []);
  assert.deepEqual(errors, []);
  console.log('Cross-company review, three role drills, five cases, 25 questions, 30 skill panels, three report cutoffs, practice, notes and offline navigation passed.');
} catch (error) {
  for (const context of browser.contexts()) for (const page of context.pages()) {
    console.error('Page:', page.url(), errors, badRequests);
    await shot(page,'failure').catch(()=>{});
  }
  throw error;
} finally {
  await browser.close();
}
