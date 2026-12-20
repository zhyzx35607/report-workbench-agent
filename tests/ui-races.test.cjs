// Run with: node --test tests/ui-races.test.cjs
// Execute the shipped UI in a small DOM harness; fetch resolution is controlled.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../report_workbench/static/app.js'), 'utf8');
const indexSource = fs.readFileSync(path.join(__dirname, '../report_workbench/static/index.html'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const report = (id, title = `Report ${id}`, status = 'completed') => ({
  id, title, status, mode: 'rules', progress: 100, stage: status,
  sources: [], trace: [], created_at: '2026-11-06T00:00:00Z',
});
const citationsClear = {
  ok: true, citation_count: 0,
  missing_references: [], invalid_citations: [], unused_sources: [],
};

async function harness({ missingElements = [] } = {}) {
  const elements = new Map(), pending = [], requests = [], downloads = [], downloadBlobs = [], prints = [], streams = [], timers = [], chartTimers = [];
  const clipboardWrites = [], legacyClipboardWrites = [];
  let clipboardWrite = async text => clipboardWrites.push(text);
  let chartOptions, chartInvalidations = 0, chartRefreshes = 0;
  const missing = new Set(missingElements);
  const checkedTemplates = ['study', 'comparison', 'overview'];
  let automaticHistory = true, uuid = 0, confirmResult = true, legacyCopyResult = true;
  function element(tagName = 'div') {
    return { tagName: tagName.toUpperCase(), hidden: false, textContent: '', disabled: false, src: '', value: '', style: {}, dataset: {}, children: [], listeners: {},
      addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); },
      dispatchEvent(event) {
        event.target ||= this;
        for (const callback of this.listeners[event.type] || []) callback.call(this, event);
        this[`on${event.type}`]?.call(this, event);
      },
      replaceChildren(...values) { this.children = values; },
      append(...values) {
        values.forEach(value => { if (value && typeof value === 'object') value.parentNode = this; });
        this.children.push(...values);
      },
      removeChild(child) {
        const index = this.children.indexOf(child);
        if (index >= 0) this.children.splice(index, 1);
        child.parentNode = null;
        return child;
      },
      setAttribute(name, value) { this[name] = value; },
      getAttribute(name) { return this[name]; }, focus() {},
      removeAttribute(name) { delete this[name]; },
      select() { this.selected = true; },
      showModal() { this.open = true; },
      close() { this.open = false; },
      setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
      querySelectorAll(selector) {
        const matches = [];
        const matchesSelector = node => {
          const input = node.tagName === 'INPUT' || node.type === 'checkbox';
          if (selector === 'input') return input;
          if (selector === 'input:checked') return input && node.checked;
          if (selector === 'input[type="checkbox"]') return node.type === 'checkbox';
          return false;
        };
        const visit = node => {
          if (matchesSelector(node)) matches.push(node);
          node.children.forEach(visit);
        };
        this.children.forEach(visit);
        return matches;
      },
      scrollIntoView() {},
      click() { downloads.push({ name: this.download, href: this.href }); },
    };
  }
  const documentBody = element('body');
  documentBody.removeChild = child => {
    const index = documentBody.children.indexOf(child);
    if (index >= 0) documentBody.children.splice(index, 1);
    child.parentNode = null;
  };
  function el(id) {
    if (missing.has(id)) return null;
    if (!elements.has(id)) {
      const node = element();
      if (id === 'include-toc') node.checked = true;
      elements.set(id, node);
    }
    return elements.get(id);
  }
  const response = body => ({ ok: true, json: async () => body, blob: async () => body });
  const context = {
    TextEncoder, URLSearchParams, Date,
    FormData: class {
      constructor() { this.fields = new Map(); }
      append(name, value) { this.fields.set(name, value); }
      get(name) { return this.fields.has(name) ? this.fields.get(name) : null; }
    },
    Event: class { constructor(type, options = {}) { this.type = type; Object.assign(this, options); } },
    setTimeout: (callback, delay) => {
      if (delay === 700 || delay === 350) {
        (delay === 700 ? timers : chartTimers).push(callback);
        return callback;
      }
      callback();
    },
    clearTimeout: callback => {
      for (const queue of [timers, chartTimers]) {
        const index = queue.indexOf(callback);
        if (index >= 0) queue.splice(index, 1);
      }
    },
    URL: class extends URL {
      static createObjectURL(blob) { downloadBlobs.push(blob); return 'blob:test-report'; }
      static revokeObjectURL() {}
    },
    crypto: { randomUUID: () => `workspace-${++uuid}` },
    localStorage: { getItem: () => null, setItem() {} },
    navigator: { clipboard: { writeText: text => clipboardWrite(text) } },
    document: { getElementById: el, createElement: element, body: documentBody,
      execCommand: command => {
        if (command !== 'copy') return false;
        const outlineFallback = el('report-outline').children.at(-1)?.value;
        const bodyFallback = documentBody.children.at(-1)?.value;
        legacyClipboardWrites.push(outlineFallback ?? bodyFallback);
        return legacyCopyResult;
      },
      querySelectorAll: selector => {
        assert.equal(selector, 'input[name="batch-template"]:checked');
        return checkedTemplates.map(value => ({ value }));
      } },
    window: {
      location: { href: 'http://localhost/' },
      open: (...args) => prints.push(args),
      confirm: () => confirmResult,
      ReportChartBlocks: { mount: (_root, options) => {
        chartOptions = options;
        return { reset() {}, setBlocks() {}, invalidateSources() { chartInvalidations++; }, refreshSources() { chartRefreshes++; } };
      } },
    },
    EventSource: class {
      constructor(url) { this.url = url; this.listeners = {}; streams.push(this); }
      addEventListener(name, callback) { this.listeners[name] = callback; }
      close() { this.closed = true; }
    },
    fetch: (url, options = {}) => {
      requests.push({ url, options });
      if (url === '/api/config') return Promise.resolve(response({ model_available: false }));
      if (url === '/api/batches' && !options.method) return Promise.resolve(response([]));
      if (url === '/api/jobs' && !options.method && automaticHistory) return Promise.resolve(response([]));
      return new Promise((resolve, reject) => pending.push({ url, options, resolve, reject }));
    },
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  await settle(); // Complete the page's initial config/history load.
  function take(url) {
    const index = pending.findIndex(item => item.url === url
      || (!url.includes('?') && item.url.split('?')[0] === url));
    assert.notEqual(index, -1, `Expected an outstanding request for ${url}`);
    return pending.splice(index, 1)[0];
  }
  return { el, requests, downloads, downloadBlobs, prints, streams, pending, timers, chartTimers, checkedTemplates,
    clipboardWrites, legacyClipboardWrites, documentBody,
    chartOptions, chartInvalidations: () => chartInvalidations, chartRefreshes: () => chartRefreshes,
    run: code => vm.runInContext(code, context),
    historyManual: () => { automaticHistory = false; },
    setConfirm: value => { confirmResult = value; },
    setLegacyCopyResult: value => { legacyCopyResult = value; },
    setClipboardWrite: callback => { clipboardWrite = callback; },
    take,
    respond: (url, body) => take(url).resolve(response(body)),
    reject: (url, error) => take(url).reject(error),
    response,
  };
}

test('报告来源清单按章节渲染，并安全呈现来源链接', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 报告\n\n## 市场概况'}); await selecting;
  h.respond('/api/jobs/A/source-index', {
    report_id: 'A',
    sections: [
      {title: '市场概况', level: 2, sources: [
        {source_index: 1, name: '官方统计', url: 'https://example.com/stats', content_url: '/api/jobs/A/sources/1/content?workspace=workspace-1'},
        {source_index: 2, name: '无效链接', url: 'javascript:alert(1)', content_url: 'https://evil.example/source'},
      ]},
      {title: '建议', level: 2, sources: [
        {source_index: 3, name: '行业报告', url: 'http://example.com/report'},
      ]},
    ],
  });
  await settle();

  const container = h.el('report-source-index-sections');
  assert.equal(h.el('report-source-index').hidden, false);
  assert.equal(h.el('report-source-index-status').textContent, '2 个章节 · 3 条来源');
  assert.equal(container.children.length, 2);
  assert.equal(container.children[0].children[0].textContent, '市场概况');
  const firstSectionSources = container.children[0].children[1].children;
  assert.equal(firstSectionSources[0].children[0].tagName, 'A');
  assert.equal(firstSectionSources[0].children[0].textContent, '来源 1：官方统计');
  assert.equal(firstSectionSources[0].children[0].href, 'https://example.com/stats');
  assert.equal(firstSectionSources[0].children[0].target, '_blank');
  assert.equal(firstSectionSources[0].children[0].rel, 'noopener noreferrer');
  assert.equal(firstSectionSources[0].children[1].tagName, 'A');
  assert.equal(firstSectionSources[0].children[1].textContent, '查看已保存原文');
  assert.equal(firstSectionSources[0].children[1].href, 'http://localhost/api/jobs/A/sources/1/content?workspace=workspace-1');
  assert.equal(firstSectionSources[0].children[1].target, '_blank');
  assert.equal(firstSectionSources[0].children[1].rel, 'noopener noreferrer');
  assert.equal(firstSectionSources[1].children[0].tagName, 'SPAN');
  assert.equal(firstSectionSources[1].children[0].textContent, '来源 2：无效链接');
  assert.equal(firstSectionSources[1].children.length, 1);
  assert.equal(container.children[1].children[0].textContent, '建议');
});

test('报告详情来源清单呈现引用段落及无来源章节提示', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 报告\n\n## 市场概况\n\n## 建议'}); await selecting;
  h.respond('/api/jobs/A/source-index', {
    report_id: 'A',
    sections: [
      {title: '市场概况', level: 2, sources: [
        {source_index: 1, name: '官方统计', url: 'https://example.com/stats'},
      ], paragraphs: [{
        text: '市场营收同比增长 12%。',
        sources: [{source_index: 1, name: '官方统计', url: 'https://example.com/stats'}],
      }]},
      {title: '建议', level: 2, sources: [], paragraphs: []},
    ],
  });
  await settle();

  const container = h.el('report-source-index-sections');
  assert.equal(h.el('report-source-index').hidden, false);
  assert.equal(h.el('report-source-index-status').textContent, '1 个章节 · 1 条来源');
  assert.equal(container.children.length, 2);
  const paragraph = container.children[0].children[1];
  assert.equal(paragraph.children[0].textContent, '市场营收同比增长 12%。');
  assert.equal(paragraph.children[1].children[0].children[0].textContent, '来源 1：官方统计');
  assert.equal(paragraph.children[1].children[0].children[0].href, 'https://example.com/stats');
  assert.equal(container.children[1].children[1].textContent, '本章节暂无有效来源引用。');
});

test('报告来源清单导出 Markdown Blob，并丢弃切换报告后的过期响应', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 报告 A'}); await selecting;
  const staleIndexRequest = h.take('/api/jobs/A/source-index');

  const switching = h.run("selectJob('B')");
  h.respond('/api/jobs/B', {...report('B'), markdown: '# 报告 B'}); await switching;
  const currentIndexRequest = h.take('/api/jobs/B/source-index');
  currentIndexRequest.resolve(h.response({report_id: 'B', sections: [
    {title: '报告 B 章节', sources: [{source_index: 1, name: 'B 来源', url: 'https://example.com/b'}]},
  ]}));
  await settle();
  staleIndexRequest.resolve(h.response({report_id: 'A', sections: [
    {title: '过期章节', sources: [{source_index: 9, name: 'A 来源', url: 'https://example.com/a'}]},
  ]}));
  await settle();
  assert.equal(h.el('report-source-index-status').textContent, '1 个章节 · 1 条来源');
  assert.equal(h.el('report-source-index-sections').children[0].children[0].textContent, '报告 B 章节');

  const markdownBlob = {content: '# 报告 B 来源清单\n', type: 'text/markdown'};
  const downloading = h.el('report-source-index-export-md').onclick();
  h.respond('/api/jobs/B/source-index.md', markdownBlob);
  await downloading;
  assert.equal(h.downloadBlobs.length, 1);
  assert.equal(h.downloadBlobs[0], markdownBlob);
  assert.equal(h.downloadBlobs[0].content, '# 报告 B 来源清单\n');
  assert.equal(h.downloads[0].name, '报告来源清单-B.md');
  assert.equal(h.downloads[0].href, 'blob:test-report');

  const staleDownloading = h.el('report-source-index-export-md').onclick();
  const staleDownloadRequest = h.take('/api/jobs/B/source-index.md');
  const selectingC = h.run("selectJob('C')");
  h.respond('/api/jobs/C', {...report('C'), markdown: '# 报告 C'}); await selectingC;
  const indexC = h.take('/api/jobs/C/source-index');
  indexC.resolve(h.response({report_id: 'C', sections: [
    {title: '报告 C 章节', sources: [{source_index: 1, name: 'C 来源', url: 'https://example.com/c'}]},
  ]}));
  await settle();
  staleDownloadRequest.resolve(h.response({content: '# 过期的报告 B 来源清单\n'}));
  await staleDownloading;
  assert.equal(h.downloadBlobs.length, 1);
  assert.equal(h.downloads.length, 1);
  assert.equal(h.el('report-source-index-sections').children[0].children[0].textContent, '报告 C 章节');
});

test('报告表格检查只为当前正文应用最新来源 ID', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const markdown = '# 经营月报\n\n| 区域 | 销售额 |\n| --- | --- |\n| 华东 | 12 |';
  h.respond('/api/jobs/A', {...report('A'), markdown}); await selecting;
  const editor = h.el('report-markdown-editor');
  editor.setSelectionRange(markdown.length, markdown.length);
  const older = h.chartOptions.onTables(), olderRequest = h.take('/api/jobs/A/chart-tables');
  const latest = h.chartOptions.onTables(), latestRequest = h.take('/api/jobs/A/chart-tables');
  assert.deepEqual(JSON.parse(latestRequest.options.body), {markdown});
  const stamped = markdown.replace('| 区域', '<!-- report-table:stable -->\n| 区域');
  latestRequest.resolve(h.response({markdown: stamped, tables: [{id: 'stable'}]}));
  assert.equal((await latest).tables[0].id, 'stable');
  assert.equal(editor.value, stamped);
  assert.equal(editor.selectionStart, stamped.length);
  assert.equal(h.el('report-editor-status').textContent, '');
  editor.value = stamped.replace('华东 | 12', '华东 | 13'); editor.oninput();
  assert.equal(h.el('report-editor-status').textContent, '有未保存编辑');
  editor.value = stamped; editor.oninput();
  assert.equal(h.el('report-editor-status').textContent, '');
  olderRequest.resolve(h.response({markdown: '过期正文', tables: []}));
  assert.equal(await older, null);
  assert.equal(editor.value, stamped);
});

test('正文变化和报告切换会作废表格预览及旧错误', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '原始表格'}); await selecting;
  const preview = h.chartOptions.onTablePreview('table-a', {value_column: '订单量', chart_type: 'line'});
  const request = h.take('/api/jobs/A/chart-tables/preview');
  assert.equal(JSON.parse(request.options.body).source_table_id, 'table-a');
  const staleTables = h.chartOptions.onTables(), staleRequest = h.take('/api/jobs/A/chart-tables');
  const invalidations = h.chartInvalidations();
  h.el('report-markdown-editor').value = '更新后的表格';
  h.el('report-markdown-editor').oninput();
  assert.equal(h.chartInvalidations(), invalidations + 1);
  request.resolve(h.response({block: {rows: [{category: '华东', value: 0}]}}));
  staleRequest.reject(new Error('过期检查错误'));
  assert.equal(await preview, null);
  assert.equal(await staleTables, null);
  h.chartTimers.shift()();
  assert.equal(h.chartRefreshes(), 1);

  const lateError = h.chartOptions.onTablePreview('table-a', {});
  const lateRequest = h.take('/api/jobs/A/chart-tables/preview');
  const switching = h.run("selectJob('B')");
  h.respond('/api/jobs/B', {...report('B'), markdown: '另一份报告'}); await switching;
  lateRequest.reject(new Error('过期预览错误'));
  assert.equal(await lateError, null);
  assert.equal(h.el('report-markdown-editor').value, '另一份报告');
  const currentError = h.chartOptions.onTablePreview('table-b', {});
  h.reject('/api/jobs/B/chart-tables/preview', new Error('当前来源不存在'));
  await assert.rejects(currentError, /当前来源不存在/);
});

test('report cover and footer edits enable a report-specific save', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A');
  job.brand_kit = {name: 'Product Team', cover_title: 'Existing cover', footer_text: 'Internal'};
  h.respond('/api/jobs/A', job); await selecting;
  assert.equal(h.el('report-brand-kit-save').disabled, true);

  const cover = h.el('report-brand-cover-title');
  cover.value = 'New cover'; cover.dispatchEvent({type: 'input', target: cover});
  assert.equal(h.el('report-brand-kit-save').disabled, false);
  assert.equal(h.el('report-brand-kit-status').textContent, '封面与页脚有未保存编辑');

  const saving = h.el('report-brand-kit-save').onclick(), request = h.take('/api/jobs/A/brand-kit');
  const payload = JSON.parse(request.options.body);
  assert.equal(request.options.method, 'PUT');
  assert.equal(payload.cover_title, 'New cover');
  assert.equal(payload.footer_text, 'Internal');
  request.resolve(h.response({...job, brand_kit: payload})); await saving;
  assert.equal(h.el('report-brand-kit-save').disabled, true);
  assert.equal(h.el('report-brand-kit-status').textContent, '报告封面与页脚已保存');
});

test('switching reports preserves unsaved cover and footer edits when cancelled', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A');
  job.brand_kit = {name: 'Product Team', cover_title: 'Existing cover', footer_text: 'Internal'};
  h.respond('/api/jobs/A', job); await selecting;

  const cover = h.el('report-brand-cover-title');
  cover.value = 'Unsaved cover'; cover.dispatchEvent({type: 'input', target: cover});
  h.setConfirm(false);
  await h.run("selectJob('B')");

  assert.equal(h.run('activeId'), 'A');
  assert.equal(h.el('report-brand-cover-title').value, 'Unsaved cover');
  assert.equal(h.requests.some(item => item.url === '/api/jobs/B'), false);
});

test('review section anchors stay with their headings and distinguish duplicate titles', async () => {
  const h = await harness();
  const headings = h.el('report-markdown-editor');
  headings.value = '# 销售趋势\n# 风险\n# 销售趋势';
  const before = JSON.parse(JSON.stringify(h.run('reviewCommentAnchors()')));
  headings.value = '# 风险\n# 销售趋势\n# 销售趋势';
  const after = JSON.parse(JSON.stringify(h.run('reviewCommentAnchors()')));
  const beforeSales = before.filter(anchor => anchor.name === '销售趋势');
  const afterSales = after.filter(anchor => anchor.name === '销售趋势');
  assert.equal(before.find(anchor => anchor.name === '风险').id, after.find(anchor => anchor.name === '风险').id);
  assert.equal(beforeSales[0].id, afterSales[0].id);
  assert.notEqual(beforeSales[0].id, beforeSales[1].id);
  assert.equal(beforeSales[0].id, 'section:heading:销售趋势');
});

test('report outline links preserve percent-encoded heading IDs in the preview', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A');
  job.markdown = '# 报告标题\n\n## @';
  h.respond('/api/jobs/A', job);
  await selecting;
  h.respond('/api/jobs/A/outline', { title: '报告标题', sections: [
    { title: '@', level: 2, anchor: '%40' },
  ] });
  await settle();

  const link = h.el('report-outline-list').children[0].children[0];
  assert.equal(link.href, '#%2540');
  let prevented = false;
  link.onclick({ preventDefault() { prevented = true; } });

  assert.equal(prevented, true);
  assert.equal(new URL(h.el('preview').src).hash, '#%2540');
});

test('report outline displays excerpts and copies a nested plain-text outline', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 经营月报\n## 销售分析'});
  await selecting;
  h.respond('/api/jobs/A/outline', { title: '经营月报', sections: [
    { title: '经营月报', level: 1, anchor: '经营月报', content: '本月销售额增长。' },
    { title: '销售分析', level: 2, anchor: '销售分析', content: '华东地区领先。' },
    { title: '风险提示', level: 2, anchor: '风险提示', content: '' },
  ] });
  await settle();

  const list = h.el('report-outline-list');
  const root = list.children[0];
  assert.equal(root.children[1].textContent, '本月销售额增长。');
  assert.equal(root.children[2].children[0].children[1].textContent, '华东地区领先。');
  assert.equal(h.el('outline-copy-text').disabled, false);

  await h.el('outline-copy-text').onclick();
  assert.deepEqual(h.clipboardWrites, [
    '章节大纲\n\n- 经营月报 — 本月销售额增长。\n  - 销售分析 — 华东地区领先。\n  - 风险提示\n',
  ]);
  assert.equal(h.el('report-outline-status').textContent, '纯文本大纲已复制到剪贴板。');
});

test('report outline copy falls back to selected text and clears it when switching reports', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 经营月报'});
  await selecting;
  h.respond('/api/jobs/A/outline', { sections: [
    { title: '经营月报', level: 1, content: '季度结果已确认。' },
  ] });
  await settle();
  h.setClipboardWrite(async () => { throw new Error('clipboard unavailable'); });
  h.setLegacyCopyResult(false);

  await h.el('outline-copy-text').onclick();
  const fallback = h.el('report-outline').children[0];
  assert.equal(fallback.className, 'report-outline-copy-fallback');
  assert.equal(fallback.value, '章节大纲\n\n- 经营月报 — 季度结果已确认。\n');
  assert.equal(fallback.selected, true);
  assert.deepEqual(h.legacyClipboardWrites, [fallback.value]);
  assert.equal(h.el('report-outline-status').textContent, '大纲文本已选中，请按 Ctrl+C 或 ⌘C 手动复制。');

  const switching = h.run("selectJob('B')");
  assert.equal(h.el('outline-copy-text').disabled, true);
  assert.equal(fallback.parentNode, null);
  assert.equal(h.el('report-outline').hidden, true);
  assert.deepEqual(h.el('report-outline-list').children, []);
  h.respond('/api/jobs/B', {...report('B'), markdown: '# 新报告'});
  await switching;
  assert.equal(h.el('outline-copy-text').disabled, true);
  h.respond('/api/jobs/B/outline', { sections: [] });
  await settle();
  assert.equal(h.el('outline-copy-text').disabled, true);
});

test('legacy clipboard success removes the temporary report-outline selection', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', {...report('A'), markdown: '# 经营月报'});
  await selecting;
  h.respond('/api/jobs/A/outline', { sections: [
    { title: '经营月报', level: 1, content: '季度结果已确认。' },
  ] });
  await settle();
  h.setClipboardWrite(async () => { throw new Error('clipboard unavailable'); });

  await h.el('outline-copy-text').onclick();
  assert.deepEqual(h.legacyClipboardWrites, ['章节大纲\n\n- 经营月报 — 季度结果已确认。\n']);
  assert.equal(h.el('report-outline').children.length, 0);
  assert.equal(h.el('report-outline-status').textContent, '纯文本大纲已复制到剪贴板。');
});

test('section checklist progress keeps its full denominator when filtering pending items', async () => {
  const h = await harness(), job = report('A');
  job.markdown = '# 销售趋势';
  job.section_checklists = [{section: '销售趋势', items: [
    {id: 'checked', text: '核对已完成销售汇总', completed: true},
    {id: 'pending', text: '核对待处理销售来源', completed: false},
  ]}];
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', job); await selecting;

  const filter = h.el('report-checklist-filter');
  filter.value = 'pending'; filter.onchange();
  const group = h.el('report-checklist-groups').children[0];
  const summary = group.children[0].children[2];
  assert.equal(summary.children[0].max, 2);
  assert.equal(summary.children[0].value, 1);
  assert.equal(summary.children[1].textContent, '已完成 1/2 项');
  assert.equal(group.children[1].children.length, 1);
  assert.equal(group.children[1].children[0].children[1].value, '核对待处理销售来源');
});

test('a checklist item can be added, checked, and saved with its report', async () => {
  const h = await harness(), job = report('A');
  job.markdown = '# 销售趋势';
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', job); await selecting;
  h.respond('/api/jobs/A/versions', {versions: []}); await settle();

  h.el('report-checklist-section').value = '销售趋势';
  h.el('report-checklist-item').value = '核对销售来源';
  h.el('report-checklist-add').onclick();
  const checkbox = h.el('report-checklist-groups').children[0].children[1].children[0].children[0];
  assert.equal(checkbox.checked, false);
  checkbox.checked = true;
  checkbox.onchange();
  assert.equal(h.el('report-checklist-progress').textContent, '已完成 1/1 项 · 0 项未完成');
  assert.equal(h.el('report-editor-status').textContent, '有未保存编辑');

  const saving = h.el('save-report-edits').onclick();
  const request = h.take('/api/jobs/A');
  assert.equal(request.options.method, 'PATCH');
  const payload = JSON.parse(request.options.body);
  assert.deepEqual(payload.section_checklists[0].items.map(item => ({
    text: item.text, completed: item.completed,
  })), [{text: '核对销售来源', completed: true}]);
  request.resolve(h.response({...job, ...payload}));
  await settle();
  h.respond('/api/jobs/A/versions', {versions: []});
  await saving;
  assert.equal(h.el('report-editor-status').textContent, '报告已保存。');
});

test('legacy section comments follow a unique heading label and ambiguous comments remain reachable', async () => {
  const h = await harness();
  h.el('report-markdown-editor').value = '# 结论\n# 附录';
  h.run(`reviewComments = [
    {id:'legacy-match', anchor_type:'section', anchor_id:'section:1', anchor_label:'附录', status:'open'},
    {id:'legacy-missing', anchor_type:'section', anchor_id:'section:8', anchor_label:'已删除章节', status:'open'},
  ]; renderReviewAnchors()`);
  const rows = h.el('review-anchor-list').children;
  const appendix = rows.find(row => row.children[0].children[0].textContent === '章节 · 附录');
  assert.equal(appendix.children[0].children[1].textContent, '1 条未处理');
  appendix.children.find(child => child.textContent === '定位章节').onclick();
  assert.equal(h.el('report-editor').open, true);
  assert.equal(h.el('report-markdown-editor').selectionStart, 5);
  assert.equal(h.el('report-markdown-editor').selectionEnd, 9);
  assert.equal(appendix.children.some(child => child.textContent === '查看讨论'), true);
  const missing = rows.find(row => row.children[0].children[0].textContent === '历史位置 · 已删除章节');
  assert.ok(missing);
  assert.equal(missing.children.some(child => child.textContent === '添加意见'), false);
  assert.equal(missing.children.some(child => child.textContent === '查看讨论'), true);

  h.el('report-markdown-editor').value = '# 附录\n# 附录';
  h.run('renderReviewAnchors()');
  const ambiguous = h.el('review-anchor-list').children.find(row => row.children[0].children[0].textContent === '历史位置 · 附录');
  assert.ok(ambiguous);
  assert.equal(ambiguous.children.some(child => child.textContent === '查看讨论'), true);
});

test('legacy title anchors follow only a unique current heading', async () => {
  const h = await harness();
  h.el('report-markdown-editor').value = '# 结论\n# 附录';
  h.run(`reviewComments = [
    {id:'legacy-title', anchor_type:'section', anchor_id:'附录', anchor_label:'附录', status:'open'},
  ]; renderReviewAnchors()`);
  let rows = h.el('review-anchor-list').children;
  let appendix = rows.find(row => row.children[0].children[0].textContent === '章节 · 附录');
  assert.equal(appendix.children[0].children[1].textContent, '1 条未处理');
  appendix.children.find(child => child.textContent === '定位章节').onclick();
  assert.equal(h.el('report-markdown-editor').selectionStart, 5);
  assert.equal(h.el('report-markdown-editor').selectionEnd, 9);

  h.el('report-markdown-editor').value = '# 附录\n# 附录';
  h.run('renderReviewAnchors()');
  rows = h.el('review-anchor-list').children;
  const duplicateHeadings = rows.filter(row => row.children[0].children[0].textContent.startsWith('章节 · 附录'));
  assert.equal(duplicateHeadings.length, 2);
  assert.equal(duplicateHeadings.every(row => row.children[0].children[1].textContent === '暂无未处理意见'), true);
  const historical = rows.find(row => row.children[0].children[0].textContent === '历史位置 · 附录');
  assert.ok(historical);
  assert.equal(historical.children.some(child => child.textContent === '定位章节'), false);
  assert.equal(historical.children.some(child => child.textContent === '查看讨论'), true);
});

test('late A response cannot replace B preview or change B export/print targets', async () => {
  const h = await harness();
  const a = h.run("selectJob('A')"), b = h.run("selectJob('B')");
  assert.equal(h.el('export-md').disabled, true);
  h.respond('/api/jobs/B', report('B')); await b;
  h.respond('/api/jobs/A', report('A')); await a;
  assert.equal(h.run('activeId'), 'B');
  assert.match(h.el('result-meta').textContent, /^Report B /);
  assert.match(h.el('preview').src, /^\/api\/jobs\/B\/preview\?/);
  const checkingExport = h.el('export-md').onclick();
  h.respond('/api/jobs/B/citation-check', citationsClear); await checkingExport;
  const download = h.el('citation-check-continue').onclick();
  assert.match(h.requests.at(-1).url, /include_toc=true/);
  h.respond('/api/jobs/B/export/md', 'report B'); await download;
  assert.equal(h.downloads[0].name, '报告-B.md');
  const checkingPrint = h.el('print').onclick();
  h.respond('/api/jobs/B/citation-check', citationsClear); await checkingPrint;
  const openingPrintLayout = h.el('citation-check-continue').onclick();
  h.respond('/api/jobs/B/print-layout', {
    cover_title: '董事会报告', author: '', header: '', footer: '', page_break_before_h1: false,
  });
  await openingPrintLayout;
  assert.equal(h.el('print-layout-dialog').open, true);
  assert.equal(h.el('print-layout-report-title').textContent, 'Report B');
  assert.equal(h.el('print-layout-cover-title').value, '董事会报告');
});

test('reselecting the same ID keeps the newest request, including while loading', async () => {
  const h = await harness();
  const first = h.run("selectJob('A')");
  const old = h.take('/api/jobs/A');
  const second = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A', 'New revision')); await second;
  old.resolve(h.response(report('A', 'Old revision'))); await first;
  assert.match(h.el('result-meta').textContent, /^New revision /);
  const loading = h.run("selectJob('B')");
  assert.equal(h.el('preview').hidden, true);
  assert.equal(h.el('export-md').disabled, true);
  await h.run("download('md')");
  assert.equal(h.requests.filter(item => item.url.includes('/export/')).length, 0);
  h.respond('/api/jobs/B', report('B')); await loading;
});

test('canceling a report switch preserves unsaved report edits', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A'); job.markdown = '# 结论';
  h.respond('/api/jobs/A', job); await selecting;
  const editor = h.el('report-markdown-editor');
  editor.value = '# 修改后的结论'; editor.oninput();
  assert.equal(h.el('report-editor-status').textContent, '有未保存编辑');

  h.setConfirm(false);
  const requestCount = h.requests.length;
  await h.run("selectJob('B')");
  assert.equal(h.requests.length, requestCount);
  assert.equal(h.run('activeId'), 'A');
  assert.equal(editor.value, '# 修改后的结论');
  assert.match(h.el('preview').src, /\/api\/jobs\/A\/preview/);
});

test('checklist groups can be reassigned to current headings and merge together', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A');
  job.markdown = '# 结论\n# 建议';
  job.section_checklists = [
    {section: '结论', items: [{id: 'one', text: '核对结论', completed: false}]},
    {section: '建议', items: [{id: 'two', text: '核对建议', completed: true}]},
  ];
  h.respond('/api/jobs/A', job); await selecting;
  const groups = h.el('report-checklist-groups').children;
  assert.equal(groups.length, 2);
  const sectionSelect = groups[0].children[0].children[1];
  sectionSelect.value = '建议';
  sectionSelect.onchange();
  const savedGroups = JSON.parse(h.run('JSON.stringify(reportSectionChecklists)'));
  assert.equal(savedGroups.length, 1);
  assert.equal(savedGroups[0].section, '建议');
  assert.deepEqual(savedGroups[0].items.map(item => item.id), ['two', 'one']);
  assert.equal(h.el('report-editor-status').textContent, '有未保存编辑');
});

test('resetting the editor discards a pending selection and its late error', async () => {
  const h = await harness();
  const selecting = h.run("selectJob('A')");
  h.run('resetEditor()');
  h.reject('/api/jobs/A', new Error('obsolete error')); await selecting;
  assert.equal(h.run('activeId'), null);
  assert.equal(h.el('notice').textContent, '');
  assert.equal(h.el('preview').hidden, true);
  assert.equal(h.el('export-md').disabled, true);
});

test('old workspace history and selection cannot overwrite the new workspace', async () => {
  const h = await harness(); h.historyManual();
  const oldHistory = h.run('refreshHistory()'), oldSelection = h.run("selectJob('A')");
  const old = h.take('/api/jobs');
  h.el('switch-workspace').onclick();
  assert.equal(h.el('history').children.length, 0);
  h.respond('/api/jobs', [report('B', 'New workspace report')]); await settle();
  old.resolve(h.response([report('A', 'Old workspace report')])); await oldHistory;
  h.respond('/api/jobs/A', report('A')); await oldSelection;
  assert.equal(h.el('history').children[0].children[0].textContent, 'New workspace report');
  assert.equal(h.run('activeId'), null);
  assert.equal(h.el('preview').hidden, true);
  assert.equal(h.el('export-md').disabled, true);
  const historyHeaders = h.requests.filter(item => item.url === '/api/jobs').map(item => item.options.headers['X-Workspace-Id']);
  assert.notEqual(historyHeaders.at(-1), historyHeaders.at(-2));
});

test('overlapping history refreshes keep the newest response and discard stale failures', async () => {
  const h = await harness(); h.historyManual();
  const first = h.run('refreshHistory()'), old = h.take('/api/jobs');
  const second = h.run('refreshHistory()');
  h.respond('/api/jobs', [report('B')]); await second;
  old.resolve(h.response([report('A')])); await first;
  assert.equal(h.el('history').children[0].children[0].textContent, 'Report B');
  const failing = h.run('refreshHistory()'), stale = h.take('/api/jobs');
  const latest = h.run('refreshHistory()');
  h.respond('/api/jobs', [report('C')]); await latest;
  stale.reject(new Error('stale failure')); await failing;
  assert.equal(h.el('history').children[0].children[0].textContent, 'Report C');
});

test('late cancellation and closed SSE callbacks cannot replace the selected report', async () => {
  const h = await harness();
  const a = h.run("selectJob('A')"); h.respond('/api/jobs/A', report('A', 'Report A', 'running')); await a;
  const oldStream = h.streams[0], cancelling = h.el('cancel').onclick();
  const b = h.run("selectJob('B')"); h.respond('/api/jobs/B', report('B')); await b;
  h.respond('/api/jobs/A/cancel', report('A', 'Report A', 'cancelled')); await cancelling;
  oldStream.listeners.progress({ data: JSON.stringify(report('A')) });
  oldStream.onerror();
  assert.match(h.el('result-meta').textContent, /^Report B /);
  assert.equal(h.el('export-md').disabled, false);
  assert.equal(h.el('notice').textContent, '');
});

test('an export keeps its original filename when selection changes during download', async () => {
  const h = await harness();
  const a = h.run("selectJob('A')"); h.respond('/api/jobs/A', report('A')); await a;
  const checking = h.el('export-md').onclick();
  h.respond('/api/jobs/A/citation-check', citationsClear); await checking;
  const downloading = h.el('citation-check-continue').onclick();
  assert.match(h.requests.at(-1).url, /include_toc=true/);
  const exportRequest = h.take('/api/jobs/A/export/md');
  const b = h.run("selectJob('B')"); h.respond('/api/jobs/B', report('B')); await b;
  exportRequest.resolve(h.response('report A')); await downloading;
  assert.equal(h.downloads[0].name, '报告-A.md');
  assert.match(h.el('preview').src, /^\/api\/jobs\/B\/preview\?/);
});

test('离线 HTML 导出仅对完成报告开放并说明阅读条件', async () => {
  const h = await harness();
  assert.match(indexSource, /<button id="export-offline-html"[^>]*disabled>/);
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A', 'Report A', 'running')); await selecting;
  assert.equal(h.el('export-offline-html').disabled, true);
  assert.equal(h.el('offline-html-hint').hidden, true);
  h.streams.at(-1).listeners.progress({data: JSON.stringify(report('A'))});
  assert.equal(h.el('export-offline-html').disabled, false);
  assert.equal(h.el('offline-html-hint').hidden, false);
  const loading = h.run("selectJob('B')");
  assert.equal(h.el('export-offline-html').disabled, true);
  h.respond('/api/jobs/B', report('B', 'Failed report', 'failed')); await loading;
  assert.equal(h.el('export-offline-html').disabled, true);
  assert.equal(h.el('offline-html-hint').hidden, true);
  h.run('resetEditor()');
  assert.equal(h.el('export-offline-html').disabled, true);
  assert.equal(h.el('offline-html-hint').hidden, true);
  assert.match(indexSource, /离线 HTML 为单个文件，无需登录即可阅读。来源链接需联网访问。/);
});

test('离线 HTML 导出沿用引用检查、共享选项和下载命名', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;
  h.el('include-toc').checked = false;
  h.el('export-review-comments').checked = true;
  const checking = h.el('export-offline-html').onclick();
  const citationRequest = h.take('/api/jobs/A/citation-check');
  assert.equal(h.requests.some(item => item.url.includes('/export/offline-html')), false);
  assert.equal(citationRequest.options.headers['X-Workspace-Id'], h.requests.find(item => item.url === '/api/jobs/A').options.headers['X-Workspace-Id']);
  citationRequest.resolve(h.response(citationsClear)); await checking;
  const confirming = h.el('citation-check-continue').onclick();
  const exportRequest = h.take('/api/jobs/A/export/offline-html');
  assert.match(exportRequest.url, /\?include_toc=false&include_review_comments=true$/);
  assert.equal(exportRequest.options.headers['X-Workspace-Id'], citationRequest.options.headers['X-Workspace-Id']);
  exportRequest.resolve(h.response('offline report A')); await confirming;
  assert.equal(h.downloads[0].name, '报告-A.offline.html');
});

test('离线 HTML 导出保留原报告文件名并丢弃工作区切换后的过期响应', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;
  const downloading = h.run("download('offline-html', 'offline.html')");
  const exportRequest = h.take('/api/jobs/A/export/offline-html');
  const switching = h.run("selectJob('B')");
  h.respond('/api/jobs/B', report('B')); await switching;
  exportRequest.resolve(h.response('offline report A')); await downloading;
  assert.equal(h.downloads[0].name, '报告-A.offline.html');

  const staleDownload = h.run("download('offline-html', 'offline.html')");
  const staleRequest = h.take('/api/jobs/B/export/offline-html');
  const staleSuccess = h.run("download('offline-html', 'offline.html')");
  const staleSuccessRequest = h.take('/api/jobs/B/export/offline-html');
  h.el('switch-workspace').onclick();
  staleSuccessRequest.resolve(h.response('obsolete offline report')); await staleSuccess;
  staleRequest.reject(new Error('obsolete export failure')); await staleDownload;
  assert.equal(h.downloads.length, 1);
  assert.equal(h.el('notice').textContent, '');
});

test('late job creation after switching workspace does not select the old job', async () => {
  const h = await harness();
  h.run("addSource({name:'note.txt',kind:'txt',content:'example'})");
  h.el('title').value = 'Example'; h.el('mode').value = 'rules';
  const creating = h.el('generate').onclick();
  h.el('switch-workspace').onclick();
  h.respond('/api/jobs', { id: 'A' }); await creating;
  assert.equal(h.run('activeId'), null);
  assert.equal(h.requests.some(item => item.url === '/api/jobs/A'), false);
  assert.equal(h.el('export-md').disabled, true);
});

const batch = (id, terminal = true) => ({ id, title: `Batch ${id}`, terminal,
  completed: terminal ? 1 : 0, jobs: [report(`${id}-job`, `Report ${id}`, terminal ? 'completed' : 'queued')] });

test('batch submission preserves selected templates and original source evidence', async () => {
  const h = await harness();
  h.run("addSource({name:'data.csv',kind:'csv',content:'minutes\\n15\\n25'})");
  h.el('title').value = 'Batch example'; h.el('mode').value = 'rules'; h.el('instruction').value = '核验投入';
  h.checkedTemplates.splice(1, 1);
  const creating = h.el('generate-batch').onclick();
  const request = h.take('/api/batches'), body = JSON.parse(request.options.body);
  assert.deepEqual(body.templates, ['study', 'overview']);
  assert.equal(body.sources[0].content, 'minutes\n15\n25');
  assert.equal(body.instruction, '核验投入');
  request.resolve(h.response({ id: 'B' })); await settle();
  h.respond('/api/batches/B', batch('B')); await creating;
  assert.equal(h.el('batch-title').textContent, 'Batch B');
  assert.equal(h.el('export-batch').disabled, false);
});

test('late batch creation cannot replace a newer batch selection', async () => {
  const h = await harness();
  h.run("addSource({name:'note.txt',kind:'txt',content:'example'})");
  h.el('title').value = 'Example'; h.el('mode').value = 'rules';
  const creating = h.el('generate-batch').onclick();
  const selecting = h.run("selectBatch('B')"); h.respond('/api/batches/B', batch('B')); await selecting;
  h.respond('/api/batches', { id: 'A' }); await creating;
  assert.equal(h.run('activeBatchId'), 'B');
  assert.equal(h.requests.some(item => item.url === '/api/batches/A'), false);
  assert.equal(h.el('batch-title').textContent, 'Batch B');
});

test('late batch creation after switching workspace never selects the old batch', async () => {
  const h = await harness();
  h.run("addSource({name:'note.txt',kind:'txt',content:'example'})");
  h.el('title').value = 'Example'; h.el('mode').value = 'rules';
  const creating = h.el('generate-batch').onclick();
  h.el('switch-workspace').onclick(); h.respond('/api/batches', { id: 'A' }); await creating;
  assert.equal(h.run('activeBatchId'), null);
  assert.equal(h.requests.some(item => item.url === '/api/batches/A'), false);
  assert.equal(h.el('batch-panel').hidden, true);
});

test('batch polling and ZIP cannot use an obsolete or loading batch', async () => {
  const h = await harness();
  const a = h.run("selectBatch('A')"); h.respond('/api/batches/A', batch('A', false)); await a;
  assert.equal(h.timers.length, 1); h.timers.shift()();
  const old = h.take('/api/batches/A');
  const b = h.run("selectBatch('B')");
  assert.equal(h.el('export-batch').disabled, true);
  await h.el('export-batch').onclick();
  assert.equal(h.requests.some(item => item.url.includes('/export/zip')), false);
  h.respond('/api/batches/B', batch('B')); await b;
  old.resolve(h.response(batch('A'))); await settle();
  assert.equal(h.el('batch-title').textContent, 'Batch B');
  const downloading = h.el('export-batch').onclick();
  h.respond('/api/batches/B/export/zip', 'zip B'); await downloading;
  assert.equal(h.downloads[0].name, '批次-B.zip');
});

test('late comparison results cannot cross a workspace boundary', async () => {
  const h = await harness(); h.el('compare-left').value = 'A'; h.el('compare-right').value = 'B';
  const comparing = h.el('compare').onclick(); h.el('switch-workspace').onclick();
  h.respond('/api/compare?left=A&right=B', { left:{title:'Old A'}, right:{title:'Old B'}, note:'old', sources:[], metrics:[] }); await comparing;
  assert.equal(h.el('comparison').hidden, true);
  assert.equal(h.el('comparison').children.length, 0);
});

test('changing or refreshing saved versions discards an in-flight report comparison', async () => {
  const h = await harness();
  const versions = [
    { id: 'v1', name: '初稿', saved_at: '2026-12-08T10:00:00Z' },
    { id: 'v2', name: '修订', saved_at: '2026-12-08T11:00:00Z' },
  ];
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;
  h.respond('/api/jobs/A/versions', { versions }); await settle();
  h.el('report-version-changes-only').checked = false;
  const oldComparison = h.el('report-version-compare-button').onclick();
  const old = h.take('/api/jobs/A/compare?left=v1&right=v2&changes_only=false');
  h.el('report-version-left').value = 'v2'; h.el('report-version-left').onchange();
  h.el('report-version-right').value = 'v1'; h.el('report-version-right').onchange();
  old.resolve(h.response({ left: versions[0], right: versions[1], sections: [] })); await oldComparison;
  assert.equal(h.el('report-version-results').children.length, 0);
  assert.equal(h.el('report-version-status').textContent, '已更改所选版本，请重新比较。');
  assert.equal(h.el('report-version-compare-button').disabled, false);

  const newest = h.el('report-version-compare-button').onclick();
  const reversed = { left: versions[1], right: versions[0], sections: [] };
  h.respond('/api/jobs/A/compare?left=v2&right=v1&changes_only=false', reversed); await newest;
  assert.match(h.el('report-version-results').children[0].textContent, /^修订.* → 初稿/);

  const beforeRefresh = h.el('report-version-compare-button').onclick();
  const stale = h.take('/api/jobs/A/compare?left=v2&right=v1&changes_only=false');
  const refreshing = h.run("loadReportVersions('A', true)");
  stale.resolve(h.response(reversed)); await beforeRefresh;
  assert.equal(h.el('report-version-results').children.length, 0);
  assert.equal(h.el('report-version-status').textContent, '正在读取保存版本…');
  assert.equal(h.el('report-version-compare-button').disabled, true);
  h.respond('/api/jobs/A/versions', { versions }); await refreshing;
  assert.equal(h.el('report-version-compare-button').disabled, false);
});

test('all six report templates have distinct labels and batch options', async () => {
  const h = await harness();
  assert.deepEqual(Object.keys(h.run('templateNames')).sort(), ['ab','comparison','finance','overview','risk','study'].sort());
  assert.equal(h.el('dependency-options').children.length, 6);
});

test('source validation rejects empty content and enforces the per-file bound', async () => {
  const h = await harness();
  assert.throws(() => h.run("addSource({name:'empty.txt',kind:'txt',content:'  '})"), /资料内容不能为空/);
  assert.throws(() => h.run("addSource({name:'large.txt',kind:'txt',content:'x'.repeat(1048577)})"), /1 MiB/);
  assert.equal(h.el('sources').children.length, 0);
});

test('source validation enforces source count and aggregate bounds', async () => {
  const h = await harness();
  for(let i=0;i<8;i++) h.run(`addSource({name:'${i}.txt',kind:'txt',content:'x'})`);
  assert.throws(() => h.run("addSource({name:'9.txt',kind:'txt',content:'x'})"), /最多添加 8/);
});

test('removing a source updates the editor list', async () => {
  const h=await harness();h.run("addSource({name:'a.txt',kind:'txt',content:'hello'})");
  assert.equal(h.el('sources').children.length,1);
  h.el('sources').children[0].children[2].onclick();
  assert.equal(h.el('sources').children.length,0);
});

test('creating a new report clears selected report and batch state', async () => {
  const h=await harness();h.run("addSource({name:'a.txt',kind:'txt',content:'hello'})");
  h.run("selectBatch('B')");h.el('new-report').onclick();
  assert.equal(h.run('activeBatchId'),null);assert.equal(h.run('activeId'),null);
  assert.equal(h.el('batch-panel').hidden,true);assert.equal(h.el('sources').children.length,0);
});

test('canceling new report preserves unsaved report content', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A'); job.markdown = '# 原始内容';
  h.respond('/api/jobs/A', job); await selecting;
  const editor = h.el('report-markdown-editor');
  editor.value = '# 未保存的内容'; editor.oninput();
  h.setConfirm(false);
  const requestCount = h.requests.length;
  h.el('new-report').onclick();

  assert.equal(h.requests.length, requestCount);
  assert.equal(h.run('activeId'), 'A');
  assert.equal(editor.value, '# 未保存的内容');
});

test('canceling new report preserves unsaved cover and footer edits', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  const job = report('A');
  job.brand_kit = {name: 'Product Team', cover_title: 'Existing cover', footer_text: 'Internal'};
  h.respond('/api/jobs/A', job); await selecting;
  const cover = h.el('report-brand-cover-title');
  cover.value = 'Unsaved cover'; cover.dispatchEvent({type: 'input', target: cover});
  h.setConfirm(false);
  const requestCount = h.requests.length;
  h.el('new-report').onclick();

  assert.equal(h.requests.length, requestCount);
  assert.equal(h.run('activeId'), 'A');
  assert.equal(cover.value, 'Unsaved cover');
});

test('failed job shows retry action and keeps exports disabled', async () => {
  const h=await harness();const selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A','Failed','failed'));await selecting;
  assert.equal(h.el('retry').hidden,false);assert.equal(h.el('export-md').disabled,true);
});

test('cancelled job shows retry action without pretending it has a report', async () => {
  const h=await harness();const selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A','Cancelled','cancelled'));await selecting;
  assert.equal(h.el('retry').hidden,false);assert.equal(h.el('preview').hidden,true);
});

test('retry endpoint creates a new selection and remains workspace bounded', async () => {
  const h=await harness();const selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A','Failed','failed'));await selecting;
  const retry=h.el('retry').onclick(), request=h.take('/api/jobs/A/retry');
  request.resolve(h.response({id:'B'}));await settle();
  h.respond('/api/jobs/B',report('B'));await retry;
  assert.equal(h.run('activeId'),'B');
});

test('a stale retry response cannot change a newer workspace selection', async () => {
  const h=await harness();let selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A','Failed','failed'));await selecting;
  const retry=h.el('retry').onclick(), request=h.take('/api/jobs/A/retry');
  h.el('switch-workspace').onclick();request.resolve(h.response({id:'B'}));await retry;
  assert.equal(h.run('activeId'),null);assert.equal(h.requests.some(x=>x.url==='/api/jobs/B'),false);
});

test('faithfulness panel distinguishes evidence matches from unsupported values', async () => {
  const h=await harness(),job=report('A');
  job.faithfulness={verified:1,unverified:1,claims:[{text:'Value 12',status:'verified',evidence:['metric total']},{text:'Value 99',status:'unverified',evidence:[]}]};
  const selecting=h.run("selectJob('A')");h.respond('/api/jobs/A',job);await selecting;
  assert.equal(h.el('claim-panel').hidden,false);assert.match(h.el('claim-count').textContent,/1 条已核验/);
  assert.match(h.el('claim-list').children[0].children[0].textContent,/已核验/);
  assert.match(h.el('claim-list').children[1].children[0].textContent,/未匹配/);
});

test('reports without faithfulness evidence do not show a misleading badge panel', async () => {
  const h=await harness(),selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A'));await selecting;
  assert.equal(h.el('claim-panel').hidden,true);
});

test('chart export is disabled when there is no selected chart', async () => {
  const h=await harness();const selecting=h.run("selectJob('A')");
  const job=report('A');job.evidence=[{}];h.respond('/api/jobs/A',job);await selecting;
  await h.el('export-svg').onclick();
  assert.equal(h.requests.some(item=>item.url.includes('/charts/')),false);
});

test('retry stays disabled during a single in-flight retry request', async () => {
  const h=await harness();const selecting=h.run("selectJob('A')");
  h.respond('/api/jobs/A',report('A','Failed','failed'));await selecting;
  const retry=h.el('retry').onclick();assert.equal(h.el('retry').disabled,true);
  h.reject('/api/jobs/A/retry',new Error('retry error'));await retry;
  assert.equal(h.el('retry').disabled,false);
});

test('completed report restores its latest executive summary without a load error', async () => {
  const h = await harness(), selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;
  const context = h.take('/api/jobs/A/executive-summary');
  const history = h.take('/api/jobs/A/executive-summary/versions');
  const latest = {id: 'summary-1', markdown: '# Restored summary',
    selected_sections: ['overview'], saved_at: '2026-11-06T00:00:00Z'};
  context.resolve(h.response({title: 'Report A', sections: [
    {id: 'overview', title: 'Overview'}, {id: 'details', title: 'Details'},
  ], latest}));
  history.resolve(h.response({versions: [latest]}));
  await settle();

  assert.equal(h.el('executive-summary-panel').hidden, false);
  assert.equal(h.el('executive-summary-editor').value, latest.markdown);
  assert.equal(h.el('executive-summary-version').value, latest.id);
  assert.deepEqual(h.el('executive-summary-sections').querySelectorAll('input').map(input => input.checked), [true, false]);
  assert.match(h.el('executive-summary-status').textContent, /已恢复最近保存的摘要/);
});

async function restoreSummaryForCopy(h) {
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;
  const context = h.take('/api/jobs/A/executive-summary');
  const history = h.take('/api/jobs/A/executive-summary/versions');
  const latest = {id: 'summary-1', markdown: '# Restored summary',
    selected_sections: ['overview'], saved_at: '2026-11-06T00:00:00Z'};
  context.resolve(h.response({title: 'Report A', sections: [
    {id: 'overview', title: 'Overview'}, {id: 'details', title: 'Details'},
  ], latest}));
  history.resolve(h.response({versions: [latest]}));
  await settle();
  return latest.markdown;
}

test('executive summary copies through the clipboard API', async () => {
  const h = await harness();
  const markdown = await restoreSummaryForCopy(h);

  await h.el('executive-summary-copy').onclick();

  assert.deepEqual(h.clipboardWrites, [markdown]);
  assert.equal(h.legacyClipboardWrites.length, 0);
  assert.match(h.el('executive-summary-status').textContent, /已复制到剪贴板/);
});

test('executive summary uses the legacy clipboard command when the clipboard API is unavailable', async () => {
  const h = await harness();
  const markdown = await restoreSummaryForCopy(h);
  h.run('navigator.clipboard = undefined');

  await h.el('executive-summary-copy').onclick();

  assert.deepEqual(h.legacyClipboardWrites, [markdown]);
  assert.equal(h.documentBody.children.length, 0);
  assert.match(h.el('executive-summary-status').textContent, /已复制到剪贴板/);
});

test('executive summary selects its text when both clipboard methods fail', async () => {
  const h = await harness();
  await restoreSummaryForCopy(h);
  h.run('navigator.clipboard = undefined');
  h.setLegacyCopyResult(false);

  await h.el('executive-summary-copy').onclick();

  assert.equal(h.el('executive-summary-editor').selected, true);
  assert.match(h.el('executive-summary-status').textContent, /正文已选中/);
});

test('completed report loads when an executive summary control is missing', async () => {
  const h = await harness({ missingElements: ['executive-summary-editor'] });
  const selecting = h.run("selectJob('A')");
  h.respond('/api/jobs/A', report('A')); await selecting;

  assert.equal(h.el('executive-summary-editor'), null);
  assert.equal(h.requests.some(({ url }) => url.includes('/executive-summary')), false);
});

test('batch submission forwards retries and selected dependency mapping', async () => {
  const h=await harness();h.run("addSource({name:'a.txt',kind:'txt',content:'hello'})");
  h.el('title').value='Work';h.el('batch-retries').value='2';
  h.checkedTemplates.splice(3);const creating=h.el('generate-batch').onclick();
  const request=h.take('/api/batches'),body=JSON.parse(request.options.body);
  assert.equal(body.retries,2);assert.deepEqual(body.dependencies,{});
  request.resolve(h.response({id:'C'}));await settle();h.respond('/api/batches/C',batch('C'));await creating;
});

test('diff display filters rows with unchanged metrics only when selected', async () => {
  const h=await harness();const comparison=h.run("document.getElementById('comparison')");
  const row={hidden:false,dataset:{changed:'false'}};
  comparison.querySelectorAll=()=>[row];h.el('diff-changed').checked=true;
  h.el('diff-changed').onchange();assert.equal(row.hidden,true);
  row.dataset.changed='true';h.el('diff-changed').onchange();assert.equal(row.hidden,false);
});

test('theme selector defaults to a supported light mode', async () => {
 const h=await harness();assert.equal(h.el('chart-theme').value,'');
 h.el('chart-theme').value='dark';assert.equal(h.el('chart-theme').value,'dark');
});
test('comparison filter starts unchecked', async () => {
 const h=await harness();assert.equal(h.el('diff-changed').checked,undefined);
});
test('template options expose all six required template IDs', async () => {
 const h=await harness();assert.equal(h.run("ALL_TEMPLATES.join('|')"),'study|comparison|overview|finance|ab|risk');
});

const groupedSummaryDownloadButtons = [
  'grouped-summary-export-markdown', 'grouped-summary-export',
  'grouped-summary-export-xlsx', 'grouped-summary-export-pdf', 'grouped-summary-export-html',
];

function groupedSummaryFixture(groupColumns = ['区域']) {
  const total = '18014398509481986.2469135780246913578';
  const average = '9007199254740993.1234567890123456789';
  return {
    group_column: groupColumns[0], group_columns: groupColumns, metric_column: '金额',
    groups: [{group: '', group_values: groupColumns.length === 2 ? ['华|东', ''] : [''], count: 2, total, average}],
    totals: {count: 2, total, average}, row_count: 3, skipped_rows: 1,
    markdown: '# CSV 分组汇总\n',
  };
}

async function loadGroupedSummary(h, name = '数据.csv', columns = ['区域', '业务线', '金额']) {
  const file = {name};
  const loading = h.el('grouped-summary-file').onchange({target: {files: [file]}});
  const request = h.take('/api/grouped-csv-summary/columns');
  assert.equal(request.options.body.get('file'), file);
  request.resolve(h.response({columns}));
  await loading;
  return file;
}

async function generateGroupedSummary(h, result = groupedSummaryFixture()) {
  const generating = h.el('grouped-summary-run').onclick();
  const request = h.take('/api/grouped-csv-summary');
  request.resolve(h.response(result));
  await generating;
  return request;
}

test('CSV 分组汇总默认单维，显示空白分组、精确小数和总计', async () => {
  assert.match(indexSource, /id="grouped-summary-group-2"[^>]*disabled/);
  assert.match(indexSource, /id="grouped-summary-export-markdown"[^>]*disabled/);
  assert.match(indexSource, /id="grouped-summary-export-html"[^>]*disabled/);
  assert.match(indexSource, /↓ 下载独立 HTML/);
  assert.match(indexSource, /空分组值显示为“（空白）”/);
  const h = await harness();
  await loadGroupedSummary(h);
  assert.equal(h.run('csvCrosstabDisplayValue(1234.5)'), (1234.5).toLocaleString(undefined, {maximumFractionDigits: 20}));
  assert.equal(h.el('grouped-summary-group').value, '区域');
  assert.equal(h.el('grouped-summary-group-2').value, '');
  assert.equal(h.el('grouped-summary-group-2').children[0].textContent, '不使用第二分组字段');
  assert.equal(h.el('grouped-summary-group-2').children.find(option => option.value === '区域').disabled, true);
  assert.equal(h.el('grouped-summary-metric').value, '金额');
  assert.equal(h.el('grouped-summary-run').disabled, false);
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));

  const result = groupedSummaryFixture();
  const request = await generateGroupedSummary(h, result);
  assert.equal(request.options.body.get('group_column_2'), '');
  assert.equal(h.el('grouped-summary-result').hidden, false);
  assert.equal(h.el('grouped-summary-group-heading').textContent, '区域');
  assert.equal(h.el('grouped-summary-group-heading-2').hidden, true);
  const rows = h.el('grouped-summary-rows').children;
  assert.deepEqual(rows[0].children.map(cell => cell.textContent), ['（空白）', '2', result.totals.total, result.totals.average]);
  assert.deepEqual(rows[1].children.map(cell => cell.textContent), ['总计', '2', result.totals.total, result.totals.average]);
  assert.equal(rows[1].children[0].colSpan, 1);
  assert.equal(h.el('grouped-summary-meta').textContent, 'CSV 共 3 行 · 汇总 1 组 · 跳过 1 行');
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, false));
});

test('CSV 双维分组按独立字段渲染动态表头并保留分隔符与空白', async () => {
  const h = await harness();
  await loadGroupedSummary(h);
  h.el('grouped-summary-group-2').value = '业务线';
  h.el('grouped-summary-group-2').onchange();
  const result = groupedSummaryFixture(['区域', '业务线']);
  const request = await generateGroupedSummary(h, result);
  assert.equal(request.options.body.get('group_column'), '区域');
  assert.equal(request.options.body.get('group_column_2'), '业务线');
  assert.equal(request.options.body.get('metric_column'), '金额');
  assert.equal(h.el('grouped-summary-group-heading').textContent, '区域');
  assert.equal(h.el('grouped-summary-group-heading-2').hidden, false);
  assert.equal(h.el('grouped-summary-group-heading-2').textContent, '业务线');
  const rows = h.el('grouped-summary-rows').children;
  assert.deepEqual(rows[0].children.map(cell => cell.textContent), ['华|东', '（空白）', '2', result.totals.total, result.totals.average]);
  assert.equal(rows[1].children[0].colSpan, 2);

  h.el('grouped-summary-group-2').value = '';
  h.el('grouped-summary-group-2').onchange();
  await generateGroupedSummary(h);
  assert.equal(h.el('grouped-summary-group-heading-2').hidden, true);
  assert.equal(h.el('grouped-summary-rows').children[0].children.length, 4);
});

test('CSV 分组字段重复时禁止请求，并显示中文提示', async () => {
  const h = await harness();
  await loadGroupedSummary(h);
  await generateGroupedSummary(h);
  h.el('grouped-summary-group-2').value = '区域';
  h.el('grouped-summary-group-2').onchange();
  assert.equal(h.el('grouped-summary-run').disabled, true);
  assert.equal(h.el('grouped-summary-status').dataset.error, 'true');
  assert.match(h.el('grouped-summary-status').textContent, /两个分组字段不能相同/);
  assert.equal(h.el('grouped-summary-result').hidden, true);
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));
  const requestCount = h.requests.length;
  await h.el('grouped-summary-run').onclick();
  assert.equal(h.requests.length, requestCount);

  h.el('grouped-summary-group-2').value = '业务线';
  h.el('grouped-summary-group-2').onchange();
  assert.equal(h.el('grouped-summary-run').disabled, false);
  assert.equal(h.el('grouped-summary-status').dataset.error, 'false');
  h.el('grouped-summary-group').value = '业务线';
  h.el('grouped-summary-group').onchange();
  assert.equal(h.el('grouped-summary-run').disabled, true);
  assert.match(h.el('grouped-summary-status').textContent, /两个分组字段不能相同/);
});

test('CSV 双维分组的 Markdown、CSV、Excel、PDF 和独立 HTML 下载均携带当前字段', async () => {
  const h = await harness();
  const file = await loadGroupedSummary(h);
  h.el('grouped-summary-group-2').value = '业务线';
  h.el('grouped-summary-group-2').onchange();
  await generateGroupedSummary(h, groupedSummaryFixture(['区域', '业务线']));
  for (const [button, endpoint, extension] of [
    ['grouped-summary-export-markdown', '/api/grouped-csv-summary/export.md', 'md'],
    ['grouped-summary-export', '/api/grouped-csv-summary/export', 'csv'],
    ['grouped-summary-export-xlsx', '/api/grouped-csv-summary/export.xlsx', 'xlsx'],
    ['grouped-summary-export-pdf', '/api/grouped-csv-summary/export.pdf', 'pdf'],
    ['grouped-summary-export-html', '/api/grouped-csv-summary/export.html', 'html'],
  ]) {
    const downloading = h.el(button).onclick();
    const request = h.take(endpoint);
    assert.equal(request.options.method, 'POST');
    assert.equal(request.options.body.get('file'), file);
    assert.equal(request.options.body.get('group_column'), '区域');
    assert.equal(request.options.body.get('group_column_2'), '业务线');
    assert.equal(request.options.body.get('metric_column'), '金额');
    groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));
    request.resolve(h.response(`导出 ${extension}`));
    await downloading;
    assert.equal(h.downloads.at(-1).name, `CSV分组汇总.${extension}`);
    assert.equal(h.downloadBlobs.at(-1), `导出 ${extension}`);
    groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, false));
  }
});

test('更改第二分组字段后丢弃旧统计与 Markdown 下载响应', async () => {
  const h = await harness();
  await loadGroupedSummary(h);
  const generating = h.el('grouped-summary-run').onclick();
  const oldSummary = h.take('/api/grouped-csv-summary');
  h.el('grouped-summary-group-2').value = '业务线';
  h.el('grouped-summary-group-2').onchange();
  oldSummary.resolve(h.response(groupedSummaryFixture()));
  await generating;
  assert.equal(h.el('grouped-summary-result').hidden, true);
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));

  await generateGroupedSummary(h, groupedSummaryFixture(['区域', '业务线']));
  const downloading = h.el('grouped-summary-export-markdown').onclick();
  const oldDownload = h.take('/api/grouped-csv-summary/export.md');
  h.el('grouped-summary-group-2').value = '';
  h.el('grouped-summary-group-2').onchange();
  oldDownload.resolve(h.response('过期 Markdown'));
  await downloading;
  assert.equal(h.downloads.length, 0);
  assert.equal(h.el('grouped-summary-result').hidden, true);
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));
});

test('更换 CSV 后不接受旧列名或下载结果，并重置可选第二维', async () => {
  const h = await harness();
  const oldLoading = h.el('grouped-summary-file').onchange({target: {files: [{name: '旧.csv'}]}});
  const oldColumns = h.take('/api/grouped-csv-summary/columns');
  await loadGroupedSummary(h, '新.csv');
  oldColumns.resolve(h.response({columns: ['旧字段', '旧金额']}));
  await oldLoading;
  assert.equal(h.el('grouped-summary-group').value, '区域');
  assert.equal(h.el('grouped-summary-metric').value, '金额');
  h.el('grouped-summary-group-2').value = '业务线';
  h.el('grouped-summary-group-2').onchange();
  await generateGroupedSummary(h, groupedSummaryFixture(['区域', '业务线']));
  const downloading = h.el('grouped-summary-export').onclick();
  const oldDownload = h.take('/api/grouped-csv-summary/export');
  await loadGroupedSummary(h, '第三份.csv');
  oldDownload.resolve(h.response('过期 CSV'));
  await downloading;
  assert.equal(h.downloads.length, 0);
  assert.equal(h.el('grouped-summary-group-2').value, '');
  assert.equal(h.el('grouped-summary-result').hidden, true);
  groupedSummaryDownloadButtons.forEach(id => assert.equal(h.el(id).disabled, true));
});

test('更改第一分组或数值字段会使已有汇总及全部下载失效', async () => {
  const h = await harness();
  await loadGroupedSummary(h);
  for (const id of ['grouped-summary-group', 'grouped-summary-metric']) {
    await generateGroupedSummary(h);
    h.el(id).value = '业务线';
    h.el(id).onchange();
    assert.equal(h.el('grouped-summary-result').hidden, true);
    assert.match(h.el('grouped-summary-status').textContent, /请重新生成汇总/);
    groupedSummaryDownloadButtons.forEach(button => assert.equal(h.el(button).disabled, true));
  }
});
