// A reader for CLI schema 1. It never executes, navigates to or fetches paths.
const el = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
function tag(type, text = '', name = '') {
  const element = document.createElement(type);
  element.textContent = text;
  if (name) element.className = name;
  return element;
}
const params = new URLSearchParams(location.search);
let zh = params.has('lang') ? params.get('lang') === 'zh' : navigator.language.startsWith('zh');
const t = (en, cn) => zh ? cn : en;
const examples = all('[data-case]');
const snapshots = all('[data-snapshot]');
const translations = all('[data-zh]').map(e => [e, e.textContent]);
let name = Object.hasOwn(DATA.reports, params.get('case')) ? params.get('case') : 'shared';
let selected, local, report, groups, pageSize, filtered, generation = 0;
const fixes = {
  'missing': '把缺失的路径打进部署包，或修正引用该路径的链接。',
  'outside': '把依赖一同打包，再用相对链接指向部署目录中的副本。',
  'hardlink-outside': '把硬链接依赖的原始 TAR 成员一起解包，或在所选子目录中直接存放文件。',
  'absolute': '将依赖放进部署包，从链接所在的目录重新创建相对链接。',
  'case-mismatch': '路径大小写必须和包内名称完全一致。',
  'cycle': '把链中的一环改为指向实际的文件或目录，解除循环。',
  'not-directory': '这里需要一个目录。检查路径中间的文件名和末尾斜杠。',
  'hop-limit': '缩短链接链，最多展开 40 次。',
  'path-limit': '缩短目标路径或降低目录嵌套层级。',
  'backslash': '部署到 POSIX 环境时，用正斜杠分隔路径。',
};
const reasons = {
  'missing': ['Missing path', '路径缺失'], 'outside': ['Outside deployment', '超出部署目录'],
  'absolute': ['Absolute target', '绝对路径'], 'cycle': ['Link cycle', '链接循环'],
  'case-mismatch': ['Case mismatch', '大小写不一致'], 'not-directory': ['Not a directory', '不是目录'],
  'hop-limit': ['Too many links', '链接层数过多'], 'path-limit': ['Path too long', '路径过长'],
  'backslash': ['Backslash in target', '目标含反斜杠'],
  'hardlink-outside': ['Hard link needs an external TAR member', '硬链接依赖外部 TAR 成员'],
};
const reason = code => t(...reasons[code]);
const text = s => typeof s === 'string' && s.length <= 8192;
const count = n => Number.isSafeInteger(n) && n >= 0;
const visible = s => s.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/gu,
  c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));

function valid(r) {
  if (!r || r.schema !== 1) return false;
  if (r.status === 'error') return text(r.error) && !('findings' in r) && !('omitted' in r);
  if (!['ok','issues'].includes(r.status) || !['tar','tar.gz','tar.bz2','zip','directory'].includes(r.input)
    || ![r.entries,r.links,r.checked,r.issues,r.omitted].every(count) || r.issues > r.checked
    || (r.status === 'ok') !== (r.issues === 0) || !Array.isArray(r.findings)
    || r.issues !== r.findings.length + r.omitted) return false;
  return r.findings.every(f => f && Object.hasOwn(reasons, f.code) && typeof f.code === 'string'
    && text(f.path) && text(f.at) && (f.suggestion === null || text(f.suggestion))
    && Array.isArray(f.chain) && f.chain.length <= 40
    && f.chain.every(step => step && text(step.path) && text(step.target)));
}

function makeGroups(r) {
  const table = new Map();
  for (const f of r.findings || []) {
    const id = JSON.stringify([f.code, f.at]);
    if (!table.has(id)) table.set(id, { code: f.code, at: f.at, items: [] });
    table.get(id).items.push(f);
  }
  return [...table.values()].sort((a,b) => b.items.length - a.items.length);
}

function stats() {
  const failed = report.status === 'error';
  const none = !failed && !report.checked;
  const ok = report.status === 'ok' && !none;
  const source = name === 'local' ? t('Local report', '本地报告')
    : name === 'pnpm' ? 'pnpm v11.0.1' : name === 'pnpm-fixed' ? 'pnpm v11.1.0'
    : t('Example', '示例');
  const replay = name === 'pnpm' || name === 'pnpm-fixed';
  el('replay').hidden = !replay;
  if (replay) {
    for (const b of snapshots) b.setAttribute('aria-pressed', String(name === b.dataset.snapshot));
    el('fixed-links').hidden = name !== 'pnpm-fixed';
    el('release-note').textContent = name === 'pnpm'
      ? t('In this recorded scan, four links pointed back to the build machine. The CLI hides absolute targets. Select v11.1.0 to see what changed.',
          '这份实测报告里的 4 条链接指向构建机。命令行会隐藏绝对路径。选择 v11.1.0 查看修复结果。')
      : t('The same four names now point to files inside the archive. Both reports come from public release files. No pnpm code ran during the check.',
          '4 条链接名保持不变，目标都能在包内找到。两份报告均来自公开发行包，检查过程没有运行 pnpm。');
  }
  const headline = failed ? t('Scan incomplete', '扫描未完成')
    : none ? t('No paths checked', '未检查任何路径')
    : ok ? t('All checked paths resolved', '所有待查路径均可解析')
    : t(report.issues === 1 ? '1 failing path' : report.issues+' failing paths', report.issues+' 条路径解析失败');
  const caption = failed ? visible(report.error)
    : none ? t('Use --require to check an entry point.', '请用 --require 指定入口文件。')
    : t(report.checked+(report.checked === 1 ? ' path checked' : ' paths checked')+'  ·  '+
        report.links+(report.links === 1 ? ' symlink' : ' symlinks')+'  ·  '+
        report.entries+(report.entries === 1 ? ' entry' : ' entries'),
        '共检查 '+report.checked+' 条路径  ·  '+report.links+' 个符号链接  ·  '+report.entries+' 个条目');
  const result = tag('div', '', 'result'), labels = tag('div');
  labels.append(tag('strong', headline), tag('small', caption));
  const signal = tag('span', ok ? '✓' : none ? 'i' : '!', 'signal ' + (ok ? 'ok' : none ? 'empty' : ''));
  signal.setAttribute('aria-hidden','true');
  result.append(signal, labels);
  el('summary').replaceChildren(result, tag('small', source + (failed ? '' : '  /  ' + report.input)));
  const note = el('notice');
  note.hidden = !report.omitted && !ok && !none;
  if (report.omitted) note.textContent = t(
    report.omitted+' findings omitted from this report. Only saved findings are grouped. Rerun with a larger --limit.',
    '该报告省略了 '+report.omitted+' 项问题。下方只统计已保存的条目。请增大 --limit 后重新生成。');
  else if (ok || none) note.textContent = t(
    'A link check cannot verify every dependency. Require important files inside packages and test the deployed app.',
    '路径检查无法验证所有依赖。请用 --require 指定关键包内文件，并实际运行部署后的应用。');
  el('panes').hidden = !groups.length;
}

function showDetail(group) {
  const detail = el('detail');
  detail.replaceChildren();
  el('group-type').hidden = !group;
  if (!group) {
    detail.append(tag('p', t('Clear the search to see all paths.', '清空搜索即可查看全部路径。')));
    return;
  }
  el('group-type').textContent = group.code;
  const label = tag('label', t('Affected path', '受影响路径')+'  ·  '+group.items.length);
  label.htmlFor = 'affected';
  const pick = tag('select');
  pick.id = 'affected';
  const q = el('filter').value.trim().toLowerCase();
  const options = document.createDocumentFragment();
  for (const [i, item] of group.items.entries()) options.append(new Option(visible(item.path), String(i)));
  pick.append(options);
  if (q) pick.selectedIndex = Math.max(0, group.items.findIndex(item => item.path.toLowerCase().includes(q)));
  const chain = tag('ol');
  chain.id = 'chain';
  const fix = tag('div', '', 'fix');
  const draw = () => {
    const f = group.items[pick.selectedIndex];
    chain.replaceChildren();
    for (const step of f.chain) {
      const line = tag('li');
      line.append(tag('code', visible(step.path)), tag('small', '↳ '+visible(step.target)));
      chain.append(line);
    }
    const stop = tag('li');
    stop.append(tag('code', visible(f.at)), tag('small', reason(f.code)));
    chain.append(stop);
    fix.replaceChildren(tag('strong', t('Next check', '处理建议')),
      tag('p', t(DATA.fixes[f.code], fixes[f.code])));
    if (f.suggestion) {
      const spelling = tag('p', t('Packaged spelling  ', '包内写法  '));
      spelling.append(tag('code', visible(f.suggestion)));
      fix.append(spelling);
    }
  };
  pick.onchange = draw;
  detail.append(label, pick, chain, fix);
  draw();
}

function list() {
  const target = el('list');
  target.replaceChildren();
  el('more').hidden = filtered.length <= pageSize;
  el('total').textContent = filtered.length + ' / ' + groups.length;
  if (!filtered.length) target.append(tag('p', t('No matching groups.', '没有符合的分组。')));
  for (const group of filtered.slice(0,pageSize)) {
    const button = tag('button');
    const location = tag('div', visible(group.at), 'location');
    location.append(tag('span', group.items.length));
    button.append(location, tag('small', reason(group.code)));
    button.setAttribute('aria-pressed', String(selected === group));
    button.onclick = () => {
      selected = group;
      for (const b of target.children) b.setAttribute('aria-pressed', String(b === button));
      showDetail(selected);
    };
    target.append(button);
  }
  showDetail(selected);
}

function filter() {
  const q = el('filter').value.trim().toLowerCase();
  filtered = q ? groups.filter(g => [g.code, g.at, reason(g.code)].some(s => s.toLowerCase().includes(q))
    || g.items.some(f => f.path.toLowerCase().includes(q))) : groups;
  selected = filtered[0];
  pageSize = 50;
  list();
}
function display() {
  for (const button of examples) {
    button.hidden = button.dataset.case === 'local' && !local;
    button.setAttribute('aria-pressed', String((name === 'pnpm-fixed' ? 'pnpm' : name) === button.dataset.case));
  }
  report = name === 'local' ? local : DATA.reports[name];
  groups = makeGroups(report);
  el('filter').value = '';
  el('error').hidden = true;
  stats();
  filter();
}
function translate() {
  document.documentElement.lang = t('en','zh-CN');
  el('language').lang = t('zh-CN','en');
  el('language').textContent = t('中文','English');
  el('filter').placeholder = t('Filter by path or issue', '按路径或问题类型查找');
  el('filter').setAttribute('aria-label', el('filter').placeholder);
  el('examples').setAttribute('aria-label', t('Examples','示例'));
  for (const [node, en] of translations) node.textContent = t(en, node.dataset.zh);
}
function error(message) {
  el('error').textContent = message;
  el('error').hidden = false;
}
async function readReport(file, ticket) {
  // Windows WebKit can transiently lose a selected file with whole-second mtime.
  // Retry only the original File, never another selection or a failed JSON decode.
  const deadline = performance.now() + 500;
  for (let attempt = 1; ; attempt++) {
    try {
      return await file.arrayBuffer();
    } catch (err) {
      if (ticket !== generation || err?.name !== 'NotFoundError' || file.lastModified % 1000 !== 0
        || attempt >= 16 || performance.now() + 5 >= deadline) throw err;
      await new Promise(resolve => setTimeout(resolve, 5));
      if (ticket !== generation || performance.now() >= deadline) throw err;
    }
  }
}
async function openReport(file) {
  if (!file) return;
  const ticket = ++generation;
  if (file.size > 8 * 1024 * 1024) return error(t('Report exceeds 8 MiB. Reduce --limit.', '报告超过 8 MiB，请调小 --limit。'));
  try {
    const buffer = await readReport(file, ticket);
    if (ticket !== generation) return;
    // Windows PowerShell can redirect text to a BOM-prefixed UTF-16 file.
    const bytes = new Uint8Array(buffer);
    const encoding = bytes[0] === 255 && bytes[1] === 254 ? 'utf-16le'
      : bytes[0] === 254 && bytes[1] === 255 ? 'utf-16be' : 'utf-8';
    const data = JSON.parse(new TextDecoder(encoding, { fatal: true }).decode(bytes));
    if (!valid(data)) throw new Error();
    local = data;
    name = 'local';
    display();
  } catch {
    if (ticket === generation) error(t('Could not read a Packlink JSON report. The previous view is unchanged.',
      '无法读取 Packlink JSON 报告。下方仍是之前的结果。'));
  }
}
el('language').onclick = () => {
  zh = !zh;
  translate();
  stats();
  const index = el('affected')?.selectedIndex;
  list();
  if (index !== undefined && el('affected')) {
    el('affected').selectedIndex = index;
    el('affected').onchange();
  }
};
for (const button of examples) button.onclick = () => { generation++; name = button.dataset.case; display(); };
for (const button of snapshots) button.onclick = () => { generation++; name = button.dataset.snapshot; display(); };
for (const [path, target] of Object.entries(DATA.targets)) {
  el('targets').append(tag('dt', path), tag('dd', target));
}
el('filter').oninput = filter;
el('more').onclick = () => { pageSize += 50; list(); };
el('choose').onclick = () => el('file').click();
el('file').onchange = () => { openReport(el('file').files[0]); el('file').value = ''; };
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => { e.preventDefault(); openReport(e.dataTransfer?.files[0]); });
el('version').textContent = 'Packlink Check  /  '+DATA.version;
el('offline').hidden = location.protocol === 'file:';
translate();
display();
