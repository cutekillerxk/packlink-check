import assert from 'node:assert/strict';
import { mkdtemp, readFile, rmdir, unlink, utimes, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chromium, firefox, webkit } from 'playwright-core';

async function selectDiskReport(page, report) {
  const dir = await mkdtemp(join(tmpdir(), 'packlink-viewer-'));
  const path = join(dir, 'report.json');
  try {
    await writeFile(path, JSON.stringify({ ...report, issues: 1, omitted: 0,
      findings: [{ ...report.findings[0], at: 'disk-only' }] }));
    // Simulate an extracted ZIP member. A Playwright buffer skips the native file read.
    await utimes(path, 1700000000, 1700000000);
    const [picker] = await Promise.all([page.waitForEvent('filechooser'), page.click('#choose')]);
    await picker.setFiles(path);
    await page.locator('#chain li:last-child code', { hasText: 'disk-only' }).waitFor();
    assert.equal(await page.isVisible('#error'), false);
  } finally {
    await unlink(path);
    await rmdir(dir);
  }
}

async function checkRetries(page) {
  const results = await page.evaluate(async () => {
    const message = text => JSON.stringify({ schema: 1, status: 'error', error: text });
    const summary = () => document.getElementById('summary').textContent;
    const error = () => !document.getElementById('error').hidden;
    const make = (text, millis = 0) => new File([message(text)], 'report.json',
      { lastModified: 1700000000000 + millis });
    // Keep real event-loop turns but charge only simulated read time to the deadline.
    let now = 0;
    const saved = Object.getOwnPropertyDescriptor(performance, 'now');
    Object.defineProperty(performance, 'now', { configurable: true, value: () => now });
    async function run(failures, reason = 'NotFoundError', millis = 0, readTime = 0) {
      document.querySelector('[data-case="shared"]').click();
      const file = make('Recovered report', millis);
      const original = file.arrayBuffer;
      let attempts = 0, same = true, yielded = false, waited = true;
      setTimeout(() => { yielded = true; }, 0);
      file.arrayBuffer = async function() {
        same &&= this === file;
        if (attempts) waited &&= yielded;
        now += readTime;
        if (++attempts <= failures) throw new DOMException('read failed', reason);
        return original.call(this);
      };
      await openReport(file);
      return [attempts, error(), summary().includes('Recovered report'), same, waited];
    }
    try {
      const recovered = await run(3);
      const persistent = await run(20);
      const slow = await run(20, 'NotFoundError', 0, 180);
      const precise = await run(3, 'NotFoundError', 250);
      const other = await run(3, 'NotReadableError');

      // Selecting an example during the retry delay cancels the next attempt.
      const stale = make('Old report');
      let calls = 0;
      stale.arrayBuffer = async () => { calls++; throw new DOMException('', 'NotFoundError'); };
      const pending = openReport(stale);
      await Promise.resolve();
      document.querySelector('[data-case="portable"]').click();
      await pending;
      const cancelled = [calls, error(), document.querySelector('[data-case="portable"]').getAttribute('aria-pressed')];

      // A successful late read cannot replace a newer report either.
      let release;
      stale.arrayBuffer = () => new Promise(resolve => { release = resolve; });
      const old = openReport(stale);
      await openReport(make('New report'));
      release(new TextEncoder().encode(message('Old report')).buffer);
      await old;
      const latest = summary().includes('New report') && !error();
      return { recovered, persistent, slow, precise, other, cancelled, latest };
    } finally {
      if (saved) Object.defineProperty(performance, 'now', saved);
      else delete performance.now;
    }
  });
  const failed = n => [n, true, false, true, true];
  assert.deepEqual(results, {
    recovered: [4, false, true, true, true], persistent: failed(16), slow: failed(3),
    precise: failed(1), other: failed(1), cancelled: [1, false, 'true'], latest: true,
  });
}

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
  let readingDisk = false;
  page.on('request', r => { if (/^https?:/.test(r.url()) && !r.url().startsWith(target)) errors.push(r.url()); });
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => {
    // Windows WebKit also logs each failed native File read. Network requests are tracked separately.
    if (readingDisk && engine === 'webkit' && process.platform === 'win32' && m.text() === 'Failed to load resource') return;
    if (m.type() === 'error') errors.push(m.text().slice(0, 200));
  });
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
  await page.click('[data-case="pnpm"]');
  assert.ok(await page.isVisible('#replay'));
  assert.match(await page.innerText('#summary'), /778/);
  assert.equal(await page.innerText('#group-type'), 'absolute');
  assert.match(await page.innerText('#detail'), /<absolute>/);
  await page.click('[data-snapshot="pnpm-fixed"]');
  assert.equal(await page.isVisible('#panes'), false);
  assert.match(await page.innerText('#summary'), /546/);
  await page.click('#fixed-links summary');
  assert.equal(await page.locator('#targets dd').count(), 4);
  assert.match(await page.innerText('#targets'), /node-gyp\.js/);
  await page.click('[data-snapshot="pnpm"]');
  assert.ok(await page.isVisible('#panes'));
  await page.click('[data-case="portable"]');
  assert.equal(await page.isVisible('#replay'), false);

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
  readingDisk = true;
  await selectDiskReport(page, report);
  readingDisk = false;
  await checkRetries(page);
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
  console.log(engine + ' passed samples, grouping, search, omitted findings, invalid inputs, disk reads, retries and layout.');
} finally {
  await browser.close();
}
