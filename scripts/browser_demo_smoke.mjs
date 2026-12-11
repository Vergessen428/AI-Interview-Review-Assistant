import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";

const baseUrl = process.env.STATIC_DEMO_URL || "http://127.0.0.1:8766/";
const browser = await chromium.launch({ headless: true });
const checks = {};

async function mustContain(page, selector, value) {
  // A visible panel may still show the previous request while the new data loads.
  await page.locator(selector).filter({ hasText: value }).waitFor({ state: "visible" });
}

try {
  await mkdir("artifacts", { recursive: true });
  const desktop = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await desktop.goto(baseUrl, { waitUntil: "networkidle" });
  await desktop.locator("#load-demo").click();
  await mustContain(desktop, "body", "产品判断");
  await mustContain(desktop, "body", "业务与岗位理解");
  const expectedScore = await desktop.evaluate(() => window.AUTUMN_SAMPLE_REVIEW.interview.review.score_summary.coach_score);
  await mustContain(desktop, ".score-summary", `${expectedScore}/100`);
  const execution = desktop.locator(".skill-score").filter({ has: desktop.getByText("推进与协作", { exact: true }) });
  await execution.locator(".score-basis > summary").click();
  const tradeoff = execution.locator(".dimension-row").filter({ hasText: "资源取舍" });
  await tradeoff.locator(".score-source > summary").click();
  await mustContain(desktop, ".score-source[open] p", "运营想多做活动入口、开发觉得时间不够");
  await mustContain(desktop, ".dimension-row", "缺少双方确认范围的过程");
  checks.review = true;

  await desktop.locator('[data-view="growth-view"]').click();
  await mustContain(desktop, '#growth-empty', '还需 1 场');
  const reportStatus = await desktop.evaluate(async () => {
    const response = await fetch('/api/growth-report', {method:'POST'});
    return [response.status, (await response.json()).code];
  });
  if (reportStatus.join() !== '400,insufficient_reviews') throw Error('Single-round report gate failed');
  await desktop.locator('#memory-summary .memory-source').click();
  await mustContain(desktop, '#review-content', '推进与协作');
  checks.growthSources = true;

  await desktop.locator('[data-view="research-view"]').click();
  await desktop.locator("#discover-platform").selectOption("xiaohongshu");
  await desktop.locator("#discover-company").fill("示例科技");
  await desktop.locator("#discover-topic").fill("指标与项目深挖");
  await desktop.locator("#discover-button").click();
  await desktop.locator("#search-meta").waitFor({ state: "visible" });
  await mustContain(desktop, "#search-meta", "site:xiaohongshu.com");
  await mustContain(desktop, "#discovery-results", "manual_check_required");
  checks.xiaohongshuPreview = true;

  await desktop.locator("#agent-button").click();
  await desktop.locator("#agent-trace").waitFor({ state: "visible" });
  await mustContain(desktop, "#agent-trace", "不联网");
  checks.agentTrace = true;

  await desktop.locator('[data-view="review-view"]').click();
  await desktop.locator("#note-questions").click();
  await desktop.locator("#note-questions-panel .note-question").first().waitFor({ state: "visible" });
  const questionCount = await desktop.locator("#note-questions-panel .note-question").count();
  if (questionCount < 1) throw new Error("JD-to-question handoff produced no questions");
  await mustContain(desktop, "#note-questions-panel", "公开线索");
  await desktop.locator("#review-button").click();
  await mustContain(desktop, "#toast", "静态 Demo");
  checks.jdQuestionHandoff = questionCount;
  checks.readOnlyWrite = true;
  await desktop.screenshot({ path: "artifacts/static-demo-desktop.png", fullPage: true });

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await mobile.goto(baseUrl, { waitUntil: "networkidle" });
  const layout = await mobile.evaluate(() => {
    const overflow = document.body.scrollWidth > window.innerWidth + 1;
    const overflowingText = [...document.querySelectorAll("button,h1,h2,h3,h4,p,strong,span")]
      .filter((element) => {
        const rect = element.getBoundingClientRect();
        return rect.width > 0 && rect.right > window.innerWidth + 1;
      }).length;
    return { viewport: window.innerWidth, bodyWidth: document.body.scrollWidth, overflow, overflowingText };
  });
  if (layout.overflow || layout.overflowingText) {
    throw new Error(`mobile overflow: ${JSON.stringify(layout)}`);
  }
  checks.mobile = layout;
  await mobile.screenshot({ path: "artifacts/static-demo-mobile.png", fullPage: true });

  console.log(JSON.stringify({ ok: true, checks }));
} finally {
  await browser.close();
}
