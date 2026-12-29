import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium, firefox, webkit } from 'playwright-core';

const engine = process.env.TEST_BROWSER || 'chrome';
const browser = await ({ chrome: chromium, firefox, webkit })[engine].launch(
  engine === 'chrome' ? { channel: 'chrome' } : {}
);
const target = new URL(process.argv[2] && process.argv[2] !== '--screenshots' ? process.argv[2] :
  '../dist/site/index.html', import.meta.url).href;
const capture = process.argv.includes('--screenshots');
try {
  const context = await browser.newContext({ locale: 'en-US', offline: target.startsWith('file:'),
    viewport: { width: 1320, height: 930 } });
  const page = await context.newPage();
  const errors = [];
  page.on('request', r => { if (/^https?:/.test(r.url()) && !r.url().startsWith(target)) errors.push(r.url()); });
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)); });
  await page.goto(target);
  assert.match(await page.innerText('#summary'), /5 failing paths/);
  assert.equal(await page.locator('#list button').count(), 2);
  assert.equal(await page.locator('#affected option').count(), 4);
  assert.equal(await page.locator('#chain li').count(), 3);
  assert.equal(await page.innerText('#chain li:last-child code'), 'vendor/shared');
  if (capture) await page.screenshot({ path: new URL('../docs/viewer.png', import.meta.url).pathname
    .replace(/^\/([A-Za-z]:)/, '$1'), fullPage: true });
  await page.selectOption('#affected', '3');
  assert.equal(await page.innerText('#chain li:first-child code'), 'worker/common');
  await page.click('#language');
  assert.equal(await page.innerText('#chain li:first-child code'), 'worker/common');
  assert.match(await page.innerText('#summary'), /5 条路径/);
  await page.locator('#list button').last().click();
  assert.match(await page.innerText('.fix'), /vendor\/Logger/);
  await page.fill('#filter', 'nowhere');
  assert.equal(await page.locator('#list button').count(), 0);
  await page.fill('#filter', 'api/common');
  assert.equal(await page.locator('#list button').count(), 1);
  await page.fill('#filter', 'worker/common');
  assert.equal(await page.innerText('#chain li:first-child code'), 'worker/common');
  await page.click('[data-case="outside"]');
  assert.equal(await page.innerText('#group-type'), 'outside');
  await page.click('[data-case="omitted"]');
  assert.equal(await page.innerText('#group-type'), 'missing');
  await page.click('[data-case="portable"]');
  assert.equal(await page.isVisible('#panes'), false);

  const report = {
    schema: 1, status: 'issues', input: 'zip', entries: 91, links: 90,
    checked: 90, issues: 90, omitted: 1,
    findings: Array.from({ length: 89 }, (_, n) => ({
      code: 'missing', path: 'link' + n, at: 'app/' + n + '/<b>local</b>\\x',
      suggestion: null, chain: [{ path: 'link' + n, target: 'missing' }],
    })),
  };
  async function load(value) {
    await page.setInputFiles('#file', { name: 'test.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(value)) });
  }
  await load(report);
  await page.locator('#notice', { hasText: '省略' }).waitFor();
  assert.equal(await page.locator('#list button').count(), 50);
  assert.equal(await page.locator('#list b').count(), 0);
  await page.click('#more');
  assert.equal(await page.locator('#list button').count(), 89);
  await load({ ...report, status: 'ok' });
  await page.locator('#error').waitFor();
  assert.equal(await page.locator('#list button').count(), 89);
  await load({ schema: 1, status: 'error', error: 'Cannot read the archive.' });
  await page.locator('#summary', { hasText: '扫描未完成' }).waitFor();
  await page.setInputFiles('#file', { name: 'redirect.json', mimeType: 'application/json',
    buffer: Buffer.from('\ufeff' + JSON.stringify(report), 'utf16le') });
  await page.locator('#notice', { hasText: '省略' }).waitFor();
  await load({ ...report, status: 'ok', issues: 0, omitted: 0, findings: [], links: 0, checked: 0 });
  await page.locator('#summary', { hasText: '未检查任何路径' }).waitFor();
  await page.click('[data-case="shared"]');
  for (const width of [320, 390, 720, 768, 1024, 1400]) {
    await page.setViewportSize({ width, height: 900 });
    for (let i = 0; i < 2; i++) {
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'overflow at ' + width);
      await page.click('#language');
    }
  }
  if (!target.startsWith('file:')) {
    const [copy] = await Promise.all([page.waitForEvent('download'), page.click('#offline')]);
    assert.deepEqual(await readFile(await copy.path()), await readFile(new URL('../dist/site/index.html',import.meta.url)));
  }
  assert.deepEqual(errors, []);
  console.log(engine + ' passed four samples, grouping, search, omitted findings, invalid inputs and responsive layout.');
} finally {
  await browser.close();
}
