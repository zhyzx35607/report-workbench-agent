"use strict";
const $ = id => document.getElementById(id);
let workspace = localStorage.getItem("report-workspace") || crypto.randomUUID();
localStorage.setItem("report-workspace", workspace);
let sources = [], activeId = null, stream = null, activeJob = null;
let reportEditorSourceId = null, reportEditorDirty = false;
let chapterReorderReportId = null, chapterReorderSections = [], chapterReorderUndo = [];
let chapterReorderRequest = 0, chapterReorderTimer = null, chapterReorderLoadedMarkdown = null;
let chapterReorderPendingSave = null, chapterReorderStructure = null, chapterReorderBusy = false;
let reportChartBlocks = [], reportChartBlockEditor = null, reportSectionChecklists = [];
let reportChartSourceRevision = 0, reportChartSourceRequest = 0, reportChartSourceMarkdown = null, reportChartSourceTimer = null;
let reportChartBaseline = null;
let reportVersionsReportId = null, reportVersions = [], reportVersionsRequest = 0, reportCompareRequest = 0;
let reportVersionDetails = new Map(), reportVersionSectionsRequest = 0;
let reportVersionHistorySelectedId = null, reportVersionHistoryDetailsRequest = 0;
let reportVersionHistoryRestoreRequest = 0, reportVersionHistoryRestoreBusy = false;
let reviewCommentsReportId = null, reviewComments = [], reviewCommentsProgress = {}, reviewCommentRequest = 0;
let reviewShareReportId = null, reviewShareActive = false, reviewShareUrl = '', reviewShareRequest = 0;
let reportOutlineReportId = null, reportOutlineRequest = 0, reportOutlineSections = [], reportOutlineFallbackTextarea = null;
let reportSourceIndexReportId = null, reportSourceIndexRequest = 0, reportSourceIndexMarkdown = null;
let reportTablesReportId = null, reportTablesRequest = 0, reportTablesCatalog = [], reportTableSelection = new Set(), reportTablesTitle = '';
let reportTableRefreshRequest = 0, reportTableRefreshBusy = false, reportTableRefreshCommitting = false, reportTableRefreshPreview = null;
let executiveSummaryReportId = null, executiveSummaryRequest = 0, executiveSummaryVersions = [];
let executiveSummarySavedId = null, executiveSummaryDirty = false, executiveSummaryBusy = false, executiveSummaryReportTitle = '';
let executiveSummarySourceSections = [];
let selectionVersion = 0, historyVersion = 0;
let activeBatchId = null, batchVersion = 0, batchHistoryVersion = 0, compareVersion = 0;
let editionCompareVersion = 0, editionComparisonState = null, editionSectionMatches = {};
let presentationReport = null, presentationRequestVersion = 0;
let printLayoutRequestVersion = 0;
let printLayoutStyleRequestVersion = 0;
let printLayoutStyles = [];
let citationCheckVersion = 0, citationPendingAction = null, citationCheckMarkdown = null;
let brandKits = [], activeBrandKitId = null, brandKitLogoDataUrl = '', reportBrandLogoDataUrl = '';
let brandKitPreviewUrl = null, brandKitRequestVersion = 0, reportBrandDirty = false, reportBrandSelectionDirty = false;
let reusableBlocks = [], reusableBlocksWorkspace = null, reusableBlocksRequest = 0, reusableBlocksEditingId = null, reusableBlocksSearchTimer = null, reusableBlocksFormBaseline = null;
let reportMarkdownSelection = null;
const templateNames = {study:'学习复盘', comparison:'数据对比', overview:'资料综述'};
const statusNames = {queued:"等待中", running:"生成中", completed:"已完成", failed:"失败", cancelled:"已取消"};
const modeNames = {rules:"规则模式", model:"直接模型解读", agent:"报告智能体"};

function notice(message = "") { $("notice").textContent = message; $("notice").hidden = !message; }
function textNode(tag, text, className) { const node=document.createElement(tag);node.textContent=text;if(className)node.className=className;return node; }
function clearCitationCheck() {
  citationCheckVersion++;
  citationPendingAction = null;
  citationCheckMarkdown = null;
  $('citation-check-results').hidden = true;
  $('citation-check-groups').replaceChildren();
  $('citation-check-summary').textContent = '';
  $('citation-check-next-step').textContent = '';
  $('citation-check-continue').hidden = true;
  $('citation-check-status').textContent = '';
}
function issueLocation(issue, category = '') {
  const editor = $('report-markdown-editor'), markdown = editor.value || '';
  const lines = markdown.split('\n');
  const checkedMarkdown = citationCheckMarkdown;
  const stale = checkedMarkdown !== null && checkedMarkdown !== markdown;
  const title = String(issue?.section_title || '').trim();
  const sectionBounds = () => {
    if (!title) return null;
    const wanted = title.toLocaleLowerCase().replace(/^#+\s*/, '').replace(/\s+/g, ' ');
    const start = lines.findIndex(line => {
      const heading = line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/)?.[2]?.trim();
      return heading && (heading.toLocaleLowerCase().replace(/\s+/g, ' ') === wanted || heading.toLocaleLowerCase().includes(wanted));
    });
    if (start < 0) return null;
    const level = lines[start].match(/^\s{0,3}(#{1,6})/)?.[1].length || 6;
    let end = lines.length;
    for (let i = start + 1; i < lines.length; i++) {
      const nextLevel = lines[i].match(/^\s{0,3}(#{1,6})\s+/)?.[1].length;
      if (nextLevel && nextLevel <= level) { end = i; break; }
    }
    return {start, end};
  };
  if (stale && issue?.text) {
    const bounds = sectionBounds();
    const start = bounds?.start ?? 0, end = bounds?.end ?? lines.length;
    const exactLine = lines.findIndex((line, index) => index >= start && index < end && line.trim() === String(issue.text).trim());
    if (exactLine >= 0) return {lineNumber: exactLine + 1, lines};
  }
  if (stale && title) {
    const bounds = sectionBounds();
    return bounds ? {lineNumber: bounds.start + 1, lines} : null;
  }
  if (stale) return null;
  let lineNumber = Number(issue?.line);
  if (!Number.isInteger(lineNumber) || lineNumber < 1 || lineNumber > lines.length) lineNumber = 0;
  if (!lineNumber && title) {
    const wanted = title.toLocaleLowerCase().replace(/^#+\s*/, '').replace(/\s+/g, ' ');
    const index = lines.findIndex(line => {
      const heading = line.match(/^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/)?.[1]?.trim();
      return heading && (heading.toLocaleLowerCase().replace(/\s+/g, ' ') === wanted || heading.toLocaleLowerCase().includes(wanted));
    });
    if (index >= 0) lineNumber = index + 1;
  }
  if (!lineNumber && issue?.section_id) {
    const slug = String(issue.section_id).toLocaleLowerCase();
    const index = lines.findIndex(line => line.match(/^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/)?.[1]?.trim().toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-') === slug);
    if (index >= 0) lineNumber = index + 1;
  }
  if (!lineNumber && !title && (category === 'unused_sources' || issue?.kind === 'unused_source')) {
    const index = lines.findIndex(line => /^\s{0,3}#{1,6}\s+(参考来源|参考文献|references|sources)\s*#*\s*$/i.test(line));
    if (index >= 0) lineNumber = index + 1;
  }
  return lineNumber ? {lineNumber, lines} : null;
}
function locateCitationIssue(issue, category = '') {
  const location = issueLocation(issue, category);
  if (!location) return;
  $('report-editor').open = true;
  const editor = $('report-markdown-editor');
  const start = location.lines.slice(0, location.lineNumber - 1).reduce((total, line) => total + line.length + 1, 0);
  const end = start + (location.lines[location.lineNumber - 1]?.length || 0);
  editor.focus();
  editor.setSelectionRange(start, end);
  editor.scrollIntoView({behavior: 'smooth', block: 'center'});
}
function renderCitationCheck(result, pendingAction = null) {
  const groups = [
    ['missing_references', '正文引用缺少来源'],
    ['invalid_citations', '无效引用标记'],
    ['unused_sources', '未被正文引用的来源'],
  ];
  const list = $('citation-check-groups');
  list.replaceChildren();
  let total = 0;
  for (const [key, label] of groups) {
    const issues = Array.isArray(result?.[key]) ? result[key] : [];
    total += issues.length;
    const group = document.createElement('section');
    group.className = 'citation-check-group';
    const heading = document.createElement('h4');
    heading.append(textNode('span', label), textNode('small', `${issues.length} 项`));
    group.append(heading);
    if (!issues.length) group.append(textNode('p', '未发现此类问题。', 'citation-check-empty'));
    else {
      const items = document.createElement('ul');
      for (const issue of issues) {
        const item = document.createElement('li');
        const details = document.createElement('div'); details.className = 'citation-check-issue-details';
        const marker = issue?.marker || issue?.citation || issue?.source || issue?.text || issue?.message || '引用条目';
        details.append(textNode('strong', String(marker)));
        const location = issueLocation(issue, key);
        const locationText = [issue?.section_title, location ? `第 ${location.lineNumber} 行` : ''].filter(Boolean).join(' · ');
        if (locationText) details.append(textNode('small', locationText));
        const explanation = issue?.message || issue?.reason;
        if (explanation && marker !== explanation) details.append(textNode('p', String(explanation)));
        item.append(details);
        const jump = textNode('button', location ? '定位章节' : '无章节位置');
        jump.type = 'button'; jump.className = 'button secondary'; jump.disabled = !location;
        if (location) jump.onclick = () => locateCitationIssue(issue, key);
        item.append(jump); items.append(item);
      }
      group.append(items);
    }
    list.append(group);
  }
  $('citation-check-title').textContent = pendingAction ? `操作前引用检查 · ${pendingAction.label}` : '引用检查结果';
  $('citation-check-summary').textContent = total ? `发现 ${total} 项需要复核；可定位到报告正文对应行。` : '未发现缺失引用、无效标记或未使用来源。';
  $('citation-check-next-step').textContent = pendingAction ? (total ? '请复核上方结果，确认后可继续导出或打印。' : '检查通过，确认后继续。') : '';
  $('citation-check-continue').hidden = !pendingAction;
  $('citation-check-continue').textContent = pendingAction ? (total ? `仍然${pendingAction.label}` : `继续${pendingAction.label}`) : '';
  citationPendingAction = pendingAction;
  $('citation-check-results').hidden = false;
  $('citation-check-results').scrollIntoView({behavior: 'smooth', block: 'nearest'});
  return total;
}
async function runCitationCheck({useDraft = true, pendingAction = null} = {}) {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return null;
  const id = activeId, owner = workspace, version = ++citationCheckVersion;
  const checkedMarkdown = useDraft ? $('report-markdown-editor').value : (activeJob.markdown || '');
  $('citation-check-status').textContent = '正在检查引用…';
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/citation-check`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(useDraft ? {markdown: checkedMarkdown} : {}),
    });
    const result = await response.json();
    if (owner !== workspace || id !== activeId || version !== citationCheckVersion) return null;
    citationCheckMarkdown = checkedMarkdown;
    $('citation-check-status').textContent = '';
    renderCitationCheck(result, pendingAction);
    return result;
  } catch (error) {
    if (owner === workspace && id === activeId && version === citationCheckVersion) {
      $('citation-check-status').textContent = error.message;
      if (pendingAction) {
        citationPendingAction = null;
        $('citation-check-title').textContent = '引用检查失败';
        $('citation-check-summary').textContent = error.message;
        $('citation-check-groups').replaceChildren();
        $('citation-check-continue').hidden = true;
        $('citation-check-results').hidden = false;
        $('citation-check-results').scrollIntoView({behavior: 'smooth', block: 'nearest'});
      }
    }
    return null;
  }
}
async function checkBeforeAction(label, action) {
  return runCitationCheck({useDraft: false, pendingAction: {label, action}});
}
async function api(path, options = {}) {
  const headers = {"X-Workspace-Id": workspace, ...options.headers};
  const response = await fetch(path, {...options, headers});
  if (!response.ok) {
    let detail;
    try { detail = (await response.json()).detail; } catch { detail = "请求失败"; }
    throw new Error(Array.isArray(detail) ? detail.map(v=>v.msg).join("；") : detail || `请求失败 (${response.status})`);
  }
  return response;
}
function brandKitFormPayload() {
  return {
    name: $('brand-kit-name').value,
    cover_title: $('brand-kit-cover-title').value,
    cover_subtitle: $('brand-kit-cover-subtitle').value,
    cover_text: $('brand-kit-cover-text').value,
    logo_text: $('brand-kit-logo-text').value,
    logo_data_url: brandKitLogoDataUrl,
    footer_text: $('brand-kit-footer-text').value,
    primary_color: $('brand-kit-primary-color').value,
    accent_color: $('brand-kit-accent-color').value,
  };
}
function reportBrandKitPayload() {
  return {
    name: (activeJob?.brand_kit?.name || activeJob?.title || '报告样式').slice(0, 100),
    cover_title: $('report-brand-cover-title').value,
    cover_subtitle: $('report-brand-cover-subtitle').value,
    cover_text: $('report-brand-cover-text').value,
    logo_text: $('report-brand-logo-text').value,
    logo_data_url: reportBrandLogoDataUrl,
    footer_text: $('report-brand-footer-text').value,
    primary_color: $('report-brand-primary-color').value,
    accent_color: $('report-brand-accent-color').value,
  };
}
function setBrandKitPreview(html) {
  const nextUrl = URL.createObjectURL(new Blob([html], {type: 'text/html'}));
  $('brand-kit-preview').src = nextUrl;
  if (brandKitPreviewUrl) URL.revokeObjectURL(brandKitPreviewUrl);
  brandKitPreviewUrl = nextUrl;
}
function updateBrandKitSelectors() {
  const managerValue = activeBrandKitId || '';
  const newReportValue = $('brand-kit-id').value;
  const reportValue = $('report-brand-kit-select').value;
  const managerOptions = [textNode('option', '新建样式')];
  managerOptions[0].value = '';
  const newReportOptions = [textNode('option', '不套用团队样式')];
  newReportOptions[0].value = '';
  const reportOptions = [textNode('option', '选择已保存样式')];
  reportOptions[0].value = '';
  for (const kit of brandKits) {
    for (const options of [managerOptions, newReportOptions, reportOptions]) {
      const option = textNode('option', kit.name);
      option.value = kit.id;
      options.push(option);
    }
  }
  $('brand-kit-saved-select').replaceChildren(...managerOptions);
  $('brand-kit-id').replaceChildren(...newReportOptions);
  $('report-brand-kit-select').replaceChildren(...reportOptions);
  $('brand-kit-saved-select').value = brandKits.some(kit => kit.id === managerValue) ? managerValue : '';
  $('brand-kit-id').value = brandKits.some(kit => kit.id === newReportValue) ? newReportValue : '';
  const currentReportKitId = activeJob?.brand_kit?.id || reportValue;
  $('report-brand-kit-select').value = brandKits.some(kit => kit.id === currentReportKitId) ? currentReportKitId : '';
}
function showBrandKitInForm(kit) {
  activeBrandKitId = kit?.id || null;
  $('brand-kit-name').value = kit?.name || '';
  $('brand-kit-cover-title').value = kit?.cover_title || '';
  $('brand-kit-cover-subtitle').value = kit?.cover_subtitle || '';
  $('brand-kit-cover-text').value = kit?.cover_text || '';
  $('brand-kit-logo-text').value = kit?.logo_text || '';
  $('brand-kit-footer-text').value = kit?.footer_text || '';
  $('brand-kit-primary-color').value = kit?.primary_color || '#236b60';
  $('brand-kit-accent-color').value = kit?.accent_color || '#b88a4a';
  brandKitLogoDataUrl = kit?.logo_data_url || '';
  $('brand-kit-logo-file').value = '';
  $('brand-kit-logo-name').textContent = brandKitLogoDataUrl ? '已保存标识图片' : '未选择图片';
  $('brand-kit-save-new').disabled = !$('brand-kit-name').value.trim();
  $('brand-kit-save').disabled = !activeBrandKitId;
  $('brand-kit-delete').disabled = !activeBrandKitId;
  $('brand-kit-saved-select').value = activeBrandKitId || '';
}
function showReportBrandKit(kit) {
  $('report-brand-cover-title').value = kit?.cover_title || '';
  $('report-brand-cover-subtitle').value = kit?.cover_subtitle || '';
  $('report-brand-cover-text').value = kit?.cover_text || '';
  $('report-brand-logo-text').value = kit?.logo_text || '';
  $('report-brand-footer-text').value = kit?.footer_text || '';
  $('report-brand-primary-color').value = kit?.primary_color || '#236b60';
  $('report-brand-accent-color').value = kit?.accent_color || '#b88a4a';
  reportBrandLogoDataUrl = kit?.logo_data_url || '';
  $('report-brand-logo-file').value = '';
  $('report-brand-logo-name').textContent = reportBrandLogoDataUrl ? '已保存标识图片' : '未选择图片';
  $('report-brand-kit-select').value = kit?.id && brandKits.some(value => value.id === kit.id) ? kit.id : '';
  reportBrandDirty = false;
  reportBrandSelectionDirty = false;
  $('report-brand-kit-status').textContent = '';
}
function markReportBrandDirty() {
  reportBrandDirty = true;
  $('report-brand-kit-status').textContent = '封面与页脚有未保存编辑';
  $('report-brand-kit-save').disabled = !activeJob || activeJob.id !== activeId || activeJob.status !== 'completed';
}
function readBrandKitImage(file) {
  if (!file) return Promise.resolve('');
  if (!['image/png', 'image/jpeg', 'image/webp', 'image/gif'].includes(file.type)) {
    return Promise.reject(new Error('请选择 PNG、JPEG、WebP 或 GIF 图片。'));
  }
  if (file.size > 1024 * 1024) return Promise.reject(new Error('标识图片不能超过 1 MiB。'));
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取标识图片失败。'));
    reader.readAsDataURL(file);
  });
}
async function refreshBrandKits(selectedId = activeBrandKitId) {
  const requestVersion = ++brandKitRequestVersion, owner = workspace;
  try {
    const kits = await (await api('/api/brand-kits')).json();
    if (requestVersion !== brandKitRequestVersion || owner !== workspace) return;
    brandKits = kits;
    activeBrandKitId = kits.some(kit => kit.id === selectedId) ? selectedId : null;
    updateBrandKitSelectors();
    if (selectedId && !activeBrandKitId) showBrandKitInForm(null);
    $('brand-kit-status').textContent = kits.length ? `已保存 ${kits.length} 个团队样式` : '还没有团队样式';
  } catch (error) {
    if (requestVersion === brandKitRequestVersion && owner === workspace) $('brand-kit-status').textContent = error.message;
  }
}
async function previewBrandKit() {
  const owner = workspace;
  $('brand-kit-status').textContent = '正在生成预览…';
  try {
    const response = await api('/api/brand-kits/preview', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(brandKitFormPayload()),
    });
    const html = await response.text();
    if (owner !== workspace) return;
    setBrandKitPreview(html);
    $('brand-kit-status').textContent = '预览已更新';
  } catch (error) {
    if (owner === workspace) $('brand-kit-status').textContent = error.message;
  }
}
async function saveBrandKit(update) {
  const owner = workspace;
  const id = activeBrandKitId;
  if (!$('brand-kit-name').value.trim()) {
    $('brand-kit-status').textContent = '请填写样式名称';
    $('brand-kit-name').focus();
    return;
  }
  const path = update ? `/api/brand-kits/${encodeURIComponent(id)}` : '/api/brand-kits';
  $('brand-kit-status').textContent = '正在保存…';
  try {
    const kit = await (await api(path, {
      method: update ? 'PUT' : 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(brandKitFormPayload()),
    })).json();
    if (owner !== workspace) return;
    await refreshBrandKits(kit.id);
    if (owner !== workspace) return;
    showBrandKitInForm(kit);
    $('brand-kit-status').textContent = update ? '团队样式已更新' : '团队样式已保存';
  } catch (error) {
    if (owner === workspace) $('brand-kit-status').textContent = error.message;
  }
}
async function deleteBrandKit() {
  if (!activeBrandKitId) return;
  const id = activeBrandKitId, owner = workspace;
  if (!window.confirm('删除所选团队样式？已套用到报告的样式不会受影响。')) return;
  $('brand-kit-status').textContent = '正在删除…';
  try {
    await api(`/api/brand-kits/${encodeURIComponent(id)}`, {method: 'DELETE'});
    if (owner !== workspace) return;
    showBrandKitInForm(null);
    await refreshBrandKits();
    if (owner === workspace) $('brand-kit-status').textContent = '团队样式已删除';
  } catch (error) {
    if (owner === workspace) $('brand-kit-status').textContent = error.message;
  }
}
async function applyBrandKitToReport() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const id = activeId, kitId = $('report-brand-kit-select').value, owner = workspace;
  if (!kitId) {
    $('report-brand-kit-status').textContent = '请先选择已保存的团队样式';
    return;
  }
  if (reportBrandDirty && !window.confirm('这份报告的封面或页脚有未保存修改。套用团队样式会覆盖这些内容，仍要继续吗？')) return;
  $('report-brand-kit-status').textContent = '正在套用…';
  try {
    const updated = await (await api(`/api/jobs/${encodeURIComponent(id)}/brand-kit`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({brand_kit_id: kitId}),
    })).json();
    if (owner !== workspace || activeId !== id) return;
    reportBrandDirty = false;
    reportBrandSelectionDirty = false;
    renderJob(updated);
    $('preview').src = `/api/jobs/${encodeURIComponent(id)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
    $('report-brand-kit-status').textContent = '团队样式已套用，可逐项修改后保存';
  } catch (error) {
    if (owner === workspace && activeId === id) $('report-brand-kit-status').textContent = error.message;
  }
}
async function saveReportBrandKit() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const id = activeId, owner = workspace;
  $('report-brand-kit-status').textContent = '正在保存封面与页脚…';
  try {
    const updated = await (await api(`/api/jobs/${encodeURIComponent(id)}/brand-kit`, {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(reportBrandKitPayload()),
    })).json();
    if (owner !== workspace || activeId !== id) return;
    reportBrandDirty = false;
    renderJob(updated);
    $('preview').src = `/api/jobs/${encodeURIComponent(id)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
    $('report-brand-kit-status').textContent = '报告封面与页脚已保存';
  } catch (error) {
    if (owner === workspace && activeId === id) $('report-brand-kit-status').textContent = error.message;
  }
}
function resetReportChartSources(markdown = $('report-markdown-editor').value) {
  clearTimeout(reportChartSourceTimer);
  reportChartSourceTimer = null;
  reportChartSourceRevision++;
  reportChartSourceRequest++;
  reportChartSourceMarkdown = markdown;
  reportChartBlockEditor?.invalidateSources();
}
function refreshReportEditorDirty() {
  if (!activeJob || activeJob.id !== activeId) return;
  const markdown = $('report-markdown-editor').value;
  renderReportSourceCitationList(markdown);
  if (markdown !== reportChartSourceMarkdown) {
    resetReportChartSources(markdown);
    const revision = reportChartSourceRevision;
    reportChartSourceTimer = setTimeout(() => {
      reportChartSourceTimer = null;
      if (revision === reportChartSourceRevision) reportChartBlockEditor?.refreshSources();
    }, 350);
  }
  reportEditorDirty = (markdown !== (activeJob.markdown || '') && markdown !== reportChartBaseline?.markdown) ||
    JSON.stringify(reportChartBlocks) !== JSON.stringify(activeJob.chart_blocks || []) ||
    JSON.stringify(reportSectionChecklists) !== JSON.stringify(activeJob.section_checklists || []);
  $('report-editor-status').textContent = reportEditorDirty ? '有未保存编辑' : '';
  updateReportVersionDocxStatus();
  if (reportEditorDirty && !reportTableRefreshCommitting && (reportTableRefreshPreview || reportTableRefreshBusy)) {
    invalidateReportTableRefresh('报告有未保存编辑，已清除 CSV 预览。保存报告后请重新预览。');
  } else {
    updateReportTableRefreshActions();
  }
}
function isReportMarkdownPositionEscaped(markdown, index) {
  let backslashes = 0;
  for (let cursor = index - 1; cursor >= 0 && markdown[cursor] === '\\'; cursor--) backslashes++;
  return backslashes % 2 === 1;
}
function reportMarkdownCodeRanges(markdown) {
  const ranges = [];
  let offset = 0, fenceCharacter = null, fenceSize = 0, fenceStart = 0;
  for (const line of markdown.split(/(?<=\n)/)) {
    const lineEnd = offset + line.length;
    const content = line.replace(/\r?\n$/, '');
    const fenceMatch = content.match(/^ {0,3}(`{3,}|~{3,})/);
    if (fenceCharacter) {
      if (fenceMatch) {
        const marker = fenceMatch[1];
        if (marker[0] === fenceCharacter && marker.length >= fenceSize && !content.slice(fenceMatch[0].length).trim()) {
          ranges.push([fenceStart, lineEnd]);
          fenceCharacter = null;
        }
      }
      offset = lineEnd;
      continue;
    }
    if (fenceMatch && !isReportMarkdownPositionEscaped(content, fenceMatch.index + fenceMatch[0].indexOf(fenceMatch[1]))) {
      const marker = fenceMatch[1];
      fenceCharacter = marker[0];
      fenceSize = marker.length;
      fenceStart = offset;
      offset = lineEnd;
      continue;
    }
    let cursor = 0;
    while (cursor < content.length) {
      if (content[cursor] !== '`' || isReportMarkdownPositionEscaped(content, cursor)) {
        cursor++;
        continue;
      }
      let runEnd = cursor + 1;
      while (runEnd < content.length && content[runEnd] === '`') runEnd++;
      const marker = content.slice(cursor, runEnd);
      let close = runEnd;
      let found = false;
      while (close < content.length) {
        close = content.indexOf(marker, close);
        if (close < 0) break;
        const beforeIsBacktick = close > 0 && content[close - 1] === '`';
        const after = close + marker.length;
        const afterIsBacktick = after < content.length && content[after] === '`';
        if (!beforeIsBacktick && !afterIsBacktick) {
          ranges.push([offset + cursor, offset + after]);
          cursor = after;
          found = true;
          break;
        }
        close = after;
      }
      if (!found) cursor = runEnd;
    }
    offset = lineEnd;
  }
  if (fenceCharacter) ranges.push([fenceStart, markdown.length]);
  return ranges;
}
function reportSourceName(source, index) {
  if (!source || typeof source !== 'object') return `来源 ${index}`;
  return String(source.name || source.title || source.source_name || source.url || `来源 ${index}`);
}
function reportSourceCitationIndices(markdown, sourceCount) {
  const ranges = reportMarkdownCodeRanges(markdown);
  const indices = [], seen = new Set();
  let rangeIndex = 0;
  for (const match of markdown.matchAll(/\[\^source-(\d+)\]/g)) {
    while (rangeIndex < ranges.length && ranges[rangeIndex][1] <= match.index) rangeIndex++;
    if (rangeIndex < ranges.length && ranges[rangeIndex][0] <= match.index && match.index < ranges[rangeIndex][1]) continue;
    if (isReportMarkdownPositionEscaped(markdown, match.index)) continue;
    const index = Number(match[1]);
    if (index < 1 || index > sourceCount || seen.has(index)) continue;
    seen.add(index);
    indices.push(index);
  }
  return indices;
}
function renderReportSourceCitationList(markdown = $('report-markdown-editor').value || '') {
  const list = $('report-cited-source-list');
  const status = $('report-source-citation-status');
  if (!list || !status) return;
  list.replaceChildren();
  const reportSources = Array.isArray(activeJob?.sources) ? activeJob.sources : [];
  if (!reportSources.length) {
    status.textContent = '当前报告没有可引用来源。';
    return;
  }
  const cited = reportSourceCitationIndices(markdown, reportSources.length);
  status.textContent = cited.length ? `正文已引用 ${cited.length} 个来源：` : '正文尚未引用来源。';
  for (const index of cited) {
    list.append(textNode('li', `[^source-${index}] ${reportSourceName(reportSources[index - 1], index)}`));
  }
}
function renderReportSourceCitationTools() {
  const select = $('report-source-citation-select');
  const button = $('insert-report-source-citation');
  if (!select || !button) return;
  const previousValue = select.value;
  const reportSources = Array.isArray(activeJob?.sources) ? activeJob.sources : [];
  select.replaceChildren();
  for (let index = 0; index < reportSources.length; index++) {
    const option = document.createElement('option');
    option.value = String(index + 1);
    option.textContent = `${index + 1}. ${reportSourceName(reportSources[index], index + 1)}`;
    select.append(option);
  }
  select.disabled = reportSources.length === 0;
  button.disabled = reportSources.length === 0 || activeJob?.status !== 'completed';
  if (reportSources.some((_, index) => String(index + 1) === previousValue)) select.value = previousValue;
  renderReportSourceCitationList();
}
function insertReportSourceCitation() {
  const editor = $('report-markdown-editor');
  const sourceIndex = Number($('report-source-citation-select').value);
  const reportSources = Array.isArray(activeJob?.sources) ? activeJob.sources : [];
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed' ||
      !Number.isInteger(sourceIndex) || sourceIndex < 1 || sourceIndex > reportSources.length) return;
  const value = editor.value;
  const liveSelection = {start: editor.selectionStart, end: editor.selectionEnd};
  const selection = liveSelection.start !== liveSelection.end
    ? liveSelection
    : (reportMarkdownSelection || {start: value.length, end: value.length});
  const start = Math.max(0, Math.min(selection.start, value.length));
  const end = Math.max(start, Math.min(selection.end, value.length));
  editor.setRangeText(`[^source-${sourceIndex}]`, start, end, 'end');
  reportMarkdownSelection = {start: editor.selectionStart, end: editor.selectionEnd};
  editor.dispatchEvent(new Event('input', {bubbles: true}));
  editor.focus();
}
function clearChapterReorderState() {
  chapterReorderRequest++;
  clearTimeout(chapterReorderTimer);
  chapterReorderTimer = null;
  chapterReorderReportId = null;
  chapterReorderSections = [];
  chapterReorderUndo = [];
  chapterReorderLoadedMarkdown = null;
  chapterReorderPendingSave = null;
  chapterReorderStructure = null;
  chapterReorderBusy = false;
  $('chapter-reorder-tree').replaceChildren();
  $('chapter-reorder-status').textContent = '';
  $('undo-chapter-reorder').disabled = true;
  $('chapter-reorder-preview').hidden = true;
}
function renderChapterReorderTree() {
  const tree = $('chapter-reorder-tree');
  const items = new Map(chapterReorderSections.map(section => [section.anchor, {...section, children: []}]));
  const roots = [];
  for (const section of chapterReorderSections) {
    const item = items.get(section.anchor);
    const parent = items.get(section.parent_anchor);
    (parent ? parent.children : roots).push(item);
  }
  const renderItems = (sections, parentList) => {
    sections.forEach((section, index) => {
      const item = document.createElement('li');
      item.setAttribute('role', 'treeitem');
      item.dataset.anchor = section.anchor;
      item.draggable = true;
      const row = document.createElement('div');
      row.className = 'chapter-reorder-item-row';
      const label = textNode('span', `${section.number}. ${section.display_title}`, 'chapter-reorder-item-label');
      row.append(label);
      const actions = document.createElement('div');
      actions.className = 'chapter-reorder-item-actions';
      const siblings = section.parent_anchor
        ? items.get(section.parent_anchor)?.children || []
        : roots;
      const actionButtons = [
        ['上移', 'move_up', index === 0],
        ['下移', 'move_down', index === siblings.length - 1],
        ['缩进', 'indent', index === 0 && !section.parent_anchor],
        ['取消缩进', 'outdent', !section.parent_anchor],
      ];
      for (const [labelText, type, disabled] of actionButtons) {
        const button = textNode('button', labelText, 'button secondary');
        button.type = 'button';
        button.disabled = Boolean(disabled) || chapterReorderBusy;
        button.setAttribute('aria-label', `${labelText}“${section.display_title}”`);
        button.onclick = event => {
          event.stopPropagation();
          applyChapterReorder({type, anchor: section.anchor}).catch(error => setChapterReorderStatus(error.message));
        };
        actions.append(button);
      }
      row.append(actions);
      item.append(row);
      item.addEventListener('dragstart', event => {
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', section.anchor);
        event.dataTransfer.setData('application/x-report-chapter', section.anchor);
      });
      item.addEventListener('dragend', clearChapterDropStyles);
      item.addEventListener('dragover', event => {
        if (chapterReorderBusy) return;
        event.preventDefault();
        const placement = chapterDropPlacement(event, item);
        clearChapterDropStyles();
        item.classList.add(`is-drop-${placement}`);
        event.dataTransfer.dropEffect = 'move';
      });
      item.addEventListener('dragleave', event => {
        if (!item.contains(event.relatedTarget)) item.classList.remove('is-drop-before', 'is-drop-after', 'is-drop-inside');
      });
      item.addEventListener('drop', event => {
        event.preventDefault();
        const sourceAnchor = event.dataTransfer.getData('application/x-report-chapter') || event.dataTransfer.getData('text/plain');
        const placement = chapterDropPlacement(event, item);
        clearChapterDropStyles();
        if (!sourceAnchor || sourceAnchor === section.anchor) return;
        applyChapterReorder({type: 'move', anchor: sourceAnchor, target_anchor: section.anchor, placement})
          .catch(error => setChapterReorderStatus(error.message));
      });
      parentList.append(item);
      if (section.children.length) {
        const children = document.createElement('ul');
        children.setAttribute('role', 'group');
        renderItems(section.children, children);
        item.append(children);
      }
    });
  };
  tree.replaceChildren();
  if (!roots.length) {
    tree.append(textNode('li', '当前内容没有可调整的章节。'));
  } else renderItems(roots, tree);
  $('undo-chapter-reorder').disabled = chapterReorderUndo.length === 0 || chapterReorderBusy;
}
function clearChapterDropStyles() {
  $('chapter-reorder-tree').querySelectorAll('.is-drop-before,.is-drop-after,.is-drop-inside')
    .forEach(item => item.classList.remove('is-drop-before', 'is-drop-after', 'is-drop-inside'));
}
function chapterDropPlacement(event, item) {
  const bounds = item.getBoundingClientRect();
  const verticalPosition = bounds.height ? (event.clientY - bounds.top) / bounds.height : 0.5;
  if (event.clientX > bounds.left + bounds.width * 0.78) return 'inside';
  return verticalPosition < 0.25 ? 'before' : 'after';
}
function setChapterReorderStatus(message) {
  $('chapter-reorder-status').textContent = message;
}
function renderChapterReorderPreview(structure) {
  const renderRows = (id, rows) => {
    const list = $(id);
    list.replaceChildren();
    for (const section of rows || []) {
      const item = textNode('li', `${section.number}. ${section.display_title}`);
      item.style.marginLeft = `${Math.max(0, Number(section.level || 1) - 1) * 12}px`;
      list.append(item);
    }
  };
  const movedCount = structure?.moved?.length || 0;
  const renumberedCount = structure?.renumbered?.length || 0;
  renderRows('chapter-reorder-before-list', structure?.before);
  renderRows('chapter-reorder-after-list', structure?.after);
  $('chapter-reorder-preview-status').textContent = `位置或层级变化 ${movedCount} 项，编号变化 ${renumberedCount} 项。`;
  $('chapter-reorder-preview').hidden = false;
}
async function requestChapterReorder(markdown, operations = [], options = {}) {
  const reportId = activeId, owner = workspace;
  if (!reportId || activeJob?.id !== reportId || activeJob.status !== 'completed') return null;
  const requestId = ++chapterReorderRequest;
  chapterReorderReportId = reportId;
  if (options.busy) {
    chapterReorderBusy = true;
    renderChapterReorderTree();
  }
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(reportId)}/chapter-reorder`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({markdown, operations}),
    });
    const result = await response.json();
    if (requestId !== chapterReorderRequest || owner !== workspace || activeId !== reportId ||
        $('report-markdown-editor').value !== markdown) return null;
    chapterReorderSections = Array.isArray(result.sections) ? result.sections : [];
    chapterReorderLoadedMarkdown = markdown;
    chapterReorderStructure = result.structure || null;
    renderChapterReorderTree();
    if (result.markdown !== markdown && options.normalize !== false) {
      $('report-markdown-editor').value = result.markdown;
      chapterReorderLoadedMarkdown = result.markdown;
      refreshReportEditorDirty();
      refreshReportChecklistSections();
      refreshReviewCommentAnchors();
    }
    setChapterReorderStatus(chapterReorderSections.length
      ? `已载入 ${chapterReorderSections.length} 个章节。`
      : '当前内容没有可调整的章节。');
    return result;
  } finally {
    if (requestId === chapterReorderRequest) {
      chapterReorderBusy = false;
      renderChapterReorderTree();
    }
  }
}
async function applyChapterReorder(operation, undo = false) {
  if (chapterReorderBusy) return;
  const editor = $('report-markdown-editor');
  const previousMarkdown = editor.value;
  if (!undo) chapterReorderUndo.push(previousMarkdown);
  setChapterReorderStatus('正在调整章节…');
  try {
    const result = await requestChapterReorder(previousMarkdown, [operation], {busy: true});
    if (!result) {
      if (!undo) chapterReorderUndo.pop();
      return;
    }
    if (result.markdown !== previousMarkdown) {
      editor.value = result.markdown;
      refreshReportEditorDirty();
      refreshReportChecklistSections();
      refreshReviewCommentAnchors();
    }
    if (undo) chapterReorderUndo.pop();
    $('undo-chapter-reorder').disabled = chapterReorderUndo.length === 0;
  } catch (error) {
    if (!undo) chapterReorderUndo.pop();
    throw error;
  }
}
async function syncChapterReorder(markdown = $('report-markdown-editor').value) {
  clearTimeout(chapterReorderTimer);
  chapterReorderTimer = null;
  return requestChapterReorder(markdown, [], {normalize: false});
}
function scheduleChapterReorderRefresh() {
  chapterReorderRequest++;
  clearTimeout(chapterReorderTimer);
  chapterReorderTimer = setTimeout(() => {
    chapterReorderTimer = null;
    syncChapterReorder().catch(error => setChapterReorderStatus(error.message));
  }, 250);
  setChapterReorderStatus('章节内容已修改，正在更新结构…');
}
function updateChapterReorderOnJob(job) {
  if (job.status !== 'completed') {
    clearChapterReorderState();
    return;
  }
  const markdown = $('report-markdown-editor').value;
  if (chapterReorderReportId !== job.id || chapterReorderLoadedMarkdown !== markdown) {
    clearTimeout(chapterReorderTimer);
    chapterReorderTimer = null;
    syncChapterReorder(markdown).catch(error => setChapterReorderStatus(error.message));
  }
}
function renderReusableBlocks() {
  const list = $('reusable-block-list');
  if (!list) return;
  list.replaceChildren();
  if (!reusableBlocks.length) {
    list.append(textNode('p', $('reusable-block-search').value.trim() ? '没有匹配的片段。' : '还没有常用片段，可从选中文字收藏或新增片段。', 'report-reusable-block-empty'));
    return;
  }
  for (const block of reusableBlocks) {
    const row = document.createElement('article'); row.className = 'report-reusable-block-item';
    const info = document.createElement('div'); info.className = 'report-reusable-block-info';
    const heading = document.createElement('h4'); heading.append(document.createTextNode(block.name));
    heading.append(textNode('small', block.category || '通用'));
    const body = textNode('p', block.body.length > 240 ? `${block.body.slice(0, 240)}…` : block.body);
    info.append(heading, body);
    const actions = document.createElement('div'); actions.className = 'report-reusable-block-item-actions';
    const insert = textNode('button', '插入', 'button primary'); insert.type = 'button'; insert.setAttribute('aria-label', `插入片段“${block.name}”`); insert.onclick = () => insertReusableBlock(block);
    const edit = textNode('button', '编辑', 'button secondary'); edit.type = 'button'; edit.setAttribute('aria-label', `编辑片段“${block.name}”`); edit.onclick = () => openReusableBlockForm(block);
    const remove = textNode('button', '删除', 'button secondary'); remove.type = 'button'; remove.setAttribute('aria-label', `删除片段“${block.name}”`); remove.onclick = () => deleteReusableBlock(block);
    actions.append(insert, edit, remove); row.append(info, actions); list.append(row);
  }
}
async function refreshReusableBlocks(query = $('reusable-block-search').value) {
  const owner = workspace, request = ++reusableBlocksRequest;
  $('reusable-block-status').textContent = '正在加载常用片段…';
  try {
    const result = await (await api(`/api/reusable-blocks?query=${encodeURIComponent(query.trim())}`)).json();
    if (owner !== workspace || request !== reusableBlocksRequest) return;
    reusableBlocksWorkspace = owner;
    reusableBlocks = Array.isArray(result.blocks) ? result.blocks : [];
    renderReusableBlocks();
    $('reusable-block-status').textContent = `${reusableBlocks.length} 个片段`;
  } catch (error) {
    if (owner === workspace && request === reusableBlocksRequest) $('reusable-block-status').textContent = error.message;
  }
}
function openReusableBlockForm(block = null, body = '') {
  if (reusableBlocksFormIsDirty() && !window.confirm('常用片段有未保存的修改。切换编辑项会放弃这些修改，是否继续？')) return;
  reusableBlocksEditingId = block?.id || null;
  reusableBlocksFormBaseline = block
    ? {id: block.id, name: block.name, category: block.category || '通用', body: block.body}
    : {id: null, name: '', category: '通用', body: ''};
  $('reusable-block-name').value = block?.name || '';
  $('reusable-block-category').value = block?.category || '通用';
  $('reusable-block-body').value = block?.body || body;
  $('reusable-block-form-save').textContent = block ? '保存修改' : '保存片段';
  $('reusable-block-form').hidden = false;
  $('reusable-block-status').textContent = block ? '正在编辑片段。' : (body ? '选中文字已填入正文，请填写名称和分类。' : '填写名称、分类和正文后保存。');
  $('reusable-block-name').focus();
}
function reusableBlocksFormIsDirty() {
  const form = $('reusable-block-form'), baseline = reusableBlocksFormBaseline;
  return !form.hidden && baseline && (
    reusableBlocksEditingId !== baseline.id ||
    $('reusable-block-name').value !== baseline.name ||
    $('reusable-block-category').value !== baseline.category ||
    $('reusable-block-body').value !== baseline.body
  );
}
async function saveReusableBlock() {
  const name = $('reusable-block-name').value.trim();
  const category = $('reusable-block-category').value.trim();
  const body = $('reusable-block-body').value;
  if (!name || !category || !body.trim()) {
    $('reusable-block-status').textContent = '请填写片段名称、分类和正文。';
    return;
  }
  const owner = workspace, id = reusableBlocksEditingId;
  $('reusable-block-form-save').disabled = true;
  $('reusable-block-status').textContent = '正在保存片段…';
  try {
    await api(id ? `/api/reusable-blocks/${encodeURIComponent(id)}` : '/api/reusable-blocks', {
      method: id ? 'PUT' : 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, category, body}),
    });
    if (owner !== workspace) return;
    $('reusable-block-form').hidden = true;
    $('reusable-block-form').reset();
    $('reusable-block-category').value = '通用';
    reusableBlocksEditingId = null;
    reusableBlocksFormBaseline = null;
    if (!id) $('reusable-block-search').value = '';
    await refreshReusableBlocks();
    if (owner === workspace) $('reusable-block-status').textContent = id ? '片段已更新。' : '片段已保存。';
  } catch (error) {
    if (owner === workspace) $('reusable-block-status').textContent = error.message;
  } finally {
    if (owner === workspace) $('reusable-block-form-save').disabled = false;
  }
}
async function deleteReusableBlock(block) {
  if (!window.confirm(`删除常用片段“${block.name}”？`)) return;
  const owner = workspace;
  $('reusable-block-status').textContent = '正在删除片段…';
  try {
    await api(`/api/reusable-blocks/${encodeURIComponent(block.id)}`, {method: 'DELETE'});
    if (owner !== workspace) return;
    await refreshReusableBlocks();
    if (owner === workspace) $('reusable-block-status').textContent = '片段已删除。';
  } catch (error) {
    if (owner === workspace) $('reusable-block-status').textContent = error.message;
  }
}
function insertReusableBlock(block) {
  const editor = $('report-markdown-editor');
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') {
    $('reusable-block-status').textContent = '请先打开一份已完成报告，再插入常用片段。';
    return;
  }
  const value = editor.value;
  const liveSelection = {start: editor.selectionStart, end: editor.selectionEnd};
  const selection = liveSelection.start !== liveSelection.end
    ? liveSelection
    : (reportMarkdownSelection || {start: value.length, end: value.length});
  const start = selection.start, end = selection.end;
  const before = value.slice(0, start), after = value.slice(end);
  const prefix = !before ? '' : before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
  const suffix = !after ? '' : after.startsWith('\n\n') ? '' : after.startsWith('\n') ? '\n' : '\n\n';
  const insertion = `${prefix}${block.body}${suffix}`;
  editor.setRangeText(insertion, start, end, 'end');
  reportMarkdownSelection = {start: editor.selectionStart, end: editor.selectionEnd};
  editor.dispatchEvent(new Event('input', {bubbles: true}));
  $('reusable-block-status').textContent = '片段已插入草稿，请保存报告后应用到版本与打印预览。';
  editor.focus();
}
function checklistItemId() {
  return crypto.randomUUID ? crypto.randomUUID() : `checklist-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
function refreshReportChecklistSections() {
  const select = $('report-checklist-section');
  if (!select) return;
  const current = select.value;
  const sections = reviewCommentAnchors().filter(anchor => anchor.type === 'section').map(anchor => anchor.name);
  if (!sections.length) sections.push('报告正文');
  for (const group of reportSectionChecklists) {
    if (group.section && !sections.includes(group.section)) sections.push(group.section);
  }
  const options = sections.map(section => {
    const option = textNode('option', section);
    option.value = section;
    return option;
  });
  select.replaceChildren(...options);
  select.value = sections.includes(current) ? current : (sections[0] || '');
}
function renderReportChecklists() {
  const groupsNode = $('report-checklist-groups');
  if (!groupsNode) return;
  const allItems = reportSectionChecklists.flatMap(group => group.items || []);
  const completeCount = allItems.filter(item => item.completed === true).length;
  const pendingCount = allItems.length - completeCount;
  $('report-checklist-progress').textContent = allItems.length
    ? `已完成 ${completeCount}/${allItems.length} 项 · ${pendingCount} 项未完成`
    : '尚无核对项';
  groupsNode.replaceChildren();
  const pendingOnly = $('report-checklist-filter').value === 'pending';
  let visibleCount = 0;
  for (const group of reportSectionChecklists) {
    const items = (group.items || []).filter(item => !pendingOnly || item.completed !== true);
    if (!items.length) continue;
    visibleCount += items.length;
    const article = document.createElement('section');
    article.className = 'report-checklist-group';
    const heading = document.createElement('div');
    heading.className = 'report-checklist-group-heading';
    const sectionTitle = textNode('h4', group.section);
    const sectionSelect = document.createElement('select');
    sectionSelect.setAttribute('aria-label', `更改“${group.section}”核对清单所属章节`);
    sectionSelect.title = '更改核对清单所属章节';
    const sections = reviewCommentAnchors().filter(anchor => anchor.type === 'section').map(anchor => anchor.name);
    if (!sections.length) sections.push('报告正文');
    if (group.section && !sections.includes(group.section)) sections.push(group.section);
    sectionSelect.replaceChildren(...sections.map(section => {
      const option = textNode('option', section);
      option.value = section;
      return option;
    }));
    sectionSelect.value = group.section;
    sectionSelect.onchange = () => {
      const target = reportSectionChecklists.find(candidate => candidate !== group && candidate.section === sectionSelect.value);
      if (target) {
        target.items.push(...group.items);
        reportSectionChecklists = reportSectionChecklists.filter(candidate => candidate !== group);
      } else {
        group.section = sectionSelect.value;
      }
      refreshReportChecklistSections();
      renderReportChecklists();
      refreshReportEditorDirty();
    };
    const sectionCompleteCount = group.items.filter(item => item.completed === true).length;
    const sectionProgress = document.createElement('progress');
    sectionProgress.className = 'report-checklist-section-progress';
    sectionProgress.max = group.items.length;
    sectionProgress.value = sectionCompleteCount;
    sectionProgress.setAttribute('aria-label', `${group.section}完成进度`);
    const sectionProgressLabel = textNode('span', `已完成 ${sectionCompleteCount}/${group.items.length} 项`);
    const sectionProgressSummary = document.createElement('div');
    sectionProgressSummary.className = 'report-checklist-section-summary';
    sectionProgressSummary.append(sectionProgress, sectionProgressLabel);
    heading.append(
      sectionTitle,
      sectionSelect,
      sectionProgressSummary,
    );
    const list = document.createElement('div');
    list.className = 'report-checklist-items';
    for (const item of items) {
      const row = document.createElement('div');
      row.className = item.completed === true
        ? 'report-checklist-item-row is-completed'
        : 'report-checklist-item-row';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.checked = item.completed === true;
      checkbox.dataset.checklistItemId = item.id;
      checkbox.setAttribute('aria-label', `${group.section}：${item.text}，完成状态`);
      checkbox.onchange = () => {
        item.completed = checkbox.checked;
        refreshReportEditorDirty();
        renderReportChecklists();
        const visibleCheckboxes = [...groupsNode.querySelectorAll('input[type="checkbox"]')];
        const nextCheckbox = visibleCheckboxes.find(candidate => candidate.dataset.checklistItemId === item.id)
          || visibleCheckboxes[0];
        (nextCheckbox || $('report-checklist-filter')).focus();
      };
      const text = document.createElement('input');
      text.type = 'text';
      text.maxLength = 500;
      text.value = item.text;
      text.setAttribute('aria-label', `${group.section}核对内容`);
      text.className = 'report-checklist-item-text';
      text.oninput = () => {
        item.text = text.value;
        refreshReportEditorDirty();
      };
      const remove = textNode('button', '删除', 'button secondary');
      remove.type = 'button';
      remove.setAttribute('aria-label', `删除${group.section}中的核对项`);
      remove.onclick = () => {
        group.items = group.items.filter(candidate => candidate.id !== item.id);
        reportSectionChecklists = reportSectionChecklists.filter(candidate => candidate.items.length);
        refreshReportChecklistSections();
        renderReportChecklists();
        refreshReportEditorDirty();
      };
      row.append(checkbox, text, remove);
      list.append(row);
    }
    article.append(heading, list);
    groupsNode.append(article);
  }
  if (!visibleCount) {
    const empty = textNode('p', allItems.length ? '没有未完成的核对项。' : '还没有核对项，请选择章节并添加内容。', 'report-checklists-empty');
    groupsNode.append(empty);
  }
}
function addReportChecklistItem() {
  const section = $('report-checklist-section').value;
  const input = $('report-checklist-item');
  const value = input.value.trim();
  if (!value) {
    $('report-checklist-status').textContent = '请填写核对内容。';
    input.focus();
    return;
  }
  let group = reportSectionChecklists.find(candidate => candidate.section === section);
  if (!group) {
    group = {section, items: []};
    reportSectionChecklists.push(group);
  }
  group.items.push({id: checklistItemId(), text: value, completed: false});
  input.value = '';
  $('report-checklist-status').textContent = '已添加核对项，保存报告后生效。';
  renderReportChecklists();
  refreshReportEditorDirty();
  input.focus();
}
reportChartBlockEditor = window.ReportChartBlocks.mount($('report-chart-block-editor'), {
  blocks: [],
  onTables: async () => {
    const reportId = activeId, owner = workspace, editor = $('report-markdown-editor');
    if (!reportId || activeJob?.id !== reportId || activeJob.status !== 'completed') return null;
    const markdown = editor.value, revision = reportChartSourceRevision, request = ++reportChartSourceRequest;
    const current = () => owner === workspace && activeId === reportId && activeJob?.id === reportId &&
      revision === reportChartSourceRevision && request === reportChartSourceRequest && editor.value === markdown;
    try {
      const result = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/chart-tables`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({markdown}),
      })).json();
      if (!current()) return null;
      if (markdown === (activeJob.markdown || '')) {
        reportChartBaseline = {markdown: result.markdown, tableIds: result.tables.map(table => table.id)};
      }
      if (typeof result.markdown === 'string' && result.markdown !== markdown) {
        const next = result.markdown, start = editor.selectionStart, end = editor.selectionEnd;
        let prefix = 0, suffix = 0;
        while (prefix < markdown.length && prefix < next.length && markdown[prefix] === next[prefix]) prefix++;
        while (suffix < markdown.length - prefix && suffix < next.length - prefix && markdown[markdown.length - suffix - 1] === next[next.length - suffix - 1]) suffix++;
        const moveSelection = position => position <= prefix ? position :
          position >= markdown.length - suffix ? position + next.length - markdown.length : Math.min(position, next.length);
        editor.value = next;
        if (Number.isInteger(start) && Number.isInteger(end)) editor.setSelectionRange(moveSelection(start), moveSelection(end));
        reportChartSourceMarkdown = next;
        reportChartSourceRevision++;
        if (next !== reportChartBaseline?.markdown) refreshReportEditorDirty();
        refreshReportChecklistSections();
        refreshReviewCommentAnchors();
      }
      return result;
    } catch (error) {
      if (!current()) return null;
      throw error;
    }
  },
  onTablePreview: async (sourceTableId, config) => {
    const reportId = activeId, owner = workspace, markdown = $('report-markdown-editor').value;
    if (!reportId || activeJob?.id !== reportId || activeJob.status !== 'completed') return null;
    const revision = reportChartSourceRevision;
    const current = () => owner === workspace && activeId === reportId && activeJob?.id === reportId &&
      revision === reportChartSourceRevision && $('report-markdown-editor').value === markdown;
    try {
      const result = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/chart-tables/preview`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...config, markdown, source_table_id: sourceTableId}),
      })).json();
      return current() ? result : null;
    } catch (error) {
      if (!current()) return null;
      throw error;
    }
  },
  onPreview: async (file, config) => {
    const form = new FormData();
    form.append('file', file);
    if (config) Object.entries(config).forEach(([key, value]) => form.append(key, String(value)));
    return (await api('/api/chart-blocks/preview', {method: 'POST', body: form})).json();
  },
  onChange: blocks => {
    reportChartBlocks = blocks;
    refreshReportEditorDirty();
    refreshReviewCommentAnchors();
  },
  onReviewAnchor: block => {
    const anchor = {type: 'block', id: String(block.id), name: block.title || '数据图表'};
    const marker = document.createElement('div');
    marker.className = 'chart-block-review-marker';
    const count = reviewComments.filter(comment => comment.anchor_type === anchor.type && comment.anchor_id === anchor.id).length;
    marker.append(textNode('span', count ? `${count} 条意见` : '暂无意见', 'chart-block-review-count'));
    const button = textNode('button', '添加意见', 'button secondary');
    button.type = 'button';
    button.onclick = () => openReviewCommentForm(anchor);
    marker.append(button);
    return marker;
  },
});
function renderSources() {
  $("sources").replaceChildren();
  sources.forEach((source, index) => {
    const chip = document.createElement("div"); chip.className = "source-chip";
    const name = document.createElement("span"); name.textContent = source.name;
    const size = document.createElement("small"); size.textContent = `${(new TextEncoder().encode(source.content).length/1024).toFixed(1)} KiB`;
    const remove = document.createElement("button"); remove.textContent = "×"; remove.ariaLabel = `移除 ${source.name}`;
    remove.onclick = () => { sources.splice(index, 1); renderSources(); };
    chip.append(name, size, remove); $("sources").append(chip);
  });
}
function renderDocxImportSummary(job) {
  const panel = $('docx-import-summary');
  const summary = job.import_summary;
  if (job.template !== 'docx-import' || !summary) {
    panel.hidden = true;
    panel.replaceChildren();
    return;
  }
  panel.hidden = false;
  const counts = [
    ['标题', summary.headings], ['段落', summary.paragraphs], ['列表项', summary.list_items],
    ['表格', summary.tables], ['图片', summary.images],
  ].filter(([, value]) => Number.isFinite(value));
  const countText = counts.map(([label, value]) => `${label} ${value}`).join('、');
  panel.replaceChildren(
    textNode('h3', 'Word 导入摘要'),
    textNode('p', `已转换 ${countText || '文档正文'}。可在下方编辑区继续修改并保存。`),
  );
  if (Array.isArray(summary.limitations) && summary.limitations.length) {
    panel.append(textNode('p', '以下复杂排版未保留'));
    const list = document.createElement('ul');
    summary.limitations.forEach(item => list.append(textNode('li', item)));
    panel.append(list);
  }
}
function reportVersionDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '') : date.toLocaleString('zh-CN');
}
function reviewCommentDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '') : date.toLocaleString('zh-CN');
}
function reviewSectionSlug(label) {
  return label.normalize('NFKC').toLocaleLowerCase('zh-CN')
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-|-$/g, '') || encodeURIComponent(label.normalize('NFKC'));
}
function reviewCommentAnchors() {
  const markdown = $('report-markdown-editor').value || '';
  const headings = [...markdown.matchAll(/^#{1,6}\s+(.+?)\s*#*\s*$/gm)];
  const anchors = [{type: 'section', id: 'section:0', label: '报告正文', name: '报告正文', start: 0, end: 0}];
  const occurrences = new Map();
  headings.forEach(match => {
    const label = match[1].trim();
    const slug = reviewSectionSlug(label);
    const occurrence = (occurrences.get(slug) || 0) + 1;
    occurrences.set(slug, occurrence);
    const suffix = occurrence > 1 ? `-${occurrence}` : '';
    anchors.push({
      type: 'section', id: `section:heading:${slug}${suffix}`, label: `章节 · ${label}`, name: label,
      start: match.index, end: match.index + match[0].length,
    });
  });
  (reportChartBlocks || []).forEach((block, index) => {
    if (block.id) {
      const name = block.title || `图表 ${index + 1}`;
      anchors.push({type: 'block', id: String(block.id), label: `内容块 · ${name}`, name});
    }
  });
  return anchors;
}
function reviewCommentAnchorMatches(comment, anchor, anchors = reviewCommentAnchors()) {
  if (comment.anchor_type !== anchor.type) return false;
  if (comment.anchor_id === anchor.id) return true;
  if (anchor.type !== 'section') return false;
  const legacyTitle = (comment.anchor_id || '').trim();
  const titleMatches = anchors.filter(item => item.type === 'section' && item.name === legacyTitle);
  if (legacyTitle && titleMatches.length === 1 && titleMatches[0].id === anchor.id) return true;
  if (!/^section:\d+$/.test(comment.anchor_id || '')) return false;
  const label = (comment.anchor_label || '').trim();
  if (!label || label === '报告正文') return false;
  const matches = anchors.filter(item => item.type === 'section' && item.name === label);
  return matches.length === 1 && matches[0].id === anchor.id;
}
function refreshReviewCommentAnchors() {
  const select = $('review-comment-anchor');
  if (!select) return;
  const currentOptions = [...(select.options || select.children || [])];
  const current = select.selectedOptions?.[0] || currentOptions.find(option => option.value === select.value);
  const previous = `${current?.dataset.type || ''}:${select.value}`;
  const anchors = reviewCommentAnchors();
  select.replaceChildren(...anchors.map(anchor => {
    const option = textNode('option', anchor.label);
    option.value = anchor.id;
    option.dataset.type = anchor.type;
    option.dataset.label = anchor.name;
    return option;
  }));
  const matching = [...(select.options || select.children || [])].find(option => `${option.dataset.type}:${option.value}` === previous);
  if (matching) select.value = matching.value;
  renderReviewAnchors();
}
function openReviewCommentForm(anchor) {
  const select = $('review-comment-anchor');
  const option = [...(select.options || select.children || [])].find(item =>
    item.value === anchor.id && item.dataset.type === anchor.type);
  if (!option) {
    $('review-comment-status').textContent = '请先保存章节和内容块，再添加审阅意见。';
    return;
  }
  select.value = option.value;
  $('review-comment-status').textContent = '已选择意见位置，请填写反馈内容。';
  const body = $('review-comment-body');
  body.scrollIntoView?.({behavior: 'smooth', block: 'center'});
  body.focus();
}
function locateReviewSection(anchor) {
  if (anchor.type !== 'section') return;
  $('report-editor').open = true;
  const editor = $('report-markdown-editor');
  editor.focus();
  editor.setSelectionRange(anchor.start || 0, anchor.end || 0);
  editor.scrollIntoView({behavior: 'smooth', block: 'center'});
}
function renderReviewAnchors() {
  const list = $('review-anchor-list');
  if (!list) return;
  list.replaceChildren();
  const anchors = reviewCommentAnchors();
  const addRow = (anchor, matching, historical = false) => {
    const row = document.createElement('article');
    row.className = 'review-anchor-item';
    const details = document.createElement('div');
    details.className = 'review-anchor-item-details';
    details.append(textNode('strong', anchor.label));
    const count = matching.length;
    const openCount = matching.filter(comment => comment.status !== 'resolved').length;
    const resolvedCount = matching.length - openCount;
    const countLabel = $('review-comments-filter').value === 'all'
      ? `${openCount} 条未处理 · ${resolvedCount} 条已处理`
      : `${count} 条未处理`;
    const emptyLabel = $('review-comments-filter').value === 'all' ? '暂无审阅意见' : '暂无未处理意见';
    details.append(textNode('small', count ? countLabel : emptyLabel));
    row.append(details);
    if (!historical) {
      const locate = textNode('button', '定位章节', 'button secondary');
      locate.type = 'button';
      locate.onclick = () => locateReviewSection(anchor);
      row.append(locate);
      const add = textNode('button', '添加意见', 'button secondary');
      add.type = 'button';
      add.onclick = () => openReviewCommentForm(anchor);
      row.append(add);
    }
    if (matching.length) {
      const view = textNode('button', '查看讨论', 'review-anchor-view');
      view.type = 'button';
      view.onclick = () => {
        locateReviewSection(anchor);
        const card = document.getElementById(`review-comment-${encodeURIComponent(matching[0].id)}`);
        card?.scrollIntoView?.({behavior: 'smooth', block: 'center'});
        card?.focus?.();
      };
      row.append(view);
    }
    list.append(row);
  };
  anchors.forEach(anchor => {
    const matching = reviewComments.filter(comment => reviewCommentAnchorMatches(comment, anchor, anchors));
    addRow(anchor, matching);
  });
  const historical = new Map();
  reviewComments.forEach(comment => {
    if (comment.anchor_type !== 'section') return;
    if (anchors.some(anchor => reviewCommentAnchorMatches(comment, anchor, anchors))) return;
    const key = `${comment.anchor_id}\u0000${comment.anchor_label || ''}`;
    if (!historical.has(key)) historical.set(key, []);
    historical.get(key).push(comment);
  });
  historical.forEach((matching, key) => {
    const [, label] = key.split('\u0000');
    addRow({type: 'section', id: matching[0].anchor_id, label: `历史位置 · ${label || matching[0].anchor_id}`}, matching, true);
  });
}
function reviewCommentsExportEnabled() {
  return $('export-review-comments').checked;
}
function reviewCommentsQuery(separator) {
  return reviewCommentsExportEnabled() ? `${separator}include_review_comments=true` : '';
}
function includeTocQuery(separator) {
  return `${separator}include_toc=${$('include-toc').checked}`;
}
function renderReviewComments() {
  const list = $('review-comment-list');
  const progress = reviewCommentsProgress || {};
  const open = Number(progress.open ?? progress.unresolved ?? 0);
  const total = Number(progress.total ?? (reviewComments.length));
  const resolved = Number(progress.resolved ?? Math.max(0, total - open));
  const percent = Number(progress.progress_percent ?? (total ? Math.round(resolved * 100 / total) : 100));
  $('review-comments-progress').textContent = total
    ? `已处理 ${resolved}/${total} 条（${percent}%）· 未处理 ${open} 条`
    : '暂无审阅意见';
  list.replaceChildren();
  if (!reviewComments.length) {
    list.append(textNode('p', $('review-comments-filter').value === 'open' ? '当前没有未处理意见。' : '还没有审阅意见。', 'review-comments-empty'));
    renderReviewAnchors();
    return;
  }
  reviewComments.forEach(comment => {
    const card = document.createElement('article'); card.className = 'review-comment';
    card.id = `review-comment-${encodeURIComponent(comment.id)}`;
    card.tabIndex = -1;
    const header = document.createElement('div'); header.className = 'review-comment-header';
    const anchorKind = comment.anchor_type === 'block' ? '内容块' : '章节';
    const identity = textNode('strong', `${anchorKind} · ${comment.anchor_label || '报告正文'} · ${comment.author || '未署名'}`);
    const time = textNode('small', reviewCommentDate(comment.updated_at || comment.created_at));
    const state = textNode('span', comment.status === 'resolved' ? '已处理' : '未处理', `review-comment-state ${comment.status === 'resolved' ? 'resolved' : ''}`);
    header.append(identity, time, state);
    card.append(header, textNode('p', comment.body || '', 'review-comment-body-text'));
    const actions = document.createElement('div'); actions.className = 'review-comment-actions';
    const edit = textNode('button', '编辑', 'button secondary'); edit.type = 'button';
    edit.onclick = () => {
      const body = window.prompt('编辑审阅意见', comment.body || '');
      if (body === null || !body.trim()) return;
      updateReviewComment(comment.id, {body: body.trim()});
    };
    const toggle = textNode('button', comment.status === 'resolved' ? '重新打开' : '标记已处理', 'button secondary'); toggle.type = 'button';
    toggle.onclick = () => updateReviewComment(comment.id, {status: comment.status === 'resolved' ? 'open' : 'resolved'});
    actions.append(edit, toggle); card.append(actions);
    if (comment.replies?.length) {
      const replies = document.createElement('div'); replies.className = 'review-comment-replies';
      comment.replies.forEach(reply => {
        const item = document.createElement('div'); item.className = 'review-comment-reply';
        const meta = textNode('small', `${reply.author || '未署名'} · ${reviewCommentDate(reply.updated_at || reply.created_at)}`);
        const content = textNode('p', reply.body || '');
        const editReply = textNode('button', '编辑回复', 'button secondary'); editReply.type = 'button';
        editReply.onclick = () => {
          const body = window.prompt('编辑回复', reply.body || '');
          if (body === null || !body.trim()) return;
          updateReviewReply(comment.id, reply.id, body.trim());
        };
        item.append(meta, content, editReply); replies.append(item);
      });
      card.append(replies);
    }
    const replyForm = document.createElement('form'); replyForm.className = 'review-comment-reply-form';
    const replyBody = document.createElement('textarea'); replyBody.rows = 2; replyBody.maxLength = 5000; replyBody.required = true; replyBody.placeholder = '回复这条意见';
    const replyButton = textNode('button', '回复', 'button secondary'); replyButton.type = 'submit';
    replyForm.append(replyBody, replyButton);
    replyForm.onsubmit = event => {
      event.preventDefault();
      submitReviewReply(comment.id, replyBody.value.trim());
    };
    card.append(replyForm); list.append(card);
  });
  renderReviewAnchors();
}
async function loadReviewComments(reportId = activeId) {
  if (!reportId) return;
  const request = ++reviewCommentRequest, owner = workspace;
  reviewCommentsReportId = reportId;
  $('review-comment-status').textContent = '';
  try {
    const filter = $('review-comments-filter').value;
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/review-comments?status=${filter}`)).json();
    if (request !== reviewCommentRequest || owner !== workspace || activeId !== reportId) return;
    reviewComments = data.comments || [];
    reviewCommentsProgress = data.progress || {};
    reviewCommentsReportId = reportId;
    renderReviewComments();
  } catch (error) {
    if (request === reviewCommentRequest && owner === workspace && activeId === reportId) $('review-comment-status').textContent = error.message;
  }
}
async function updateReviewComment(commentId, body) {
  const reportId = activeId, owner = workspace;
  try {
    await api(`/api/jobs/${encodeURIComponent(reportId)}/review-comments/${encodeURIComponent(commentId)}`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    if (owner === workspace && reportId === activeId) await loadReviewComments(reportId);
  } catch (error) { if (owner === workspace && reportId === activeId) $('review-comment-status').textContent = error.message; }
}
async function updateReviewReply(commentId, replyId, body) {
  const reportId = activeId, owner = workspace;
  try {
    await api(`/api/jobs/${encodeURIComponent(reportId)}/review-comments/${encodeURIComponent(commentId)}/replies/${encodeURIComponent(replyId)}`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({body}),
    });
    if (owner === workspace && reportId === activeId) await loadReviewComments(reportId);
  } catch (error) { if (owner === workspace && reportId === activeId) $('review-comment-status').textContent = error.message; }
}
async function submitReviewReply(commentId, body) {
  if (!body) return;
  const reportId = activeId, owner = workspace;
  try {
    await api(`/api/jobs/${encodeURIComponent(reportId)}/review-comments/${encodeURIComponent(commentId)}/replies`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({body, author: $('review-comment-author').value.trim()}),
    });
    if (owner === workspace && reportId === activeId) await loadReviewComments(reportId);
  } catch (error) { if (owner === workspace && reportId === activeId) $('review-comment-status').textContent = error.message; }
}
async function submitReviewComment(body) {
  const anchor = $('review-comment-anchor').selectedOptions[0];
  const reportId = activeId, owner = workspace;
  if (!body || !anchor || !reportId) return;
  if (reportEditorDirty) {
    $('review-comment-status').textContent = '请先保存报告内容，再添加审阅意见。';
    return;
  }
  $('review-comment-status').textContent = '正在添加意见…';
  try {
    await api(`/api/jobs/${encodeURIComponent(reportId)}/review-comments`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        anchor_type: anchor.dataset.type, anchor_id: anchor.value, anchor_label: anchor.dataset.label,
        body, author: $('review-comment-author').value.trim(),
      }),
    });
    if (owner === workspace && reportId === activeId) {
      $('review-comment-body').value = '';
      await loadReviewComments(reportId);
    }
  } catch (error) {
    if (owner === workspace && reportId === activeId) $('review-comment-status').textContent = error.message;
  }
}
const reviewCommentForm = $('review-comment-form');
reviewCommentForm.onsubmit = event => {
  event.preventDefault();
  submitReviewComment($('review-comment-body').value.trim());
};
$('review-comments-filter').onchange = () => loadReviewComments();
function resetReviewShare() {
  reviewShareRequest++;
  reviewShareReportId = null;
  reviewShareActive = false;
  reviewShareUrl = '';
  $('review-share-panel').hidden = true;
  $('review-share-status').textContent = '';
  $('review-share-link').value = '';
  $('review-share-link-row').hidden = true;
  $('review-share-revoke').hidden = true;
  $('review-share-create').textContent = '生成审阅链接';
  $('review-share-create').disabled = false;
}
function renderReviewShare(message) {
  $('review-share-panel').hidden = !activeJob || activeJob.id !== activeId || activeJob.status !== 'completed';
  $('review-share-create').textContent = reviewShareActive ? '生成新链接' : '生成审阅链接';
  $('review-share-revoke').hidden = !reviewShareActive;
  $('review-share-link-row').hidden = !reviewShareUrl;
  $('review-share-link').value = reviewShareUrl;
  if (message !== undefined) $('review-share-status').textContent = message;
  else if (reviewShareUrl) $('review-share-status').textContent = '审阅链接已生成，可复制后发送给同事。';
  else if (reviewShareActive) $('review-share-status').textContent = '当前已有有效审阅链接，但本页面未保留其地址。生成新链接会使旧链接失效。';
  else $('review-share-status').textContent = '';
}
async function loadReviewShare(reportId = activeId) {
  if (!reportId) return;
  const request = ++reviewShareRequest, owner = workspace;
  reviewShareReportId = reportId;
  renderReviewShare('正在读取审阅链接状态…');
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/review-share`)).json();
    if (request !== reviewShareRequest || owner !== workspace || activeId !== reportId) return;
    reviewShareActive = Boolean(data.share?.active);
    reviewShareUrl = '';
    const storageKey = `report-review-share:${encodeURIComponent(owner)}:${encodeURIComponent(reportId)}`;
    try {
      if (reviewShareActive) {
        const token = sessionStorage.getItem(storageKey);
        if (token) reviewShareUrl = new URL(`/review/${encodeURIComponent(token)}`, window.location.href).href;
      } else {
        sessionStorage.removeItem(storageKey);
      }
    } catch {
      // Storage may be unavailable in restricted browser contexts.
    }
    renderReviewShare();
  } catch (error) {
    if (request === reviewShareRequest && owner === workspace && activeId === reportId) renderReviewShare(error.message);
  }
}
async function createReviewShare() {
  const reportId = activeId, owner = workspace;
  if (!reportId || activeJob?.status !== 'completed') return;
  if (reportEditorDirty || reportBrandDirty || reportBrandSelectionDirty) {
    renderReviewShare('请先保存报告内容和封面页脚，再生成审阅链接。');
    return;
  }
  const button = $('review-share-create');
  button.disabled = true;
  renderReviewShare('正在生成审阅链接…');
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/review-share`, {method: 'POST'})).json();
    if (owner !== workspace || activeId !== reportId) return;
    reviewShareActive = true;
    reviewShareUrl = new URL(data.url, window.location.href).href;
    try {
      sessionStorage.setItem(`report-review-share:${encodeURIComponent(owner)}:${encodeURIComponent(reportId)}`, data.token);
    } catch {
      // The link remains available in this page even when browser storage is unavailable.
    }
    renderReviewShare();
  } catch (error) {
    if (owner === workspace && activeId === reportId) renderReviewShare(error.message);
  } finally {
    if (owner === workspace && activeId === reportId) button.disabled = false;
  }
}
async function revokeReviewShare() {
  const reportId = activeId, owner = workspace;
  if (!reportId || !reviewShareActive) return;
  const button = $('review-share-revoke');
  button.disabled = true;
  renderReviewShare('正在撤销审阅链接…');
  try {
    await api(`/api/jobs/${encodeURIComponent(reportId)}/review-share`, {method: 'DELETE'});
    if (owner !== workspace || activeId !== reportId) return;
    reviewShareActive = false;
    reviewShareUrl = '';
    try {
      sessionStorage.removeItem(`report-review-share:${encodeURIComponent(owner)}:${encodeURIComponent(reportId)}`);
    } catch {
      // The server-side revocation is authoritative.
    }
    renderReviewShare('审阅链接已撤销。');
  } catch (error) {
    if (owner === workspace && activeId === reportId) renderReviewShare(error.message);
  } finally {
    if (owner === workspace && activeId === reportId) button.disabled = false;
  }
}
$('review-share-create').onclick = () => createReviewShare();
$('review-share-revoke').onclick = () => revokeReviewShare();
$('review-share-copy').onclick = async () => {
  if (!reviewShareUrl) return;
  try {
    await navigator.clipboard.writeText(reviewShareUrl);
    renderReviewShare('审阅链接已复制。');
  } catch {
    $('review-share-link').focus();
    $('review-share-link').select();
    renderReviewShare('请复制已选中的审阅链接。');
  }
};
function updateReportVersionControls() {
  const left = $('report-version-left').value, right = $('report-version-right').value;
  const ready = reportVersions.length >= 2 && left && right && left !== right;
  $('report-version-compare-button').disabled = !ready;
  $('report-version-compare-section-button').disabled = !ready || !$('report-version-section').value;
  $('report-version-editor').disabled = !ready;
  $('report-version-edit-newer').disabled = !ready;
  $('report-version-export').disabled = !ready;
  $('report-version-export-md').disabled = !ready;
  $('report-version-export-docx').disabled = !reportVersions.length || !$('report-version-docx-version').value;
  updateReportVersionDocxStatus();
}
function updateReportVersionDocxStatus() {
  const status = $('report-version-docx-status');
  if (!activeJob || activeJob.id !== activeId) {
    status.textContent = '请选择已完成的报告并保存版本后下载 Word。';
    return;
  }
  if (!reportVersions.length) {
    status.textContent = '该报告尚无保存版本。保存报告后即可下载 Word。';
    return;
  }
  const version = reportVersions.find(item => item.id === $('report-version-docx-version').value);
  if (!version) {
    status.textContent = '请选择要下载的保存版本。';
    return;
  }
  const summary = `Word 下载内容：${version.name}（${reportVersionDate(version.saved_at)}），仅包含此已保存版本。`;
  status.textContent = reportEditorDirty ? `${summary} 当前报告有未保存编辑，下载不会包含这些内容。` : summary;
}
function setReportVersionOptions(versions, selectLatestWordVersion = false) {
  reportVersions = versions;
  const ordered = [...versions].sort((a, b) => new Date(a.saved_at) - new Date(b.saved_at));
  reportVersionHistorySelectedId = ordered.at(-1)?.id || null;
  const makeOptions = selected => {
    const placeholder = textNode('option', '选择保存版本');
    placeholder.value = '';
    const options = [placeholder, ...ordered.map(version => {
      const option = textNode('option', `${version.name} · ${reportVersionDate(version.saved_at)}`);
      option.value = version.id;
      return option;
    })];
    return {options, selected};
  };
  const previousLeft = $('report-version-left').value;
  const previousRight = $('report-version-right').value;
  const ids = new Set(ordered.map(version => version.id));
  const leftDefault = ordered.length > 1 ? ordered[ordered.length - 2].id : '';
  const rightDefault = ordered.length ? ordered[ordered.length - 1].id : '';
  const left = makeOptions(ids.has(previousLeft) ? previousLeft : leftDefault);
  const right = makeOptions(ids.has(previousRight) ? previousRight : rightDefault);
  $('report-version-left').replaceChildren(...left.options);
  $('report-version-right').replaceChildren(...right.options);
  $('report-version-left').value = left.selected;
  $('report-version-right').value = right.selected;
  const previousWordVersion = $('report-version-docx-version').value;
  const wordSelected = selectLatestWordVersion ? (ordered.at(-1)?.id || '') : (ids.has(previousWordVersion) ? previousWordVersion : (ordered.at(-1)?.id || ''));
  const wordOptions = makeOptions(wordSelected);
  $('report-version-docx-version').replaceChildren(...wordOptions.options);
  $('report-version-docx-version').value = wordOptions.selected;
  $('report-version-left').disabled = ordered.length < 2;
  $('report-version-right').disabled = ordered.length < 2;
  $('report-version-docx-version').disabled = ordered.length === 0;
  if (ordered.length < 2) {
    $('report-version-status').textContent = ordered.length ? '再保存一次报告后即可比较两个版本。' : '保存报告后，版本会显示在这里。';
  } else {
    $('report-version-status').textContent = '';
  }
  updateReportVersionControls();
  updateReportVersionSections();
  renderReportVersionHistory();
  if (reportVersionHistorySelectedId) loadReportVersionHistoryDetails(reportVersionHistorySelectedId);
}
function updateReportVersionHistoryControls() {
  $('report-version-history-restore').disabled = !reportVersionHistorySelectedId || reportVersionHistoryRestoreBusy;
  $('report-version-history-list').querySelectorAll('button').forEach(button => {
    button.disabled = reportVersionHistoryRestoreBusy;
  });
}
function renderReportVersionHistory() {
  const list = $('report-version-history-list');
  const ordered = [...reportVersions].reverse().sort((a, b) => new Date(b.saved_at) - new Date(a.saved_at));
  list.replaceChildren();
  if (!ordered.length) {
    const empty = textNode('li', '此报告尚无保存版本。保存后可查看和恢复。', 'report-version-history-empty');
    list.append(empty);
    $('report-version-history-selected').textContent = '';
    $('report-version-history-preview').textContent = '';
    $('report-version-history-status').textContent = '此报告尚无保存版本。';
    updateReportVersionHistoryControls();
    return;
  }
  ordered.forEach(version => {
    const item = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'report-version-history-item';
    button.setAttribute('aria-pressed', String(version.id === reportVersionHistorySelectedId));
    button.append(
      textNode('strong', version.name || '未命名版本'),
      textNode('span', `${reportVersionDate(version.saved_at)}${version.title ? ` · ${version.title}` : ''}`),
    );
    button.onclick = () => selectReportVersionHistory(version.id);
    item.append(button);
    list.append(item);
  });
  const selected = reportVersions.find(version => version.id === reportVersionHistorySelectedId);
  if (selected) {
    $('report-version-history-selected').textContent = `${selected.name || '未命名版本'} · ${reportVersionDate(selected.saved_at)}`;
  }
  updateReportVersionHistoryControls();
}
function selectReportVersionHistory(versionId) {
  if (reportVersionHistoryRestoreBusy || !reportVersions.some(version => version.id === versionId)) return;
  reportVersionHistorySelectedId = versionId;
  renderReportVersionHistory();
  loadReportVersionHistoryDetails(versionId);
}
async function loadReportVersionHistoryDetails(versionId) {
  const version = reportVersions.find(item => item.id === versionId);
  const reportId = activeId, owner = workspace;
  if (!version || !reportId || activeJob?.id !== reportId) return;
  const request = ++reportVersionHistoryDetailsRequest;
  $('report-version-history-selected').textContent = `${version.name || '未命名版本'} · ${reportVersionDate(version.saved_at)}`;
  $('report-version-history-preview').textContent = '正在读取版本正文…';
  $('report-version-history-status').textContent = '正在读取所选版本的完整正文…';
  try {
    const details = await loadReportVersionDetails(reportId, versionId);
    if (request !== reportVersionHistoryDetailsRequest || owner !== workspace || activeId !== reportId
        || reportVersionHistorySelectedId !== versionId) return;
    $('report-version-history-preview').textContent = String(details.markdown || '');
    $('report-version-history-status').textContent = '已加载所选版本的完整正文。';
  } catch (error) {
    if (request === reportVersionHistoryDetailsRequest && owner === workspace && activeId === reportId
        && reportVersionHistorySelectedId === versionId) {
      $('report-version-history-preview').textContent = '';
      $('report-version-history-status').textContent = `版本正文读取失败：${error.message}`;
    }
  }
}
function resetReportVersionHistory(status = '请选择已完成的报告查看保存版本。') {
  reportVersionHistoryDetailsRequest++;
  reportVersionHistoryRestoreRequest++;
  reportVersionHistorySelectedId = null;
  reportVersionHistoryRestoreBusy = false;
  $('report-version-history-list').replaceChildren();
  $('report-version-history-selected').textContent = '';
  $('report-version-history-preview').textContent = '';
  $('report-version-history-status').textContent = status;
  updateReportVersionHistoryControls();
}
async function restoreSelectedReportVersion() {
  const reportId = activeId, owner = workspace, versionId = reportVersionHistorySelectedId;
  const selected = reportVersions.find(version => version.id === versionId);
  if (!reportId || activeJob?.id !== reportId || activeJob.status !== 'completed' || !selected
      || reportVersionHistoryRestoreBusy) return;
  const unsavedWarning = reportEditorDirty ? ' 未保存的报告正文修改会被覆盖。' : '';
  const brandDraftNote = reportBrandDirty || reportBrandSelectionDirty
    ? ' 未保存的封面或页脚修改会被丢弃。' : '';
  if (!window.confirm(`确定将整份报告恢复到“${selected.name || '未命名版本'}”吗？恢复会覆盖当前报告，服务器会先保存恢复前快照。${unsavedWarning}${brandDraftNote}`)) return;
  const request = ++reportVersionHistoryRestoreRequest;
  reportVersionHistoryRestoreBusy = true;
  $('report-version-history-status').textContent = `正在恢复“${selected.name || '未命名版本'}”…`;
  updateReportVersionHistoryControls();
  try {
    const updated = await (await api(
      `/api/jobs/${encodeURIComponent(reportId)}/versions/${encodeURIComponent(versionId)}/restore`,
      {method: 'POST'},
    )).json();
    if (request !== reportVersionHistoryRestoreRequest || owner !== workspace || activeId !== reportId) return;
    reportEditorDirty = false;
    reportBrandDirty = false;
    reportBrandSelectionDirty = false;
    renderJob(updated);
    $('preview').src = `/api/jobs/${encodeURIComponent(reportId)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
    $('report-editor-status').textContent = `已恢复到“${selected.name || '未命名版本'}”。`;
    loadReportTables(reportId, true);
    loadReportOutline(reportId, true);
    await loadReportVersions(reportId, true, true);
    if (owner === workspace && activeId === reportId && reportVersions.length >= 2) await compareReportVersions();
    if (owner === workspace && activeId === reportId) {
      $('report-version-history-status').textContent = `已恢复到“${selected.name || '未命名版本'}”，并已保存恢复前快照。`;
      refreshHistory().catch(error => notice(error.message));
    }
  } catch (error) {
    if (request === reportVersionHistoryRestoreRequest && owner === workspace && activeId === reportId) {
      $('report-version-history-status').textContent = `恢复失败：${error.message}`;
    }
  } finally {
    if (request === reportVersionHistoryRestoreRequest && owner === workspace && activeId === reportId) {
      reportVersionHistoryRestoreBusy = false;
      updateReportVersionHistoryControls();
    }
  }
}
async function loadReportVersions(reportId, force = false, selectLatestWordVersion = false) {
  if (!force && reportVersionsReportId === reportId) return;
  reportCompareRequest++;
  const owner = workspace, request = ++reportVersionsRequest;
  reportVersionsReportId = reportId;
  reportVersionDetails = new Map();
  reportVersionSectionsRequest++;
  $('report-version-status').textContent = '正在读取保存版本…';
  $('report-version-history-status').textContent = '正在读取保存版本…';
  $('report-version-docx-status').textContent = selectLatestWordVersion ? '报告已保存，正在更新 Word 导出版本…' : '正在读取保存版本…';
  $('report-version-results').replaceChildren();
  $('report-version-left').disabled = true;
  $('report-version-right').disabled = true;
  $('report-version-compare-button').disabled = true;
  $('report-version-export').disabled = true;
  $('report-version-export-md').disabled = true;
  $('report-version-docx-version').disabled = true;
  $('report-version-export-docx').disabled = true;
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/versions`)).json();
    if (request !== reportVersionsRequest || owner !== workspace || activeId !== reportId) return;
    setReportVersionOptions(Array.isArray(data.versions) ? data.versions : [], selectLatestWordVersion);
  } catch (error) {
    if (request === reportVersionsRequest && owner === workspace && activeId === reportId) {
      $('report-version-status').textContent = error.message;
      $('report-version-history-status').textContent = `保存版本读取失败：${error.message}`;
      $('report-version-docx-status').textContent = selectLatestWordVersion
        ? `报告已保存，但无法确认最新 Word 版本：${error.message}。请刷新页面后重试。`
        : `保存版本读取失败：${error.message}`;
    }
  }
}
function reportVersionSectionKeys(markdown) {
  return reportVersionSections(markdown).map(section => ({
    title: section.title,
    occurrence: section.occurrence,
  }));
}
function reportVersionSections(markdown) {
  const source = String(markdown || '');
  const sections = [];
  let current = {title: '正文', start: 0, contentStart: 0, hasContent: false};
  let fence = null, sawHeading = false, offset = 0;
  while (offset < source.length) {
    let lineEnd = offset;
    while (lineEnd < source.length && source[lineEnd] !== '\n' && source[lineEnd] !== '\r') lineEnd++;
    let nextOffset = lineEnd;
    if (source[nextOffset] === '\r' && source[nextOffset + 1] === '\n') nextOffset += 2;
    else if (nextOffset < source.length) nextOffset++;
    const line = source.slice(offset, lineEnd);
    const fenceMatch = line.match(/^\s{0,3}(`{3,}|~{3,})/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      if (fence === null) fence = marker;
      else if (marker[0] === fence[0] && marker.length >= fence.length) fence = null;
      current.hasContent ||= Boolean(line.trim());
      offset = nextOffset;
      continue;
    }
    const heading = fence === null ? line.match(/^(#{1,6})\s+(.+?)\s*#*\s*$/) : null;
    if (heading) {
      if (current.hasContent || sawHeading) sections.push({...current, end: offset});
      current = {title: heading[2].trim(), start: offset, contentStart: nextOffset, hasContent: false};
      sawHeading = true;
    } else {
      current.hasContent ||= Boolean(line.trim());
    }
    offset = nextOffset;
  }
  if (current.hasContent || sawHeading || !sections.length) sections.push({...current, end: source.length});
  const occurrences = new Map();
  return sections.map(section => {
    const occurrence = (occurrences.get(section.title) || 0) + 1;
    occurrences.set(section.title, occurrence);
    return {...section, occurrence};
  });
}
function reportVersionSectionIndex(sections, title, occurrence) {
  return sections.findIndex(section => section.title === title && section.occurrence === occurrence);
}
function reportVersionSectionMatch(sections, title, occurrence) {
  return sections[reportVersionSectionIndex(sections, title, occurrence)] || null;
}
function reportVersionSectionInsertionPoint(sourceSections, targetIndex, draftSections, draftMarkdown) {
  for (let index = targetIndex + 1; index < sourceSections.length; index++) {
    const neighbor = sourceSections[index];
    const match = reportVersionSectionMatch(draftSections, neighbor.title, neighbor.occurrence);
    if (match) return match.start;
  }
  for (let index = targetIndex - 1; index >= 0; index--) {
    const neighbor = sourceSections[index];
    const match = reportVersionSectionMatch(draftSections, neighbor.title, neighbor.occurrence);
    if (match) return match.end;
  }
  return draftMarkdown.length;
}
async function restoreComparedReportSection(context, button) {
  if (!activeJob || activeJob.id !== context.reportId || activeId !== context.reportId
      || workspace !== context.owner || activeJob.status !== 'completed') return;
  button.disabled = true;
  $('report-version-status').textContent = '正在将较早版本章节恢复到草稿…';
  try {
    const version = await loadReportVersionDetails(context.reportId, context.leftVersionId);
    if (workspace !== context.owner || activeId !== context.reportId || activeJob?.id !== context.reportId) return;
    const sourceMarkdown = String(version.markdown || '');
    const draftMarkdown = $('report-markdown-editor').value || '';
    const sourceSections = reportVersionSections(sourceMarkdown);
    const draftSections = reportVersionSections(draftMarkdown);
    const sourceSection = reportVersionSectionMatch(sourceSections, context.title, context.occurrence);
    const draftSection = reportVersionSectionMatch(draftSections, context.title, context.occurrence);
    let updatedMarkdown = draftMarkdown;
    if (sourceSection && draftSection) {
      updatedMarkdown = draftMarkdown.slice(0, draftSection.start)
        + sourceMarkdown.slice(sourceSection.start, sourceSection.end)
        + draftMarkdown.slice(draftSection.end);
    } else if (sourceSection) {
      const insertionPoint = reportVersionSectionInsertionPoint(
        sourceSections, reportVersionSectionIndex(sourceSections, context.title, context.occurrence),
        draftSections, draftMarkdown,
      );
      const restored = sourceMarkdown.slice(sourceSection.start, sourceSection.end);
      const before = draftMarkdown.slice(0, insertionPoint);
      const after = draftMarkdown.slice(insertionPoint);
      const prefix = before && !/[\r\n]$/.test(before) ? '\n' : '';
      const suffix = after && !/[\r\n]$/.test(restored) ? '\n' : '';
      updatedMarkdown = before + prefix + restored + suffix + after;
    } else if (draftSection) {
      updatedMarkdown = draftMarkdown.slice(0, draftSection.start) + draftMarkdown.slice(draftSection.end);
    }
    if (updatedMarkdown === draftMarkdown) {
      $('report-version-status').textContent = sourceSection
        ? `“${context.title}”已与较早版本一致，无需修改。`
        : `草稿中没有“${context.title}”章节，无需移除。`;
      return;
    }
    clearCitationCheck();
    $('report-markdown-editor').value = updatedMarkdown;
    $('report-markdown-editor').dispatchEvent(new Event('input', {bubbles: true}));
    $('report-editor').hidden = false;
    $('report-editor').open = true;
    $('report-editor').scrollIntoView({behavior: 'smooth', block: 'start'});
    $('report-markdown-editor').focus({preventScroll: true});
    const action = sourceSection ? '已恢复' : '已按较早版本移除';
    const status = `${action}“${context.title}”章节到编辑器草稿，尚未保存。`;
    $('report-editor-status').textContent = status;
    $('report-version-status').textContent = status;
  } catch (error) {
    if (workspace === context.owner && activeId === context.reportId) {
      $('report-version-status').textContent = error.message;
    }
  } finally {
    button.disabled = false;
  }
}
function normalizeReportVersionPair() {
  const leftId = $('report-version-left').value, rightId = $('report-version-right').value;
  if (!leftId || !rightId || leftId === rightId) return null;
  return {left: $('report-version-left').value, right: $('report-version-right').value};
}
async function loadReportVersionDetails(reportId, versionId) {
  const key = `${reportId}:${versionId}`;
  if (!reportVersionDetails.has(key)) {
    const request = api(`/api/jobs/${encodeURIComponent(reportId)}/versions/${encodeURIComponent(versionId)}`)
      .then(response => response.json());
    reportVersionDetails.set(key, request);
  }
  try {
    return await reportVersionDetails.get(key);
  } catch (error) {
    reportVersionDetails.delete(key);
    throw error;
  }
}
async function updateReportVersionSections() {
  const select = $('report-version-section');
  const request = ++reportVersionSectionsRequest;
  const reportId = activeId, owner = workspace;
  const pair = normalizeReportVersionPair();
  const placeholder = textNode('option', pair ? '正在读取章节…' : '先选择两个版本');
  placeholder.value = '';
  select.replaceChildren(placeholder);
  select.disabled = true;
  updateReportVersionControls();
  if (!pair || !reportId) return;
  try {
    const [left, right] = await Promise.all([
      loadReportVersionDetails(reportId, pair.left),
      loadReportVersionDetails(reportId, pair.right),
    ]);
    if (request !== reportVersionSectionsRequest || owner !== workspace || activeId !== reportId
        || $('report-version-left').value !== pair.left || $('report-version-right').value !== pair.right) return;
    const sections = [...reportVersionSectionKeys(left.markdown)];
    const seen = new Set(sections.map(section => JSON.stringify([section.title, section.occurrence])));
    reportVersionSectionKeys(right.markdown).forEach(section => {
      const key = JSON.stringify([section.title, section.occurrence]);
      if (!seen.has(key)) {
        seen.add(key);
        sections.push(section);
      }
    });
    const previous = select.value;
    const options = [textNode('option', '选择要比较的章节')];
    options[0].value = '';
    sections.forEach(section => {
      const option = textNode('option', section.occurrence > 1
        ? `${section.title} · 第 ${section.occurrence} 处` : section.title);
      option.value = JSON.stringify([section.title, section.occurrence]);
      options.push(option);
    });
    select.replaceChildren(...options);
    select.value = sections.some(section => JSON.stringify([section.title, section.occurrence]) === previous)
      ? previous : '';
    select.disabled = sections.length === 0;
    $('report-version-status').textContent = sections.length ? '' : '所选版本中没有可比较的章节。';
  } catch (error) {
    if (request === reportVersionSectionsRequest && owner === workspace && activeId === reportId) {
      $('report-version-status').textContent = error.message;
    }
  } finally {
    if (request === reportVersionSectionsRequest && owner === workspace && activeId === reportId) updateReportVersionControls();
  }
}
function versionStatusLabel(status) {
  return ({added: '新增', removed: '删除', modified: '修改', unchanged: '未变化'})[status] || '变化';
}
function appendVersionText(pre, value, segments, side) {
  if (!Array.isArray(segments)) {
    pre.textContent = value || '（空）';
    return;
  }
  const visible = segments.filter(segment => segment.kind === 'same'
    || (side === 'before' && segment.kind === 'removed')
    || (side === 'after' && segment.kind === 'added'));
  if (!visible.length) {
    pre.textContent = value || '（空）';
    return;
  }
  visible.forEach(segment => {
    const span = textNode('span', segment.text || '');
    if (segment.kind === 'removed' || segment.kind === 'added') span.className = `is-${segment.kind}`;
    pre.append(span);
  });
}
function appendTextPair(parent, before, after, segments = null) {
  const pair = document.createElement('div');
  pair.className = 'report-version-text-pair';
  const changed = String(before || '') !== String(after || '');
  for (const [label, value, sideName] of [['修改前', before, 'before'], ['修改后', after, 'after']]) {
    const side = document.createElement('div');
    if (changed) side.classList.add(label === '修改前' ? 'is-before-changed' : 'is-after-changed');
    const pre = document.createElement('pre');
    appendVersionText(pre, value, segments, sideName);
    side.append(textNode('strong', label), pre);
    pair.append(side);
  }
  parent.append(pair);
}
function markdownTableRows(value) {
  return String(value || '').split('\n')
    .filter(line => line.includes('|') && !/^\s*\|?\s*:?-{3,}/.test(line))
    .map(line => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim()));
}
function renderVersionTable(parent, rows, changedCells, side) {
  if (!Array.isArray(rows) || !rows.length) return;
  const table = document.createElement('table');
  const body = document.createElement('tbody');
  rows.forEach((row, rowIndex) => {
    if (!Array.isArray(row)) return;
    const tr = document.createElement('tr');
    row.forEach((cell, columnIndex) => {
      const cellNode = document.createElement(rowIndex === 0 ? 'th' : 'td');
      cellNode.textContent = String(cell ?? '');
      if (changedCells.has(`${rowIndex}:${columnIndex}`)) cellNode.classList.add(`is-${side}-changed`);
      tr.append(cellNode);
    });
    body.append(tr);
  });
  table.append(body);
  parent.append(table);
}
function renderTableChange(parent, change) {
  const beforeRows = change.rows_before || markdownTableRows(change.before);
  const afterRows = change.rows_after || markdownTableRows(change.after);
  if (!beforeRows.length && !afterRows.length) {
    appendTextPair(parent, change.before, change.after);
    return;
  }
  const changedBefore = new Set(), changedAfter = new Set();
  (change.cell_changes || []).forEach(cell => {
    const row = cell.row ?? cell.row_index;
    const column = cell.column ?? cell.column_index;
    if (Number.isInteger(row) && Number.isInteger(column)) {
      changedBefore.add(`${row}:${column}`);
      changedAfter.add(`${row}:${column}`);
    }
  });
  const pair = document.createElement('div');
  pair.className = 'report-version-table-pair';
  for (const [label, rows, changed, side] of [
    ['修改前', beforeRows, changedBefore, 'before'],
    ['修改后', afterRows, changedAfter, 'after'],
  ]) {
    const section = document.createElement('div');
    section.append(textNode('strong', label));
    if (rows.length) renderVersionTable(section, rows, changed, side);
    else section.append(textNode('p', '（空）', 'report-version-empty-side'));
    pair.append(section);
  }
  parent.append(pair);
}
function imageSource(value) {
  const text = String(value || '').trim();
  const markdown = text.match(/!\[[^\]]*\]\(([^)]+)\)/);
  return markdown ? markdown[1] : text;
}
function renderImageChange(parent, change) {
  const pair = document.createElement('div');
  pair.className = 'report-version-image-pair';
  for (const [label, value] of [['修改前', change.before_url || change.before], ['修改后', change.after_url || change.after]]) {
    const figure = document.createElement('figure');
    figure.append(textNode('figcaption', label));
    const source = imageSource(value);
    if (source) {
      const image = document.createElement('img');
      image.src = source;
      image.alt = label === '修改前' ? '旧版本图片' : '新版本图片';
      image.loading = 'lazy';
      figure.append(image);
    } else {
      figure.append(textNode('p', '（无图片）'));
    }
    pair.append(figure);
  }
  parent.append(pair);
}
function renderVersionChange(parent, change) {
  if (change.title) parent.append(textNode('h5', change.title));
  if (change.type === 'text') {
    appendTextPair(parent, change.before, change.after, change.segments);
  } else if (change.type === 'table') {
    renderTableChange(parent, change);
  } else if (change.type === 'image') {
    renderImageChange(parent, change);
  } else {
    appendTextPair(parent, change.before, change.after);
  }
}
function renderVersionComparison(data, restoreContext = null) {
  const results = $('report-version-results');
  results.replaceChildren();
  const heading = textNode('p', `${data.left.name}（${reportVersionDate(data.left.saved_at)}） → ${data.right.name}（${reportVersionDate(data.right.saved_at)}）`, 'report-version-pair-label');
  results.append(heading);
  const sections = Array.isArray(data.sections) ? data.sections : [];
  if (!sections.length) {
    results.append(textNode('p', '所选版本之间没有变化。', 'report-version-empty'));
    return;
  }
  const occurrences = new Map();
  sections.forEach(section => {
    const sectionTitle = section.title || section.name || '报告内容';
    const fallbackOccurrence = (occurrences.get(sectionTitle) || 0) + 1;
    occurrences.set(sectionTitle, fallbackOccurrence);
    const occurrence = section.occurrence ?? fallbackOccurrence;
    const article = document.createElement('article');
    article.className = 'report-version-section';
    const title = document.createElement('div');
    title.className = 'report-version-section-heading';
    title.append(textNode('h4', sectionTitle));
    title.append(textNode('span', versionStatusLabel(section.status), `report-version-badge is-${section.status || 'modified'}`));
    if (restoreContext) {
      const sectionRestoreContext = {...restoreContext, title: sectionTitle, occurrence};
      const restore = textNode('button', section.status === 'added'
        ? '按较早版本移除此节' : '恢复较早版本章节');
      restore.type = 'button';
      restore.className = 'button secondary report-version-restore';
      restore.setAttribute('aria-label', section.status === 'added'
        ? `按较早版本移除${sectionTitle}章节` : `恢复较早版本的${sectionTitle}章节`);
      restore.onclick = () => restoreComparedReportSection(sectionRestoreContext, restore);
      title.append(restore);
    }
    article.append(title);
    if (section.status === 'added' || section.status === 'removed') {
      (section.changes || []).forEach(change => renderVersionChange(article, change));
      results.append(article);
      return;
    }
    (section.changes || []).forEach(change => renderVersionChange(article, change));
    results.append(article);
  });
}
async function compareReportVersions() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const reportId = activeId, owner = workspace, request = ++reportCompareRequest;
  const pair = normalizeReportVersionPair();
  if (!pair) return;
  $('report-version-compare-button').disabled = true;
  $('report-version-status').textContent = '正在比较保存版本…';
  const query = new URLSearchParams({left: pair.left, right: pair.right, changes_only: String($('report-version-changes-only').checked)});
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/compare?${query}`)).json();
    if (request !== reportCompareRequest || owner !== workspace || activeId !== reportId) return;
    renderVersionComparison(data, {
      reportId,
      owner,
      leftVersionId: pair.left,
    });
    $('report-version-status').textContent = '';
  } catch (error) {
    if (request === reportCompareRequest && owner === workspace && activeId === reportId) {
      $('report-version-status').textContent = error.message;
    }
  } finally {
    if (request === reportCompareRequest && owner === workspace && activeId === reportId) updateReportVersionControls();
  }
}
async function downloadReportVersionChanges() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const reportId = activeId, owner = workspace;
  const pair = normalizeReportVersionPair();
  if (!pair) return;
  const query = new URLSearchParams({left: pair.left, right: pair.right, changes_only: String($('report-version-changes-only').checked)});
  try {
    const blob = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/versions/export.html?${query}`)).blob();
    if (owner !== workspace || activeId !== reportId) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = `报告改动清单-${reportId.slice(0, 8)}.html`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (owner === workspace && activeId === reportId) $('report-version-status').textContent = error.message;
  }
}
async function downloadReportVersionSummary() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const reportId = activeId, owner = workspace;
  const pair = normalizeReportVersionPair();
  if (!pair) return;
  const query = new URLSearchParams({left: pair.left, right: pair.right, changes_only: String($('report-version-changes-only').checked)});
  try {
    const blob = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/versions/export.md?${query}`)).blob();
    if (owner !== workspace || activeId !== reportId) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = `报告改动摘要-${reportId.slice(0, 8)}.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (owner === workspace && activeId === reportId) $('report-version-status').textContent = error.message;
  }
}
async function downloadReportVersionDocx() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const reportId = activeId, owner = workspace;
  const versionId = $('report-version-docx-version').value;
  if (!versionId) return;
  try {
    const blob = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/versions/${encodeURIComponent(versionId)}/export.docx`)).blob();
    if (owner !== workspace || activeId !== reportId) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = `报告版本-${reportId.slice(0, 8)}-${versionId.slice(0, 8)}.docx`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (owner === workspace && activeId === reportId) $('report-version-status').textContent = error.message;
  }
}
async function compareSelectedReportSection() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const pair = normalizeReportVersionPair();
  const sectionValue = $('report-version-section').value;
  if (!pair || !sectionValue) return;
  const [section, occurrence] = JSON.parse(sectionValue);
  const reportId = activeId, owner = workspace, request = ++reportCompareRequest;
  $('report-version-compare-section-button').disabled = true;
  $('report-version-status').textContent = '正在比较所选章节…';
  const query = new URLSearchParams({
    left: pair.left,
    right: pair.right,
    section,
    occurrence: String(occurrence),
    changes_only: String($('report-version-changes-only').checked),
  });
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/versions/compare-section?${query}`)).json();
    if (request !== reportCompareRequest || owner !== workspace || activeId !== reportId) return;
    renderVersionComparison(data);
    $('report-version-status').textContent = '';
  } catch (error) {
    if (request === reportCompareRequest && owner === workspace && activeId === reportId) {
      $('report-version-status').textContent = error.message;
    }
  } finally {
    if (request === reportCompareRequest && owner === workspace && activeId === reportId) updateReportVersionControls();
  }
}
function returnToReportEditor() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const editor = $('report-editor');
  editor.hidden = false;
  editor.open = true;
  editor.scrollIntoView({behavior: 'smooth', block: 'start'});
  $('report-markdown-editor').focus({preventScroll: true});
}
async function editNewerReportVersion() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  if (reportEditorDirty && !window.confirm('加载保存版本会替换当前未保存的报告内容。是否继续？')) return;
  const pair = normalizeReportVersionPair();
  if (!pair) return;
  const reportId = activeId, owner = workspace, versionId = pair.right;
  $('report-version-edit-newer').disabled = true;
  $('report-version-status').textContent = '正在载入较新版本…';
  try {
    const version = await loadReportVersionDetails(reportId, versionId);
    if (owner !== workspace || activeId !== reportId || activeJob?.id !== reportId) return;
    clearCitationCheck();
    $('report-markdown-editor').value = version.markdown || '';
    reportChartBlocks = Array.isArray(version.chart_blocks) ? version.chart_blocks : [];
    reportSectionChecklists = Array.isArray(version.section_checklists) ? version.section_checklists : [];
    resetReportChartSources();
    reportChartBlockEditor.setBlocks(reportChartBlocks);
    refreshReportChecklistSections();
    renderReportChecklists();
    refreshReviewCommentAnchors();
    refreshReportEditorDirty();
    $('report-version-name').value = '';
    $('report-editor').open = true;
    $('report-editor').scrollIntoView({behavior: 'smooth', block: 'start'});
    $('report-markdown-editor').focus({preventScroll: true});
    $('report-editor-status').textContent = `已载入“${version.name}”（${reportVersionDate(version.saved_at)}），可继续编辑并保存。`;
    $('report-version-status').textContent = `已将“${version.name}”（${reportVersionDate(version.saved_at)}）载入编辑器。`;
  } catch (error) {
    if (owner === workspace && activeId === reportId) $('report-version-status').textContent = error.message;
  } finally {
    if (owner === workspace && activeId === reportId) updateReportVersionControls();
  }
}
function addSource(source) {
  const bytes = text => new TextEncoder().encode(text).length;
  if (sources.length >= 8) throw new Error("最多添加 8 份资料");
  if (!source.content.trim()) throw new Error("资料内容不能为空");
  if (bytes(source.content)>1048576) throw new Error("单份资料不得超过 1 MiB");
  if (sources.reduce((n,s)=>n+bytes(s.content),0)+bytes(source.content)>4194304) throw new Error("总资料不得超过 4 MiB");
  sources.push(source); renderSources(); notice();
}
$("files").onchange = async event => {
  try {
    for (const file of event.target.files) {
      if(file.size>1048576) throw new Error(`${file.name} 超过 1 MiB`);
      const form = new FormData(); form.append("file", file);
      addSource(await (await api("/api/uploads", {method:"POST", body:form})).json());
    }
  } catch (error) { notice(error.message); } finally { event.target.value = ""; }
};
$("docx-import-file").onchange = async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    notice('正在导入 Word 报告…');
    const form = new FormData();
    form.append('file', file);
    const result = await (await api('/api/docx-import', {method: 'POST', body: form})).json();
    await selectJob(result.id);
    $('result-meta').scrollIntoView({behavior: 'smooth', block: 'start'});
    notice();
  } catch (error) {
    notice(error.message);
  } finally {
    event.target.value = '';
  }
};
$("add-paste").onclick = () => { try {
  const kind = $("paste-kind").value;
  let name = $("paste-name").value.trim() || `粘贴资料-${sources.length+1}.${kind}`;
  if (!name.toLowerCase().endsWith(`.${kind}`)) name += `.${kind}`;
  addSource({name,kind,content:$("paste").value}); $("paste").value=""; $("paste-name").value="";
} catch(error) {notice(error.message);} };
$("sample-csv").onclick = () => { try { addSource({name:"合成样例-学习记录.csv",kind:"csv",content:"日期,主题,投入分钟,练习数\n2026-01-05,Python,45,3\n2026-01-06,数据分析,60,4\n2026-01-07,Python,30,2\n2026-01-08,开源阅读,50,1\n2026-01-09,数据分析,75,5\n"}); } catch(e){notice(e.message);} };
$("sample-notes").onclick = () => { try { addSource({name:"合成样例-开源项目笔记.md",kind:"md",content:"# 开源项目学习记录\n\n本周阅读了一个命令行工具的源码，重点追踪参数解析和错误处理。这里的内容是演示用合成笔记。\n\n## 已完成\n\n整理了三个使用示例，运行了项目自带的单元测试，并记录了安装步骤。\n\n## 待验证\n\n尚未验证 Windows 路径包含空格时的行为；下周计划增加一个最小复现场景。\n\n## 个人观察\n\n本周学习以阅读和小规模实验为主，尚不能据此评价项目整体质量。\n"}); } catch(e){notice(e.message);} };
$("mode").onchange = () => {$("mode-note").textContent = ({model:"模型模式会将统计与有限摘录发往已配置的接口；连接失败会明确报错。",agent:"智能体自主选择检查资料或比较指标，最多 6 轮；动作可追溯，随时可取消。",rules:"规则模式生成真实统计和原文摘录，不推断全文含义。"})[$("mode").value];};

async function refreshHistory() {
  const version = ++historyVersion, requestedWorkspace = workspace;
  const current = () => version === historyVersion && requestedWorkspace === workspace;
  let jobs;
  try { jobs = await (await api("/api/jobs")).json(); }
  catch (error) { if (current()) throw error; return; }
  if (!current()) return;
  for(const id of ['compare-left','compare-right','edition-compare-previous','edition-compare-current']) {
    const selected=$(id).value;
    const options=[textNode('option','选择已完成报告')];options[0].value='';
    for(const job of jobs.filter(job=>job.status==='completed')) {const option=textNode('option',job.title);option.value=job.id;options.push(option);}
    $(id).replaceChildren(...options);$(id).value=selected;
  }
  $("history").replaceChildren();
  if(!jobs.length) { const empty=document.createElement("div");empty.className="history-empty";empty.textContent="这里会保存你的报告。";$("history").append(empty); }
  jobs.forEach(job=>{
    const button=document.createElement("button");button.className="history-item"+(activeId===job.id?" active":"");
    const title=document.createElement("strong");title.textContent=job.title;
    const meta=document.createElement("small");meta.textContent=`${statusNames[job.status]} · ${new Date(job.created_at).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})}`;
    button.append(title,meta);button.onclick=()=>selectJob(job.id).catch(e=>notice(e.message));$("history").append(button);
  });
  refreshDigestReports().catch(error=>{$("digest-status").textContent=error.message;});
}
function renderJob(job) {
  const newReport = job.id !== reportEditorSourceId;
  if (newReport) {
    resetReportVersionHistory('正在读取保存版本…');
    resetReviewShare();
    reportEditorSourceId = job.id;
    reportEditorDirty = false;
    $('report-editor').open = job.template === 'docx-import';
    reportSectionChecklists = Array.isArray(job.section_checklists) ? job.section_checklists : [];
    reportVersionsReportId = null;
    reportVersions = [];
    reviewCommentRequest++;
    reviewCommentsReportId = null;
    reviewComments = [];
    reviewCommentsProgress = {};
    $('report-version-results').replaceChildren();
    $('report-version-name').value = '';
    reportChartBlockEditor.reset();
    $('report-markdown-editor').value = job.markdown || '';
    reportMarkdownSelection = null;
    reportBrandDirty = false;
    showReportBrandKit(job.brand_kit || null);
  }
  activeJob=job;
  const running=["queued","running"].includes(job.status), done=job.status==="completed";
  if (done && reusableBlocksWorkspace !== workspace) refreshReusableBlocks();
  if (!reportBrandDirty && !reportBrandSelectionDirty) showReportBrandKit(job.brand_kit || null);
  $('report-brand-kit-apply').disabled = !done || !$('report-brand-kit-select').value;
  $('report-brand-kit-save').disabled = !done || !reportBrandDirty;
  $("progress-panel").hidden=false;$("progress").value=job.progress;$("stage").textContent=job.stage;$("cancel").hidden=!running;
  $("generate").disabled=running;$("result-empty").hidden=true;
  $("result-meta").hidden=!done;
  $("result-meta").textContent=`${job.title} · ${modeNames[job.mode]} · ${job.sources.length} 份输入 · ${new Date(job.created_at).toLocaleString("zh-CN")}`;
  $('report-editor').hidden = !done;
  $('report-checklists').hidden = !done;
  $('review-comments').hidden = !done;
  $('review-anchor-navigator').hidden = !done;
  $('export-review-comments-wrap').hidden = !done;
  $('export-toc-wrap').hidden = !done;
  $('offline-html-hint').hidden = !done;
  $('report-version-compare').hidden = !done;
  renderDocxImportSummary(job);
  $('save-report-template').disabled = !done;
  if (!reportEditorDirty && job.markdown !== undefined) {
    $('report-markdown-editor').value = job.markdown;
    reportChartBaseline = null;
    reportChartBlocks = job.chart_blocks || [];
    reportSectionChecklists = Array.isArray(job.section_checklists) ? job.section_checklists : [];
    resetReportChartSources();
    reportChartBlockEditor.setBlocks(reportChartBlocks);
  }
  renderReportSourceCitationTools();
  refreshReportChecklistSections();
  renderReportChecklists();
  if (done) {
    if (reportOutlineReportId !== job.id) loadReportOutline(job.id);
    const sourceIndexMarkdown = typeof job.markdown === 'string' ? job.markdown : null;
    if (reportSourceIndexReportId !== job.id || reportSourceIndexMarkdown !== sourceIndexMarkdown) {
      loadReportSourceIndex(job.id, sourceIndexMarkdown);
    }
    if (reportTablesReportId !== job.id) loadReportTables(job.id);
    if (executiveSummaryControlsAvailable()) {
      if (executiveSummaryReportId !== job.id) loadExecutiveSummary(job.id);
    } else {
      clearExecutiveSummary();
    }
    refreshReviewCommentAnchors();
    if (reviewCommentsReportId !== job.id) loadReviewComments(job.id);
    if (reviewShareReportId !== job.id) loadReviewShare(job.id);
  } else {
    clearReportSourceIndex();
    clearExecutiveSummary();
  }
  $("agent-trace").hidden=job.mode!=="agent";$("trace-list").replaceChildren();
  (job.trace||[]).forEach(entry=>{const li=document.createElement("li");li.dataset.status=entry.status;const round=document.createElement("span");round.textContent=`第 ${entry.round} 轮`;const summary=document.createElement("span");summary.textContent=entry.summary+(entry.arguments?' · 参数 '+JSON.stringify(entry.arguments):'')+(entry.duration_ms!==undefined?` · ${entry.duration_ms} ms`:'')+(entry.kind==='model'&&entry.status==='completed'?' · tokens '+(entry.usage?JSON.stringify(entry.usage):'未提供'):'');li.append(round,summary);$("trace-list").append(li);});
  $("failure").hidden=done||running;$("failure").textContent=job.status==="cancelled"?"任务已取消，没有保存不完整报告。":job.error||"";
  ["export-md","export-html","export-offline-html","export-pdf","export-pptx","print","compare-active-edition"].forEach(id=>$(id).disabled=!done);
  $("preview").hidden=!done;
  if(done) { const url=`/api/jobs/${job.id}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}`;if($("preview").getAttribute("src")!==url) $("preview").src=url; }
  if (done && reportVersionsReportId !== job.id) loadReportVersions(job.id);
}
function executiveSummarySelection() {
  return Array.from($('executive-summary-sections').querySelectorAll('input:checked'), input => input.value);
}
const executiveSummaryControlIds = [
  'executive-summary-panel', 'executive-summary-sections', 'executive-summary-editor',
  'executive-summary-version', 'executive-summary-title-preview', 'executive-summary-status',
  'executive-summary-preview', 'executive-summary-generate', 'executive-summary-save',
  'executive-summary-copy', 'executive-summary-load-version', 'executive-summary-export-md',
  'executive-summary-export-html', 'executive-summary-print',
];
function executiveSummaryControlsAvailable() {
  return executiveSummaryControlIds.every(id => $(id));
}
function executiveSummarySourcesMatch() {
  const selected = executiveSummarySelection();
  return selected.length === executiveSummarySourceSections.length &&
    selected.every(section => executiveSummarySourceSections.includes(section));
}
function updateExecutiveSummaryActions() {
  const hasDraft = Boolean($('executive-summary-editor').value.trim());
  const sourcesMatch = executiveSummarySourcesMatch();
  const hasSummary = hasDraft || executiveSummaryDirty || Boolean(executiveSummarySavedId) || executiveSummaryVersions.length > 0;
  $('executive-summary-generate').disabled = executiveSummaryBusy || !executiveSummarySelection().length;
  $('executive-summary-generate').textContent = hasSummary ? '重新生成摘要' : '生成摘要';
  $('executive-summary-editor').disabled = executiveSummaryBusy || !hasSummary;
  $('executive-summary-save').disabled = executiveSummaryBusy || !hasDraft || !sourcesMatch;
  $('executive-summary-version').disabled = executiveSummaryBusy || !executiveSummaryVersions.length;
  $('executive-summary-load-version').disabled = executiveSummaryBusy || !$('executive-summary-version').value;
  for (const id of ['executive-summary-copy', 'executive-summary-export-md', 'executive-summary-export-html', 'executive-summary-print']) {
    $(id).disabled = executiveSummaryBusy || !hasDraft || !sourcesMatch;
  }
  $('executive-summary-sections').querySelectorAll('input').forEach(input => input.disabled = executiveSummaryBusy);
}
function renderExecutiveSummaryPreview() {
  const preview = $('executive-summary-preview');
  const markdown = $('executive-summary-editor').value;
  preview.replaceChildren();
  if (!markdown.trim()) {
    preview.append(textNode('p', '生成摘要后在这里查看。'));
    return;
  }
  let list = null;
  for (const line of markdown.split('\n')) {
    if (!line.trim()) {
      list = null;
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    const item = line.match(/^\s*[-*+]\s+(.+)$/);
    const text = (heading?.[2] || item?.[1] || line)
      .replace(/\\([\\`*_{}\[\]<>#|])/g, '$1').replace(/\*\*(.*?)\*\*/g, '$1').replace(/^\*([^*]+)\*$/, '$1');
    if (item) {
      if (!list) {
        list = document.createElement('ul');
        preview.append(list);
      }
      list.append(textNode('li', text));
    } else {
      list = null;
      preview.append(textNode(heading ? `h${Math.min(heading[1].length, 6)}` : 'p', text));
    }
  }
}
function clearExecutiveSummary() {
  executiveSummaryRequest++;
  executiveSummaryReportId = null;
  executiveSummaryVersions = [];
  executiveSummarySavedId = null;
  executiveSummaryDirty = false;
  executiveSummarySourceSections = [];
  executiveSummaryBusy = false;
  executiveSummaryReportTitle = '';
  if (!executiveSummaryControlsAvailable()) return;
  $('executive-summary-panel').hidden = true;
  $('executive-summary-sections').replaceChildren();
  $('executive-summary-editor').value = '';
  const emptyVersion = textNode('option', '暂无保存版本');
  emptyVersion.value = '';
  $('executive-summary-version').replaceChildren(emptyVersion);
  $('executive-summary-title-preview').textContent = '';
  $('executive-summary-status').textContent = '';
  renderExecutiveSummaryPreview();
  updateExecutiveSummaryActions();
}
function renderExecutiveSummaryVersions(selectedId = '') {
  const select = $('executive-summary-version');
  select.replaceChildren();
  for (const [index, version] of executiveSummaryVersions.entries()) {
    const date = new Date(version.saved_at).toLocaleString('zh-CN');
    const option = textNode('option', `第 ${executiveSummaryVersions.length - index} 版 · ${date}`);
    option.value = version.id;
    select.append(option);
  }
  if (!executiveSummaryVersions.length) {
    const option = textNode('option', '暂无保存版本');
    option.value = '';
    select.append(option);
  } else {
    select.value = selectedId || executiveSummaryVersions[0].id;
  }
}
function showExecutiveSummaryVersion(version) {
  $('executive-summary-editor').value = version.markdown;
  executiveSummarySourceSections = version.selected_sections || [];
  const selected = new Set(executiveSummarySourceSections);
  $('executive-summary-sections').querySelectorAll('input').forEach(input => input.checked = selected.has(input.value));
  executiveSummarySavedId = version.id;
  executiveSummaryDirty = false;
  $('executive-summary-version').value = version.id;
  renderExecutiveSummaryPreview();
  updateExecutiveSummaryActions();
}
async function loadExecutiveSummary(id) {
  if (!executiveSummaryControlsAvailable()) {
    clearExecutiveSummary();
    return;
  }
  clearExecutiveSummary();
  const request = ++executiveSummaryRequest, owner = workspace;
  executiveSummaryReportId = id;
  executiveSummaryBusy = true;
  $('executive-summary-panel').hidden = false;
  $('executive-summary-status').textContent = '正在读取摘要章节与保存版本…';
  updateExecutiveSummaryActions();
  const current = () => request === executiveSummaryRequest && workspace === owner && activeId === id;
  try {
    const base = `/api/jobs/${encodeURIComponent(id)}/executive-summary`;
    const [context, history] = await Promise.all([
      api(base).then(response => response.json()),
      api(`${base}/versions`).then(response => response.json()),
    ]);
    if (!current()) return;
    executiveSummaryReportTitle = context.title;
    $('executive-summary-title-preview').textContent = context.title;
    $('executive-summary-sections').replaceChildren();
    for (const section of context.sections) {
      const label = document.createElement('label');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = section.id;
      checkbox.checked = true;
      label.append(checkbox, textNode('span', section.title));
      $('executive-summary-sections').append(label);
    }
    executiveSummaryVersions = history.versions;
    renderExecutiveSummaryVersions(context.latest?.id);
    if (context.latest) {
      showExecutiveSummaryVersion(context.latest);
      $('executive-summary-status').textContent = '已恢复最近保存的摘要，可编辑、重新生成或导出。';
    } else {
      $('executive-summary-status').textContent = '勾选报告章节后生成摘要。';
    }
  } catch (error) {
    if (current()) {
      executiveSummaryReportId = null;
      $('executive-summary-status').textContent = `摘要读取失败：${error.message}`;
    }
  } finally {
    if (current()) {
      executiveSummaryBusy = false;
      updateExecutiveSummaryActions();
    }
  }
}
async function generateExecutiveSummary() {
  const id = executiveSummaryReportId, owner = workspace, request = executiveSummaryRequest;
  const selected = executiveSummarySelection();
  if (!id || executiveSummaryBusy || !selected.length) return;
  executiveSummaryBusy = true;
  $('executive-summary-status').textContent = '正在生成执行摘要…';
  updateExecutiveSummaryActions();
  const current = () => request === executiveSummaryRequest && workspace === owner && activeId === id;
  try {
    const summary = await (await api(`/api/jobs/${encodeURIComponent(id)}/executive-summary/generate`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({selected_sections: selected}),
    })).json();
    if (!current()) return;
    $('executive-summary-editor').value = summary.markdown;
    executiveSummarySourceSections = selected;
    executiveSummarySavedId = null;
    executiveSummaryDirty = true;
    renderExecutiveSummaryPreview();
    $('executive-summary-status').textContent = '摘要已生成，可编辑重点、保存版本或直接导出。';
  } catch (error) {
    if (current()) $('executive-summary-status').textContent = `摘要生成失败：${error.message}`;
  } finally {
    if (current()) {
      executiveSummaryBusy = false;
      updateExecutiveSummaryActions();
    }
  }
}
async function saveExecutiveSummary() {
  const id = executiveSummaryReportId, owner = workspace, request = executiveSummaryRequest;
  const markdown = $('executive-summary-editor').value;
  if (!id || executiveSummaryBusy || !markdown.trim() || !executiveSummarySourcesMatch()) return;
  executiveSummaryBusy = true;
  $('executive-summary-status').textContent = '正在保存摘要版本…';
  updateExecutiveSummaryActions();
  const current = () => request === executiveSummaryRequest && workspace === owner && activeId === id;
  try {
    const version = await (await api(`/api/jobs/${encodeURIComponent(id)}/executive-summary/versions`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title: executiveSummaryReportTitle, markdown, selected_sections: executiveSummarySourceSections}),
    })).json();
    if (!current()) return;
    executiveSummaryVersions.unshift(version);
    renderExecutiveSummaryVersions(version.id);
    showExecutiveSummaryVersion(version);
    $('executive-summary-status').textContent = '摘要版本已保存，可重新打开报告恢复，或下载并打印。';
    return version;
  } catch (error) {
    if (current()) $('executive-summary-status').textContent = `摘要保存失败：${error.message}`;
  } finally {
    if (current()) {
      executiveSummaryBusy = false;
      updateExecutiveSummaryActions();
    }
  }
}
async function loadExecutiveSummaryVersion() {
  const id = executiveSummaryReportId, owner = workspace, request = executiveSummaryRequest;
  const versionId = $('executive-summary-version').value;
  if (!id || !versionId || executiveSummaryBusy) return;
  executiveSummaryBusy = true;
  updateExecutiveSummaryActions();
  const current = () => request === executiveSummaryRequest && workspace === owner && activeId === id;
  try {
    const version = await (await api(`/api/jobs/${encodeURIComponent(id)}/executive-summary/versions/${encodeURIComponent(versionId)}`)).json();
    if (!current()) return;
    showExecutiveSummaryVersion(version);
    $('executive-summary-status').textContent = '已载入所选保存版本，可继续编辑或导出。';
  } catch (error) {
    if (current()) $('executive-summary-status').textContent = `版本读取失败：${error.message}`;
  } finally {
    if (current()) {
      executiveSummaryBusy = false;
      updateExecutiveSummaryActions();
    }
  }
}
async function copyExecutiveSummary() {
  const id = executiveSummaryReportId, owner = workspace, request = executiveSummaryRequest;
  const editor = $('executive-summary-editor');
  const markdown = editor.value;
  if (!id || executiveSummaryBusy || !markdown.trim() || !executiveSummarySourcesMatch()) return;
  const current = () => request === executiveSummaryRequest && owner === workspace && activeId === id;
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(markdown);
      if (current()) $('executive-summary-status').textContent = '摘要已复制到剪贴板。';
      return;
    }
  } catch {
    // Fall through to the browser's legacy clipboard command.
  }

  const textarea = document.createElement('textarea');
  textarea.value = markdown;
  textarea.setAttribute('readonly', '');
  textarea.style.position = 'fixed';
  textarea.style.opacity = '0';
  let copied = false;
  try {
    document.body.append(textarea);
    textarea.focus();
    textarea.select();
    copied = document.execCommand('copy');
  } catch {
    copied = false;
  } finally {
    if (textarea.parentNode) textarea.parentNode.removeChild(textarea);
  }
  if (!current()) return;
  if (copied) {
    $('executive-summary-status').textContent = '摘要已复制到剪贴板。';
  } else {
    editor.focus();
    editor.select();
    $('executive-summary-status').textContent = '浏览器未允许自动复制，摘要正文已选中，请按 Ctrl+C 或 ⌘C。';
  }
}
async function exportExecutiveSummary(format) {
  const id = executiveSummaryReportId, owner = workspace;
  if (!id || !$('executive-summary-editor').value.trim() || executiveSummaryBusy || !executiveSummarySourcesMatch()) return;
  const printWindow = format === 'print' ? window.open('', '_blank') : null;
  if (format === 'print' && !printWindow) {
    $('executive-summary-status').textContent = '请允许浏览器打开打印预览窗口后重试。';
    return;
  }
  try {
    if (executiveSummaryDirty || !executiveSummarySavedId) {
      const version = await saveExecutiveSummary();
      if (!version) {
        printWindow?.close();
        return;
      }
    }
    if (owner !== workspace || activeId !== id) {
      printWindow?.close();
      return;
    }
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/executive-summary/export/${format}?version_id=${encodeURIComponent(executiveSummarySavedId)}`);
    if (owner !== workspace || activeId !== id) {
      printWindow?.close();
      return;
    }
    if (printWindow) {
      const documentHtml = await response.text();
      printWindow.document.open();
      printWindow.document.write(documentHtml);
      printWindow.document.close();
      printWindow.focus();
      printWindow.print();
    } else {
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `执行摘要-${id.slice(0, 8)}.${format}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    $('executive-summary-status').textContent = format === 'print' ? '已打开摘要打印预览。' : '摘要文件已下载。';
  } catch (error) {
    printWindow?.close();
    if (owner === workspace && activeId === id) $('executive-summary-status').textContent = `摘要导出失败：${error.message}`;
  }
}
if (executiveSummaryControlsAvailable()) {
  $('executive-summary-generate').onclick = generateExecutiveSummary;
  $('executive-summary-save').onclick = saveExecutiveSummary;
  $('executive-summary-copy').onclick = copyExecutiveSummary;
  $('executive-summary-load-version').onclick = loadExecutiveSummaryVersion;
  $('executive-summary-version').onchange = updateExecutiveSummaryActions;
  $('executive-summary-editor').oninput = () => {
    executiveSummaryDirty = true;
    renderExecutiveSummaryPreview();
    updateExecutiveSummaryActions();
    $('executive-summary-status').textContent = executiveSummarySourcesMatch()
      ? '摘要有未保存的编辑，导出时会自动保存新版本。'
      : '摘要有未保存的编辑，章节选择已调整，请重新生成后再保存或导出。';
  };
  $('executive-summary-sections').onchange = () => {
    updateExecutiveSummaryActions();
    $('executive-summary-status').textContent = !executiveSummarySelection().length
      ? '请至少选择一个报告章节。'
      : !executiveSummarySourcesMatch()
        ? '章节选择已调整，请重新生成摘要后再保存或导出。'
        : executiveSummaryDirty
          ? '摘要有未保存的编辑，章节选择与当前摘要来源一致。'
          : '章节选择与当前摘要来源一致。';
  };
  $('executive-summary-export-md').onclick = () => exportExecutiveSummary('md');
  $('executive-summary-export-html').onclick = () => exportExecutiveSummary('html');
  $('executive-summary-print').onclick = () => exportExecutiveSummary('print');
}
function clearReportOutline() {
  reportOutlineRequest++;
  reportOutlineReportId = null;
  if (reportOutlineFallbackTextarea?.parentNode) reportOutlineFallbackTextarea.parentNode.removeChild(reportOutlineFallbackTextarea);
  reportOutlineFallbackTextarea = null;
  $('report-outline').hidden = true;
  $('report-outline-status').textContent = '';
  $('report-outline-list').replaceChildren();
  reportOutlineSections = [];
  $('outline-copy-text').disabled = true;
  $('outline-export-md').disabled = true;
  $('outline-export-txt').disabled = true;
}
function renderReportOutline(sections) {
  const list = $('report-outline-list');
  list.replaceChildren();
  const validSections = validReportOutlineSections(sections);
  if (!validSections.length) return false;

  const baseLevel = Math.min(...validSections.map(section => Math.max(1, Number(section.level) || 1)));
  const lists = [list];
  const lastItems = [];
  let previousLevel = 1;
  for (const section of validSections) {
    const rawLevel = Math.max(1, Number(section.level) || baseLevel);
    const level = Math.min(Math.max(1, rawLevel - baseLevel + 1), previousLevel + 1);
    while (lists.length > level) lists.pop();
    while (lists.length < level) {
      const parent = lastItems[lists.length - 1];
      if (!parent) break;
      const nested = document.createElement('ol');
      parent.append(nested);
      lists.push(nested);
    }
    const item = document.createElement('li');
    item.className = `report-outline-level-${Math.min(6, rawLevel)}`;
    const title = String(section.title).trim();
    const anchor = String(section.anchor || '').trim();
    if (anchor) {
      const link = textNode('a', title, 'report-outline-link');
      link.href = `#${encodeURIComponent(anchor)}`;
      link.onclick = event => {
        event.preventDefault();
        const frame = $('preview');
        if (!frame.hidden && activeJob?.id === activeId) {
          const target = new URL(frame.src, window.location.href);
          target.hash = encodeURIComponent(anchor);
          frame.src = target.href;
          frame.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };
      item.append(link);
    } else {
      item.append(textNode('span', title));
    }
    const excerpt = String(section.content || '').trim();
    if (excerpt) item.append(textNode('p', excerpt, 'report-outline-content'));
    lists[Math.min(level - 1, lists.length - 1)].append(item);
    lastItems[level - 1] = item;
    lastItems.length = level;
    previousLevel = level;
  }
  return true;
}
function validReportOutlineSections(sections) {
  return Array.isArray(sections) ? sections.filter(section => String(section?.title || '').trim()) : [];
}
function renderReportOutlineText(sections) {
  const validSections = validReportOutlineSections(sections);
  if (!validSections.length) return '章节大纲\n';
  const baseLevel = Math.min(...validSections.map(section => Math.max(1, Number(section.level) || 1)));
  const lines = ['章节大纲', ''];
  for (const section of validSections) {
    const level = Math.max(1, Number(section.level) || baseLevel);
    const depth = Math.max(0, level - baseLevel);
    const title = String(section.title ?? '');
    const content = String(section.content ?? '');
    const excerpt = content ? ` — ${content}` : '';
    lines.push(`${'  '.repeat(depth)}- ${title}${excerpt}`);
  }
  return `${lines.join('\n')}\n`;
}
function removeReportOutlineFallback() {
  if (reportOutlineFallbackTextarea?.parentNode) reportOutlineFallbackTextarea.parentNode.removeChild(reportOutlineFallbackTextarea);
  reportOutlineFallbackTextarea = null;
}
async function copyReportOutline() {
  const id = reportOutlineReportId, request = reportOutlineRequest, owner = workspace;
  const sections = reportOutlineSections;
  if (!id || !validReportOutlineSections(sections).length || $('outline-copy-text').disabled) return;
  const current = () => request === reportOutlineRequest && reportOutlineReportId === id && activeId === id && workspace === owner;
  const outlineText = renderReportOutlineText(sections);
  removeReportOutlineFallback();
  $('outline-copy-text').disabled = true;
  $('report-outline-status').textContent = '正在复制纯文本大纲…';
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(outlineText);
        if (!current()) return;
        $('report-outline-status').textContent = '纯文本大纲已复制到剪贴板。';
        return;
      } catch {
        // Continue with the browser's legacy clipboard command.
      }
    }
    if (!current()) return;
    const textarea = document.createElement('textarea');
    textarea.className = 'report-outline-copy-fallback';
    textarea.value = outlineText;
    textarea.rows = 3;
    textarea.setAttribute('readonly', '');
    textarea.setAttribute('aria-label', '供手动复制的报告演示提纲');
    $('report-outline').append(textarea);
    reportOutlineFallbackTextarea = textarea;
    textarea.focus();
    textarea.select();
    let copied = false;
    try {
      copied = document.execCommand('copy');
    } catch {
      copied = false;
    }
    if (!current()) {
      removeReportOutlineFallback();
      return;
    }
    if (copied) {
      removeReportOutlineFallback();
      $('report-outline-status').textContent = '纯文本大纲已复制到剪贴板。';
    } else {
      $('report-outline-status').textContent = '大纲文本已选中，请按 Ctrl+C 或 ⌘C 手动复制。';
    }
  } finally {
    if (current()) $('outline-copy-text').disabled = false;
  }
}
async function loadReportOutline(id, force = false) {
  if (!force && reportOutlineReportId === id) return;
  const request = ++reportOutlineRequest, owner = workspace;
  removeReportOutlineFallback();
  reportOutlineReportId = id;
  $('report-outline').hidden = false;
  $('report-outline-status').textContent = '正在读取章节大纲…';
  $('report-outline-list').replaceChildren();
  reportOutlineSections = [];
  $('outline-copy-text').disabled = true;
  $('outline-export-md').disabled = true;
  $('outline-export-txt').disabled = true;
  const current = () => request === reportOutlineRequest && reportOutlineReportId === id && activeId === id && owner === workspace;
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(id)}/outline`)).json();
    if (!current()) return;
    reportOutlineSections = Array.isArray(data.sections) ? data.sections : [];
    const hasSections = renderReportOutline(reportOutlineSections);
    const sectionCount = validReportOutlineSections(reportOutlineSections).length;
    $('report-outline-status').textContent = hasSections ? `${sectionCount} 个章节` : '报告暂无可导出的章节大纲。';
    $('outline-copy-text').disabled = !hasSections;
    $('outline-export-md').disabled = !hasSections;
    $('outline-export-txt').disabled = !hasSections;
  } catch (error) {
    if (!current()) return;
    $('report-outline-status').textContent = `大纲读取失败：${error.message}`;
  }
}
function clearReportSourceIndex() {
  reportSourceIndexRequest++;
  reportSourceIndexReportId = null;
  reportSourceIndexMarkdown = null;
  $('report-source-index').hidden = true;
  $('report-source-index-status').textContent = '';
  $('report-source-index-sections').replaceChildren();
  $('report-source-index-export-md').disabled = true;
}
function safeReportSourceUrl(value) {
  const rawUrl = String(value || '').trim();
  if (!rawUrl) return null;
  try {
    const url = new URL(rawUrl);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}
function safeReportSourceContentUrl(value, reportId, sourceIndex) {
  const rawUrl = String(value || '').trim();
  if (!rawUrl || !Number.isInteger(sourceIndex) || sourceIndex < 1) return null;
  try {
    const pageUrl = new URL(window.location.href);
    const url = new URL(rawUrl, pageUrl);
    const query = [...url.searchParams.entries()];
    const expectedPath = `/api/jobs/${encodeURIComponent(reportId)}/sources/${sourceIndex}/content`;
    if (url.origin !== pageUrl.origin || url.pathname !== expectedPath || url.hash || url.username || url.password ||
        query.length !== 1 || query[0][0] !== 'workspace' || query[0][1] !== workspace) return null;
    return url.href;
  } catch {
    return null;
  }
}
function appendReportSourceLinks(list, sources, reportId) {
  for (const source of sources) {
    const item = document.createElement('li');
    const name = String(source.name || '').trim() || '未命名来源';
    const sourceIndex = Number(source.source_index);
    const label = Number.isInteger(sourceIndex) && sourceIndex > 0 ? `来源 ${sourceIndex}：${name}` : name;
    const href = safeReportSourceUrl(source.url);
    const contentHref = safeReportSourceContentUrl(source.content_url, reportId, sourceIndex);
    if (href) {
      const link = textNode('a', label, 'report-source-index-link');
      link.href = href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      item.append(link);
    } else {
      item.append(textNode('span', label));
    }
    if (contentHref) {
      const contentLink = textNode('a', '查看已保存原文', 'report-source-index-content-link');
      contentLink.href = contentHref;
      contentLink.target = '_blank';
      contentLink.rel = 'noopener noreferrer';
      item.append(contentLink);
    }
    list.append(item);
  }
}
function renderReportSourceIndex(sections, reportId) {
  const renderedSections = [];
  let sourceCount = 0;
  for (const section of Array.isArray(sections) ? sections : []) {
    const sources = Array.isArray(section?.sources) ? section.sources.filter(source => source && typeof source === 'object') : [];
    const paragraphs = Array.isArray(section?.paragraphs)
      ? section.paragraphs.filter(paragraph => paragraph && typeof paragraph === 'object')
      : [];
    const sectionCard = document.createElement('section');
    sectionCard.className = 'report-source-index-section';
    sectionCard.append(textNode('h4', String(section.title || '').trim() || '正文'));
    const paragraphSourceIndexes = new Set();
    for (const paragraph of paragraphs) {
      const paragraphCard = document.createElement('div');
      paragraphCard.className = 'report-source-index-paragraph';
      const paragraphText = String(paragraph.text || '').trim();
      if (paragraphText) paragraphCard.append(textNode('p', paragraphText, 'report-source-index-paragraph-text'));
      const paragraphSources = Array.isArray(paragraph.sources)
        ? paragraph.sources.filter(source => source && typeof source === 'object')
        : [];
      for (const source of paragraphSources) paragraphSourceIndexes.add(String(source.source_index));
      if (paragraphSources.length) {
        const list = document.createElement('ul');
        list.className = 'report-source-index-sources';
        appendReportSourceLinks(list, paragraphSources, reportId);
        paragraphCard.append(list);
      } else {
        paragraphCard.append(textNode('p', '本段暂无有效来源引用。', 'report-source-index-no-sources'));
      }
      sectionCard.append(paragraphCard);
    }

    const unassociatedSources = sources.filter(source => !paragraphSourceIndexes.has(String(source.source_index)));
    if (!paragraphs.length && sources.length) {
      const list = document.createElement('ul');
      list.className = 'report-source-index-sources';
      appendReportSourceLinks(list, sources, reportId);
      sectionCard.append(list);
    } else if (unassociatedSources.length) {
      sectionCard.append(textNode('p', '其他章节来源', 'report-source-index-extra-sources-title'));
      const list = document.createElement('ul');
      list.className = 'report-source-index-sources';
      appendReportSourceLinks(list, unassociatedSources, reportId);
      sectionCard.append(list);
    }

    if (!sources.length && !paragraphs.some(paragraph => Array.isArray(paragraph.sources) && paragraph.sources.length)) {
      sectionCard.append(textNode('p', '本章节暂无有效来源引用。', 'report-source-index-no-sources'));
    }
    sourceCount += sources.length || paragraphs.reduce((count, paragraph) => {
      const paragraphSources = Array.isArray(paragraph.sources) ? paragraph.sources : [];
      return count + paragraphSources.length;
    }, 0);
    renderedSections.push(sectionCard);
  }
  $('report-source-index-sections').replaceChildren(...renderedSections);
  const citedSectionCount = (Array.isArray(sections) ? sections : []).filter(section => {
    const sources = Array.isArray(section?.sources) ? section.sources : [];
    return sources.length || (Array.isArray(section?.paragraphs) && section.paragraphs.some(paragraph =>
      Array.isArray(paragraph?.sources) && paragraph.sources.length));
  }).length;
  return {sectionCount: citedSectionCount, sourceCount};
}
async function loadReportSourceIndex(id, markdownSnapshot = null) {
  const request = ++reportSourceIndexRequest, owner = workspace;
  reportSourceIndexReportId = id;
  reportSourceIndexMarkdown = markdownSnapshot;
  $('report-source-index').hidden = false;
  $('report-source-index-status').textContent = '正在读取报告来源清单…';
  $('report-source-index-sections').replaceChildren();
  $('report-source-index-export-md').disabled = true;
  const current = () => request === reportSourceIndexRequest && reportSourceIndexReportId === id &&
    owner === workspace && activeId === id && activeJob?.id === id && activeJob.status === 'completed';
  try {
    const data = await (await api(`/api/jobs/${encodeURIComponent(id)}/source-index`)).json();
    if (!current()) return;
    if (data?.report_id && data.report_id !== id) throw new Error('返回的报告来源清单与当前报告不匹配。');
    const {sectionCount, sourceCount} = renderReportSourceIndex(data?.sections, id);
    $('report-source-index-status').textContent = sourceCount
      ? `${sectionCount} 个章节 · ${sourceCount} 条来源`
      : '报告暂无有效的来源引用。';
    $('report-source-index-export-md').disabled = false;
  } catch (error) {
    if (!current()) return;
    $('report-source-index-status').textContent = `来源清单读取失败：${error.message}`;
  }
}
async function downloadReportSourceIndexMarkdown() {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed' || reportSourceIndexReportId !== activeId) return;
  const id = activeId, owner = workspace, request = reportSourceIndexRequest;
  const current = () => request === reportSourceIndexRequest && reportSourceIndexReportId === id &&
    owner === workspace && activeId === id && activeJob?.id === id && activeJob.status === 'completed';
  $('report-source-index-export-md').disabled = true;
  $('report-source-index-status').textContent = '正在下载 Markdown 来源清单…';
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/source-index.md`);
    const blob = await response.blob();
    if (!current()) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = `报告来源清单-${id.slice(0, 8)}.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $('report-source-index-status').textContent = 'Markdown 来源清单已下载。';
  } catch (error) {
    if (current()) $('report-source-index-status').textContent = `来源清单下载失败：${error.message}`;
  } finally {
    if (current()) $('report-source-index-export-md').disabled = false;
  }
}
$('report-source-index-export-md').onclick = downloadReportSourceIndexMarkdown;
function clearReportTables() {
  reportTablesRequest++;
  reportTablesReportId = null;
  reportTablesCatalog = [];
  reportTableSelection = new Set();
  reportTablesTitle = '';
  $('report-table-workbook').hidden = true;
  $('report-tables-status').textContent = '';
  $('report-tables-list').replaceChildren();
  $('report-tables-selection-status').textContent = '已选择 0 张表';
  $('report-tables-select-all').disabled = true;
  $('report-tables-clear').disabled = true;
  $('report-tables-download').disabled = true;
  clearReportTableRefresh();
}
function updateReportTableRefreshActions() {
  const available = activeJob?.id === activeId && activeJob.status === 'completed' && reportTablesReportId === activeId;
  const file = $('report-table-refresh-file').files?.[0];
  const target = String($('report-table-refresh-target').value || '');
  const dirty = reportEditorDirty;
  $('report-table-refresh-file').disabled = !available || reportTableRefreshCommitting;
  $('report-table-refresh-target').disabled = !available || !reportTablesCatalog.length || reportTableRefreshCommitting;
  $('report-table-refresh-preview-button').disabled = !available || dirty || reportTableRefreshBusy || reportTableRefreshCommitting || !file || !reportTablesCatalog.some(table => String(table.refresh_id || table.id) === target);
  $('report-table-refresh-cancel').disabled = reportTableRefreshCommitting || (!reportTableRefreshBusy && !reportTableRefreshPreview);
  $('report-table-refresh-confirm').disabled = !available || dirty || reportTableRefreshBusy || reportTableRefreshCommitting || !reportTableRefreshPreview;
}
function clearReportTableRefresh(status = '') {
  reportTableRefreshRequest++;
  reportTableRefreshBusy = false;
  reportTableRefreshCommitting = false;
  reportTableRefreshPreview = null;
  $('report-table-refresh-preview').replaceChildren();
  $('report-table-refresh-preview').hidden = true;
  $('report-table-refresh-file').value = '';
  $('report-table-refresh-target').value = '';
  $('report-table-refresh-status').textContent = status;
  updateReportTableRefreshActions();
}
function renderReportTableRefreshTargets() {
  const select = $('report-table-refresh-target');
  const selected = String(select.value || '');
  const placeholder = document.createElement('option');
  placeholder.value = '';
  placeholder.textContent = '请选择报告表格';
  select.replaceChildren(placeholder);
  reportTablesCatalog.forEach((table, index) => {
    const option = document.createElement('option');
    option.value = String(table.refresh_id || table.id);
    option.textContent = `${table.caption || `第 ${index + 1} 张表`} · ${table.section || '未归属章节'}`;
    select.append(option);
  });
  select.value = reportTablesCatalog.some(table => String(table.refresh_id || table.id) === selected) ? selected : '';
  updateReportTableRefreshActions();
}
function renderReportTableRefreshPreview(preview) {
  const container = $('report-table-refresh-preview');
  container.replaceChildren();
  const title = String(preview.table?.caption || '所选报告表格');
  container.append(textNode('p', `目标：${title} · CSV 共 ${Number(preview.row_count) || 0} 行。以下为导入预览；此时尚未修改报告。`, 'report-table-refresh-preview-summary'));
  container.append(renderReportTablePreview({headers: preview.headers, preview: preview.rows, row_count: preview.row_count}));
  container.hidden = false;
}
function invalidateReportTableRefresh(status = '') {
  reportTableRefreshRequest++;
  reportTableRefreshBusy = false;
  reportTableRefreshPreview = null;
  $('report-table-refresh-preview').replaceChildren();
  $('report-table-refresh-preview').hidden = true;
  $('report-table-refresh-status').textContent = status;
  updateReportTableRefreshActions();
}
async function previewReportTableRefresh() {
  const id = activeId, owner = workspace, tableId = String($('report-table-refresh-target').value || ''), file = $('report-table-refresh-file').files?.[0];
  const table = reportTablesCatalog.find(item => String(item.refresh_id || item.id) === tableId);
  if (!id || !table || !file || activeJob?.id !== id || activeJob.status !== 'completed' || reportEditorDirty) return;
  const request = ++reportTableRefreshRequest;
  reportTableRefreshBusy = true;
  reportTableRefreshPreview = null;
  $('report-table-refresh-preview').replaceChildren();
  $('report-table-refresh-preview').hidden = true;
  $('report-table-refresh-status').textContent = '正在读取 CSV 并生成预览…';
  updateReportTableRefreshActions();
  const current = () => request === reportTableRefreshRequest && owner === workspace && activeId === id && reportTablesReportId === id && !reportEditorDirty;
  try {
    const csvText = await file.text();
    if (!current()) return;
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/tables/refresh-preview`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({table_id: tableId, csv_text: csvText}),
    });
    const preview = await response.json();
    if (!current()) return;
    reportTableRefreshPreview = {reportId: id, workspace: owner, tableId, csvText, sourceName: file.name || '数据文件.csv', revision: preview.revision, data: preview};
    renderReportTableRefreshPreview(preview);
    $('report-table-refresh-status').textContent = `预览完成：${Number(preview.row_count) || 0} 行将替换“${table.caption || '所选表格'}”。确认前不会修改报告。`;
  } catch (error) {
    if (current()) $('report-table-refresh-status').textContent = `CSV 预览失败：${error.message}`;
  } finally {
    if (request === reportTableRefreshRequest) {
      reportTableRefreshBusy = false;
      updateReportTableRefreshActions();
    }
  }
}
async function confirmReportTableRefresh() {
  const pending = reportTableRefreshPreview;
  if (!pending || pending.workspace !== workspace || pending.reportId !== activeId || reportEditorDirty || reportTableRefreshBusy || reportTableRefreshCommitting) return;
  const {reportId: id, workspace: owner} = pending;
  const request = ++reportTableRefreshRequest;
  reportTableRefreshCommitting = true;
  $('report-table-refresh-status').textContent = '正在保存 CSV 表格更新…';
  updateReportTableRefreshActions();
  const current = () => request === reportTableRefreshRequest && owner === workspace && activeId === id && reportTablesReportId === id;
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/tables/refresh`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({table_id: pending.tableId, csv_text: pending.csvText, source_name: pending.sourceName, revision: pending.revision}),
    });
    const updated = await response.json();
    if (!current()) return;
    const draftChanged = reportEditorDirty;
    clearReportTableRefresh();
    if (!draftChanged) reportEditorDirty = false;
    renderJob(updated);
    loadReportTables(id, true);
    loadReportOutline(id, true);
    refreshReviewCommentAnchors();
    $('preview').src = `/api/jobs/${encodeURIComponent(id)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
    $('report-version-name').value = '';
    $('report-version-left').value = '';
    $('report-version-right').value = '';
    await loadReportVersions(id, true);
    if (owner === workspace && activeId === id && reportVersions.length >= 2) await compareReportVersions();
    $('report-table-refresh-status').textContent = draftChanged
      ? 'CSV 表格已保存；保存期间新增了未保存编辑，请检查报告内容。'
      : 'CSV 表格已保存为新报告版本。';
    refreshHistory().catch(error => notice(error.message));
  } catch (error) {
    if (current()) {
      if (reportEditorDirty) clearReportTableRefresh(`CSV 更新失败：${error.message}。报告已有未保存编辑，请保存后重新预览。`);
      else $('report-table-refresh-status').textContent = `CSV 更新失败：${error.message}。报告未被本次操作修改。`;
    }
  } finally {
    if (request === reportTableRefreshRequest) {
      reportTableRefreshCommitting = false;
      reportTableRefreshBusy = false;
      updateReportTableRefreshActions();
    }
  }
}
function normalizedSectionTitle(value) {
  return String(value || '').trim().replace(/^\s*#+\s*/, '').replace(/\s+/g, ' ').toLocaleLowerCase();
}
function reportSectionAnchor(section) {
  const wanted = normalizedSectionTitle(section);
  if (!wanted) return '';
  const stack = [];
  const paths = reportOutlineSections.map(item => {
    const level = Math.max(1, Number(item.level) || 1);
    while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
    stack.push({level, title: String(item.title || '')});
    return {item, path: normalizedSectionTitle(stack.map(part => part.title).join(' / '))};
  });
  const exact = paths.filter(entry => entry.path === wanted);
  if (exact.length === 1) return String(exact[0].item.anchor || '');
  const suffix = paths.filter(entry => wanted.endsWith(` / ${entry.path}`));
  if (suffix.length === 1) return String(suffix[0].item.anchor || '');
  const finalTitle = wanted.split(' / ').pop();
  const titleMatches = reportOutlineSections.filter(item => normalizedSectionTitle(item.title) === finalTitle);
  return titleMatches.length === 1 ? String(titleMatches[0].anchor || '') : '';
}
function renderReportTablePreview(table) {
  const wrapper = document.createElement('div');
  wrapper.className = 'report-table-preview';
  const caption = document.createElement('p');
  caption.textContent = `预览 · ${Number(table.row_count) || (Array.isArray(table.preview) ? table.preview.length : 0)} 行`;
  wrapper.append(caption);
  const scroll = document.createElement('div');
  scroll.className = 'report-table-preview-scroll';
  const preview = document.createElement('table');
  const headers = Array.isArray(table.headers) ? table.headers : [];
  const head = document.createElement('thead'), headRow = document.createElement('tr');
  headers.forEach(value => headRow.append(textNode('th', String(value ?? ''))));
  head.append(headRow);
  const body = document.createElement('tbody');
  (Array.isArray(table.preview) ? table.preview : []).slice(0, 3).forEach(row => {
    const values = Array.isArray(row) ? row : headers.map(header => row?.[header]);
    const tr = document.createElement('tr');
    values.forEach(value => tr.append(textNode('td', String(value ?? ''))));
    body.append(tr);
  });
  preview.append(head, body);
  scroll.append(preview);
  wrapper.append(scroll);
  return wrapper;
}
function renderReportTables() {
  const list = $('report-tables-list');
  list.replaceChildren();
  const available = reportTablesCatalog.length > 0;
  for (let index = 0; index < reportTablesCatalog.length; index++) {
    const table = reportTablesCatalog[index];
    const item = document.createElement('article');
    item.className = 'report-table-item';
    const heading = document.createElement('div');
    heading.className = 'report-table-item-heading';
    const label = document.createElement('label');
    label.className = 'report-table-select';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.value = String(table.id);
    checkbox.checked = reportTableSelection.has(String(table.id));
    checkbox.setAttribute('aria-label', `选择表格：${table.caption || `第 ${index + 1} 张表`}`);
    label.append(checkbox, textNode('strong', String(table.caption || `第 ${index + 1} 张表`)));
    heading.append(label);
    const create = textNode('button', '生成图表', 'report-table-create-chart button secondary');
    create.type = 'button';
    create.onclick = () => {
      clearTimeout(reportChartSourceTimer);
      reportChartSourceTimer = null;
      const saved = $('report-markdown-editor').value === activeJob.markdown;
      reportChartBlockEditor.createFromTable(saved ? index : -1, table.source_table_id || reportChartBaseline?.tableIds[index]);
    };
    heading.append(create);
    const section = String(table.section || '未归属章节');
    const anchor = reportSectionAnchor(section);
    if (anchor) {
      const locate = textNode('a', '定位章节', 'report-table-locate');
      locate.href = `#${encodeURIComponent(anchor)}`;
      locate.onclick = event => {
        event.preventDefault();
        const frame = $('preview');
        if (frame.hidden || activeJob?.id !== activeId) return;
        const target = new URL(frame.src, window.location.href);
        target.hash = encodeURIComponent(anchor);
        frame.src = target.href;
        frame.scrollIntoView({behavior: 'smooth', block: 'start'});
      };
      heading.append(locate);
    }
    item.append(heading, textNode('p', `来源章节：${section}`, 'report-table-section'));
    if (checkbox.checked) item.append(renderReportTablePreview(table));
    list.append(item);
  }
  if (!available && reportTablesReportId) {
    list.append(textNode('p', '这份报告没有可导出的表格。', 'report-tables-empty'));
  }
  const selected = reportTableSelection.size;
  $('report-tables-selection-status').textContent = `已选择 ${selected} 张表`;
  $('report-tables-select-all').disabled = !available || selected === reportTablesCatalog.length;
  $('report-tables-clear').disabled = !selected;
  $('report-tables-download').disabled = !selected;
}
async function loadReportTables(id, force = false) {
  if (!force && reportTablesReportId === id) return;
  const request = ++reportTablesRequest, owner = workspace;
  reportTablesReportId = id;
  reportTablesCatalog = [];
  reportTableSelection = new Set();
  $('report-table-workbook').hidden = false;
  $('report-table-refresh-target').disabled = true;
  $('report-tables-status').textContent = '正在读取报告表格…';
  $('report-tables-list').replaceChildren();
  $('report-tables-selection-status').textContent = '已选择 0 张表';
  $('report-tables-select-all').disabled = true;
  $('report-tables-clear').disabled = true;
  $('report-tables-download').disabled = true;
  const current = () => request === reportTablesRequest && reportTablesReportId === id && activeId === id && owner === workspace;
  try {
    const [catalog, outline] = await Promise.all([
      api(`/api/jobs/${encodeURIComponent(id)}/tables`).then(response => response.json()),
      api(`/api/jobs/${encodeURIComponent(id)}/outline`).then(response => response.json()).catch(() => ({sections: []})),
    ]);
    if (!current()) return;
    reportTablesCatalog = Array.isArray(catalog.tables) ? catalog.tables : [];
    reportTablesTitle = String(catalog.title || activeJob?.title || '报告');
    reportOutlineSections = Array.isArray(outline.sections) ? outline.sections : reportOutlineSections;
    renderReportTables();
    renderReportTableRefreshTargets();
    $('report-tables-status').textContent = reportTablesCatalog.length
      ? `共找到 ${reportTablesCatalog.length} 张表格，可查看已勾选表格的表头和内容预览。`
      : '这份报告没有可导出的表格。';
  } catch (error) {
    if (!current()) return;
    $('report-tables-status').textContent = `表格目录读取失败：${error.message}`;
  }
}
$('report-table-refresh-file').addEventListener('change', () => {
  invalidateReportTableRefresh('CSV 文件已更改，请重新预览后再保存。');
});
$('report-table-refresh-target').addEventListener('change', () => {
  invalidateReportTableRefresh('目标表格已更改，请重新预览后再保存。');
});
$('report-table-refresh-preview-button').onclick = previewReportTableRefresh;
$('report-table-refresh-cancel').onclick = () => {
  invalidateReportTableRefresh('已取消预览；报告未作任何修改。');
};
$('report-table-refresh-confirm').onclick = confirmReportTableRefresh;
$('report-tables-list').addEventListener('change', event => {
  const checkbox = event.target.closest('input[type="checkbox"]');
  if (!checkbox) return;
  const id = checkbox.value;
  if (checkbox.checked) reportTableSelection.add(id);
  else reportTableSelection.delete(id);
  renderReportTables();
  const updatedCheckbox = [...$('report-tables-list').querySelectorAll('input[type="checkbox"]')].find(item => item.value === id);
  updatedCheckbox?.focus();
});
$('report-tables-select-all').onclick = () => {
  reportTableSelection = new Set(reportTablesCatalog.map(table => String(table.id)));
  renderReportTables();
};
$('report-tables-clear').onclick = () => {
  reportTableSelection.clear();
  renderReportTables();
};
$('report-tables-download').onclick = async () => {
  if (!reportTablesReportId || !reportTableSelection.size) return;
  const id = reportTablesReportId, owner = workspace;
  const button = $('report-tables-download');
  button.disabled = true;
  $('report-tables-status').textContent = '正在生成 Excel 工作簿…';
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/tables/export`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({table_ids: [...reportTableSelection]}),
    });
    const blob = await response.blob();
    if (owner !== workspace || activeId !== id || reportTablesReportId !== id) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = `工作簿-${id.slice(0, 8)}.xlsx`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $('report-tables-status').textContent = `已下载《${reportTablesTitle}》的 Excel 工作簿。`;
  } catch (error) {
    if (owner === workspace && activeId === id && reportTablesReportId === id) {
      $('report-tables-status').textContent = `工作簿下载失败：${error.message}`;
    }
  } finally {
    if (owner === workspace && activeId === id && reportTablesReportId === id) renderReportTables();
  }
};
function watchJob(id) {
  if(stream) stream.close();
  const watchedWorkspace = workspace;
  const connection = new EventSource(`/api/jobs/${id}/events?workspace=${encodeURIComponent(workspace)}`);
  stream = connection;
  const current = () => stream === connection && activeId === id && workspace === watchedWorkspace;
  connection.addEventListener("progress",event=>{
    if(!current())return;
    const job=JSON.parse(event.data);renderJob(job);
    if(["completed","failed","cancelled"].includes(job.status)) {connection.close();stream=null;refreshHistory().catch(e=>notice(e.message));refreshBatches().catch(e=>notice(e.message));}
  });
  connection.onerror=()=>{if(!current())return;connection.close();stream=null;notice("进度连接已断开。可以刷新历史查看任务状态。");};
}
async function selectJob(id) {
  if (activeJob?.id === activeId && (reportEditorDirty || reportBrandDirty || reportBrandSelectionDirty) && !window.confirm('报告有未保存的内容或封面页脚编辑，切换报告将丢弃这些更改。仍要切换吗？')) return;
  clearChapterReorderState();
  resetReportChartSources();
  printLayoutRequestVersion++;
  if ($('print-layout-dialog').open) $('print-layout-dialog').close();
  reportEditorDirty = false;
  reportBrandDirty = false;
  reportBrandSelectionDirty = false;
  const version = ++selectionVersion, requestedWorkspace = workspace;
  const current = () => version === selectionVersion && activeId === id && requestedWorkspace === workspace;
  resetReviewShare();
  activeId=id;notice();clearCitationCheck();if(stream){stream.close();stream=null;}
  clearReportOutline();
  clearReportSourceIndex();
  clearReportTables();
  clearExecutiveSummary();
  activeJob=null;reportEditorDirty=false;reportSectionChecklists=[];renderReportChecklists();reportVersionsReportId=null;reportVersions=[];reportVersionsRequest++;reportCompareRequest++;resetReportVersionHistory();setReportVersionOptions([]);$('report-version-results').replaceChildren();["preview","result-meta","cancel","progress-panel","agent-trace","failure","report-editor","report-checklists","report-version-compare"].forEach(panel=>$(panel).hidden=true);
  reviewCommentRequest++;reviewCommentsReportId=null;reviewComments=[];reviewCommentsProgress={};$('review-comments').hidden=true;$('review-anchor-navigator').hidden=true;$('export-review-comments-wrap').hidden=true;$('review-comment-list').replaceChildren();$('review-comment-status').textContent='';
  $('export-toc-wrap').hidden = true;
  $('offline-html-hint').hidden = true;
  ["export-md","export-html","export-offline-html","export-pdf","export-pptx","print","compare-active-edition"].forEach(button=>$(button).disabled=true);
  try {
    const job=await(await api(`/api/jobs/${id}`)).json();
    if(!current())return;
    renderJob(job);
    if(["queued","running"].includes(job.status))watchJob(id);
    await refreshHistory();
  } catch(error) { if(current())throw error; }
}
$("generate").onclick=async()=>{
  const requestedWorkspace = workspace, version = selectionVersion;
  const current = () => workspace === requestedWorkspace && selectionVersion === version;
  try {
    notice();if(!sources.length)throw new Error("请先添加至少一份资料");
    if(!$("title").value.trim())throw new Error("请填写报告标题");
    $("generate").disabled=true;
    const brandKitId = $('brand-kit-id').value;
    const data=await(await api("/api/jobs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({title:$("title").value.trim(),mode:$("mode").value,template:$("template").value || 'study',instruction:$("instruction").value,sources,...(brandKitId ? {brand_kit_id: brandKitId} : {})})})).json();
    if(!current())return;
    await selectJob(data.id).catch(error=>{notice(error.message);$("generate").disabled=false;});
  } catch(e){if(current()){notice(e.message);$("generate").disabled=false;}}
};
$("cancel").onclick=async()=>{
  const id=activeId, requestedWorkspace=workspace, version=selectionVersion;
  const current=()=>activeId===id && workspace===requestedWorkspace && selectionVersion===version;
  try {
    if(id){const job=await(await api(`/api/jobs/${id}/cancel`,{method:"POST"})).json();if(current())renderJob(job);}
    if(workspace===requestedWorkspace)await refreshHistory();
  } catch(e){if(current())notice(e.message);}
};
async function download(format, extension = format) {
  if(activeJob?.id!==activeId || activeJob?.status!=="completed")return;
  const id=activeId, requestedWorkspace=workspace;
  try {
    const response=await api(`/api/jobs/${id}/export/${format}${includeTocQuery('?')}${reviewCommentsQuery('&')}`), blob=await response.blob();
    if(workspace!==requestedWorkspace)return;
    const url=URL.createObjectURL(blob), link=document.createElement("a");link.href=url;link.download=`报告-${id.slice(0,8)}.${extension}`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){if(workspace===requestedWorkspace)notice(e.message);}
}
$("export-md").onclick=()=>checkBeforeAction('导出 Markdown', () => download('md'));
$("export-html").onclick=()=>checkBeforeAction('导出 HTML', () => download('html'));
$("export-offline-html").onclick=()=>checkBeforeAction('下载离线 HTML', () => download('offline-html', 'offline.html'));
$("export-pdf").onclick=()=>checkBeforeAction('导出 PDF', () => download('pdf'));
async function downloadOutline(format) {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  const id = activeId, owner = workspace;
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}/outline/export/${format}`);
    const blob = await response.blob();
    if (owner !== workspace || activeId !== id) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `大纲-${id.slice(0, 8)}.${format}`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (owner === workspace && activeId === id) notice(error.message);
  }
}
$('outline-export-md').onclick = () => downloadOutline('md');
$('outline-export-txt').onclick = () => downloadOutline('txt');
$('outline-copy-text').onclick = copyReportOutline;
function presentationItem(kind, id, title, checked = true) {
  const item = document.createElement('li');
  item.className = 'presentation-item'; item.dataset.kind = kind;
  if (id) item.dataset.id = id;
  const include = document.createElement('input'); include.type = 'checkbox'; include.checked = checked;
  include.setAttribute('aria-label', `包含${title}`);
  const titleInput = document.createElement('input');
  titleInput.className = 'presentation-item-title'; titleInput.value = title; titleInput.maxLength = 200;
  titleInput.setAttribute('aria-label', `${title}的幻灯片标题`);
  const heading = document.createElement('div'); heading.className = 'presentation-item-heading';
  heading.append(textNode('span', kind === 'section' ? '章节' : kind === 'chart' ? '图表' : kind === 'title' ? '标题页' : '关键发现'), titleInput);
  const controls = document.createElement('div'); controls.className = 'presentation-item-controls';
  if (kind === 'section') {
    const layout = document.createElement('select'); layout.className = 'presentation-item-layout';
    layout.setAttribute('aria-label', `${title}的版式`);
    [['standard', '标准'], ['compact', '紧凑'], ['table', '表格']].forEach(([value, label]) => {
      const option = textNode('option', label); option.value = value; layout.append(option);
    });
    controls.append(layout);
  }
  if (kind === 'chart') {
    const chart = presentationReport?.charts.find(value => value.id === id);
    controls.append(textNode('span', chart?.native ? '可编辑图表' : '图表以图片呈现', chart?.native ? 'presentation-chart-native' : 'presentation-chart-image'));
  }
  const up = textNode('button', '↑'); up.type = 'button'; up.className = 'presentation-move'; up.setAttribute('aria-label', `上移${title}`);
  const down = textNode('button', '↓'); down.type = 'button'; down.className = 'presentation-move'; down.setAttribute('aria-label', `下移${title}`);
  controls.append(up, down);
  const row = document.createElement('div'); row.className = 'presentation-item-row'; row.append(include, heading, controls);
  item.append(row); return item;
}

function refreshPresentationPreview() {
  const items = [...$('presentation-items').children];
  const selected = items.filter(item => item.querySelector('input[type="checkbox"]').checked);
  const preview = $('presentation-preview-list'); preview.replaceChildren();
  selected.forEach((item, index) => {
    const kind = item.dataset.kind;
    const chart = kind === 'chart' ? presentationReport?.charts.find(value => value.id === item.dataset.id) : null;
    const section = kind === 'section' ? presentationReport?.sections.find(value => value.id === item.dataset.id) : null;
    const slide = document.createElement('li'); slide.className = 'presentation-preview-slide';
    slide.append(textNode('small', `${index + 1} · ${kind === 'chart' ? '图表' : kind === 'section' ? '章节' : kind === 'title' ? '标题页' : '关键发现'}`));
    slide.append(textNode('strong', item.querySelector('.presentation-item-title').value.trim() || '未命名幻灯片'));
    if (kind === 'title') slide.append(textNode('span', $('presentation-date').value));
    if (kind === 'findings' && presentationReport?.findings_preview) slide.append(textNode('span', presentationReport.findings_preview));
    if (kind === 'section' && section?.preview) slide.append(textNode('span', section.preview));
    if (kind === 'chart') {
      slide.append(textNode('span', chart?.title || ''));
      slide.append(textNode('span', chart?.native ? '可编辑图表' : '图表以图片呈现', chart?.native ? 'presentation-chart-native' : 'presentation-chart-image'));
    }
    if (kind === 'section') {
      const layout = item.querySelector('.presentation-item-layout');
      slide.append(textNode('span', `版式 · ${layout.options[layout.selectedIndex].text}`));
    }
    preview.append(slide);
  });
  $('presentation-slide-count').textContent = `${selected.length} 张`;
  $('presentation-download').disabled = selected.length === 0;
  items.forEach((item, index) => {
    item.querySelector('[aria-label^="上移"]').disabled = index === 0;
    item.querySelector('[aria-label^="下移"]').disabled = index === items.length - 1;
  });
}

function renderPresentation(metadata) {
  presentationReport = metadata;
  $('presentation-report-title').textContent = metadata.title;
  $('presentation-title').value = metadata.title;
  $('presentation-date').value = metadata.report_date;
  $('presentation-items').replaceChildren(
    presentationItem('title', '', metadata.title),
    presentationItem('findings', '', '关键发现'),
    ...metadata.sections.map(section => presentationItem('section', section.id, section.title)),
    ...metadata.charts.map(chart => presentationItem('chart', chart.id, chart.title)),
  );
  $('presentation-filters').value = '';
  $('presentation-status').textContent = `${metadata.sections.length} 个章节 · ${metadata.charts.length} 张图表 · 来源 ${metadata.sources.map(source => source.name).join('、') || '无'}`;
  refreshPresentationPreview();
}

async function openPresentation() {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  const id = activeId, owner = workspace, version = ++presentationRequestVersion;
  presentationReport = null;
  $('presentation-items').replaceChildren();
  $('presentation-preview-list').replaceChildren();
  $('presentation-dialog').showModal();
  $('presentation-status').textContent = '正在读取保存的报告…';
  $('presentation-download').disabled = true;
  try {
    const metadata = await (await api(`/api/jobs/${id}/presentation`)).json();
    if (owner !== workspace || id !== activeId || version !== presentationRequestVersion) return;
    renderPresentation(metadata);
  } catch (error) {
    if (owner === workspace && version === presentationRequestVersion) $('presentation-status').textContent = error.message;
  }
}

$("export-pptx").onclick = openPresentation;
$("presentation-cancel").onclick = () => $('presentation-dialog').close();
$("presentation-items").oninput = event => {
  if (event.target.matches('.presentation-item-title') && event.target.closest('.presentation-item')?.dataset.kind === 'title') {
    $('presentation-title').value = event.target.value;
  }
  refreshPresentationPreview();
};
$("presentation-items").onchange = refreshPresentationPreview;
$("presentation-title").oninput = () => {
  const titleSlide = $('presentation-items').querySelector('.presentation-item[data-kind="title"] .presentation-item-title');
  if (titleSlide) titleSlide.value = $('presentation-title').value;
  refreshPresentationPreview();
};
$("presentation-items").onclick = event => {
  const button = event.target.closest('.presentation-move'); if (!button) return;
  const item = button.closest('.presentation-item');
  if (button.getAttribute('aria-label').startsWith('上移')) {
    if (item.previousElementSibling) item.parentElement.insertBefore(item, item.previousElementSibling);
  } else if (item.nextElementSibling) item.parentElement.insertBefore(item.nextElementSibling, item);
  refreshPresentationPreview();
};
async function exportPresentation(id, owner, version, payload) {
  try {
    $('presentation-download').disabled = true;
    $('citation-check-next-step').textContent = '正在生成演示文稿…';
    const response = await api(`/api/jobs/${id}/presentation/export`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    if (owner !== workspace || version !== presentationRequestVersion || id !== activeId) return;
    const blob = await response.blob();
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `演示文稿-${id.slice(0, 8)}.pptx`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $('citation-check-next-step').textContent = '演示文稿已下载。';
  } catch (error) {
    if (owner === workspace && version === presentationRequestVersion && id === activeId) {
      $('presentation-status').textContent = error.message;
      if (!$('presentation-dialog').open) $('presentation-dialog').showModal();
    }
  } finally {
    if (owner === workspace && version === presentationRequestVersion && id === activeId && presentationReport?.id === id) {
      $('presentation-download').disabled = false;
    }
  }
}
$('presentation-download').onclick = () => {
  const id = activeId, owner = workspace, version = presentationRequestVersion;
  if (!presentationReport || id !== presentationReport.id) return;
  const items = [...$('presentation-items').children];
  const selected = items.filter(item => item.querySelector('input[type="checkbox"]').checked);
  const order = selected.map(item => ['section', 'chart'].includes(item.dataset.kind)
    ? `${item.dataset.kind}:${item.dataset.id}` : item.dataset.kind);
  const sections = items.filter(item => item.dataset.kind === 'section').map(item => ({
    id: item.dataset.id,
    title: presentationReport.sections.find(section => section.id === item.dataset.id)?.title,
    included: item.querySelector('input[type="checkbox"]').checked,
    slide_title: item.querySelector('.presentation-item-title').value.trim(),
    layout: item.querySelector('.presentation-item-layout').value,
  }));
  const charts = selected.filter(item => item.dataset.kind === 'chart');
  const slideTitles = Object.fromEntries(selected.filter(item => ['title', 'findings'].includes(item.dataset.kind)).map(item => [
    item.dataset.kind, item.querySelector('.presentation-item-title').value.trim(),
  ]));
  const payload = {
    sections, chart_ids: charts.map(item => item.dataset.id),
    chart_titles: Object.fromEntries(charts.map(item => [item.dataset.id, item.querySelector('.presentation-item-title').value.trim()])),
    slide_titles: slideTitles,
    slide_order: order,
    include_title: selected.some(item => item.dataset.kind === 'title'),
    include_findings: selected.some(item => item.dataset.kind === 'findings'),
    filters: $('presentation-filters').value,
    deck_title: $('presentation-title').value.trim(),
    include_review_comments: reviewCommentsExportEnabled(),
    include_toc: $('include-toc').checked,
  };
  $('presentation-dialog').close();
  checkBeforeAction('导出演示文稿', () => exportPresentation(id, owner, version, payload));
};
function printLayoutPayload() {
  return {
    cover_title: $('print-layout-cover-title').value.trim(),
    author: $('print-layout-author').value.trim(),
    header: $('print-layout-header').value.trim(),
    footer: $('print-layout-footer').value.trim(),
    page_break_before_h1: $('print-layout-page-break').checked,
  };
}
function setPrintLayoutFields(layout) {
  const settings = layout?.settings || layout || {};
  $('print-layout-cover-title').value = settings.cover_title || '';
  $('print-layout-author').value = settings.author || '';
  $('print-layout-header').value = settings.header || '';
  $('print-layout-footer').value = settings.footer || '';
  $('print-layout-page-break').checked = Boolean(settings.page_break_before_h1);
}
function updatePrintLayoutStyleControls() {
  const selected = Boolean($('print-layout-style-select').value);
  $('print-layout-style-apply').disabled = !selected;
  $('print-layout-style-delete').disabled = !selected;
}
async function refreshPrintLayoutStyles(selectedId = '') {
  const version = printLayoutRequestVersion, requestVersion = ++printLayoutStyleRequestVersion;
  const owner = workspace, reportId = activeId;
  const current = () => version === printLayoutRequestVersion && requestVersion === printLayoutStyleRequestVersion && owner === workspace && reportId === activeId;
  const select = $('print-layout-style-select');
  select.disabled = true;
  $('print-layout-style-status').textContent = '正在读取已保存的样式…';
  try {
    const styles = await (await api('/api/print-layout-styles')).json();
    if (!current()) return false;
    printLayoutStyles = styles;
    const options = [textNode('option', styles.length ? '选择要套用或删除的样式' : '还没有已保存的样式')];
    options[0].value = '';
    for (const style of styles) {
      const option = textNode('option', style.name);
      option.value = style.id;
      options.push(option);
    }
    select.replaceChildren(...options);
    select.value = styles.some(style => style.id === selectedId) ? selectedId : '';
    select.disabled = !styles.length;
    updatePrintLayoutStyleControls();
    $('print-layout-style-status').textContent = styles.length ? `当前工作区已保存 ${styles.length} 个打印样式。` : '保存的样式可在当前工作区的其他报告中套用。';
    return true;
  } catch (error) {
    if (current()) {
      select.replaceChildren(textNode('option', '读取样式失败'));
      updatePrintLayoutStyleControls();
      $('print-layout-style-status').textContent = error.message;
    }
    return false;
  }
}
async function savePrintLayoutStyle() {
  const name = $('print-layout-style-name').value.trim();
  if (!name) {
    $('print-layout-style-status').textContent = '请填写样式名称';
    $('print-layout-style-name').focus();
    return;
  }
  const version = printLayoutRequestVersion, owner = workspace, reportId = activeId;
  const current = () => version === printLayoutRequestVersion && owner === workspace && reportId === activeId;
  $('print-layout-style-save').disabled = true;
  $('print-layout-style-status').textContent = '正在保存样式…';
  try {
    const style = await (await api('/api/print-layout-styles', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, settings: printLayoutPayload()}),
    })).json();
    if (!current()) return;
    const refreshed = await refreshPrintLayoutStyles(style.id);
    if (current()) $('print-layout-style-status').textContent = refreshed ? `样式“${style.name}”已保存，可在其他报告中套用。` : `样式“${style.name}”已保存，但列表刷新失败。`;
  } catch (error) {
    if (current()) $('print-layout-style-status').textContent = error.message;
  } finally {
    if (current()) $('print-layout-style-save').disabled = false;
  }
}
async function applyPrintLayoutStyle() {
  const styleId = $('print-layout-style-select').value;
  const style = printLayoutStyles.find(item => item.id === styleId);
  if (!style || activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  const version = printLayoutRequestVersion, owner = workspace, reportId = activeId;
  const current = () => version === printLayoutRequestVersion && owner === workspace && reportId === activeId;
  $('print-layout-style-apply').disabled = true;
  $('print-layout-style-status').textContent = `正在将“${style.name}”套用到此报告…`;
  try {
    const layout = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/print-layout/apply`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({style_id: styleId}),
    })).json();
    if (!current()) return;
    setPrintLayoutFields(layout);
    $('print-layout-style-status').textContent = `已套用“${style.name}”并保存到此报告；可点“保存并预览”检查效果。`;
  } catch (error) {
    if (current()) $('print-layout-style-status').textContent = error.message;
  } finally {
    if (current()) updatePrintLayoutStyleControls();
  }
}
async function deletePrintLayoutStyle() {
  const styleId = $('print-layout-style-select').value;
  const style = printLayoutStyles.find(item => item.id === styleId);
  if (!style) return;
  if (!window.confirm(`删除打印样式“${style.name}”？已套用到报告的设置不会受影响。`)) return;
  const version = printLayoutRequestVersion, owner = workspace, reportId = activeId;
  const current = () => version === printLayoutRequestVersion && owner === workspace && reportId === activeId;
  $('print-layout-style-delete').disabled = true;
  $('print-layout-style-status').textContent = '正在删除样式…';
  try {
    await api(`/api/print-layout-styles/${encodeURIComponent(styleId)}`, {method: 'DELETE'});
    if (!current()) return;
    await refreshPrintLayoutStyles();
    if (current()) $('print-layout-style-status').textContent = `样式“${style.name}”已删除。`;
  } catch (error) {
    if (current()) $('print-layout-style-status').textContent = error.message;
  } finally {
    if (current()) updatePrintLayoutStyleControls();
  }
}
async function openPrintLayoutDialog() {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  const id = activeId, owner = workspace, version = ++printLayoutRequestVersion;
  const current = () => version === printLayoutRequestVersion && owner === workspace && id === activeId;
  $('print-layout-status').textContent = '正在读取此报告的排版设置…';
  $('print-layout-report-title').textContent = activeJob.title || '';
  $('print-layout-save').disabled = true;
  $('print-layout-preview').disabled = true;
  try {
    const layout = await (await api(`/api/jobs/${encodeURIComponent(id)}/print-layout`)).json();
    if (!current()) return;
    setPrintLayoutFields(layout);
    $('print-layout-status').textContent = '';
    $('print-layout-style-name').value = '';
    $('print-layout-style-select').replaceChildren(textNode('option', '正在读取…'));
    $('print-layout-style-select').disabled = true;
    $('print-layout-style-status').textContent = '';
    updatePrintLayoutStyleControls();
    $('print-layout-save').disabled = false;
    $('print-layout-preview').disabled = false;
    $('print-layout-dialog').showModal();
    refreshPrintLayoutStyles();
  } catch (error) {
    if (current()) notice(error.message);
  }
}
async function savePrintLayout(preview = false) {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  const id = activeId, owner = workspace, version = printLayoutRequestVersion;
  const current = () => version === printLayoutRequestVersion && owner === workspace && id === activeId;
  const payload = printLayoutPayload();
  const previewWindow = preview ? window.open('about:blank', '_blank') : null;
  if (previewWindow) {
    previewWindow.document.title = '正在准备打印预览';
    previewWindow.document.body.textContent = '正在保存排版设置…';
    previewWindow.opener = null;
  }
  $('print-layout-save').disabled = true;
  $('print-layout-preview').disabled = true;
  $('print-layout-status').textContent = preview ? '正在保存设置并生成预览…' : '正在保存排版设置…';
  try {
    await api(`/api/jobs/${encodeURIComponent(id)}/print-layout`, {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    if (!current()) { previewWindow?.close(); return; }
    if (preview) {
      if (!previewWindow) {
        $('print-layout-status').textContent = '设置已保存，但浏览器阻止了新窗口；请允许弹出窗口后再次预览。';
      } else {
        const params = new URLSearchParams({
          workspace: owner,
          include_toc: String($('include-toc').checked),
          revision: String(Date.now()),
        });
        if (reviewCommentsExportEnabled()) params.set('include_review_comments', 'true');
        previewWindow.location.href = `/api/jobs/${encodeURIComponent(id)}/print-preview?${params}`;
        $('print-layout-dialog').close();
      }
    } else {
      $('print-layout-status').textContent = '排版设置已保存。';
    }
  } catch (error) {
    previewWindow?.close();
    if (current()) $('print-layout-status').textContent = error.message;
  } finally {
    if (current()) {
      $('print-layout-save').disabled = false;
      $('print-layout-preview').disabled = false;
    }
  }
}
$('print').onclick = () => checkBeforeAction('打印预览', openPrintLayoutDialog);
$('print-layout-cancel').onclick = () => $('print-layout-dialog').close();
$('print-layout-save').onclick = () => savePrintLayout(false);
$('print-layout-preview').onclick = () => savePrintLayout(true);
$('print-layout-style-select').onchange = updatePrintLayoutStyleControls;
$('print-layout-style-save').onclick = savePrintLayoutStyle;
$('print-layout-style-apply').onclick = applyPrintLayoutStyle;
$('print-layout-style-delete').onclick = deletePrintLayoutStyle;
$('include-toc').onchange = () => {
  if (activeJob?.id !== activeId || activeJob?.status !== 'completed') return;
  $('preview').src = `/api/jobs/${encodeURIComponent(activeId)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
};
function resetEditor() {
  clearChapterReorderState();
  resetReportChartSources();
  printLayoutRequestVersion++;
  if ($('print-layout-dialog').open) $('print-layout-dialog').close();
  clearCitationCheck();
  clearReportOutline();
  clearReportSourceIndex();
  clearReportTables();
  clearExecutiveSummary();
  selectionVersion++;
  batchVersion++;activeBatchId=null;compareVersion++;$('batch-panel').hidden=true;$('comparison').hidden=true;
  reportVersionsReportId=null;reportVersions=[];reportVersionsRequest++;reportCompareRequest++;resetReportVersionHistory();
  reviewCommentRequest++;reviewCommentsReportId=null;reviewComments=[];reviewCommentsProgress={};$('review-comments').hidden=true;$('review-anchor-navigator').hidden=true;$('export-review-comments-wrap').hidden=true;$('review-comment-list').replaceChildren();$('review-comment-status').textContent='';
  resetReviewShare();
  $('export-toc-wrap').hidden = true;
  $('offline-html-hint').hidden = true;
  if(stream){stream.close();stream=null;}activeId=null;activeJob=null;reportEditorSourceId=null;reportEditorDirty=false;reportBrandDirty=false;reportBrandSelectionDirty=false;setReportVersionOptions([]);showReportBrandKit(null);sources=[];renderSources();notice();
  reportChartBlocks = []; reportSectionChecklists = []; reportChartBlockEditor.reset(); reportChartBlockEditor.setBlocks([]);
  renderReportChecklists();
  $("generate").disabled=false;$("progress-panel").hidden=true;$("result-empty").hidden=false;$("preview").hidden=true;$("failure").hidden=true;$("result-meta").hidden=true;$("agent-trace").hidden=true;
  $('report-editor').hidden=true;$('report-checklists').hidden=true;$('report-version-compare').hidden=true;$('report-version-results').replaceChildren();$('save-report-template').disabled=true;
  ["export-md","export-html","export-offline-html","export-pdf","export-pptx","print","compare-active-edition"].forEach(id=>$(id).disabled=true);$("title").focus();
}
$("new-report").onclick=()=>{if((reportEditorDirty||reportBrandDirty||reportBrandSelectionDirty)&&!window.confirm('报告有未保存的内容或封面页脚编辑，开始新报告将丢弃这些更改。仍要继续吗？'))return;resetEditor();refreshHistory().catch(e=>notice(e.message));};
$("refresh").onclick=()=>{if(activeId)selectJob(activeId).catch(e=>notice(e.message));else refreshHistory().catch(e=>notice(e.message));};
$("switch-workspace").onclick=()=>{workspace=crypto.randomUUID();localStorage.setItem("report-workspace",workspace);$("workspace-id").textContent=workspace.slice(0,8);editionCompareVersion++;editionComparisonState=null;editionSectionMatches={};$('edition-compare-result').hidden=true;$('edition-compare-corrections').hidden=true;$('edition-compare-export').disabled=true;$('edition-compare-status').textContent='';resetEditor();$("history").replaceChildren();$('batch-history').replaceChildren();refreshHistory().catch(e=>notice(e.message));refreshBatches().catch(e=>notice(e.message));refreshReportTemplates().catch(e=>setTemplateGalleryStatus(e.message));};

async function refreshBatches() {
  const version=++batchHistoryVersion, owner=workspace;
  try {
    const batches=await(await api('/api/batches')).json();
    if(version!==batchHistoryVersion||owner!==workspace)return;
    $('batch-history').replaceChildren(...batches.map(batch=>{const button=textNode('button',batch.title,'history-item');button.onclick=()=>selectBatch(batch.id);return button;}));
  } catch(error){if(version===batchHistoryVersion&&owner===workspace)notice(error.message);}
}
async function selectBatch(id) {
  const version=++batchVersion, owner=workspace;activeBatchId=id;
  let requestVersion=0;$('export-batch').disabled=true;$('batch-panel').hidden=true;
  const current=()=>version===batchVersion&&owner===workspace&&id===activeBatchId;
  async function update() {
    const revision=++requestVersion;
    try {
      const batch=await(await api(`/api/batches/${id}`)).json();if(!current()||revision!==requestVersion)return;
      $('batch-panel').hidden=false;$('batch-title').textContent=batch.title;
      $('batch-status').textContent=`${batch.completed}/${batch.jobs.length} 已完成 · ${batch.terminal?'全部结束':'队列处理中'}`;
      $('export-batch').disabled=!batch.terminal||!batch.completed;
      $('batch-jobs').replaceChildren(...batch.jobs.map(job=>{
        const row=textNode('div','','batch-job'), info=textNode('div','');
        info.append(textNode('strong',job.title),textNode('small',`${statusNames[job.status]} · ${job.stage}${job.error?' · '+job.error:''}`));row.append(info);
        const open=textNode('button','查看报告');open.onclick=()=>selectJob(job.id).catch(e=>notice(e.message));row.append(open);
        if(['queued','running'].includes(job.status)){const cancel=textNode('button','取消任务');cancel.onclick=async()=>{cancel.disabled=true;try{await api(`/api/jobs/${job.id}/cancel`,{method:'POST'});if(current())await update();}catch(e){if(current())notice(e.message);}};row.append(cancel);}
        return row;
      }));
      if(!batch.terminal)setTimeout(()=>{if(current())update();},700);
      else await refreshHistory();
    }catch(e){if(current()&&revision===requestVersion)notice(e.message);}
  }
  await update();
}
$('generate-batch').onclick=async()=>{
  const owner=workspace, version=selectionVersion, selectedBatchVersion=batchVersion;
  const current=()=>owner===workspace&&version===selectionVersion&&selectedBatchVersion===batchVersion;
  try {
    if(!sources.length||!$('title').value.trim())throw new Error('请添加资料并填写标题');
    const templates=[...document.querySelectorAll('input[name="batch-template"]:checked')].map(input=>input.value);
    const dependencies={};for(const label of $('dependency-options').children){const select=label.children[0];
      const values=[...(select.options||[])].filter(option=>option.selected).map(option=>option.value);
      if(values.length)dependencies[select.dataset.target]=values;
    }
    if(!templates.length)throw new Error('至少选择一个批次模板');
    $('generate-batch').disabled=true;
    const brandKitId = $('brand-kit-id').value;
    const batch=await(await api('/api/batches',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:$('title').value.trim(),mode:$('mode').value,instruction:$('instruction').value,sources,templates,dependencies,retries:Number($('batch-retries').value),...(brandKitId ? {brand_kit_id: brandKitId} : {})})})).json();
    if(!current())return;
    await refreshBatches();await refreshHistory();if(current())await selectBatch(batch.id);
  }catch(e){if(current())notice(e.message);}finally{$('generate-batch').disabled=false;}
};
$('export-batch').onclick=async()=>{
  const id=activeBatchId,owner=workspace;if(!id||$('export-batch').disabled)return;
  try{const response=await api(`/api/batches/${id}/export/zip`),blob=await response.blob();if(owner!==workspace)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=`批次-${id.slice(0,8)}.zip`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){if(owner===workspace)notice(e.message);}
};
$('export-trace').onclick=async()=>{const id=activeId,owner=workspace;if(!id)return;try{const response=await api(`/api/jobs/${id}/trace`),blob=await response.blob();if(owner!==workspace)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=`轨迹-${id.slice(0,8)}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){if(owner===workspace)notice(e.message);}};
$('refresh-batches').onclick=()=>{refreshBatches();if(activeBatchId)selectBatch(activeBatchId);};
function editionStatusName(status) {
  return ({unchanged:'未变化',edited:'编辑',removed:'删除',added:'新增'})[status] || status;
}
function editionReportLink(report, label) {
  const link=document.createElement('a');link.href=report?.url || '#';link.textContent=label;link.target='_blank';link.rel='noopener noreferrer';
  if(!report?.url)link.removeAttribute('href');
  return link;
}
function editionSectionSlug(title) {
  return String(title).toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'') || 'section';
}
function editionHeadingKey(title) {
  return String(title)
    .normalize('NFKC')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g,'$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g,'$1')
    .replace(/\\([\\`*_{}\[\]()#+.!>~-])/g,'$1')
    .replace(/[`*_~]/g,'')
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}_]+/gu,' ')
    .trim();
}
function editionSectionIds(markdown) {
  const lines=String(markdown||'').split(/\r?\n/),ids=[],counts=new Map();
  let inFence=false;
  const addId=title=>{
    const base=editionSectionSlug(title),occurrence=(counts.get(base)||0)+1;
    counts.set(base,occurrence);ids.push({id:occurrence===1?base:`${base}-${occurrence}`,title});
  };
  for(const line of lines) {
    if(line.trimStart().startsWith('```')||line.trimStart().startsWith('~~~')){inFence=!inFence;continue;}
    const heading=!inFence?line.match(/^(#{2,6})\s+(.+?)\s*#*\s*$/):null;
    if(heading) {
      addId(heading[2].trim());
    } else if(!inFence&&/^#\s+/.test(line)) {
      continue;
    }
  }
  return ids;
}
async function loadEditionSectionAnchors(reportId) {
  const encodedId=encodeURIComponent(reportId);
  const [outlineResponse,reportResponse]=await Promise.all([
    api(`/api/jobs/${encodedId}/outline`).then(response=>response.json()),
    api(`/api/jobs/${encodedId}`).then(response=>response.json()),
  ]);
  const headings=editionSectionIds(reportResponse.markdown),outline=outlineResponse.sections||[];
  const anchors=new Map();let outlineIndex=0;
  for(const heading of headings) {
    const key=editionHeadingKey(heading.title);
    let matchIndex=outlineIndex;
    while(matchIndex<outline.length&&editionHeadingKey(outline[matchIndex].title)!==key)matchIndex++;
    if(matchIndex<outline.length) {
      anchors.set(heading.id,String(outline[matchIndex].anchor||''));
      outlineIndex=matchIndex+1;
    }
  }
  return anchors;
}
function editionSectionLink(report, section, side, anchors) {
  if(!report?.url||!section)return null;
  const link=document.createElement('a'),target=new URL(report.url,window.location.href);
  const anchor=anchors?.get(section.id);
  if(anchor)target.hash=encodeURIComponent(anchor);
  link.href=target.href;link.target='_blank';link.rel='noopener noreferrer';
  link.dataset.sectionJump=side;link.dataset.sectionTitle=section.title||'';
  link.textContent=`跳到${side==='previous'?'较早':'较新'}版本原章节`;
  return link;
}
function renderEditionDiff(target, chunks, side, fallback) {
  const pre=textNode('pre','',`edition-diff-text edition-diff-${side}`);
  if(Array.isArray(chunks)&&chunks.length) {
    chunks.forEach(chunk=>{
      if(side==='previous'&&chunk.kind==='added'||side==='current'&&chunk.kind==='removed')return;
      pre.append(textNode('span',`${chunk.text}\n`,`edition-diff-chunk edition-diff-${chunk.kind}`));
    });
  } else pre.textContent=fallback || '';
  if(!pre.textContent.trim())pre.append(textNode('span',side==='previous'?'此版本没有对应章节。':'此版本没有对应章节。','edition-diff-empty'));
  target.append(pre);
}
function renderEditionComparison(result) {
  editionComparisonState=result;
  const host=$('edition-compare-result');
  const previousReport=result.previous_report||{},currentReport=result.current_report||{};
  const counts={unchanged:0,edited:0,removed:0,added:0};
  (result.sections||[]).forEach(section=>counts[section.status]=(counts[section.status]||0)+1);
  const header=textNode('div','','edition-result-heading');
  header.append(textNode('h3',`${previousReport.title||'较早版本'} → ${currentReport.title||'较新版本'}`));
  header.append(textNode('p',`章节：${counts.edited} 处编辑 · ${counts.added} 个新增 · ${counts.removed} 个删除 · ${counts.unchanged} 处未变化`));
  const sectionList=textNode('div','','edition-sections');
  (result.sections||[]).forEach(section=>{
    const card=textNode('article','','edition-section');
    const title=textNode('div','','edition-section-title');
    const titleText=textNode('h4',section.title||section.current?.title||section.previous?.title||'未命名章节');
    titleText.append(textNode('span',editionStatusName(section.status),`edition-status edition-status-${section.status}`));
    title.append(titleText);
    const links=textNode('div','','edition-section-links');
    const previousLink=editionSectionLink(previousReport,section.previous,'previous',result.section_anchors?.previous);
    const currentLink=editionSectionLink(currentReport,section.current,'current',result.section_anchors?.current);
    if(previousLink)links.append(previousLink);
    if(currentLink)links.append(currentLink);
    title.append(links);card.append(title);
    const panes=textNode('div','','edition-diff-panes');
    for(const [side,report,label,source] of [
      ['previous',previousReport,'较早版本',section.previous],['current',currentReport,'较新版本',section.current],
    ]) {
      const pane=textNode('section','','edition-diff-pane');
      pane.append(textNode('h5',label));
      if(source?.title && source.title!==section.title)pane.append(textNode('p',`章节标题：${source.title}`,'edition-original-heading'));
      renderEditionDiff(pane,section.text_diff,side,source?.text);
      panes.append(pane);
    }
    card.append(panes);
    if(section.numeric_changes?.length) {
      const numeric=textNode('div','','edition-numeric-changes');
      numeric.append(textNode('h5','文本中的数值变化（仅文本差异，不代表业务结论）'));
      section.numeric_changes.forEach(change=>{
        const item=textNode('article','','edition-numeric-change');
        item.append(textNode('strong',`${change.label||'数值'}：${change.previous_value??'—'} → ${change.current_value??'—'}`));
        if(change.previous_sentence)item.append(textNode('p',`较早版本：${change.previous_sentence}`));
        if(change.current_sentence)item.append(textNode('p',`较新版本：${change.current_sentence}`));
        numeric.append(item);
      });
      card.append(numeric);
    }
    sectionList.append(card);
  });
  if(!(result.sections||[]).length)sectionList.append(textNode('p','两个报告版本都没有可比较的 Markdown 章节。','edition-no-sections'));
  host.replaceChildren(header,sectionList);host.hidden=false;

  const previousUnmatched=result.unmatched?.previous||[],currentUnmatched=result.unmatched?.current||[];
  const corrections=$('edition-compare-corrections');
  corrections.hidden=!(previousUnmatched.length&&currentUnmatched.length);
  function fillSectionPicker(id,sections,placeholder) {
    const select=$(id),options=[textNode('option',placeholder)];options[0].value='';
    sections.forEach(section=>{const option=textNode('option',section.title);option.value=section.id;options.push(option);});
    select.replaceChildren(...options);
  }
  fillSectionPicker('edition-compare-old-section',previousUnmatched,'选择较早版本章节');
  fillSectionPicker('edition-compare-new-section',currentUnmatched,'选择较新版本章节');
  $('edition-compare-correct').disabled=!(previousUnmatched.length&&currentUnmatched.length);
  $('edition-compare-export').disabled=false;
  $('edition-compare-status').textContent=`已比较 ${result.sections?.length||0} 个章节。新增与删除段落已分别标示；数值差异仅为文本变化。`;
}
async function runEditionComparison() {
  const owner=workspace,version=++editionCompareVersion;
  const previousId=$('edition-compare-previous').value,currentId=$('edition-compare-current').value;
  if(!previousId||!currentId||previousId===currentId)throw new Error('请选择两份不同的已完成报告版本');
  const body={previous_id:previousId,current_id:currentId,section_matches:editionSectionMatches,changes_only:$('edition-compare-changes-only').checked};
  $('edition-compare-run').disabled=true;$('edition-compare-export').disabled=true;
  $('edition-compare-status').textContent='正在比较报告版本…';
  try {
    const [result,previousAnchors,currentAnchors]=await Promise.all([
      api('/api/edition-compare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(response=>response.json()),
      loadEditionSectionAnchors(previousId),loadEditionSectionAnchors(currentId),
    ]);
    if(owner!==workspace||version!==editionCompareVersion)return;
    result.section_anchors={previous:previousAnchors,current:currentAnchors};
    renderEditionComparison(result);
  } catch(error) {
    if(owner===workspace&&version===editionCompareVersion){$('edition-compare-status').textContent=error.message;$('edition-compare-result').hidden=true;}
    throw error;
  } finally {
    if(owner===workspace&&version===editionCompareVersion)$('edition-compare-run').disabled=false;
  }
}
$('edition-compare-run').onclick=()=>runEditionComparison().catch(error=>notice(error.message));
for(const id of ['edition-compare-previous','edition-compare-current'])$(id).onchange=()=>{
  editionCompareVersion++;editionComparisonState=null;editionSectionMatches={};
  $('edition-compare-result').hidden=true;$('edition-compare-corrections').hidden=true;$('edition-compare-export').disabled=true;
  $('edition-compare-status').textContent='';
};
$('edition-compare-changes-only').onchange=()=>{
  editionCompareVersion++;editionComparisonState=null;$('edition-compare-result').hidden=true;$('edition-compare-export').disabled=true;
  const previousId=$('edition-compare-previous').value,currentId=$('edition-compare-current').value;
  if(previousId&&currentId&&previousId!==currentId)runEditionComparison().catch(error=>notice(error.message));
};
for(const id of ['edition-compare-old-section','edition-compare-new-section'])$(id).onchange=()=>{
  $('edition-compare-correct').disabled=!($('edition-compare-old-section').value&&$('edition-compare-new-section').value);
};
$('edition-compare-correct').onclick=async()=>{
  const previousId=$('edition-compare-old-section').value,currentId=$('edition-compare-new-section').value;
  if(!previousId||!currentId)return;
  editionSectionMatches[previousId]=currentId;
  $('edition-compare-status').textContent='正在更新章节配对…';
  try{await runEditionComparison();}catch(error){notice(error.message);}
};
$('edition-compare-export').onclick=async()=>{
  if(!editionComparisonState)return;
  const owner=workspace,version=editionCompareVersion;
  const body={previous_id:$('edition-compare-previous').value,current_id:$('edition-compare-current').value,section_matches:editionSectionMatches,changes_only:$('edition-compare-changes-only').checked};
  try {
    const response=await api('/api/edition-compare/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const blob=await response.blob();if(owner!==workspace||version!==editionCompareVersion)return;
    const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;
    link.download=`report-editions-${body.previous_id.slice(0,8)}-${body.current_id.slice(0,8)}.html`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    $('edition-compare-status').textContent='独立 HTML 比较报告已下载。';
  }catch(error){if(owner===workspace&&version===editionCompareVersion)notice(error.message);}
};
$('compare-active-edition').onclick=()=>{
  if(activeJob?.id!==activeId||activeJob?.status!=='completed')return;
  const current=$('edition-compare-current'),previous=$('edition-compare-previous');
  if(current.value&&current.value!==activeId)previous.value=current.value;
  current.value=activeId;
  editionSectionMatches={};editionComparisonState=null;$('edition-compare-result').hidden=true;$('edition-compare-export').disabled=true;
  $('edition-compare').scrollIntoView({behavior:'smooth',block:'start'});
  if(previous.value&&previous.value!==current.value)runEditionComparison().catch(error=>notice(error.message));
};
$('compare').onclick=async()=>{
  const owner=workspace, version=++compareVersion;
  try {
    const left=$('compare-left').value,right=$('compare-right').value;
    if(!left||!right||left===right)throw new Error('请选择两份不同的已完成报告');
    const result=await(await api(`/api/compare?left=${encodeURIComponent(left)}&right=${encodeURIComponent(right)}`)).json();
    if(owner!==workspace||version!==compareVersion)return;
    const sourceLabels={same:'内容相同',changed:'内容变化',added:'右侧新增',removed:'右侧缺少',ambiguous:'同名歧义，不比较'};
    const table=textNode('table','','comparison-table'),head=textNode('tr','');
    ['来源 / 列','指标','左侧','右侧','差值'].forEach(label=>head.append(textNode('th',label)));table.append(head);
    for(const item of result.metrics){const row=textNode('tr','');row.dataset.changed=String(item.delta!=='0');[`${item.source} / ${item.column}`,item.metric,item.left,item.right,item.delta].forEach(value=>row.append(textNode('td',value)));table.append(row);}
    $('comparison').replaceChildren(textNode('h3',`${result.left.title} → ${result.right.title}`),textNode('p',result.note),...result.sources.map(source=>textNode('p',`${source.name} · ${sourceLabels[source.status]} · ${source.left_sha256?.slice(0,12)||'—'} → ${source.right_sha256?.slice(0,12)||'—'}`)),table);$('comparison').hidden=false;$('diff-changed').onchange();
  }catch(e){if(owner===workspace&&version===compareVersion)notice(e.message);}
};
(async()=>{try{$("workspace-id").textContent=workspace.slice(0,8);const config=await(await api("/api/config")).json();if(config.model_available){for(const mode of ["agent","model"]){const option=$("mode").querySelector(`[value="${mode}"]`);option.disabled=false;option.textContent=modeNames[mode]+" · 已配置接口";}}await refreshHistory();await refreshBatches();}catch(e){notice(e.message);}})();

// Six report formats; dependency choices are serialized into the batch DAG.
const ALL_TEMPLATES=['study','comparison','overview','finance','ab','risk'];
Object.assign(templateNames,{finance:'财务 / 经营异动归因',ab:'实验 A/B 检验',risk:'项目风险与里程碑周报'});
$('template').onchange=()=>{
 const notes={study:'学习复盘：组织投入记录、原文依据和待核验问题。',comparison:'数据对比：对照多份资料的同名数值列。',overview:'资料综述：列出来源、范围、标题和有限摘录。',finance:'经营归因：拆解基准与本期的数值差异，待人工核实业务成因。',ab:'A/B 检验：汇总样本与转化，满足条件时执行双侧两比例检验。',risk:'项目周报：显示里程碑、负责人、日期和数据中的阻塞项。'};
 $('template-note').textContent=notes[$('template').value];
};
function buildDependencyOptions() {
 const host=$('dependency-options'); if(!host)return;
 host.replaceChildren(...ALL_TEMPLATES.map(target=>{
  const label=textNode('label',templateNames[target]), select=document.createElement('select');
  select.multiple=true;select.dataset.target=target;
  for(const prerequisite of ALL_TEMPLATES.filter(value=>value!==target)){
   const option=textNode('option',templateNames[prerequisite]);option.value=prerequisite;select.append(option);
  }
  label.append(select);return label;
 }));
}
buildDependencyOptions();
const priorRenderJob=renderJob;
renderJob=function(job){
 priorRenderJob(job);
 updateChapterReorderOnJob(job);
 const retry=$('retry');retry.hidden=!(job.status==='failed'||job.status==='cancelled');retry.disabled=false;
 const claims=job.faithfulness, panel=$('claim-panel');
 panel.hidden=!claims; $('claim-list').replaceChildren();
 if(claims){
  const verified=claims.verified??claims.claims?.filter(c=>c.status==='verified').length??0;
  const unverified=claims.unverified??claims.claims?.filter(c=>c.status!=='verified').length??0;
  $('claim-count').textContent=`${verified} 条已核验 · ${unverified} 条待核验`;
  for(const claim of claims.claims||[]){
   const li=textNode('li','');const ok=claim.status==='verified';
   li.append(textNode('span',ok?'已核验数字':'证据未匹配数字',`claim-badge ${ok?'claim-verified':'claim-unverified'}`),textNode('span',claim.text||''));
   if(claim.evidence?.length)li.append(textNode('small',` · 证据：${claim.evidence.join('；')}`));$('claim-list').append(li);
  }
 }
 const toolbar=$('chart-toolbar');toolbar.hidden=!job.evidence?.length;
 $('chart-choice').replaceChildren(textNode('option','选择图表'));$('chart-choice').value='';$('chart-choice').disabled=true;$('export-svg').disabled=true;
};
$('retry').onclick=async()=>{
 const old=activeJob?.id,owner=workspace,version=selectionVersion;
 if(!old||$('retry').disabled)return;
 $('retry').disabled=true;
 try{
  const result=await(await api(`/api/jobs/${old}/retry`,{method:'POST'})).json();
  if(owner!==workspace||version!==selectionVersion)return;
  await refreshHistory();if(owner===workspace&&version===selectionVersion)await selectJob(result.id);
 }catch(e){if(owner===workspace&&version===selectionVersion){notice(e.message);$('retry').disabled=false;}}
};
$('load-charts').onclick=async()=>{
 const job=activeJob,id=activeId,owner=workspace,version=selectionVersion;
 if(!job||job.id!==id||job.status!=='completed')return;
 try{
  const charts=await(await api(`/api/jobs/${id}/charts`)).json();
  if(owner!==workspace||id!==activeId||version!==selectionVersion)return;
  const select=$('chart-choice');select.replaceChildren(textNode('option','选择图表'));select.firstChild.value='';
  for(const chart of charts){const option=textNode('option',`${chart.title} · ${chart.kind}`);option.value=chart.id;select.append(option);}
  select.disabled=!charts.length;$('export-svg').disabled=!charts.length;
  if(charts.length)select.value=charts[0].id;
 }catch(e){if(owner===workspace&&id===activeId&&version===selectionVersion)notice(e.message);}
};
$('chart-choice').onchange=()=>{$('export-svg').disabled=!$('chart-choice').value;};
$('export-svg').onclick=async()=>{
 const id=activeId,owner=workspace,version=selectionVersion,chart=$('chart-choice').value;
 if(!id||!chart||activeJob?.status!=='completed')return;
 try{
  const theme=$('chart-theme').value,response=await api(`/api/jobs/${id}/charts/${encodeURIComponent(chart)}.svg?theme=${theme}`),blob=await response.blob();
  if(owner!==workspace||id!==activeId||version!==selectionVersion)return;
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=`chart-${id.slice(0,8)}-${chart}.svg`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }catch(e){if(owner===workspace&&id===activeId&&version===selectionVersion)notice(e.message);}
};
$('diff-changed').onchange=()=>{
 const changed=$('diff-changed').checked;
 for(const row of $('comparison').querySelectorAll?.('tr[data-changed]')||[])row.hidden=changed&&!row.dataset.changed.includes('true');
};

let clientPacksFile = null, clientPacksData = null, clientPacksResult = null;
let clientPacksLoadVersion = 0, clientPacksRequestVersion = 0, clientPacksDirty = true;
const clientPackMappings = ['client', 'project', 'status', 'note', 'due'];
function clientPackColumnPattern(name) {
  return {
    client: /client|customer|account|客户|客户名称/i,
    project: /project|initiative|workstream|项目|计划/i,
    status: /status|state|阶段|状态|进展/i,
    note: /note|comment|update|备注|说明|进展说明/i,
    due: /due|deadline|target_date|due_date|到期|截止|交付日/i
  }[name];
}
function setClientPackColumns(columns) {
  clientPackMappings.forEach(name => {
    const select = $(`client-packs-${name}`);
    const optional = name === 'note' || name === 'due';
    const options = [];
    if (optional) {
      const none = textNode('option', '不使用');
      none.value = '';
      options.push(none);
    }
    columns.forEach(column => {
      const option = textNode('option', column);
      option.value = column;
      options.push(option);
    });
    select.replaceChildren(...options);
    const match = columns.find(column => clientPackColumnPattern(name).test(column.trim()));
    select.value = match || (optional ? '' : columns[0] || '');
  });
  $('client-packs-mapping').hidden = false;
  updateClientPackControls();
}
function updateClientPackControls() {
  const selected = clientPackMappings.filter(name => $(`client-packs-${name}`).value).map(name => $(`client-packs-${name}`).value);
  const required = ['client', 'project', 'status'].every(name => $(`client-packs-${name}`).value);
  $('client-packs-generate').disabled = !clientPacksFile || !required || new Set(selected).size !== selected.length;
}
function renderClientPackTable(host, columns, rows) {
  const table = document.createElement('table');
  const head = document.createElement('tr');
  head.append(textNode('th', '来源行'));
  columns.forEach(column => head.append(textNode('th', column)));
  table.append(head);
  rows.forEach(row => {
    const line = document.createElement('tr');
    line.append(textNode('td', row.source_row));
    columns.forEach(column => line.append(textNode('td', row.values?.[column] ?? '')));
    table.append(line);
  });
  host.replaceChildren(table);
}
function markClientPacksDirty() {
  clientPacksRequestVersion += 1;
  clientPacksDirty = true;
  clientPacksResult = null;
  $('client-packs-result').hidden = true;
  $('client-packs-export-zip').disabled = true;
  updateClientPackControls();
}
$('client-packs-file').onchange = async event => {
  const file = event.target.files[0] || null;
  const version = ++clientPacksLoadVersion;
  clientPacksFile = null;
  clientPacksData = null;
  markClientPacksDirty();
  $('client-packs-file-name').textContent = file ? file.name : '尚未选择文件';
  $('client-packs-row-count').textContent = '';
  $('client-packs-mapping').hidden = true;
  $('client-packs-table-wrap').replaceChildren(textNode('p', file ? '正在读取 CSV…' : '选择 CSV 后查看前 8 行。'));
  if (!file) return;
  if (file.size > 1048576) {
    notice('CSV 文件不得超过 1 MiB。');
    event.target.value = '';
    return;
  }
  try {
    const form = new FormData();
    form.append('file', file);
    const data = await (await api('/api/client-packs/columns', {method: 'POST', body: form})).json();
    if (version !== clientPacksLoadVersion) return;
    clientPacksFile = file;
    clientPacksData = data;
    setClientPackColumns(data.columns);
    renderClientPackTable($('client-packs-table-wrap'), data.columns, data.preview);
    $('client-packs-row-count').textContent = `${data.row_count} 行`;
    notice();
  } catch (error) {
    if (version === clientPacksLoadVersion) {
      $('client-packs-table-wrap').replaceChildren(textNode('p', '无法读取此 CSV 文件。'));
      notice(error.message);
    }
  } finally {
    event.target.value = '';
  }
};
clientPackMappings.forEach(name => $(`client-packs-${name}`).onchange = markClientPacksDirty);
$('client-packs-intro').oninput = markClientPacksDirty;
function clientPackForm() {
  const form = new FormData();
  form.append('file', clientPacksFile);
  form.append('client_column', $('client-packs-client').value);
  form.append('project_column', $('client-packs-project').value);
  form.append('status_column', $('client-packs-status').value);
  form.append('note_column', $('client-packs-note').value);
  form.append('due_column', $('client-packs-due').value);
  form.append('introduction', $('client-packs-intro').value);
  return form;
}
function showClientPack(index) {
  if (!clientPacksResult) return;
  const client = clientPacksResult.clients[index];
  if (!client) return;
  $('client-packs-preview').srcdoc = client.html;
  $('client-packs-result-meta').textContent = `${client.client} · ${client.row_count} 行 · ${client.filename}`;
  renderClientPackTable($('client-packs-source-table'), clientPacksData.columns, client.rows);
}
$('client-packs-selected-client').onchange = () => showClientPack(Number($('client-packs-selected-client').value));
$('client-packs-generate').onclick = async () => {
  if (!clientPacksFile) return;
  const version = ++clientPacksRequestVersion;
  const button = $('client-packs-generate');
  button.disabled = true;
  button.textContent = '正在生成…';
  try {
    const data = await (await api('/api/client-packs/preview', {method: 'POST', body: clientPackForm()})).json();
    if (version !== clientPacksRequestVersion) return;
    clientPacksResult = data;
    clientPacksDirty = false;
    const options = data.clients.map((client, index) => {
      const option = textNode('option', `${client.client} · ${client.row_count} 行`);
      option.value = String(index);
      return option;
    });
    $('client-packs-selected-client').replaceChildren(...options);
    $('client-packs-result').hidden = !data.clients.length;
    $('client-packs-export-zip').disabled = !data.clients.length;
    if (data.clients.length) showClientPack(0);
    notice();
  } catch (error) {
    if (version === clientPacksRequestVersion) notice(error.message);
  } finally {
    if (version === clientPacksRequestVersion) {
      button.textContent = '生成客户简报预览';
      updateClientPackControls();
    }
  }
};
$('client-packs-export-zip').onclick = async () => {
  if (!clientPacksFile || !clientPacksResult || clientPacksDirty) return;
  const version = clientPacksRequestVersion;
  const button = $('client-packs-export-zip');
  button.disabled = true;
  try {
    const response = await api('/api/client-packs/export.zip', {method: 'POST', body: clientPackForm()});
    const blob = await response.blob();
    if (version !== clientPacksRequestVersion) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'client-packs.zip';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (version === clientPacksRequestVersion) notice(error.message);
  } finally {
    if (version === clientPacksRequestVersion && clientPacksResult && !clientPacksDirty) button.disabled = false;
  }
};

let weeklyFile = null, weeklyBrief = null, weeklyDirty = false, weeklyLoadVersion = 0;
const weeklyDate = $('weekly-week');
const today = new Date();
today.setDate(today.getDate() - (today.getDay() + 6) % 7);
weeklyDate.value = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;

function preferredColumn(columns, pattern) {
  return columns.find(column => pattern.test(column.trim().toLowerCase())) || columns[0] || '';
}
function fillWeeklyColumns(columns) {
  const fields = [
    ['weekly-date', /date|day|日期|时间/],
    ['weekly-group', /category|group|类别|分类/],
    ['weekly-metric', /revenue|sales|amount|收入|销售额|金额/],
  ];
  for (const [id, pattern] of fields) {
    const select = $(id);
    select.replaceChildren(...columns.map(column => {
      const option = textNode('option', column);
      option.value = column;
      return option;
    }));
    select.disabled = !columns.length;
    select.value = preferredColumn(columns, pattern);
    select.onchange = weeklyChanged;
  }
}
function renderWeeklyTable(columns, rows) {
  const table = document.createElement('table');
  const head = document.createElement('tr');
  columns.forEach(column => head.append(textNode('th', column)));
  table.append(head);
  rows.forEach(values => {
    const row = document.createElement('tr');
    columns.forEach((_, index) => row.append(textNode('td', values[index] || '')));
    table.append(row);
  });
  $('weekly-table-wrap').replaceChildren(table);
}
function updateWeeklyGenerate() {
  $('weekly-generate').disabled = !weeklyFile || !weeklyDate.value ||
    !['weekly-date', 'weekly-group', 'weekly-metric'].every(id => $(id).value);
}
function weeklyChanged() {
  updateWeeklyGenerate();
  if (weeklyBrief) {
    weeklyDirty = true;
    $('weekly-stale').hidden = false;
    $('weekly-export-md').disabled = true;
    $('weekly-export-html').disabled = true;
    $('weekly-export-pptx').disabled = true;
  }
}
$('weekly-file').onchange = async event => {
  const file = event.target.files[0];
  const version = ++weeklyLoadVersion;
  weeklyFile = null;
  weeklyBrief = null;
  weeklyDirty = false;
  ['weekly-export-md', 'weekly-export-html', 'weekly-export-pptx'].forEach(id => $(id).disabled = true);
  $('weekly-narrative').value = '';
  $('weekly-result').hidden = true;
  $('weekly-file-name').textContent = file ? file.name : '尚未选择文件';
  $('weekly-row-count').textContent = '';
  $('weekly-table-wrap').replaceChildren(textNode('p', '正在读取 CSV…'));
  ['weekly-date', 'weekly-group', 'weekly-metric'].forEach(id => {
    $(id).replaceChildren(textNode('option', '读取中…'));
    $(id).disabled = true;
  });
  $('weekly-generate').disabled = true;
  if (!file) return;
  try {
    const form = new FormData();
    form.append('file', file);
    const data = await (await api('/api/weekly-brief/columns', {method: 'POST', body: form})).json();
    if (version !== weeklyLoadVersion) return;
    weeklyFile = file;
    fillWeeklyColumns(data.columns);
    renderWeeklyTable(data.columns, data.preview);
    $('weekly-row-count').textContent = `${data.row_count} 行`;
    weeklyChanged();
    notice();
  } catch (error) {
    if (version === weeklyLoadVersion) {
      $('weekly-table-wrap').replaceChildren(textNode('p', '无法读取此 CSV 文件。'));
      notice(error.message);
    }
  } finally {
    event.target.value = '';
  }
};
weeklyDate.onchange = weeklyChanged;
$('weekly-narrative').oninput = weeklyChanged;
$('weekly-generate').onclick = async () => {
  if (!weeklyFile) return;
  const button = $('weekly-generate');
  button.disabled = true;
  button.textContent = '正在生成…';
  try {
    const form = new FormData();
    form.append('file', weeklyFile);
    form.append('date_column', $('weekly-date').value);
    form.append('group_column', $('weekly-group').value);
    form.append('metric_column', $('weekly-metric').value);
    form.append('week_start', weeklyDate.value);
    form.append('narrative', $('weekly-narrative').value);
    const result = await (await api('/api/weekly-brief', {method: 'POST', body: form})).json();
    weeklyBrief = result;
    weeklyDirty = false;
    $('weekly-narrative').value = result.narrative || '';
    $('weekly-current-total').textContent = formatWeeklyNumber(result.current_period.total);
    $('weekly-current-dates').textContent = `${result.current_period.start} – ${result.current_period.end}`;
    $('weekly-previous-total').textContent = formatWeeklyNumber(result.previous_period.total);
    $('weekly-previous-dates').textContent = `${result.previous_period.start} – ${result.previous_period.end}`;
    $('weekly-change').textContent = signedWeeklyNumber(result.change);
    $('weekly-change-percent').textContent = result.change_percent == null
      ? '上周合计为 0，无法计算百分比'
      : `${signedWeeklyNumber(result.change_percent)}%`;
    $('weekly-skipped').textContent = result.skipped_rows
      ? `已跳过 ${result.skipped_rows} 行无效日期或数值。`
      : '';
    $('weekly-skipped').hidden = !result.skipped_rows;
    $('weekly-ranking-list').replaceChildren(...result.rankings.map(item => {
      const row = document.createElement('li');
      row.append(textNode('span', item.category), textNode('strong', formatWeeklyNumber(item.total)));
      return row;
    }));
    $('weekly-preview').srcdoc = result.html;
    $('weekly-result').hidden = false;
    $('weekly-stale').hidden = true;
    $('weekly-export-md').disabled = false;
    $('weekly-export-html').disabled = false;
    $('weekly-export-pptx').disabled = false;
    notice();
    refreshDigestReports(`weekly_brief:${result.id}`).catch(error=>{$('digest-status').textContent=error.message;});
  } catch (error) {
    notice(error.message);
  } finally {
    button.textContent = '生成 / 更新简报';
    updateWeeklyGenerate();
  }
};
function formatWeeklyNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString(undefined, {maximumFractionDigits: 20}) : String(value ?? '—');
}
function signedWeeklyNumber(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value ?? '—');
  return `${number > 0 ? '+' : ''}${formatWeeklyNumber(number)}`;
}
async function downloadWeeklyBrief(format) {
  if (!weeklyBrief || weeklyDirty) return;
  if (format === 'pptx') {
    const brief = weeklyBrief;
    try {
      const response = await api('/api/weekly-brief/export/pptx', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({markdown: brief.markdown, title: 'Weekly Business Brief', source_name: brief.source_name}),
      });
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = 'weekly-business-brief.pptx';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      notice(error.message);
    }
    return;
  }
  const content = format === 'md' ? weeklyBrief.markdown : weeklyBrief.html;
  const blob = new Blob([content], {type: format === 'md' ? 'text/markdown;charset=utf-8' : 'text/html;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `weekly-brief.${format}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$('weekly-export-md').onclick = () => downloadWeeklyBrief('md');
$('weekly-export-html').onclick = () => downloadWeeklyBrief('html');
$('weekly-export-pptx').onclick = () => downloadWeeklyBrief('pptx');

let varianceBudgetFile = null, varianceActualFile = null, varianceColumns = null;
let varianceReport = null, varianceDirty = true, varianceNotesDirty = false;
let varianceRequestVersion = 0, varianceChartObjectUrl = null;
const varianceSelectIds = [
  'variance-budget-period', 'variance-budget-category', 'variance-budget-amount',
  'variance-actual-period', 'variance-actual-category', 'variance-actual-amount'
];
function updateVarianceControls() {
  const canMap = Boolean(varianceColumns && varianceBudgetFile && varianceActualFile);
  $('variance-load-columns').disabled = !varianceBudgetFile || !varianceActualFile;
  $('variance-run').disabled = !canMap || varianceSelectIds.some(id => !$(id).value);
  const current = Boolean(varianceReport && !varianceDirty);
  $('variance-export-csv').disabled = !current;
  $('variance-export-html').disabled = !current;
  $('variance-save-notes').disabled = !varianceReport || !varianceNotesDirty;
}
function resetVarianceResult(clearNotes = true) {
  varianceReport = null;
  varianceDirty = true;
  varianceNotesDirty = false;
  $('variance-result').hidden = true;
  $('variance-summary').replaceChildren();
  $('variance-category-totals').replaceChildren();
  $('variance-period-totals').replaceChildren();
  $('variance-rows').replaceChildren();
  $('variance-ranking-list').replaceChildren();
  $('variance-save-status').textContent = '';
  if (clearNotes) $('variance-notes').value = '';
  if (varianceChartObjectUrl) URL.revokeObjectURL(varianceChartObjectUrl);
  varianceChartObjectUrl = null;
  $('variance-chart').src = '';
  $('variance-chart').hidden = true;
  $('variance-chart-empty').hidden = false;
  updateVarianceControls();
}
function suggestVarianceColumn(columns, expression, avoid = []) {
  const index = columns.findIndex((column, i) => expression.test(column) && !avoid.includes(i));
  if (index >= 0) return index;
  return columns.findIndex((_, i) => !avoid.includes(i));
}
function fillVarianceSelect(id, columns, selectedIndex) {
  const select = $(id);
  select.replaceChildren(...columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    if (index === selectedIndex) option.selected = true;
    return option;
  }));
}
function appendVariancePreview(host, label, columns, rows) {
  const section = document.createElement('section');
  section.className = 'variance-source-preview';
  const heading = textNode('strong', label);
  const wrap = document.createElement('div');
  wrap.className = 'weekly-table-wrap';
  const table = document.createElement('table');
  const thead = document.createElement('thead');
  const header = document.createElement('tr');
  columns.forEach(column => header.append(textNode('th', column)));
  thead.append(header);
  const tbody = document.createElement('tbody');
  (rows || []).slice(0, 5).forEach(row => {
    const tr = document.createElement('tr');
    const values = Array.isArray(row) ? row : columns.map(column => row?.[column] ?? '');
    columns.forEach((_, index) => tr.append(textNode('td', String(values[index] ?? ''))));
    tbody.append(tr);
  });
  table.append(thead, tbody);
  wrap.append(table);
  section.append(heading, wrap);
  host.append(section);
}
function mapVarianceColumns(data) {
  varianceColumns = data;
  const budget = data.columns.budget, actual = data.columns.actual;
  const periodPattern = /period|date|month|week|year|期间|日期|时间|月份|年度/i;
  const categoryPattern = /category|group|department|cost.?center|分类|类别|部门|项目|科目/i;
  const amountPattern = /amount|budget|actual|spend|cost|expense|revenue|金额|预算|实际|支出|费用|花费/i;
  for (const [side, columns] of [['budget', budget], ['actual', actual]]) {
    const periodIndex = suggestVarianceColumn(columns, periodPattern);
    const categoryIndex = suggestVarianceColumn(columns, categoryPattern, [periodIndex]);
    const amountIndex = suggestVarianceColumn(columns, amountPattern, [periodIndex, categoryIndex]);
    fillVarianceSelect(`variance-${side}-period`, columns, periodIndex);
    fillVarianceSelect(`variance-${side}-category`, columns, categoryIndex);
    fillVarianceSelect(`variance-${side}-amount`, columns, amountIndex);
  }
  $('variance-mapping').hidden = false;
  const previews = $('variance-source-previews');
  previews.replaceChildren();
  appendVariancePreview(previews, `预算文件 · ${data.budget_rows} 行`, budget, data.budget_preview);
  appendVariancePreview(previews, `实际支出文件 · ${data.actual_rows} 行`, actual, data.actual_preview);
  updateVarianceControls();
}
$('variance-budget-file').onchange = event => {
  varianceRequestVersion += 1;
  varianceBudgetFile = event.target.files[0] || null;
  $('variance-budget-name').textContent = varianceBudgetFile ? `${varianceBudgetFile.name} · ${(varianceBudgetFile.size / 1024).toFixed(1)} KiB` : '尚未选择预算文件';
  varianceColumns = null;
  $('variance-mapping').hidden = true;
  $('variance-source-previews').replaceChildren();
  resetVarianceResult();
  updateVarianceControls();
  event.target.value = '';
};
$('variance-actual-file').onchange = event => {
  varianceRequestVersion += 1;
  varianceActualFile = event.target.files[0] || null;
  $('variance-actual-name').textContent = varianceActualFile ? `${varianceActualFile.name} · ${(varianceActualFile.size / 1024).toFixed(1)} KiB` : '尚未选择实际支出文件';
  varianceColumns = null;
  $('variance-mapping').hidden = true;
  $('variance-source-previews').replaceChildren();
  resetVarianceResult();
  updateVarianceControls();
  event.target.value = '';
};
$('variance-load-columns').onclick = async () => {
  const version = ++varianceRequestVersion;
  if (!varianceBudgetFile || !varianceActualFile) return;
  if (varianceBudgetFile.size > 1048576 || varianceActualFile.size > 1048576) {
    notice('每个预算 / 实际 CSV 文件不得超过 1 MiB。');
    return;
  }
  $('variance-load-columns').disabled = true;
  $('variance-save-status').textContent = '正在读取两个 CSV…';
  try {
    const form = new FormData();
    form.append('budget_file', varianceBudgetFile);
    form.append('actual_file', varianceActualFile);
    const response = await api('/api/budget-variance/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== varianceRequestVersion) return;
    mapVarianceColumns(data);
    $('variance-save-status').textContent = '';
    notice();
  } catch (error) {
    if (version === varianceRequestVersion) {
      $('variance-save-status').textContent = '';
      notice(error.message);
    }
  } finally {
    if (version === varianceRequestVersion) updateVarianceControls();
  }
};
function markVarianceDirty() {
  varianceRequestVersion += 1;
  varianceDirty = true;
  if (varianceReport) $('variance-save-status').textContent = '字段或方向已修改，请重新生成预览。';
  updateVarianceControls();
}
varianceSelectIds.forEach(id => $(id).onchange = markVarianceDirty);
$('variance-favorable').onchange = markVarianceDirty;
function varianceValue(value) {
  if (value === null || value === undefined || value === '') return '—';
  const raw = String(value);
  const match = raw.match(/^([+-]?)(\d+)(\.\d+)?$/);
  if (!match) return raw;
  return `${match[1]}${match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${match[3] || ''}`;
}
function decimalSum(values) {
  const parsed = values.map(value => {
    const match = String(value ?? '').trim().match(/^([+-]?)(\d+)(?:\.(\d+))?$/);
    return match ? {negative: match[1] === '-', whole: match[2], fraction: match[3] || ''} : null;
  }).filter(Boolean);
  if (!parsed.length) return null;
  const scale = Math.max(...parsed.map(value => value.fraction.length));
  const sum = parsed.reduce((total, value) => {
    const digits = BigInt(value.whole + value.fraction.padEnd(scale, '0'));
    return total + (value.negative ? -digits : digits);
  }, 0n);
  const negative = sum < 0n;
  const absolute = (negative ? -sum : sum).toString().padStart(scale + 1, '0');
  const whole = scale ? absolute.slice(0, -scale) : absolute;
  const fraction = scale ? absolute.slice(-scale).replace(/0+$/, '') : '';
  return `${negative && sum !== 0n ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`;
}
function variancePresent(row, side) {
  const key = `${side}_present`, alias = `${side}_recorded`;
  if (typeof row[key] === 'boolean') return row[key];
  if (typeof row[alias] === 'boolean') return row[alias];
  return row[side] !== null && row[side] !== undefined;
}
function varianceSummary(data) {
  const totals = data.totals?.overall || data.totals || {};
  const rows = data.rows || [];
  const budgetValues = rows.filter(row => variancePresent(row, 'budget') && row.budget != null).map(row => row.budget);
  const actualValues = rows.filter(row => variancePresent(row, 'actual') && row.actual != null).map(row => row.actual);
  const budget = totals.budget_total ?? totals.budget ?? totals.budget_amount ?? decimalSum(budgetValues);
  const actual = totals.actual_total ?? totals.actual ?? totals.actual_amount ?? decimalSum(actualValues);
  const amountVariance = totals.amount_variance ?? totals.variance_total ?? totals.variance ?? (budget !== null && actual !== null ? decimalSum([actual, `-${budget}`]) : null);
  const percentVariance = totals.percent_variance ?? totals.variance_percent ?? null;
  const metrics = [
    ['预算合计', budget], ['实际合计', actual], ['金额差异', amountVariance]
  ];
  if (percentVariance !== null && percentVariance !== undefined) metrics.push(['合计差异率', `${varianceValue(percentVariance)}%`]);
  else if (totals.percent_status === 'zero_budget') metrics.push(['合计差异率', '预算为 0，比例不可计算']);
  if (typeof totals.favorable === 'boolean') metrics.push(['整体判断', totals.favorable ? '有利' : '不利']);
  metrics.push(['有利方向', data.direction === 'higher' ? '高于预算更有利' : '低于预算更有利']);
  if (totals.missing_budget_count || totals.missing_actual_count) metrics.push(['未配对组合', `${totals.missing_budget_count || 0} 预算缺失 · ${totals.missing_actual_count || 0} 实际缺失`]);
  metrics.push(['期间 / 分类', `${(data.periods || []).length || new Set(rows.map(row => row.period)).size} / ${(data.categories || []).length || new Set(rows.map(row => row.category)).size}`]);
  $('variance-summary').replaceChildren(...metrics.map(([label, value]) => {
    const article = document.createElement('article');
    article.append(textNode('span', label), textNode('strong', typeof value === 'string' && label.includes('期间') ? value : varianceValue(value)));
    return article;
  }));
}
function renderVarianceAggregates(targetId, aggregates, groupKey) {
  const host = $(targetId);
  host.replaceChildren();
  (aggregates || []).forEach(item => {
    const row = document.createElement('tr');
    const group = item[groupKey] ?? item.name ?? '—';
    const budget = item.budget == null ? (item.budget_record_count ? '部分未记录' : '未记录') : varianceValue(item.budget);
    const actual = item.actual == null ? (item.actual_record_count ? '部分未记录' : '未记录') : varianceValue(item.actual);
    let percent = item.percent_variance;
    let percentText = percent == null ? '—' : (String(percent).endsWith('%') ? String(percent) : `${varianceValue(percent)}%`);
    if (item.percent_status === 'zero_budget') percentText = '预算为 0，比例不可计算';
    const missing = `${item.missing_budget_count || 0} 预算 / ${item.missing_actual_count || 0} 实际`;
    row.append(textNode('td', group), textNode('td', budget, budget === '未记录' ? 'variance-not-recorded' : ''), textNode('td', actual, actual === '未记录' ? 'variance-not-recorded' : ''), textNode('td', item.amount_variance == null ? '—' : varianceValue(item.amount_variance)), textNode('td', percentText), textNode('td', missing));
    host.append(row);
  });
  if (!aggregates?.length) {
    const row = document.createElement('tr');
    row.append(textNode('td', '没有汇总数据'));
    host.append(row);
  }
}
function renderVariance(data) {
  varianceSummary(data);
  renderVarianceAggregates('variance-category-totals', data.category_totals, 'category');
  renderVarianceAggregates('variance-period-totals', data.period_totals, 'period');
  const rows = [...(data.rows || [])];
  const comparable = rows.filter(row => variancePresent(row, 'budget') && variancePresent(row, 'actual') && row.amount_variance !== null && row.amount_variance !== undefined);
  const ranking = [...comparable].sort((a, b) => Math.abs(Number(b.amount_variance)) - Math.abs(Number(a.amount_variance)));
  $('variance-ranking-list').replaceChildren(...ranking.slice(0, 10).map(row => {
    const item = document.createElement('li');
    item.append(textNode('span', `${row.period} · ${row.category}`), textNode('strong', varianceValue(row.amount_variance)));
    return item;
  }));
  if (!ranking.length) $('variance-ranking-list').append(textNode('li', '目前没有可配对的预算与实际金额。'));
  const sorted = [...rows].sort((a, b) => {
    const aComparable = variancePresent(a, 'budget') && variancePresent(a, 'actual') && a.amount_variance != null;
    const bComparable = variancePresent(b, 'budget') && variancePresent(b, 'actual') && b.amount_variance != null;
    if (aComparable !== bComparable) return aComparable ? -1 : 1;
    if (!aComparable) return `${a.period}${a.category}`.localeCompare(`${b.period}${b.category}`);
    return Math.abs(Number(b.amount_variance)) - Math.abs(Number(a.amount_variance));
  });
  const tbody = $('variance-rows');
  tbody.replaceChildren();
  sorted.slice(0, 500).forEach(row => {
    const tr = document.createElement('tr');
    const budgetPresent = variancePresent(row, 'budget'), actualPresent = variancePresent(row, 'actual');
    const budgetText = budgetPresent ? varianceValue(row.budget) : '未记录';
    const actualText = actualPresent ? varianceValue(row.actual) : '未记录';
    let favorableText = '不可比较', favorableClass = 'variance-missing';
    const favorable = row.favorable ?? row.favorability;
    if (typeof favorable === 'boolean') { favorableText = favorable ? '有利' : '不利'; favorableClass = favorable ? 'variance-good' : 'variance-bad'; }
    else if (['favorable', 'good', '有利'].includes(String(favorable).toLowerCase())) { favorableText = '有利'; favorableClass = 'variance-good'; }
    else if (['unfavorable', 'bad', '不利'].includes(String(favorable).toLowerCase())) { favorableText = '不利'; favorableClass = 'variance-bad'; }
    const pct = row.percent_variance;
    let percentText = pct === null || pct === undefined ? '—' : (String(pct).endsWith('%') ? String(pct) : `${varianceValue(pct)}%`);
    if (pct === null || pct === undefined) {
      if (budgetPresent && actualPresent && Number(row.budget) === 0) percentText = '预算为 0，比例不可计算';
    }
    tr.append(textNode('td', row.period ?? '—'), textNode('td', row.category ?? '—'), textNode('td', budgetText, budgetPresent ? '' : 'variance-not-recorded'), textNode('td', actualText, actualPresent ? '' : 'variance-not-recorded'), textNode('td', row.amount_variance == null ? '—' : varianceValue(row.amount_variance)), textNode('td', percentText), textNode('td', favorableText, favorableClass));
    tbody.append(tr);
  });
  const limit = $('variance-row-limit');
  limit.hidden = sorted.length <= 500;
  limit.textContent = `共 ${sorted.length} 个期间 / 分类组合；表格先显示差异最大的 500 项。CSV 导出包含完整结果。`;
  if (data.chart_svg) {
    if (varianceChartObjectUrl) URL.revokeObjectURL(varianceChartObjectUrl);
    varianceChartObjectUrl = URL.createObjectURL(new Blob([data.chart_svg], {type: 'image/svg+xml'}));
    $('variance-chart').src = varianceChartObjectUrl;
    $('variance-chart').hidden = false;
    $('variance-chart-empty').hidden = true;
  } else {
    $('variance-chart').hidden = true;
    $('variance-chart-empty').hidden = false;
  }
  $('variance-result').hidden = false;
}
async function persistVarianceNotes() {
  if (!varianceReport?.id || !varianceNotesDirty) return;
  const owner = workspace, reportId = varianceReport.id;
  $('variance-save-notes').disabled = true;
  $('variance-save-status').textContent = '正在保存说明…';
  try {
    await api(`/api/budget-variance/${encodeURIComponent(reportId)}/notes`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({notes: $('variance-notes').value})
    });
    if (owner !== workspace || varianceReport?.id !== reportId) return;
    varianceNotesDirty = false;
    $('variance-save-status').textContent = '说明已保存';
  } catch (error) {
    if (owner !== workspace || varianceReport?.id !== reportId) return;
    $('variance-save-status').textContent = '说明未保存';
    throw error;
  } finally {
    if (owner === workspace && varianceReport?.id === reportId) updateVarianceControls();
  }
}
$('variance-notes').oninput = () => {
  varianceNotesDirty = true;
  $('variance-save-status').textContent = '有未保存的说明';
  updateVarianceControls();
};
$('variance-save-notes').onclick = async () => {
  try { await persistVarianceNotes(); notice(); }
  catch (error) { notice(error.message); }
};
$('variance-run').onclick = async () => {
  if (!varianceBudgetFile || !varianceActualFile || !varianceColumns) return;
  const version = ++varianceRequestVersion;
  const retainedNotes = $('variance-notes').value;
  $('variance-run').disabled = true;
  $('variance-save-status').textContent = '正在配对并计算差异…';
  try {
    const form = new FormData();
    form.append('budget_file', varianceBudgetFile);
    form.append('actual_file', varianceActualFile);
    for (const key of ['period', 'category', 'amount']) {
      form.append(`budget_${key}`, $(`variance-budget-${key}`).value);
      form.append(`actual_${key}`, $(`variance-actual-${key}`).value);
    }
    form.append('favorable', $('variance-favorable').value);
    const response = await api('/api/budget-variance/preview', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== varianceRequestVersion) return;
    varianceReport = data;
    varianceDirty = false;
    if (data.id) localStorage.setItem(`budget-variance-report:${workspace}`, data.id);
    $('variance-notes').value = data.notes ?? retainedNotes;
    varianceNotesDirty = $('variance-notes').value !== (data.notes ?? '');
    renderVariance(data);
    $('variance-save-status').textContent = '';
    if (varianceNotesDirty) await persistVarianceNotes();
    updateVarianceControls();
    notice();
  } catch (error) {
    if (version === varianceRequestVersion) {
      $('variance-save-status').textContent = '';
      notice(error.message);
    }
  } finally {
    if (version === varianceRequestVersion) updateVarianceControls();
  }
};
async function downloadVarianceReport(format) {
  if (!varianceReport?.id || varianceDirty) return;
  const owner = workspace, reportId = varianceReport.id;
  const button = $(`variance-export-${format}`);
  button.disabled = true;
  try {
    await persistVarianceNotes();
    if (owner !== workspace || varianceReport?.id !== reportId) return;
    const response = await api(`/api/budget-variance/${encodeURIComponent(reportId)}/export.${format}`);
    const blob = await response.blob();
    if (owner !== workspace || varianceReport?.id !== reportId) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `budget-variance.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    notice();
  } catch (error) { notice(error.message); }
  finally { if (owner === workspace && varianceReport?.id === reportId) updateVarianceControls(); }
}
$('variance-export-csv').onclick = () => downloadVarianceReport('csv');
$('variance-export-html').onclick = () => downloadVarianceReport('html');
function varianceStorageKey(owner = workspace) { return `budget-variance-report:${owner}`; }
async function restoreBudgetVariance() {
  const owner = workspace, reportId = localStorage.getItem(varianceStorageKey(owner));
  if (!reportId) return;
  try {
    const response = await api(`/api/budget-variance/${encodeURIComponent(reportId)}`);
    const data = await response.json();
    if (owner !== workspace || localStorage.getItem(varianceStorageKey(owner)) !== reportId) return;
    varianceReport = data;
    varianceDirty = false;
    varianceNotesDirty = false;
    $('variance-notes').value = data.notes || '';
    renderVariance(data);
    $('variance-save-status').textContent = '已恢复上次保存的报告';
    updateVarianceControls();
  } catch (error) {
    // Keep the saved ID if the service is temporarily unavailable; users can retry by reloading.
  }
}
const priorVarianceWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  priorVarianceWorkspaceSwitch();
  varianceRequestVersion += 1;
  varianceBudgetFile = null;
  varianceActualFile = null;
  varianceColumns = null;
  $('variance-budget-file').value = '';
  $('variance-actual-file').value = '';
  $('variance-budget-name').textContent = '尚未选择预算文件';
  $('variance-actual-name').textContent = '尚未选择实际支出文件';
  $('variance-mapping').hidden = true;
  $('variance-source-previews').replaceChildren();
  resetVarianceResult();
  restoreBudgetVariance();
};
restoreBudgetVariance();

let vbBaselineFile = null, vbCurrentFile = null, vbColumns = null, vbReport = null;
let vbDirty = true, vbCommentaryDirty = false, vbCommentaryEdited = false, vbVersion = 0, vbWaterfallUrl = null;
let vbSelectedSegment = null, vbSelectionVersion = 0;
const vbSelectIds = ['vb-baseline-metric', 'vb-baseline-group', 'vb-current-metric', 'vb-current-group'];
function vbHasSelectedRows() {
  return ['baseline', 'current'].some(period =>
    (vbReport?.source_rows?.[period] || []).some(row => String(row.group) === vbSelectedSegment));
}
function vbUpdateControls() {
  const ready = Boolean(vbColumns && vbBaselineFile && vbCurrentFile);
  $('vb-load-columns').disabled = !vbBaselineFile || !vbCurrentFile;
  $('vb-compare').disabled = !ready || vbSelectIds.some(id => !$(id).value);
  const current = Boolean(vbReport && !vbDirty);
  for (const format of ['md', 'html', 'csv']) $(`vb-export-${format}`).disabled = !current;
  $('vb-export-source-rows').disabled = !current || vbSelectedSegment === null;
  $('vb-export-selected-group-html').disabled = !current || vbSelectedSegment === null;
  $('vb-source-export-status').textContent = !current ? '请先生成简报，再选择分组导出。'
    : vbSelectedSegment === null ? '请选择要导出的分组。'
    : !vbHasSelectedRows() ? '所选分组没有来源行，导出的 HTML 会标明无匹配结果。'
    : 'HTML 包含简报总体指标、所选分组贡献及两期来源明细，可离线打开。';
  $('vb-save-commentary').disabled = !vbReport || !vbCommentaryDirty;
}
function vbMarkDirty(message = '字段或文件已修改，请重新生成简报。') {
  vbVersion += 1;
  vbDirty = true;
  if (vbReport) $('vb-status').textContent = message;
  vbUpdateControls();
}
function vbSuggestColumn(columns, pattern, avoid = []) {
  const match = columns.findIndex((column, index) => pattern.test(column) && !avoid.includes(index));
  return match >= 0 ? match : columns.findIndex((_, index) => !avoid.includes(index));
}
function vbFillSelect(id, columns, selected) {
  $(id).replaceChildren(...columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    option.selected = index === selected;
    return option;
  }));
}
function vbAppendPreview(host, label, columns, rows) {
  const section = document.createElement('section'); section.className = 'vb-preview';
  const wrap = document.createElement('div'); wrap.className = 'weekly-table-wrap';
  const table = document.createElement('table'), head = document.createElement('thead'), header = document.createElement('tr');
  columns.forEach(column => header.append(textNode('th', column)));
  head.append(header);
  const body = document.createElement('tbody');
  (rows || []).slice(0, 5).forEach(values => {
    const row = document.createElement('tr');
    columns.forEach((_, index) => row.append(textNode('td', String(values[index] ?? ''))));
    body.append(row);
  });
  table.append(head, body); wrap.append(table);
  section.append(textNode('strong', label), wrap); host.append(section);
}
function vbMapColumns(data) {
  vbColumns = data;
  for (const side of ['baseline', 'current']) {
    const columns = data.columns[side];
    const metric = vbSuggestColumn(columns, /revenue|sales|amount|value|kpi|metric|收入|销售|金额|营收|指标|数量/i);
    const group = vbSuggestColumn(columns, /region|product|team|category|segment|department|地区|区域|产品|团队|分类|部门/i, [metric]);
    vbFillSelect(`vb-${side}-metric`, columns, metric);
    vbFillSelect(`vb-${side}-group`, columns, group);
  }
  $('vb-mapping').hidden = false;
  const previews = $('vb-previews'); previews.replaceChildren();
  vbAppendPreview(previews, `${data.baseline_filename} · 基准期间`, data.columns.baseline, data.baseline_preview);
  vbAppendPreview(previews, `${data.current_filename} · 当前期间`, data.columns.current, data.current_preview);
  vbUpdateControls();
}
$('vb-baseline-file').onchange = event => {
  vbVersion += 1; vbBaselineFile = event.target.files[0] || null; vbColumns = null;
  $('vb-baseline-name').textContent = vbBaselineFile ? `${vbBaselineFile.name} · ${(vbBaselineFile.size / 1024).toFixed(1)} KiB` : '尚未选择基准期间文件';
  $('vb-mapping').hidden = true; $('vb-previews').replaceChildren(); vbMarkDirty();
};
$('vb-current-file').onchange = event => {
  vbVersion += 1; vbCurrentFile = event.target.files[0] || null; vbColumns = null;
  $('vb-current-name').textContent = vbCurrentFile ? `${vbCurrentFile.name} · ${(vbCurrentFile.size / 1024).toFixed(1)} KiB` : '尚未选择当前期间文件';
  $('vb-mapping').hidden = true; $('vb-previews').replaceChildren(); vbMarkDirty();
};
$('vb-load-columns').onclick = async () => {
  const version = ++vbVersion;
  if (!vbBaselineFile || !vbCurrentFile) return;
  if (vbBaselineFile.size > 1048576 || vbCurrentFile.size > 1048576) { notice('每个期间 CSV 文件不得超过 1 MiB。'); return; }
  $('vb-load-columns').disabled = true; $('vb-status').textContent = '正在读取两个期间的列名…';
  try {
    const form = new FormData(); form.append('baseline_file', vbBaselineFile); form.append('current_file', vbCurrentFile);
    const data = await (await api('/api/variance-brief/columns', {method: 'POST', body: form})).json();
    if (version !== vbVersion) return;
    vbMapColumns(data); $('vb-status').textContent = ''; notice();
  } catch (error) {
    if (version === vbVersion) { $('vb-status').textContent = ''; notice(error.message); }
  } finally { if (version === vbVersion) vbUpdateControls(); }
};
vbSelectIds.forEach(id => $(id).onchange = () => vbMarkDirty());
$('vb-aggregation').onchange = () => vbMarkDirty();
function vbValue(value) { return value === null || value === undefined || value === '' ? '—' : String(value); }
function vbDecimalEqual(left, right) {
  const parse = value => {
    const match = String(value ?? '').match(/^([+-]?)(\d+)(?:\.(\d+))?$/);
    if (!match) return null;
    return {negative: match[1] === '-', whole: match[2].replace(/^0+(?=\d)/, ''), fraction: (match[3] || '').replace(/0+$/, '')};
  };
  const a = parse(left), b = parse(right); if (!a || !b) return false;
  const scale = Math.max(a.fraction.length, b.fraction.length);
  const integer = value => BigInt(value.whole + value.fraction.padEnd(scale, '0')) * (value.negative ? -1n : 1n);
  return integer(a) === integer(b);
}
function vbRenderRanking(targetId, items, labelKey = 'segment') {
  const host = $(targetId); host.replaceChildren();
  (items || []).forEach(item => {
    const row = document.createElement('li'), button = document.createElement('button');
    button.append(textNode('span', String(item[labelKey] ?? item.group ?? '未命名分组')), textNode('strong', vbValue(item.contribution)));
    button.onclick = () => vbSelectSegment(item[labelKey] ?? item.group);
    row.append(button); host.append(row);
  });
  if (!items?.length) host.append(textNode('li', '没有此方向的分组贡献。'));
}
function vbRenderSourceRows(targetId, records, label) {
  const host = $(targetId); host.replaceChildren();
  if (!records.length) { host.append(textNode('p', `此期间没有“${label}”分组记录。`)); return; }
  const fields = [...new Set(records.flatMap(record => Object.keys(record.values || {})))];
  const wrap = document.createElement('div'), table = document.createElement('table');
  wrap.className = 'variance-table-wrap'; table.className = 'variance-table';
  const head = document.createElement('thead'), header = document.createElement('tr');
  ['CSV 行', '分组', '指标原值', ...fields].forEach(value => header.append(textNode('th', value)));
  head.append(header);
  const body = document.createElement('tbody');
  records.forEach(record => {
    const row = document.createElement('tr'), values = record.values || {};
    [record.row ?? '—', record.group ?? label, record.metric ?? '—', ...fields.map(field => values[field] ?? '')].forEach(value => row.append(textNode('td', String(value))));
    body.append(row);
  });
  table.append(head, body); wrap.append(table); host.append(wrap);
}
function vbSelectSegment(segment) {
  const name = String(segment ?? '');
  vbSelectionVersion += 1;
  vbSelectedSegment = name;
  $('vb-drilldown-title').textContent = `来源行明细 · ${name}`;
  const rows = vbReport?.source_rows || {};
  vbRenderSourceRows('vb-baseline-rows', (rows.baseline || []).filter(row => String(row.group) === name), name);
  vbRenderSourceRows('vb-current-rows', (rows.current || []).filter(row => String(row.group) === name), name);
  vbUpdateControls();
}
function vbRender(data) {
  vbSelectedSegment = null;
  const baseline = data.baseline || {}, current = data.current || {};
  const cards = [
    [`${baseline.source_name || '基准期间'} · KPI 合计`, baseline.total],
    [`${current.source_name || '当前期间'} · KPI 合计`, current.total],
    ['总变化', data.change],
    ['变化率', data.change_percent == null ? '—' : `${data.change_percent}%`],
    ['分组贡献合计', data.contribution_total],
  ];
  $('vb-totals').replaceChildren(...cards.map(([label, value]) => {
    const card = document.createElement('article'); card.append(textNode('span', label), textNode('strong', vbValue(value))); return card;
  }));
  const reconciled = vbDecimalEqual(data.contribution_total, data.change);
  $('vb-reconciliation').textContent = `分组贡献 ${vbValue(data.contribution_total)} ${reconciled ? '=' : '≠'} 总变化 ${vbValue(data.change)} · ${reconciled ? '贡献已完整对账' : '请检查映射与聚合设置'}`;
  if (data.waterfall_svg) {
    if (vbWaterfallUrl) URL.revokeObjectURL(vbWaterfallUrl);
    vbWaterfallUrl = URL.createObjectURL(new Blob([data.waterfall_svg], {type: 'image/svg+xml'}));
    $('vb-waterfall').src = vbWaterfallUrl; $('vb-waterfall').hidden = false; $('vb-chart-empty').hidden = true;
  } else { $('vb-waterfall').hidden = true; $('vb-chart-empty').hidden = false; }
  const segments = data.segments || [];
  const positives = data.positive_contributions || segments.filter(item => Number(item.contribution) > 0).sort((a,b) => Number(b.contribution) - Number(a.contribution));
  const negatives = data.negative_contributions || segments.filter(item => Number(item.contribution) < 0).sort((a,b) => Number(a.contribution) - Number(b.contribution));
  vbRenderRanking('vb-positive', positives); vbRenderRanking('vb-negative', negatives);
  const tbody = $('vb-segments'); tbody.replaceChildren();
  segments.forEach(item => {
    const row = document.createElement('tr'), drill = textNode('button', '查看来源行');
    drill.onclick = () => vbSelectSegment(item.segment ?? item.group);
    const baselineRows = Array.isArray(item.baseline_rows) ? item.baseline_rows.length : (item.baseline_rows ?? 0);
    const currentRows = Array.isArray(item.current_rows) ? item.current_rows.length : (item.current_rows ?? 0);
    [item.segment ?? item.group, vbValue(item.baseline_value), vbValue(item.current_value), vbValue(item.contribution), `${baselineRows} / ${currentRows}`].forEach(value => row.append(textNode('td', String(value))));
    const cell = document.createElement('td'); cell.append(drill); row.append(cell); tbody.append(row);
  });
  $('vb-commentary').value = data.commentary || '';
  vbCommentaryDirty = false;
  vbCommentaryEdited = Boolean(data.commentary_edited);
  $('vb-result').hidden = false;
  const first = segments[0]?.segment ?? segments[0]?.group;
  if (first !== undefined) vbSelectSegment(first);
  else { vbRenderSourceRows('vb-baseline-rows', [], ''); vbRenderSourceRows('vb-current-rows', [], ''); }
  vbUpdateControls();
}
async function vbPersistCommentary() {
  if (!vbReport?.id || !vbCommentaryDirty) return;
  const owner = workspace, reportId = vbReport.id, commentary = $('vb-commentary').value;
  $('vb-save-commentary').disabled = true; $('vb-save-status').textContent = '正在保存评论…';
  try {
    await api(`/api/variance-brief/${encodeURIComponent(reportId)}/commentary`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({commentary})
    });
    if (owner !== workspace || vbReport?.id !== reportId) return;
    vbReport.commentary = commentary; vbReport.commentary_edited = true; vbCommentaryEdited = true;
    vbCommentaryDirty = false; $('vb-save-status').textContent = '评论已保存';
  } catch (error) {
    if (owner !== workspace || vbReport?.id !== reportId) return;
    $('vb-save-status').textContent = '评论未保存'; throw error;
  } finally { if (owner === workspace && vbReport?.id === reportId) vbUpdateControls(); }
}
$('vb-commentary').oninput = () => {
  vbCommentaryDirty = true; vbCommentaryEdited = true; $('vb-save-status').textContent = '有未保存的评论'; vbUpdateControls();
};
$('vb-save-commentary').onclick = async () => { try { await vbPersistCommentary(); notice(); } catch (error) { notice(error.message); } };
$('vb-compare').onclick = async () => {
  if (!vbBaselineFile || !vbCurrentFile || !vbColumns) return;
  const version = ++vbVersion; $('vb-compare').disabled = true; $('vb-status').textContent = '正在汇总并对账分组贡献…';
  try {
    const form = new FormData();
    form.append('baseline_file', vbBaselineFile); form.append('current_file', vbCurrentFile);
    form.append('baseline_metric', $('vb-baseline-metric').value); form.append('baseline_group', $('vb-baseline-group').value);
    form.append('current_metric', $('vb-current-metric').value); form.append('current_group', $('vb-current-group').value);
    form.append('aggregation', $('vb-aggregation').value);
    form.append('commentary', vbCommentaryEdited ? $('vb-commentary').value : '');
    form.append('commentary_edited', String(vbCommentaryEdited));
    const data = await (await api('/api/variance-brief/compare', {method: 'POST', body: form})).json();
    if (version !== vbVersion) return;
    vbReport = data; vbDirty = false; vbCommentaryDirty = false; vbCommentaryEdited = Boolean(data.commentary_edited);
    localStorage.setItem(`variance-brief-report:${workspace}`, data.id);
    vbRender(data); $('vb-status').textContent = ''; $('vb-save-status').textContent = '评论随简报保存'; notice();
  } catch (error) { if (version === vbVersion) { $('vb-status').textContent = ''; notice(error.message); } }
  finally { if (version === vbVersion) vbUpdateControls(); }
};
async function vbDownload(format) {
  if (!vbReport?.id || vbDirty) return;
  const owner = workspace, reportId = vbReport.id;
  try {
    await vbPersistCommentary();
    if (owner !== workspace || vbReport?.id !== reportId) return;
    const response = await api(`/api/variance-brief/${encodeURIComponent(reportId)}/export.${format}`);
    const blob = await response.blob();
    if (owner !== workspace || vbReport?.id !== reportId) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `variance-brief.${format}`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notice();
  } catch (error) { notice(error.message); }
  finally { if (owner === workspace && vbReport?.id === reportId) vbUpdateControls(); }
}
for (const format of ['md', 'html', 'csv']) $(`vb-export-${format}`).onclick = () => vbDownload(format);
async function vbDownloadSourceRows(format = 'csv') {
  if (!vbReport?.id || vbDirty || vbSelectedSegment === null) return;
  if (format === 'html' && !vbHasSelectedRows()) { notice('当前筛选无结果，请选择其他分组后导出。'); return; }
  const owner = workspace, reportId = vbReport.id, segment = vbSelectedSegment;
  const version = vbVersion, selectionVersion = vbSelectionVersion;
  try {
    const response = await api(`/api/variance-brief/${encodeURIComponent(reportId)}/source-rows.${format}?group=${encodeURIComponent(segment)}`);
    const blob = await response.blob();
    if (owner !== workspace || vbReport?.id !== reportId || version !== vbVersion
        || selectionVersion !== vbSelectionVersion || segment !== vbSelectedSegment || vbDirty) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `差异简报来源行-${reportId.slice(0, 8)}.${format}`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notice();
  } catch (error) {
    if (owner === workspace && vbReport?.id === reportId && version === vbVersion
        && selectionVersion === vbSelectionVersion && segment === vbSelectedSegment) notice(error.message);
  }
  finally { if (owner === workspace && vbReport?.id === reportId) vbUpdateControls(); }
}
$('vb-export-source-rows').onclick = () => vbDownloadSourceRows('csv');
async function vbDownloadSelectedGroupHtml() {
  if (!vbReport?.id || vbDirty || vbSelectedSegment === null) return;
  const owner = workspace, reportId = vbReport.id, segment = vbSelectedSegment;
  const version = vbVersion, selectionVersion = vbSelectionVersion;
  const isCurrentSelection = () => owner === workspace && vbReport?.id === reportId
    && version === vbVersion && selectionVersion === vbSelectionVersion
    && segment === vbSelectedSegment && !vbDirty;
  try {
    await vbPersistCommentary();
    if (!isCurrentSelection()) return;
    const response = await api(`/api/variance-brief/${encodeURIComponent(reportId)}/export.html?group=${encodeURIComponent(segment)}`);
    const blob = await response.blob();
    if (!isCurrentSelection()) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `差异简报所选分组-${reportId.slice(0, 8)}.html`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notice();
  } catch (error) { if (isCurrentSelection()) notice(error.message); }
  finally { if (owner === workspace && vbReport?.id === reportId) vbUpdateControls(); }
}
$('vb-export-selected-group-html').onclick = vbDownloadSelectedGroupHtml;
async function vbRestoreReport() {
  const owner = workspace, reportId = localStorage.getItem(`variance-brief-report:${owner}`);
  if (!reportId) return;
  try {
    const data = await (await api(`/api/variance-brief/${encodeURIComponent(reportId)}`)).json();
    if (owner !== workspace || localStorage.getItem(`variance-brief-report:${owner}`) !== reportId) return;
    vbReport = data; vbDirty = false; vbCommentaryDirty = false; vbRender(data); $('vb-save-status').textContent = '已恢复上次保存的简报';
  } catch (error) { /* Keep the saved report ID so reload can retry when the service is available. */ }
}
const priorVarianceBriefWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  priorVarianceBriefWorkspaceSwitch(); vbVersion += 1; vbBaselineFile = null; vbCurrentFile = null; vbColumns = null; vbReport = null; vbSelectedSegment = null;
  $('vb-baseline-file').value = ''; $('vb-current-file').value = '';
  $('vb-baseline-name').textContent = '尚未选择基准期间文件'; $('vb-current-name').textContent = '尚未选择当前期间文件';
  $('vb-mapping').hidden = true; $('vb-previews').replaceChildren(); $('vb-result').hidden = true;
  vbDirty = true; vbCommentaryDirty = false; vbCommentaryEdited = false; vbUpdateControls(); vbRestoreReport();
};
vbRestoreReport();

let digestReportsVersion = 0, digestPreviewVersion = 0, digestPreviewTimer = null;
let digestSmtpEnabled = false, digestPreviewPayload = null, digestSending = false;
async function refreshDigestReports(preferredValue = "") {
  const version = ++digestReportsVersion, owner = workspace;
  const previousValue = preferredValue || $('digest-report').value;
  const response = await api('/api/email-digest/reports');
  const data = await response.json();
  if (version !== digestReportsVersion || owner !== workspace) return;
  digestSmtpEnabled = data.smtp_enabled;
  const placeholder = textNode('option', '选择已完成的报告');
  placeholder.value = '';
  const options = [placeholder, ...data.reports.map(report => {
    const option = textNode('option', `${report.title} · ${report.report_type === 'weekly_brief' ? '周度简报' : '报告'}`);
    option.value = `${report.report_type}:${report.id}`;
    return option;
  })];
  $('digest-report').replaceChildren(...options);
  $('digest-report').value = options.some(option => option.value === previousValue)
    ? previousValue
    : (data.reports.length ? options[1].value : '');
  $('digest-send').disabled = !digestSmtpEnabled;
  if (!digestSmtpEnabled) $('digest-status').textContent = '已生成预览后可下载 .eml；发送需配置 SMTP。';
  queueDigestPreview();
}
function digestPayload() {
  const [report_type, report_id] = $('digest-report').value.split(':', 2);
  const localSchedule = $('digest-scheduled').value;
  return {
    report_id,
    report_type,
    sections: ['summary', 'kpis', 'chart', 'sources', 'report_link'].filter(section => $(`digest-section-${section}`).checked),
    theme: $('digest-theme').value,
    recipients: $('digest-recipients').value.split(/[;,\n]/).map(value => value.trim()).filter(Boolean),
    scheduled_at: localSchedule ? new Date(localSchedule).toISOString() : null
  };
}
function setDigestActions(enabled) {
  $('digest-download').disabled = !enabled;
  $('digest-send').disabled = !enabled || !digestSmtpEnabled || digestSending;
}
function queueDigestPreview() {
  clearTimeout(digestPreviewTimer);
  digestPreviewVersion += 1;
  digestPreviewPayload = null;
  setDigestActions(false);
  const reportValue = $('digest-report').value;
  if (!reportValue) {
    digestPreviewVersion += 1;
    $('digest-html-preview').hidden = true;
    $('digest-text-preview').textContent = '选择已保存报告以生成预览。';
    $('digest-status').textContent = '选择已保存报告以生成预览。';
    return;
  }
  $('digest-status').textContent = '正在更新预览…';
  digestPreviewTimer = setTimeout(renderDigestPreview, 250);
}
async function renderDigestPreview() {
  const payload = digestPayload(), owner = workspace, version = ++digestPreviewVersion;
  try {
    const response = await api('/api/email-digest/preview', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await response.json();
    if (owner !== workspace || version !== digestPreviewVersion) return;
    $('digest-html-preview').srcdoc = data.html;
    $('digest-html-preview').hidden = false;
    $('digest-text-preview').textContent = data.text;
    $('digest-status').textContent = `${data.subject}${data.scheduled_at ? ` · 计划时间 ${new Date(data.scheduled_at).toLocaleString()}` : ''}`;
    digestPreviewPayload = payload;
    setDigestActions(true);
  } catch (error) {
    if (owner !== workspace || version !== digestPreviewVersion) return;
    $('digest-status').textContent = error.message;
    $('digest-html-preview').hidden = true;
    $('digest-text-preview').textContent = '预览生成失败。';
    setDigestActions(false);
  }
}
async function downloadDigestEml() {
  if (!digestPreviewPayload) return;
  const owner = workspace;
  try {
    const response = await api('/api/email-digest/eml', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(digestPreviewPayload)
    });
    const blob = await response.blob();
    if (owner !== workspace) return;
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url;
    link.download = 'report-digest.eml';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (owner === workspace) $('digest-status').textContent = error.message;
  }
}
async function sendDigestNow() {
  const payload = digestPreviewPayload;
  if (!payload || digestSending) return;
  const owner = workspace;
  digestSending = true;
  setDigestActions(Boolean(digestPreviewPayload));
  $('digest-status').textContent = '正在通过 SMTP 发送…';
  try {
    const response = await api('/api/email-digest/send', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await response.json();
    if (owner === workspace) $('digest-status').textContent = `已发送至 ${data.recipient_count} 位收件人。`;
  } catch (error) {
    if (owner === workspace) $('digest-status').textContent = error.message;
  } finally {
    digestSending = false;
    if (owner === workspace) setDigestActions(Boolean(digestPreviewPayload));
  }
}
$('digest-report').onchange = queueDigestPreview;
['digest-theme', 'digest-scheduled'].forEach(id => $(id).onchange = queueDigestPreview);
$('digest-recipients').oninput = queueDigestPreview;
['summary', 'kpis', 'chart', 'sources', 'report_link'].forEach(section => $(`digest-section-${section}`).onchange = queueDigestPreview);
$('digest-download').onclick = downloadDigestEml;
$('digest-send').onclick = sendDigestNow;
function setDigestPreviewWidth(mobile) {
  $('digest-html-preview').classList.toggle('digest-mobile-preview', mobile);
  $('digest-view-desktop').setAttribute('aria-pressed', String(!mobile));
  $('digest-view-mobile').setAttribute('aria-pressed', String(mobile));
}
$('digest-view-desktop').onclick = () => setDigestPreviewWidth(false);
$('digest-view-mobile').onclick = () => setDigestPreviewWidth(true);

let reportTemplates = [];
let templateSectionChoices = [];
let templateFieldDefinitions = [];
let selectedReportTemplate = null;
let editingReportTemplateId = null;
let activeTemplateSectionEditor = null;
let templatePreviewVersion = 0;
let templatePreviewTimer = null;

function setTemplateGalleryStatus(message = '') {
  $('template-gallery-status').textContent = message;
}

async function refreshReportTemplates() {
  const response = await api('/api/report-templates');
  reportTemplates = await response.json();
  const gallery = $('template-gallery');
  gallery.replaceChildren();
  if (!reportTemplates.length) {
    gallery.append(textNode('p', '还没有模板。打开一份已完成报告，选择“保存为模板”。', 'hint'));
    return;
  }
  reportTemplates.forEach(template => {
    const card = document.createElement('article');
    card.className = 'template-card';
    const heading = document.createElement('div');
    heading.className = 'template-card-heading';
    heading.append(textNode('h3', template.name));
    if (template.built_in) heading.append(textNode('span', '内置', 'template-built-in'));
    const details = textNode('p', `${(template.sections || []).length} 个章节 · ${(template.fields || []).length} 个填入字段`, 'template-card-meta');
    const fieldLabels = (template.fields || []).map(field => field.label).join('、');
    const fields = textNode('p', fieldLabels || '没有填入字段', 'template-card-fields');
    const actions = document.createElement('div');
    actions.className = 'template-card-actions';
    const create = textNode('button', '新建报告', 'button primary');
    create.type = 'button';
    create.onclick = () => openTemplateCreate(template.id);
    if (!template.built_in) {
      const edit = textNode('button', '编辑', 'button secondary');
      edit.type = 'button';
      edit.onclick = () => openTemplateEditDialog(template.id);
      actions.append(edit);
    }
    const exportButton = textNode('button', '导出 JSON', 'button secondary');
    exportButton.type = 'button';
    exportButton.onclick = () => exportReportTemplate(template.id, template.name);
    actions.append(create, exportButton);
    card.append(heading, details, fields, actions);
    gallery.append(card);
  });
}

function renderTemplateFields() {
  const list = $('template-field-list');
  list.replaceChildren();
  templateFieldDefinitions.forEach((field, index) => {
    const row = document.createElement('li');
    row.className = 'template-field-row';
    const summary = document.createElement('div');
    summary.append(textNode('strong', field.label), textNode('code', `{{field:${field.name}}}`));
    const typeLabel = field.type === 'date' ? '日期' : field.type === 'choice' ? `选项 · ${(field.choices || []).join('、')}` : '文本';
    summary.append(textNode('small', `${typeLabel} · ${field.required ? '必填' : '选填'}`));
    const controls = document.createElement('div');
    controls.className = 'template-field-controls';
    const insert = textNode('button', '插入标记', 'button secondary');
    insert.type = 'button';
    insert.onclick = () => insertTemplateToken(field.name);
    const remove = textNode('button', '移除');
    remove.type = 'button';
    remove.onclick = () => {
      templateFieldDefinitions.splice(index, 1);
      renderTemplateFields();
    };
    controls.append(insert, remove);
    row.append(summary, controls);
    list.append(row);
  });
}

function insertTemplateToken(name) {
  const editor = editingReportTemplateId
    ? (activeTemplateSectionEditor || $('template-edit-sections').querySelector('textarea'))
    : $('template-source-markdown');
  if (!editor) return;
  const token = `{{field:${name}}}`;
  const start = editor.selectionStart;
  const end = editor.selectionEnd;
  editor.setRangeText(token, start, end, 'end');
  editor.focus();
}

async function openTemplateSaveDialog() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const reportId = activeId;
  editingReportTemplateId = null;
  activeTemplateSectionEditor = null;
  $('template-save-heading').textContent = '保存为可复用模板';
  $('template-instructions').textContent = '模板仅保存选中的章节和填入字段，不复制原报告附件、客户数据或分析输出。定义字段后，可在 Markdown 中插入标记，相同标记可重复出现。';
  $('template-section-picker').hidden = false;
  $('template-edit-sections').hidden = true;
  $('template-source-label').hidden = false;
  $('template-save-status').textContent = '正在读取报告章节…';
  $('template-name').value = `${activeJob.title} 模板`;
  $('template-source-title').textContent = activeJob.title;
  $('template-source-markdown').value = $('report-markdown-editor').value || activeJob.markdown || '';
  templateFieldDefinitions = [];
  $('template-field-name').value = '';
  $('template-field-label').value = '';
  $('template-field-options').value = '';
  $('template-field-type').value = 'text';
  $('template-field-required').checked = true;
  $('template-field-options-wrap').hidden = true;
  renderTemplateFields();
  $('template-section-list').replaceChildren();
  $('template-save-submit').disabled = true;
  $('template-save-dialog').showModal();
  try {
    const result = await (await api(`/api/jobs/${encodeURIComponent(reportId)}/template-sections`)).json();
    if (activeId !== reportId || activeJob?.id !== reportId) return;
    templateSectionChoices = Array.isArray(result) ? result : result.sections || [];
    if (!templateSectionChoices.length) {
      $('template-section-list').append(textNode('p', '这份报告没有可选章节。', 'hint'));
    } else {
      templateSectionChoices.forEach(section => {
        const label = document.createElement('label');
        label.className = 'template-section-option';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = false;
        checkbox.value = section.id;
        const title = document.createElement('span');
        title.textContent = section.title;
        label.append(checkbox, title);
        $('template-section-list').append(label);
      });
    }
    $('template-save-status').textContent = '';
    $('template-save-submit').disabled = !templateSectionChoices.length;
  } catch (error) {
    $('template-save-status').textContent = error.message;
  }
}

function addTemplateField() {
  const name = $('template-field-name').value.trim();
  const label = $('template-field-label').value.trim() || name;
  const type = $('template-field-type').value;
  const required = $('template-field-required').checked;
  if (!/^[a-z][a-z0-9_]{0,39}$/.test(name)) throw new Error('字段名称需以小写字母开头，只能包含小写字母、数字和下划线，最多 40 个字符。');
  if (!label) throw new Error('请填写表单标签。');
  if (templateFieldDefinitions.some(field => field.name === name)) throw new Error('字段名称不能重复。');
  const choices = type === 'choice' ? $('template-field-options').value.split(',').map(value => value.trim()).filter(Boolean) : [];
  if (type === 'choice' && choices.length < 2) throw new Error('选项字段至少需要两个选项。');
  templateFieldDefinitions.push({name, label, type, required, ...(type === 'choice' ? {choices} : {})});
  $('template-field-name').value = '';
  $('template-field-label').value = '';
  $('template-field-options').value = '';
  renderTemplateFields();
}

async function saveReportTemplate() {
  const name = $('template-name').value.trim();
  if (!name) throw new Error('请填写模板名称。');
  let method = 'POST';
  let path = '/api/report-templates';
  let body;
  if (editingReportTemplateId) {
    const sections = [...$('template-edit-sections').querySelectorAll('.template-edit-section')].map(section => ({
      id: section.dataset.sectionId,
      title: section.querySelector('.template-edit-section-title').value.trim(),
      markdown: section.querySelector('textarea').value,
    }));
    if (!sections.length) throw new Error('模板至少需要一个章节。');
    if (sections.some(section => !section.title)) throw new Error('请为每个章节填写标题。');
    const contents = sections.map(section => section.markdown).join('\n');
    const missingTokens = templateFieldDefinitions.filter(field => !contents.includes(`{{field:${field.name}}}`));
    if (missingTokens.length) throw new Error(`请在章节中插入字段标记：${missingTokens.map(field => `{{field:${field.name}}}`).join('、')}`);
    method = 'PUT';
    path = `/api/report-templates/${encodeURIComponent(editingReportTemplateId)}`;
    body = {version: 1, name, sections, fields: templateFieldDefinitions};
  } else {
    const selectedSections = [...$('template-section-list').querySelectorAll('input:checked')].map(input => input.value);
    const markdown = $('template-source-markdown').value;
    if (!selectedSections.length) throw new Error('至少选择一个章节。');
    const missingTokens = templateFieldDefinitions.filter(field => !markdown.includes(`{{field:${field.name}}}`));
    if (missingTokens.length) throw new Error(`请在 Markdown 中插入字段标记：${missingTokens.map(field => `{{field:${field.name}}}`).join('、')}`);
    body = {name, report_id: activeId, markdown, sections: selectedSections, fields: templateFieldDefinitions};
  }
  $('template-save-submit').disabled = true;
  $('template-save-status').textContent = '正在保存模板…';
  try {
    await api(path, {
      method,
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    $('template-save-dialog').close();
    editingReportTemplateId = null;
    setTemplateGalleryStatus('模板已保存。');
    await refreshReportTemplates();
  } finally {
    $('template-save-submit').disabled = false;
  }
}

async function openTemplateEditDialog(templateId) {
  editingReportTemplateId = null;
  activeTemplateSectionEditor = null;
  $('template-save-submit').disabled = true;
  $('template-save-status').textContent = '正在读取模板…';
  $('template-save-dialog').showModal();
  try {
    const template = await (await api(`/api/report-templates/${encodeURIComponent(templateId)}`)).json();
    if (template.built_in) throw new Error('内置模板不能直接修改。');
    editingReportTemplateId = template.id;
    activeTemplateSectionEditor = null;
    $('template-save-heading').textContent = '编辑报告模板';
    $('template-source-title').textContent = template.name;
    $('template-name').value = template.name;
    $('template-instructions').textContent = '调整字段和章节内容。填入报告已经保存为独立副本，模板后续改动不会覆盖它。';
    $('template-section-picker').hidden = true;
    $('template-source-label').hidden = true;
    const sectionList = $('template-edit-sections');
    sectionList.replaceChildren();
    sectionList.hidden = false;
    template.sections.forEach(section => {
      const item = document.createElement('section');
      item.className = 'template-edit-section';
      item.dataset.sectionId = section.id;
      const title = document.createElement('label');
      title.append(textNode('span', '章节标题'));
      const titleInput = document.createElement('input');
      titleInput.className = 'template-edit-section-title';
      titleInput.value = section.title;
      title.append(titleInput);
      const content = document.createElement('label');
      content.append(textNode('span', '章节内容'));
      const textarea = document.createElement('textarea');
      textarea.rows = 8;
      textarea.spellcheck = false;
      textarea.value = section.markdown;
      textarea.onfocus = () => { activeTemplateSectionEditor = textarea; };
      content.append(textarea);
      item.append(title, content);
      sectionList.append(item);
    });
    templateFieldDefinitions = template.fields.map(field => ({...field, choices: [...(field.choices || [])]}));
    renderTemplateFields();
    $('template-save-submit').disabled = false;
    $('template-save-status').textContent = '';
  } catch (error) {
    $('template-save-status').textContent = error.message;
  }
}

function fieldValues(template) {
  return Object.fromEntries((template.fields || []).map(field => [field.name, $(`template-value-${field.name}`)?.value || '']));
}

function missingTemplateFields(template, values) {
  return (template.fields || []).filter(field => field.required && !String(values[field.name] || '').trim());
}

function renderTemplateValueFields(template) {
  const container = $('template-value-fields');
  container.replaceChildren();
  (template.fields || []).forEach(field => {
    const label = document.createElement('label');
    label.className = 'template-value-field';
    label.append(textNode('span', `${field.label}${field.required ? ' · 必填' : ''}`));
    let input;
    if (field.type === 'choice') {
      input = document.createElement('select');
      const placeholder = textNode('option', '选择一项');
      placeholder.value = '';
      input.append(placeholder);
      (field.choices || field.options || []).forEach(choice => {
        const option = textNode('option', choice);
        option.value = choice;
        input.append(option);
      });
    } else {
      input = document.createElement('input');
      input.type = field.type === 'date' ? 'date' : 'text';
      if (field.type !== 'date') input.maxLength = 500;
    }
    input.value = field.default || '';
    input.id = `template-value-${field.name}`;
    input.dataset.field = field.name;
    input.required = Boolean(field.required);
    label.append(input);
    container.append(label);
  });
}

async function updateTemplatePreview() {
  const template = selectedReportTemplate;
  if (!template) return;
  const version = ++templatePreviewVersion;
  const owner = workspace;
  const values = fieldValues(template);
  const locallyMissing = missingTemplateFields(template, values);
  $('template-create-submit').disabled = true;
  $('template-preview-state').textContent = locallyMissing.length
    ? `需要填写：${locallyMissing.map(field => field.label).join('、')}`
    : '正在更新';
  try {
    const response = await api(`/api/report-templates/${encodeURIComponent(template.id)}/preview`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({values}),
    });
    const preview = await response.json();
    if (owner !== workspace || version !== templatePreviewVersion || selectedReportTemplate?.id !== template.id) return;
    $('template-preview-markdown').textContent = preview.markdown || '';
    const missing = Array.isArray(preview.missing) ? preview.missing : locallyMissing.map(field => field.name);
    const missingLabels = missing.map(field => {
      if (typeof field === 'string') return field;
      return field.label || field.name || String(field);
    });
    const hasMissing = missingLabels.length || locallyMissing.length;
    $('template-preview-state').textContent = hasMissing
      ? `需要填写：${locallyMissing.map(field => field.label).join('、') || missingLabels.join('、')}`
      : '所有必填字段已填写';
    $('template-create-submit').disabled = Boolean(hasMissing);
  } catch (error) {
    if (owner === workspace && version === templatePreviewVersion) {
      $('template-preview-state').textContent = error.message;
      $('template-create-submit').disabled = true;
    }
  }
}

async function openTemplateCreate(templateId) {
  $('template-create-status').textContent = '';
  $('template-preview-markdown').textContent = '';
  $('template-create-submit').disabled = true;
  $('template-create-dialog').showModal();
  try {
    selectedReportTemplate = await (await api(`/api/report-templates/${encodeURIComponent(templateId)}`)).json();
    $('template-create-heading').textContent = `新建自「${selectedReportTemplate.name}」`;
    $('template-create-description').textContent = `${selectedReportTemplate.sections.length} 个章节 · ${(selectedReportTemplate.fields || []).length} 个填入字段`;
    $('template-report-title').value = selectedReportTemplate.name;
    renderTemplateValueFields(selectedReportTemplate);
    await updateTemplatePreview();
  } catch (error) {
    $('template-create-status').textContent = error.message;
  }
}

function queueTemplatePreview() {
  clearTimeout(templatePreviewTimer);
  templatePreviewTimer = setTimeout(() => updateTemplatePreview(), 180);
}

async function createReportFromTemplate() {
  const template = selectedReportTemplate;
  if (!template) return;
  const values = fieldValues(template);
  const missing = missingTemplateFields(template, values);
  const title = $('template-report-title').value.trim();
  if (!title) throw new Error('请填写报告标题。');
  if (missing.length) throw new Error(`请填写必填字段：${missing.map(field => field.label).join('、')}`);
  $('template-create-submit').disabled = true;
  $('template-create-status').textContent = '正在创建独立报告…';
  try {
    const response = await api(`/api/report-templates/${encodeURIComponent(template.id)}/reports`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({title, values}),
    });
    const report = await response.json();
    $('template-create-dialog').close();
    selectedReportTemplate = null;
    await selectJob(report.id);
    location.hash = '#editor';
  } catch (error) {
    $('template-create-status').textContent = error.message;
    $('template-create-submit').disabled = false;
  }
}

async function exportReportTemplate(id, name) {
  try {
    const response = await api(`/api/report-templates/${encodeURIComponent(id)}/export`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${name.replace(/[^\p{L}\p{N}_-]+/gu, '-') || 'report-template'}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    setTemplateGalleryStatus(error.message);
  }
}

$('template-refresh').onclick = () => refreshReportTemplates().catch(error => setTemplateGalleryStatus(error.message));
$('template-import-file').onchange = async event => {
  const file = event.target.files[0];
  event.target.value = '';
  if (!file) return;
  try {
    const template = JSON.parse(await file.text());
    await api('/api/report-templates/import', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({template}),
    });
    setTemplateGalleryStatus('模板已导入。');
    await refreshReportTemplates();
  } catch (error) {
    setTemplateGalleryStatus(error instanceof SyntaxError ? '所选文件不是有效的 JSON。' : error.message);
  }
};
$('save-report-template').onclick = () => openTemplateSaveDialog().catch(error => $('template-save-status').textContent = error.message);
$('template-add-field').onclick = () => {
  try { addTemplateField(); }
  catch (error) { $('template-save-status').textContent = error.message; }
};
$('template-field-type').onchange = () => { $('template-field-options-wrap').hidden = $('template-field-type').value !== 'choice'; };
$('template-save-submit').onclick = () => saveReportTemplate().catch(error => $('template-save-status').textContent = error.message);
$('template-save-cancel').onclick = () => $('template-save-dialog').close();
$('template-create-cancel').onclick = () => { selectedReportTemplate = null; $('template-create-dialog').close(); };
$('template-create-submit').onclick = () => createReportFromTemplate();
$('template-value-fields').oninput = queueTemplatePreview;
$('template-value-fields').onchange = queueTemplatePreview;
$('template-report-title').oninput = () => { if (selectedReportTemplate) $('template-create-submit').disabled = missingTemplateFields(selectedReportTemplate, fieldValues(selectedReportTemplate)).length > 0 || !$('template-report-title').value.trim(); };
$('report-markdown-editor').oninput = () => {
  refreshReportChecklistSections();
  refreshReportEditorDirty();
  refreshReviewCommentAnchors();
  scheduleChapterReorderRefresh();
};
$('insert-report-source-citation').onclick = insertReportSourceCitation;
for (const eventName of ['click', 'keyup', 'mouseup', 'select', 'blur']) {
  $('report-markdown-editor').addEventListener(eventName, () => {
    const editor = $('report-markdown-editor');
    reportMarkdownSelection = {start: editor.selectionStart, end: editor.selectionEnd};
  });
}
function saveSelectedTextAsReusableBlock() {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') {
    $('reusable-block-status').textContent = '请先打开一份已完成报告，再收藏选中文字。';
    return;
  }
  const editor = $('report-markdown-editor');
  const start = editor.selectionStart, end = editor.selectionEnd;
  if (start === end) {
    $('reusable-block-status').textContent = '请先在报告正文中选中要收藏的文字。';
    return;
  }
  openReusableBlockForm(null, editor.value.slice(start, end));
}
$('reusable-block-new').onclick = () => openReusableBlockForm();
$('reusable-block-save-selection').onclick = saveSelectedTextAsReusableBlock;
$('reusable-block-editor-save-selection').onclick = saveSelectedTextAsReusableBlock;
$('reusable-block-form').onsubmit = event => { event.preventDefault(); saveReusableBlock(); };
$('reusable-block-form-cancel').onclick = () => {
  $('reusable-block-form').hidden = true;
  $('reusable-block-form').reset();
  $('reusable-block-category').value = '通用';
  reusableBlocksEditingId = null;
  reusableBlocksFormBaseline = null;
  $('reusable-block-status').textContent = '';
};
$('reusable-block-search').oninput = () => {
  clearTimeout(reusableBlocksSearchTimer);
  reusableBlocksSearchTimer = setTimeout(() => refreshReusableBlocks(), 220);
};
$('citation-check-draft').onclick = () => runCitationCheck({useDraft: true});
$('citation-check-close').onclick = () => clearCitationCheck();
$('citation-check-continue').onclick = async () => {
  const pending = citationPendingAction;
  if (!pending || typeof pending.action !== 'function') return;
  if (citationCheckMarkdown !== (activeJob?.markdown || '')) {
    await runCitationCheck({useDraft: false, pendingAction: pending});
    return;
  }
  citationPendingAction = null;
  $('citation-check-continue').disabled = true;
  $('citation-check-next-step').textContent = `正在${pending.label}…`;
  try { await pending.action(); }
  finally {
    $('citation-check-continue').disabled = false;
    $('citation-check-continue').hidden = true;
  }
};
$('report-checklist-add').onclick = addReportChecklistItem;
$('report-checklist-item').onkeydown = event => {
  if (event.key === 'Enter') {
    event.preventDefault();
    addReportChecklistItem();
  }
};
$('report-checklist-filter').onchange = renderReportChecklists;
$('report-version-left').onchange = $('report-version-right').onchange = () => {
  reportCompareRequest++;
  normalizeReportVersionPair();
  updateReportVersionControls();
  $('report-version-results').replaceChildren();
  if (reportVersions.length >= 2) $('report-version-status').textContent = '已更改所选版本，请重新比较。';
  updateReportVersionSections();
};
$('report-version-docx-version').onchange = updateReportVersionControls;
$('report-version-section').onchange = () => {
  reportCompareRequest++;
  updateReportVersionControls();
  $('report-version-results').replaceChildren();
  if ($('report-version-section').value) $('report-version-status').textContent = '已更改所选章节，请重新比较。';
};
$('report-version-changes-only').onchange = () => {
  if (reportVersions.length >= 2 && $('report-version-left').value && $('report-version-right').value && $('report-version-left').value !== $('report-version-right').value) {
    compareReportVersions();
  }
};
$('report-version-compare-button').onclick = compareReportVersions;
$('report-version-history-restore').onclick = restoreSelectedReportVersion;
$('report-version-compare-section-button').onclick = compareSelectedReportSection;
$('report-version-editor').onclick = returnToReportEditor;
$('report-version-edit-newer').onclick = editNewerReportVersion;
$('report-version-export').onclick = downloadReportVersionChanges;
$('report-version-export-md').onclick = downloadReportVersionSummary;
$('report-version-export-docx').onclick = downloadReportVersionDocx;
$('report-image-file').onchange = async event => {
  const file = event.target.files?.[0];
  if (!file || !activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const id = activeId, owner = workspace, editor = $('report-markdown-editor');
  try {
    $('report-editor-status').textContent = '正在上传图片…';
    const form = new FormData();
    form.append('file', file);
    const result = await (await api(`/api/jobs/${encodeURIComponent(id)}/resources`, {method: 'POST', body: form})).json();
    if (owner !== workspace || activeId !== id) return;
    const focused = document.activeElement === editor;
    const start = focused ? editor.selectionStart : editor.value.length;
    const end = focused ? editor.selectionEnd : editor.value.length;
    const prefix = start > 0 && editor.value[start - 1] !== '\n' ? '\n\n' : '';
    const suffix = end < editor.value.length && editor.value[end] !== '\n' ? '\n\n' : '';
    editor.setRangeText(`${prefix}${result.markdown}${suffix}`, start, end, 'end');
    refreshReportEditorDirty();
    $('report-editor-status').textContent = '图片已插入，保存报告后生效。';
  } catch (error) {
    if (owner === workspace && activeId === id) $('report-editor-status').textContent = error.message;
  } finally {
    event.target.value = '';
  }
};
$('save-report-edits').onclick = async () => {
  if (!activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const id = activeId, owner = workspace;
  $('save-report-edits').disabled = true;
  $('report-editor-status').textContent = '正在保存…';
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(id)}`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title: activeJob.title, markdown: $('report-markdown-editor').value, chart_blocks: reportChartBlocks, section_checklists: reportSectionChecklists, version_name: $('report-version-name').value.trim()}),
    });
    const updated = await response.json();
    if (owner !== workspace || activeId !== id) return;
    reportEditorDirty = false;
    renderJob(updated);
    loadReportTables(id, true);
    loadReportOutline(id, true);
    refreshReviewCommentAnchors();
    $('report-editor-status').textContent = '报告已保存。';
    $('preview').src = `/api/jobs/${encodeURIComponent(id)}/preview?workspace=${encodeURIComponent(workspace)}${includeTocQuery('&')}&revision=${Date.now()}`;
    $('report-version-name').value = '';
    $('report-version-left').value = '';
    $('report-version-right').value = '';
    await loadReportVersions(id, true, true);
    if (owner === workspace && activeId === id && reportVersions.length >= 2) await compareReportVersions();
    refreshHistory().catch(error => notice(error.message));
  } catch (error) {
    if (owner === workspace && activeId === id) $('report-editor-status').textContent = error.message;
  } finally {
    if (owner === workspace && activeId === id) $('save-report-edits').disabled = false;
  }
};
refreshReportTemplates().catch(error => setTemplateGalleryStatus(error.message));

function updateReportBrandKitActions() {
  const done = activeJob?.id === activeId && activeJob.status === 'completed';
  $('report-brand-kit-apply').disabled = !done || !$('report-brand-kit-select').value;
  $('report-brand-kit-save').disabled = !done || !reportBrandDirty;
}

$('brand-kit-form').addEventListener('submit', event => event.preventDefault());
$('brand-kit-refresh').onclick = () => refreshBrandKits().catch(error => $('brand-kit-status').textContent = error.message);
$('brand-kit-saved-select').onchange = () => {
  showBrandKitInForm(brandKits.find(kit => kit.id === $('brand-kit-saved-select').value) || null);
};
$('brand-kit-save-new').onclick = () => saveBrandKit(false);
$('brand-kit-save').onclick = () => saveBrandKit(true);
$('brand-kit-delete').onclick = deleteBrandKit;
$('brand-kit-preview-button').onclick = previewBrandKit;
$('brand-kit-logo-file').onchange = async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  const owner = workspace;
  try {
    brandKitLogoDataUrl = await readBrandKitImage(file);
    if (owner !== workspace) return;
    $('brand-kit-logo-name').textContent = file.name;
    $('brand-kit-status').textContent = '标识图片已加载，请保存样式以应用。';
  } catch (error) {
    if (owner === workspace) $('brand-kit-status').textContent = error.message;
  } finally {
    event.target.value = '';
  }
};
$('brand-kit-logo-clear').onclick = () => {
  brandKitLogoDataUrl = '';
  $('brand-kit-logo-name').textContent = '未选择图片';
  $('brand-kit-logo-file').value = '';
  $('brand-kit-status').textContent = '标识图片已移除，请保存样式以应用。';
};
$('brand-kit-name').oninput = () => {
  $('brand-kit-save-new').disabled = !$('brand-kit-name').value.trim();
};
$('report-brand-kit-select').onchange = () => {
  reportBrandSelectionDirty = ($('report-brand-kit-select').value || '') !== (activeJob?.brand_kit?.id || '');
  $('report-brand-kit-status').textContent = reportBrandSelectionDirty ? '已选择团队样式，请套用后保存' : '';
  updateReportBrandKitActions();
};
for (const id of [
  'report-brand-cover-title', 'report-brand-cover-subtitle', 'report-brand-cover-text',
  'report-brand-logo-text', 'report-brand-footer-text', 'report-brand-primary-color', 'report-brand-accent-color',
]) {
  $(id).addEventListener('input', markReportBrandDirty);
  $(id).addEventListener('change', markReportBrandDirty);
}
$('report-brand-logo-file').onchange = async event => {
  const file = event.target.files?.[0];
  if (!file || !activeJob || activeJob.id !== activeId || activeJob.status !== 'completed') return;
  const id = activeId, owner = workspace;
  try {
    reportBrandLogoDataUrl = await readBrandKitImage(file);
    if (owner !== workspace || activeId !== id) return;
    $('report-brand-logo-name').textContent = file.name;
    markReportBrandDirty();
  } catch (error) {
    if (owner === workspace && activeId === id) $('report-brand-kit-status').textContent = error.message;
  } finally {
    event.target.value = '';
  }
};
$('report-brand-logo-clear').onclick = () => {
  reportBrandLogoDataUrl = '';
  $('report-brand-logo-name').textContent = '未选择图片';
  $('report-brand-logo-file').value = '';
  markReportBrandDirty();
};
$('report-brand-kit-apply').onclick = applyBrandKitToReport;
$('report-brand-kit-save').onclick = saveReportBrandKit;
const priorBrandKitWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  priorBrandKitWorkspaceSwitch();
  showBrandKitInForm(null);
  refreshBrandKits().catch(error => $('brand-kit-status').textContent = error.message);
};
refreshBrandKits();
refreshReusableBlocks().catch(error => $('reusable-block-status').textContent = error.message);
const priorReusableBlocksWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  const previousWorkspace = workspace;
  if (reusableBlocksFormIsDirty() && !window.confirm('常用片段有未保存的修改。切换工作区会放弃这些修改，是否继续？')) return;
  priorReusableBlocksWorkspaceSwitch();
  if (workspace === previousWorkspace) return;
  reusableBlocksRequest++;
  reusableBlocksWorkspace = null;
  reusableBlocks = [];
  reusableBlocksEditingId = null;
  $('reusable-block-search').value = '';
  $('reusable-block-form').hidden = true;
  reusableBlocksFormBaseline = null;
  $('reusable-block-form-save').disabled = false;
  $('reusable-block-list').replaceChildren();
  $('reusable-block-status').textContent = '常用片段按工作区分别保存。';
  refreshReusableBlocks().catch(error => $('reusable-block-status').textContent = error.message);
};

let periodPreviousFile = null;
let periodCurrentFile = null;
let periodColumns = null;
let periodResult = null;
let periodVersion = 0;

function periodUpdateControls() {
  $('period-load-columns').disabled = !periodPreviousFile || !periodCurrentFile;
  const fieldsReady = Boolean(periodColumns && periodPreviousFile && periodCurrentFile);
  $('period-compare').disabled = !fieldsReady || [
    'period-previous-key', 'period-previous-value', 'period-current-key', 'period-current-value',
  ].some(id => !$(id).value);
  $('period-export-md').disabled = !periodResult || typeof periodResult.markdown !== 'string';
  $('period-export-csv').disabled = !periodResult || typeof periodResult.csv !== 'string';
}

function periodSetStatus(message, isError = false) {
  const status = $('period-status');
  status.textContent = message;
  status.dataset.error = isError ? 'true' : 'false';
}

function periodClearResult() {
  periodResult = null;
  $('period-result').hidden = true;
  $('period-markdown-preview').textContent = '';
  const openButton = $('period-open-report');
  openButton.hidden = true;
  openButton.title = '';
  const previewLink = $('period-preview-report');
  previewLink.hidden = true;
  previewLink.removeAttribute('href');
  previewLink.title = '';
  periodUpdateControls();
}

function periodInvalidate(message = '') {
  periodVersion += 1;
  const hadResult = Boolean(periodResult);
  periodClearResult();
  periodSetStatus(message || (hadResult ? '文件或字段已修改，请重新生成对比。' : ''));
}

function periodFillSelect(id, columns, selectedIndex) {
  const select = $(id);
  select.replaceChildren(...columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    option.selected = index === selectedIndex;
    return option;
  }));
}

function periodSuggestedIndex(columns, pattern, excludedIndex = -1) {
  const match = columns.findIndex((column, index) => index !== excludedIndex && pattern.test(column));
  if (match >= 0) return match;
  return columns.findIndex((_, index) => index !== excludedIndex);
}

function periodColumnNames(data, side) {
  const columns = data?.columns?.[side];
  if (!Array.isArray(columns)) throw new Error('服务器未返回有效的列名。');
  return columns.map(column => {
    if (typeof column === 'string') return column;
    return String(column?.name ?? column?.column ?? column?.label ?? '');
  });
}

function periodMapColumns(data) {
  periodColumns = data.columns;
  for (const side of ['previous', 'current']) {
    const columns = periodColumnNames(data, side);
    if (columns.length === 0) throw new Error('有文件没有可用的列名，请检查 CSV 表头。');
    const keyPattern = /(^|\b)(id|key|code|sku|name|date)(\b|$)|编号|编码|名称|日期|地区|产品/i;
    const valuePattern = /amount|value|sales|revenue|total|count|metric|金额|数值|销售|收入|数量|总计/i;
    const keyIndex = periodSuggestedIndex(columns, keyPattern);
    const valueIndex = periodSuggestedIndex(columns, valuePattern, keyIndex);
    periodFillSelect(`period-${side}-key`, columns, keyIndex < 0 ? 0 : keyIndex);
    periodFillSelect(`period-${side}-value`, columns, valueIndex < 0 ? Math.min(1, columns.length - 1) : valueIndex);
  }
  $('period-mapping').hidden = false;
  periodUpdateControls();
}

function periodFileLabel(file) {
  return file ? `${file.name} · ${(file.size / 1024).toFixed(1)} KiB` : null;
}

function periodDownload(format) {
  if (!periodResult) return;
  const content = periodResult[format === 'md' ? 'markdown' : 'csv'];
  if (typeof content !== 'string') {
    periodSetStatus(`服务器没有返回 ${format.toUpperCase()} 文件内容。`, true);
    return;
  }
  const extension = format === 'md' ? 'md' : 'csv';
  const mimeType = format === 'md' ? 'text/markdown;charset=utf-8' : 'text/csv;charset=utf-8';
  const url = URL.createObjectURL(new Blob([content], {type: mimeType}));
  const link = document.createElement('a');
  link.href = url;
  link.download = `期间对比.${extension}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  periodSetStatus(`${extension.toUpperCase()} 文件已下载。`);
}

$('period-previous-file').onchange = event => {
  periodPreviousFile = event.target.files?.[0] || null;
  $('period-previous-name').textContent = periodFileLabel(periodPreviousFile) || '尚未选择上一期间文件';
  periodColumns = null;
  $('period-mapping').hidden = true;
  periodInvalidate();
  periodUpdateControls();
};
$('period-current-file').onchange = event => {
  periodCurrentFile = event.target.files?.[0] || null;
  $('period-current-name').textContent = periodFileLabel(periodCurrentFile) || '尚未选择当前期间文件';
  periodColumns = null;
  $('period-mapping').hidden = true;
  periodInvalidate();
  periodUpdateControls();
};
$('period-load-columns').onclick = async () => {
  if (!periodPreviousFile || !periodCurrentFile) return;
  const version = ++periodVersion;
  const owner = workspace;
  const form = new FormData();
  form.append('previous_file', periodPreviousFile);
  form.append('current_file', periodCurrentFile);
  periodColumns = null;
  $('period-mapping').hidden = true;
  periodClearResult();
  periodSetStatus('正在读取两份 CSV 的列名…');
  periodUpdateControls();
  try {
    const response = await api('/api/period-comparison/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== periodVersion || owner !== workspace) return;
    periodMapColumns(data);
    periodSetStatus('已读取列名，请分别选择每份文件的键列和数值列。');
  } catch (error) {
    if (version === periodVersion && owner === workspace) periodSetStatus(error.message, true);
  } finally {
    if (version === periodVersion && owner === workspace) periodUpdateControls();
  }
};
for (const id of ['period-previous-key', 'period-previous-value', 'period-current-key', 'period-current-value']) {
  $(id).onchange = () => {
    periodInvalidate();
    periodUpdateControls();
  };
}
$('period-title').oninput = () => periodInvalidate();
$('period-compare').onclick = async () => {
  if (!periodPreviousFile || !periodCurrentFile || !periodColumns) return;
  const version = ++periodVersion;
  const owner = workspace;
  const form = new FormData();
  form.append('previous_file', periodPreviousFile);
  form.append('current_file', periodCurrentFile);
  form.append('previous_key_column', $('period-previous-key').value);
  form.append('previous_value_column', $('period-previous-value').value);
  form.append('current_key_column', $('period-current-key').value);
  form.append('current_value_column', $('period-current-value').value);
  form.append('title', $('period-title').value.trim());
  periodClearResult();
  periodSetStatus('正在生成期间对比并保存报告…');
  periodUpdateControls();
  try {
    const response = await api('/api/period-comparison/compare', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== periodVersion || owner !== workspace) return;
    if (typeof data.markdown !== 'string') throw new Error('服务器未返回 Markdown 对比内容。');
    const reportId = String(data.report_id || '');
    if (!reportId) throw new Error('对比结果已生成，但服务器未返回已保存报告编号。');
    periodResult = data;
    $('period-markdown-preview').textContent = data.markdown;
    const reportTitle = String(data.title || '期间 CSV 对比报告');
    const openButton = $('period-open-report');
    openButton.hidden = false;
    openButton.title = reportTitle;
    const previewLink = $('period-preview-report');
    previewLink.href = `/api/jobs/${encodeURIComponent(reportId)}/preview?workspace=${encodeURIComponent(owner)}`;
    previewLink.hidden = false;
    previewLink.title = reportTitle;
    $('period-result').hidden = false;
    periodSetStatus('期间对比已生成，报告已保存到当前工作区。');
  } catch (error) {
    if (version === periodVersion && owner === workspace) periodSetStatus(error.message, true);
  } finally {
    if (version === periodVersion && owner === workspace) periodUpdateControls();
  }
};
$('period-export-md').onclick = () => periodDownload('md');
$('period-export-csv').onclick = () => periodDownload('csv');
$('period-open-report').onclick = async () => {
  const result = periodResult;
  const reportId = result?.report_id;
  if (!reportId) return;
  const owner = workspace;
  try {
    await selectJob(reportId);
    if (owner !== workspace || periodResult !== result || activeId !== reportId) return;
    location.hash = '#editor';
    $('editor').scrollIntoView({behavior: 'smooth', block: 'start'});
  } catch (error) {
    if (owner === workspace && periodResult === result) periodSetStatus(`打开已保存报告失败：${error.message}`, true);
  }
};

const priorPeriodWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  const previousWorkspace = workspace;
  priorPeriodWorkspaceSwitch();
  if (workspace !== previousWorkspace) periodInvalidate('工作区已切换，请重新生成报告。');
};

periodUpdateControls();

let targetAttainmentActualFile = null;
let targetAttainmentTargetFile = null;
let targetAttainmentColumns = null;
let targetAttainmentResult = null;
let targetAttainmentRequestVersion = 0;
let targetAttainmentBusy = false;

function targetAttainmentSetStatus(message, isError = false) {
  const status = $('target-attainment-status');
  status.textContent = message;
  status.dataset.error = isError ? 'true' : 'false';
}

function targetAttainmentUpdateControls() {
  const hasFiles = Boolean(targetAttainmentActualFile && targetAttainmentTargetFile);
  $('target-attainment-load-columns').disabled = targetAttainmentBusy || !hasFiles;
  const fieldIds = [
    'target-attainment-actual-key', 'target-attainment-actual-metric',
    'target-attainment-target-key', 'target-attainment-target-metric',
  ];
  const fieldsReady = Boolean(targetAttainmentColumns && hasFiles) && fieldIds.every(id => $(id).value);
  $('target-attainment-run').disabled = targetAttainmentBusy || !fieldsReady;
  $('target-attainment-export-md').disabled = targetAttainmentBusy || !targetAttainmentResult;
  $('target-attainment-export-html').disabled = targetAttainmentBusy || !targetAttainmentResult;
  for (const id of fieldIds) $(id).disabled = targetAttainmentBusy || !targetAttainmentColumns;
}

function targetAttainmentClearResult() {
  targetAttainmentResult = null;
  $('target-attainment-result').hidden = true;
  $('target-attainment-rows').replaceChildren();
  $('target-attainment-result-meta').textContent = '';
  $('target-attainment-markdown-preview').textContent = '';
  targetAttainmentUpdateControls();
}

function targetAttainmentInvalidate(message = '') {
  targetAttainmentRequestVersion += 1;
  const hadResult = Boolean(targetAttainmentResult);
  targetAttainmentBusy = false;
  targetAttainmentClearResult();
  targetAttainmentSetStatus(message || (hadResult ? '文件或字段已修改，请重新生成目标达成分析。' : ''));
  targetAttainmentUpdateControls();
}

function targetAttainmentFillSelect(id, columns, selectedIndex) {
  const select = $(id);
  select.replaceChildren(...columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    option.selected = index === selectedIndex;
    return option;
  }));
}

function targetAttainmentColumnNames(data, side) {
  const columns = data?.columns?.[side];
  if (!Array.isArray(columns)) throw new Error('服务器未返回有效的列名。');
  return columns.map(column => {
    if (typeof column === 'string') return column;
    return String(column?.name ?? column?.column ?? column?.label ?? '');
  });
}

function targetAttainmentSuggestedIndex(columns, pattern, excludedIndex = -1) {
  const match = columns.findIndex((column, index) => index !== excludedIndex && pattern.test(column));
  if (match >= 0) return match;
  return columns.findIndex((_, index) => index !== excludedIndex);
}

function targetAttainmentMapColumns(data) {
  const actual = targetAttainmentColumnNames(data, 'actual');
  const target = targetAttainmentColumnNames(data, 'target');
  if (!actual.length || !target.length || actual.some(column => !column) || target.some(column => !column)) {
    throw new Error('有文件没有可用的列名，请检查 CSV 表头。');
  }
  const keyPattern = /(^|\b)(id|key|code|sku|name|date)(\b|$)|编号|编码|名称|日期|地区|产品|项目/i;
  const metricPattern = /amount|value|sales|revenue|total|count|metric|target|actual|quantity|金额|数值|销售|收入|数量|总计|目标|实际|计划|完成/i;
  for (const [side, columns] of [['actual', actual], ['target', target]]) {
    const keyIndex = targetAttainmentSuggestedIndex(columns, keyPattern);
    const metricIndex = targetAttainmentSuggestedIndex(columns, metricPattern, keyIndex);
    targetAttainmentFillSelect(`target-attainment-${side}-key`, columns, keyIndex < 0 ? 0 : keyIndex);
    targetAttainmentFillSelect(`target-attainment-${side}-metric`, columns, metricIndex < 0 ? Math.min(1, columns.length - 1) : metricIndex);
  }
  targetAttainmentColumns = {actual, target};
  $('target-attainment-mapping').hidden = false;
  const previews = $('target-attainment-source-previews');
  previews.replaceChildren();
  appendVariancePreview(previews, `实际文件 · ${data.actual_filename || targetAttainmentActualFile.name} · ${Array.isArray(data.actual_preview) ? data.actual_preview.length : 0} 行预览`, actual, data.actual_preview);
  appendVariancePreview(previews, `目标文件 · ${data.target_filename || targetAttainmentTargetFile.name} · ${Array.isArray(data.target_preview) ? data.target_preview.length : 0} 行预览`, target, data.target_preview);
  targetAttainmentUpdateControls();
}

function targetAttainmentNumber(value) {
  return value === null || value === undefined ? '未记录' : String(value);
}

function targetAttainmentStatusLabel(status) {
  return ({
    actual_only: '仅有实际值（缺少目标）',
    target_only: '仅有目标值（缺少实际）',
    metric_missing: '数值未记录',
    zero_target: '目标为 0，比例不可计算',
    below_target: '未达目标',
    met_target: '达到目标',
    over_target: '超额完成',
  })[status] || '未知状态';
}

function targetAttainmentRender(result) {
  if (!Array.isArray(result?.rows)) throw new Error('服务器未返回有效的目标达成结果。');
  const rows = result.rows.map(item => {
    const row = document.createElement('tr');
    const rate = item.rate === null || item.rate === undefined
      ? (item.status === 'zero_target' ? '目标为 0，比例不可计算' : '未记录')
      : `${item.rate}%`;
    row.append(
      textNode('td', String(item.key ?? '')),
      textNode('td', targetAttainmentNumber(item.actual)),
      textNode('td', targetAttainmentNumber(item.target)),
      textNode('td', rate),
      textNode('td', targetAttainmentNumber(item.gap)),
      textNode('td', targetAttainmentStatusLabel(item.status)),
    );
    return row;
  });
  $('target-attainment-rows').replaceChildren(...rows);
  $('target-attainment-result-meta').textContent = `共 ${result.rows.length} 个配对键；实际文件：${result.actual_filename || targetAttainmentActualFile.name}；目标文件：${result.target_filename || targetAttainmentTargetFile.name}。`;
  $('target-attainment-markdown-preview').textContent = result.markdown;
  $('target-attainment-result').hidden = false;
}

function targetAttainmentForm() {
  const form = new FormData();
  form.append('actual_file', targetAttainmentActualFile);
  form.append('target_file', targetAttainmentTargetFile);
  form.append('actual_key_column', $('target-attainment-actual-key').value);
  form.append('actual_metric_column', $('target-attainment-actual-metric').value);
  form.append('target_key_column', $('target-attainment-target-key').value);
  form.append('target_metric_column', $('target-attainment-target-metric').value);
  return form;
}

function targetAttainmentFileLabel(file) {
  return file ? `${file.name} · ${(file.size / 1024).toFixed(1)} KiB` : null;
}

for (const [side, label] of [['actual', '实际数据'], ['target', '目标数据']]) {
  $(`target-attainment-${side}-file`).onchange = event => {
    if (side === 'actual') targetAttainmentActualFile = event.target.files?.[0] || null;
    else targetAttainmentTargetFile = event.target.files?.[0] || null;
    const file = side === 'actual' ? targetAttainmentActualFile : targetAttainmentTargetFile;
    $(`target-attainment-${side}-name`).textContent = targetAttainmentFileLabel(file) || `尚未选择${label}文件`;
    targetAttainmentColumns = null;
    $('target-attainment-mapping').hidden = true;
    $('target-attainment-source-previews').replaceChildren();
    for (const id of [
      'target-attainment-actual-key', 'target-attainment-actual-metric',
      'target-attainment-target-key', 'target-attainment-target-metric',
    ]) {
      $(id).replaceChildren(textNode('option', '请先读取列名'));
      $(id).disabled = true;
    }
    targetAttainmentInvalidate(targetAttainmentActualFile && targetAttainmentTargetFile
      ? '文件已更新，请重新读取列名。'
      : '选择两份 CSV 后读取列名。');
  };
}

$('target-attainment-load-columns').onclick = async () => {
  if (!targetAttainmentActualFile || !targetAttainmentTargetFile) return;
  const version = ++targetAttainmentRequestVersion;
  const owner = workspace;
  const form = new FormData();
  form.append('actual_file', targetAttainmentActualFile);
  form.append('target_file', targetAttainmentTargetFile);
  targetAttainmentColumns = null;
  $('target-attainment-mapping').hidden = true;
  $('target-attainment-source-previews').replaceChildren();
  targetAttainmentClearResult();
  targetAttainmentBusy = true;
  targetAttainmentSetStatus('正在读取两份 CSV 的列名…');
  targetAttainmentUpdateControls();
  try {
    const response = await api('/api/target-attainment/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== targetAttainmentRequestVersion || owner !== workspace) return;
    targetAttainmentMapColumns(data);
    targetAttainmentSetStatus('已读取列名，请分别选择配对键列和数值列。');
  } catch (error) {
    if (version === targetAttainmentRequestVersion && owner === workspace) targetAttainmentSetStatus(`CSV 列名读取失败：${error.message || '请检查文件格式后重试。'}`, true);
  } finally {
    if (version === targetAttainmentRequestVersion && owner === workspace) {
      targetAttainmentBusy = false;
      targetAttainmentUpdateControls();
    }
  }
};

for (const id of [
  'target-attainment-actual-key', 'target-attainment-actual-metric',
  'target-attainment-target-key', 'target-attainment-target-metric',
]) {
  $(id).onchange = () => {
    targetAttainmentInvalidate();
    targetAttainmentUpdateControls();
  };
}

$('target-attainment-run').onclick = async () => {
  if (!targetAttainmentActualFile || !targetAttainmentTargetFile || !targetAttainmentColumns) return;
  const version = ++targetAttainmentRequestVersion;
  const owner = workspace;
  targetAttainmentClearResult();
  targetAttainmentBusy = true;
  targetAttainmentSetStatus('正在生成目标达成分析…');
  targetAttainmentUpdateControls();
  try {
    const response = await api('/api/target-attainment', {method: 'POST', body: targetAttainmentForm()});
    const result = await response.json();
    if (version !== targetAttainmentRequestVersion || owner !== workspace) return;
    if (typeof result.markdown !== 'string') throw new Error('服务器未返回 Markdown 预览内容。');
    targetAttainmentRender(result);
    targetAttainmentResult = result;
    targetAttainmentSetStatus('目标达成分析已生成。');
  } catch (error) {
    if (version === targetAttainmentRequestVersion && owner === workspace) targetAttainmentSetStatus(`目标达成分析失败：${error.message || '请检查所选字段及 CSV 数据。'}`, true);
  } finally {
    if (version === targetAttainmentRequestVersion && owner === workspace) {
      targetAttainmentBusy = false;
      targetAttainmentUpdateControls();
    }
  }
};

async function targetAttainmentDownload(format) {
  if (!targetAttainmentResult) return;
  const version = ++targetAttainmentRequestVersion;
  const owner = workspace;
  targetAttainmentBusy = true;
  targetAttainmentSetStatus(`正在准备 ${format.toUpperCase()} 下载…`);
  targetAttainmentUpdateControls();
  try {
    const extension = format === 'md' ? 'md' : 'html';
    const response = await api(`/api/target-attainment/export.${extension}`, {
      method: 'POST',
      body: targetAttainmentForm(),
    });
    if (version !== targetAttainmentRequestVersion || owner !== workspace) return;
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = url;
    link.download = `目标达成分析.${extension}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    targetAttainmentSetStatus(`${extension.toUpperCase()} 报告已下载。`);
  } catch (error) {
    if (version === targetAttainmentRequestVersion && owner === workspace) targetAttainmentSetStatus(`${format.toUpperCase()} 导出失败：${error.message || '请重试。'}`, true);
  } finally {
    if (version === targetAttainmentRequestVersion && owner === workspace) {
      targetAttainmentBusy = false;
      targetAttainmentUpdateControls();
    }
  }
}

$('target-attainment-export-md').onclick = () => targetAttainmentDownload('md');
$('target-attainment-export-html').onclick = () => targetAttainmentDownload('html');
const priorTargetAttainmentWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  const previousWorkspace = workspace;
  priorTargetAttainmentWorkspaceSwitch();
  if (workspace !== previousWorkspace) targetAttainmentInvalidate('工作区已切换，请重新生成目标达成分析。');
};
targetAttainmentUpdateControls();

let groupedCsvComparisonPreviousFile = null;
let groupedCsvComparisonCurrentFile = null;
let groupedCsvComparisonColumns = null;
let groupedCsvComparisonResult = null;
let groupedCsvComparisonRequestVersion = 0;
let groupedCsvComparisonBusy = false;
const groupedCsvComparisonReportExportFormats = ['md', 'offline-html'];
const groupedCsvComparisonExportBusy = new Set();

function groupedCsvComparisonSetStatus(message, isError = false) {
  const status = $('grouped-csv-comparison-status');
  status.textContent = message;
  status.dataset.error = isError ? 'true' : 'false';
}

function groupedCsvComparisonUpdateControls() {
  const hasFiles = Boolean(groupedCsvComparisonPreviousFile && groupedCsvComparisonCurrentFile);
  $('grouped-csv-comparison-load-columns').disabled = groupedCsvComparisonBusy || !hasFiles;
  const fieldsReady = Boolean(groupedCsvComparisonColumns && hasFiles) && [
    'grouped-csv-comparison-previous-group',
    'grouped-csv-comparison-previous-metric',
    'grouped-csv-comparison-current-group',
    'grouped-csv-comparison-current-metric',
  ].every(id => $(id).value);
  $('grouped-csv-comparison-run').disabled = groupedCsvComparisonBusy || !fieldsReady;
  $('grouped-csv-comparison-export').disabled = !groupedCsvComparisonResult || typeof groupedCsvComparisonResult.csv !== 'string';
  for (const format of groupedCsvComparisonReportExportFormats) {
    const button = $(`grouped-csv-comparison-export-${format}`);
    if (button) button.disabled = !groupedCsvComparisonResult?.report_id || groupedCsvComparisonBusy || groupedCsvComparisonExportBusy.has(format);
  }
}

function groupedCsvComparisonClearResult() {
  groupedCsvComparisonResult = null;
  $('grouped-csv-comparison-result').hidden = true;
  $('grouped-csv-comparison-rows').replaceChildren();
  $('grouped-csv-comparison-meta').textContent = '';
  $('grouped-csv-comparison-open-report').hidden = true;
  const previewLink = $('grouped-csv-comparison-preview-report');
  previewLink.hidden = true;
  previewLink.href = '';
}

function groupedCsvComparisonInvalidate(message = '') {
  groupedCsvComparisonRequestVersion += 1;
  const hadResult = Boolean(groupedCsvComparisonResult);
  groupedCsvComparisonBusy = false;
  groupedCsvComparisonClearResult();
  groupedCsvComparisonSetStatus(message || (hadResult ? '文件、字段或报告标题已修改，请重新生成对比。' : ''));
  groupedCsvComparisonUpdateControls();
}

function groupedCsvComparisonColumnNames(data, side) {
  const columns = data?.columns?.[side];
  if (!Array.isArray(columns)) throw new Error('服务器未返回有效的列名。');
  return columns.map(column => {
    if (typeof column === 'string') return column;
    return String(column?.name ?? column?.column ?? column?.label ?? '');
  });
}

function groupedCsvComparisonFillSelect(id, columns, selectedIndex) {
  const select = $(id);
  select.replaceChildren(...columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    option.selected = index === selectedIndex;
    return option;
  }));
  select.disabled = columns.length === 0;
}

function groupedCsvComparisonMapColumns(data) {
  const previousColumns = groupedCsvComparisonColumnNames(data, 'previous');
  const currentColumns = groupedCsvComparisonColumnNames(data, 'current');
  if (!previousColumns.length || !currentColumns.length) throw new Error('有文件没有可用的列名，请检查 CSV 表头。');
  const groupPattern = /group|category|region|area|country|product|name|key|code|department|分组|类别|分类|地区|区域|国家|产品|名称|编码|编号|部门/i;
  const metricPattern = /amount|value|sales|revenue|total|count|metric|price|cost|金额|数值|销售|收入|数量|总计|价格|成本/i;
  for (const [side, columns] of [['previous', previousColumns], ['current', currentColumns]]) {
    const metricIndex = columns.findIndex(column => metricPattern.test(column));
    let groupIndex = columns.findIndex((column, index) => index !== metricIndex && groupPattern.test(column));
    if (groupIndex < 0) groupIndex = columns.findIndex((_, index) => index !== metricIndex);
    if (groupIndex < 0) groupIndex = 0;
    const suggestedMetricIndex = metricIndex >= 0 ? metricIndex : columns.findIndex((_, index) => index !== groupIndex);
    groupedCsvComparisonFillSelect(`grouped-csv-comparison-${side}-group`, columns, groupIndex);
    groupedCsvComparisonFillSelect(`grouped-csv-comparison-${side}-metric`, columns, suggestedMetricIndex < 0 ? groupIndex : suggestedMetricIndex);
  }
  groupedCsvComparisonColumns = {previous: previousColumns, current: currentColumns};
  $('grouped-csv-comparison-mapping').hidden = false;
  groupedCsvComparisonUpdateControls();
}

function groupedCsvComparisonFormatNumber(value) {
  if (value === null || value === undefined || value === '') return '未记录';
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(String(value));
  if (!match) return String(value);
  return `${match[1]}${match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${match[3] || ''}`;
}

function groupedCsvComparisonPercent(value) {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value));
  if (!match) return null;
  const digits = `${match[2]}${match[3] || ''}`;
  const decimalIndex = match[2].length + 2;
  const paddedDigits = digits.padEnd(decimalIndex, '0');
  const whole = paddedDigits.slice(0, decimalIndex).replace(/^0+(?=\d)/, '');
  const fraction = paddedDigits.slice(decimalIndex).replace(/0+$/, '');
  return `${match[1]}${whole}${fraction ? `.${fraction}` : ''}`;
}

function groupedCsvComparisonRateLabel(item) {
  if (item.change_rate !== null && item.change_rate !== undefined) {
    const percent = groupedCsvComparisonPercent(item.change_rate);
    return percent === null ? '无法计算（变化率数据无效）' : `${groupedCsvComparisonFormatNumber(percent)}%`;
  }
  if (item.rate_status === 'missing_numeric_value') return '无法计算（指标数据不完整）';
  if (item.status === 'added') return '不适用（新增分组）';
  if (item.status === 'removed') return '不适用（移除分组）';
  if (item.rate_status === 'zero_previous_value') return '无法计算（基期合计为零）';
  return '无法计算（变化率不可用）';
}

function groupedCsvComparisonCompareNumbers(left, right) {
  const parse = value => {
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value ?? ''));
    if (!match) return null;
    const whole = match[2].replace(/^0+(?=\d)/, '');
    const fraction = (match[3] || '').replace(/0+$/, '');
    const isZero = whole === '0' && !fraction;
    return {negative: match[1] === '-' && !isZero, whole, fraction};
  };
  const first = parse(left), second = parse(right);
  if (!first || !second) return String(left ?? '').localeCompare(String(right ?? ''));
  if (first.negative !== second.negative) return first.negative ? -1 : 1;
  let comparison = first.whole.length - second.whole.length;
  if (!comparison) comparison = first.whole < second.whole ? -1 : first.whole > second.whole ? 1 : 0;
  if (!comparison) {
    const scale = Math.max(first.fraction.length, second.fraction.length);
    const firstFraction = first.fraction.padEnd(scale, '0');
    const secondFraction = second.fraction.padEnd(scale, '0');
    comparison = firstFraction < secondFraction ? -1 : firstFraction > secondFraction ? 1 : 0;
  }
  return first.negative ? -comparison : comparison;
}

function groupedCsvComparisonRankRow(item, value) {
  const row = document.createElement('li');
  row.append(
    textNode('span', item.group === null || item.group === '' ? '（空白）' : String(item.group)),
    textNode('strong', value),
  );
  return row;
}

function groupedCsvComparisonRenderRankings(result) {
  const eligible = result.rows.filter(item => item.previous_group_present && item.current_group_present && item.difference !== null && item.difference !== undefined);
  const sortByDifference = (direction) => [...eligible]
    .filter(item => item.direction === direction)
    .sort((left, right) => {
      const difference = groupedCsvComparisonCompareNumbers(left.difference, right.difference);
      const sortedDifference = direction === 'increased' ? -difference : difference;
      return sortedDifference || String(left.group ?? '').localeCompare(String(right.group ?? ''));
    });
  const renderRank = (id, rows, direction) => {
    const list = $(id);
    list.replaceChildren(...rows.map(item => {
      const difference = groupedCsvComparisonFormatNumber(item.difference);
      const signed = direction === 'increased' ? `+${difference}` : difference;
      return groupedCsvComparisonRankRow(item, signed);
    }));
    if (!rows.length) list.append(textNode('li', direction === 'increased' ? '没有上升组。' : '没有下降组。'));
  };
  renderRank('grouped-csv-comparison-increases', sortByDifference('increased'), 'increased');
  renderRank('grouped-csv-comparison-decreases', sortByDifference('decreased'), 'decreased');

  const additions = Array.isArray(result.additions) ? result.additions : result.rows.filter(item => item.status === 'added');
  const exits = Array.isArray(result.exits) ? result.exits : result.rows.filter(item => item.status === 'removed');
  const additionList = $('grouped-csv-comparison-one-sided');
  additionList.replaceChildren(...additions.map(item => groupedCsvComparisonRankRow(item, `对比期 ${groupedCsvComparisonFormatNumber(item.current_total)}`)));
  if (!additions.length) additionList.append(textNode('li', '没有新增分组。'));
  const exitList = $('grouped-csv-comparison-removals');
  exitList.replaceChildren(...exits.map(item => groupedCsvComparisonRankRow(item, `基期 ${groupedCsvComparisonFormatNumber(item.previous_total)}`)));
  if (!exits.length) exitList.append(textNode('li', '没有移除分组。'));
}

function groupedCsvComparisonRender(result) {
  if (!Array.isArray(result.rows)) throw new Error('服务器未返回有效的逐组对比结果。');
  const statusLabels = {added: '新增', removed: '移除', changed: '有变化', unchanged: '无变化', incomplete: '数据不完整'};
  const directionLabels = {increased: '上升', decreased: '下降', unchanged: '持平', not_comparable: '无法比较'};
  const rows = result.rows.map(item => {
    if (!item || typeof item !== 'object') throw new Error('服务器返回了无效的分组结果。');
    const missing = [];
    if (!item.previous_group_present) missing.push('基期');
    if (!item.current_group_present) missing.push('对比期');
    const skipped = `${groupedCsvComparisonFormatNumber(item.previous_skipped_rows ?? 0)} / ${groupedCsvComparisonFormatNumber(item.current_skipped_rows ?? 0)}`;
    const row = document.createElement('tr');
    row.append(
      textNode('td', item.group === null || item.group === '' ? '（空白）' : String(item.group)),
      textNode('td', groupedCsvComparisonFormatNumber(item.previous_total)),
      textNode('td', groupedCsvComparisonFormatNumber(item.current_total)),
      textNode('td', item.difference === null ? '无法比较' : groupedCsvComparisonFormatNumber(item.difference)),
      textNode('td', groupedCsvComparisonRateLabel(item)),
      textNode('td', directionLabels[item.direction] || '未知'),
      textNode('td', statusLabels[item.status] || '未知'),
      textNode('td', missing.join('、') || '—'),
      textNode('td', skipped),
    );
    return row;
  });
  $('grouped-csv-comparison-rows').replaceChildren(...rows);
  groupedCsvComparisonRenderRankings(result);
  $('grouped-csv-comparison-meta').textContent = `基期跳过 ${groupedCsvComparisonFormatNumber(result.previous_skipped_rows ?? 0)} 行；对比期跳过 ${groupedCsvComparisonFormatNumber(result.current_skipped_rows ?? 0)} 行。空白分组及无效或非有限指标行会被跳过；仅在某一侧出现的分组不按缺失侧为 0 处理，不计算差值或变化率；存在但缺少有效指标的分组也不会计算差值。`;
  const reportId = String(result.report_id || '');
  if (!reportId) throw new Error('对比结果已生成，但服务器未返回已保存报告编号。');
  $('grouped-csv-comparison-open-report').hidden = false;
  const previewLink = $('grouped-csv-comparison-preview-report');
  previewLink.href = `/api/jobs/${encodeURIComponent(reportId)}/preview?workspace=${encodeURIComponent(workspace)}`;
  previewLink.hidden = false;
  $('grouped-csv-comparison-result').hidden = false;
}

function groupedCsvComparisonForm() {
  const form = new FormData();
  form.append('previous_file', groupedCsvComparisonPreviousFile);
  form.append('current_file', groupedCsvComparisonCurrentFile);
  form.append('previous_group_column', $('grouped-csv-comparison-previous-group').value);
  form.append('previous_metric_column', $('grouped-csv-comparison-previous-metric').value);
  form.append('current_group_column', $('grouped-csv-comparison-current-group').value);
  form.append('current_metric_column', $('grouped-csv-comparison-current-metric').value);
  form.append('title', $('grouped-csv-comparison-title').value.trim());
  return form;
}

function groupedCsvComparisonFileLabel(file) {
  return file ? `${file.name} · ${(file.size / 1024).toFixed(1)} KiB` : null;
}

for (const [side, label] of [['previous', '基期'], ['current', '对比期']]) {
  $(`grouped-csv-comparison-${side}-file`).onchange = event => {
    if (side === 'previous') groupedCsvComparisonPreviousFile = event.target.files?.[0] || null;
    else groupedCsvComparisonCurrentFile = event.target.files?.[0] || null;
    $(`grouped-csv-comparison-${side}-name`).textContent = groupedCsvComparisonFileLabel(side === 'previous' ? groupedCsvComparisonPreviousFile : groupedCsvComparisonCurrentFile) || `尚未选择${label}文件`;
    groupedCsvComparisonColumns = null;
    $('grouped-csv-comparison-mapping').hidden = true;
    for (const id of ['grouped-csv-comparison-previous-group', 'grouped-csv-comparison-previous-metric', 'grouped-csv-comparison-current-group', 'grouped-csv-comparison-current-metric']) {
      $(id).replaceChildren(textNode('option', '请先读取列名'));
      $(id).disabled = true;
    }
    groupedCsvComparisonInvalidate(groupedCsvComparisonPreviousFile && groupedCsvComparisonCurrentFile ? '文件已更新，请读取列名后选择字段。' : '选择两份 CSV 后读取列名。');
  };
}

$('grouped-csv-comparison-load-columns').onclick = async () => {
  if (!groupedCsvComparisonPreviousFile || !groupedCsvComparisonCurrentFile) return;
  const version = ++groupedCsvComparisonRequestVersion;
  const owner = workspace;
  const form = new FormData();
  form.append('previous_file', groupedCsvComparisonPreviousFile);
  form.append('current_file', groupedCsvComparisonCurrentFile);
  groupedCsvComparisonColumns = null;
  $('grouped-csv-comparison-mapping').hidden = true;
  groupedCsvComparisonClearResult();
  groupedCsvComparisonBusy = true;
  groupedCsvComparisonSetStatus('正在读取两份 CSV 的列名…');
  groupedCsvComparisonUpdateControls();
  try {
    const response = await api('/api/grouped-csv-comparison/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== groupedCsvComparisonRequestVersion || owner !== workspace) return;
    groupedCsvComparisonMapColumns(data);
    groupedCsvComparisonSetStatus('已读取列名，请分别选择每份文件的分组列和数值列。');
  } catch (error) {
    if (version === groupedCsvComparisonRequestVersion && owner === workspace) groupedCsvComparisonSetStatus(`CSV 列名读取失败：${error.message || '请检查文件格式后重试。'}`, true);
  } finally {
    if (version === groupedCsvComparisonRequestVersion) {
      groupedCsvComparisonBusy = false;
      groupedCsvComparisonUpdateControls();
    }
  }
};

for (const id of ['grouped-csv-comparison-previous-group', 'grouped-csv-comparison-previous-metric', 'grouped-csv-comparison-current-group', 'grouped-csv-comparison-current-metric']) {
  $(id).onchange = () => groupedCsvComparisonInvalidate();
}
$('grouped-csv-comparison-title').oninput = () => groupedCsvComparisonInvalidate();

$('grouped-csv-comparison-run').onclick = async () => {
  if (!groupedCsvComparisonPreviousFile || !groupedCsvComparisonCurrentFile || !groupedCsvComparisonColumns) return;
  const version = ++groupedCsvComparisonRequestVersion;
  const owner = workspace;
  groupedCsvComparisonClearResult();
  groupedCsvComparisonBusy = true;
  groupedCsvComparisonSetStatus('正在生成分组对比并保存报告…');
  groupedCsvComparisonUpdateControls();
  try {
    const response = await api('/api/grouped-csv-comparison', {method: 'POST', body: groupedCsvComparisonForm()});
    const result = await response.json();
    if (version !== groupedCsvComparisonRequestVersion || owner !== workspace) return;
    if (typeof result.csv !== 'string') throw new Error('服务器未返回 CSV 下载内容。');
    groupedCsvComparisonRender(result);
    groupedCsvComparisonResult = result;
    groupedCsvComparisonSetStatus('分组对比已生成，报告已保存到当前工作区。');
  } catch (error) {
    if (version === groupedCsvComparisonRequestVersion && owner === workspace) groupedCsvComparisonSetStatus(`分组对比失败：${error.message || '请检查所选字段及 CSV 数据。'}`, true);
  } finally {
    if (version === groupedCsvComparisonRequestVersion) {
      groupedCsvComparisonBusy = false;
      groupedCsvComparisonUpdateControls();
    }
  }
};

$('grouped-csv-comparison-export').onclick = () => {
  if (!groupedCsvComparisonResult || typeof groupedCsvComparisonResult.csv !== 'string') return;
  const url = URL.createObjectURL(new Blob([groupedCsvComparisonResult.csv], {type: 'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = '期间分组汇总对比.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  groupedCsvComparisonSetStatus('CSV 对比文件已下载；报告已保存在当前工作区。');
};

async function groupedCsvComparisonDownloadReport(format) {
  const result = groupedCsvComparisonResult;
  const reportId = String(result?.report_id || '');
  if (!result || !reportId || !groupedCsvComparisonReportExportFormats.includes(format)) return;
  const owner = workspace;
  const version = groupedCsvComparisonRequestVersion;
  const button = $(`grouped-csv-comparison-export-${format}`);
  const isCurrent = () => owner === workspace && version === groupedCsvComparisonRequestVersion && groupedCsvComparisonResult === result;
  groupedCsvComparisonExportBusy.add(format);
  groupedCsvComparisonUpdateControls();
  try {
    const response = await api(`/api/jobs/${encodeURIComponent(reportId)}/export/${format}`);
    const blob = await response.blob();
    if (!isCurrent()) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `期间分组汇总对比-${reportId.slice(0, 8)}.${format === 'md' ? 'md' : 'offline.html'}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    groupedCsvComparisonSetStatus(`${format === 'md' ? 'Markdown' : '独立 HTML'} 报告已下载。`);
  } catch (error) {
    if (isCurrent()) groupedCsvComparisonSetStatus(`${format === 'md' ? 'Markdown' : '独立 HTML'} 导出失败：${error.message || '请重试。'}`, true);
  } finally {
    groupedCsvComparisonExportBusy.delete(format);
    groupedCsvComparisonUpdateControls();
  }
}

$('grouped-csv-comparison-export-md').onclick = () => groupedCsvComparisonDownloadReport('md');
$('grouped-csv-comparison-export-offline-html').onclick = () => groupedCsvComparisonDownloadReport('offline-html');

$('grouped-csv-comparison-open-report').onclick = async () => {
  const result = groupedCsvComparisonResult;
  const reportId = result?.report_id;
  if (!reportId) return;
  const owner = workspace;
  try {
    await selectJob(reportId);
    if (owner !== workspace || groupedCsvComparisonResult !== result || activeId !== reportId) return;
    location.hash = '#editor';
    $('editor').scrollIntoView({behavior: 'smooth', block: 'start'});
  } catch (error) {
    if (owner === workspace && groupedCsvComparisonResult === result) groupedCsvComparisonSetStatus(`打开已保存报告失败：${error.message}`, true);
  }
};

const priorGroupedCsvComparisonWorkspaceSwitch = $('switch-workspace').onclick;
$('switch-workspace').onclick = () => {
  const previousWorkspace = workspace;
  priorGroupedCsvComparisonWorkspaceSwitch();
  if (workspace !== previousWorkspace) groupedCsvComparisonInvalidate('工作区已切换，请重新生成报告。');
};

groupedCsvComparisonUpdateControls();

let groupedSummaryFile = null;
let groupedSummaryColumns = [];
let groupedSummaryResult = null;
let groupedSummaryRequestVersion = 0;
let groupedSummaryBusy = false;

function groupedSummaryFormatNumber(value) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString(undefined, {maximumFractionDigits: 20})
    : String(value ?? '—');
}

function groupedSummarySetStatus(message, isError = false) {
  const status = $('grouped-summary-status');
  status.textContent = message;
  status.dataset.error = isError ? 'true' : 'false';
}

function groupedSummaryUpdateControls() {
  const groupColumn = $('grouped-summary-group').value;
  const groupColumn2 = $('grouped-summary-group-2').value;
  for (const option of $('grouped-summary-group-2').children) {
    option.disabled = Boolean(option.value && option.value === groupColumn);
  }
  const canRun = Boolean(groupedSummaryFile && groupedSummaryColumns.length && groupColumn && $('grouped-summary-metric').value && (!groupColumn2 || groupColumn2 !== groupColumn));
  $('grouped-summary-run').disabled = !canRun || groupedSummaryBusy;
  $('grouped-summary-export-markdown').disabled = !groupedSummaryResult || groupedSummaryBusy;
  $('grouped-summary-export').disabled = !groupedSummaryResult || groupedSummaryBusy;
  $('grouped-summary-export-xlsx').disabled = !groupedSummaryResult || groupedSummaryBusy;
  $('grouped-summary-export-pdf').disabled = !groupedSummaryResult || groupedSummaryBusy;
  $('grouped-summary-export-html').disabled = !groupedSummaryResult || groupedSummaryBusy;
}

function groupedSummaryClearResult() {
  groupedSummaryResult = null;
  $('grouped-summary-result').hidden = true;
  $('grouped-summary-meta').textContent = '';
  $('grouped-summary-rows').replaceChildren();
  groupedSummaryUpdateControls();
}

function groupedSummaryInvalidate(message = '') {
  groupedSummaryRequestVersion++;
  groupedSummaryBusy = false;
  const hadResult = Boolean(groupedSummaryResult);
  groupedSummaryClearResult();
  groupedSummarySetStatus(message || (hadResult ? '文件或字段已修改，请重新生成汇总。' : ''));
}

function groupedSummaryColumnNames(data) {
  if (!Array.isArray(data?.columns)) throw new Error('服务器未返回有效的 CSV 列名。');
  return data.columns.map(column => typeof column === 'string'
    ? column
    : String(column?.name ?? column?.column ?? column?.label ?? '')).filter(Boolean);
}

function groupedSummaryFillSelect(id, columns, selectedIndex, optional = false) {
  const select = $(id);
  const options = columns.map((column, index) => {
    const option = textNode('option', column);
    option.value = column;
    option.selected = index === selectedIndex;
    return option;
  });
  if (optional) {
    const option = textNode('option', '不使用第二分组字段');
    option.value = '';
    option.selected = selectedIndex < 0;
    options.unshift(option);
  }
  select.replaceChildren(...options);
  select.value = columns[selectedIndex] ?? '';
  select.disabled = columns.length === 0;
}

function groupedSummarySuggestedColumns(columns) {
  const metricPattern = /amount|value|sales|revenue|total|count|metric|price|cost|金额|数值|销售|收入|数量|总计|价格|成本/i;
  const metricIndex = columns.findIndex(column => metricPattern.test(column));
  const groupIndex = columns.findIndex((column, index) => index !== metricIndex);
  return {
    groupIndex: groupIndex < 0 ? 0 : groupIndex,
    metricIndex: metricIndex < 0 ? Math.min(1, columns.length - 1) : metricIndex,
  };
}

function groupedSummaryForm() {
  const form = new FormData();
  form.append('file', groupedSummaryFile);
  form.append('group_column', $('grouped-summary-group').value);
  form.append('group_column_2', $('grouped-summary-group-2').value);
  form.append('metric_column', $('grouped-summary-metric').value);
  return form;
}

function groupedSummaryRender(result) {
  const groups = Array.isArray(result.groups) ? result.groups : null;
  if (!groups) throw new Error('服务器未返回有效的分组统计结果。');
  const groupColumns = Array.isArray(result.group_columns) && result.group_columns.length
    ? result.group_columns
    : [result.group_column || $('grouped-summary-group').value || '分组'];
  $('grouped-summary-group-heading').textContent = groupColumns[0];
  $('grouped-summary-group-heading-2').textContent = groupColumns[1] || '';
  $('grouped-summary-group-heading-2').hidden = groupColumns.length < 2;
  const rows = groups.map(item => {
    const row = document.createElement('tr');
    const values = Array.isArray(item.group_values) ? item.group_values : [item.group];
    groupColumns.forEach((column, index) => {
      const value = values[index];
      row.append(textNode('td', value === null || value === undefined || value === '' ? '（空白）' : String(value)));
    });
    row.append(
      textNode('td', groupedSummaryFormatNumber(item.count)),
      textNode('td', groupedSummaryFormatNumber(item.total)),
      textNode('td', groupedSummaryFormatNumber(item.average)),
    );
    return row;
  });
  if (result.totals) {
    const row = document.createElement('tr');
    const label = textNode('th', '总计');
    label.colSpan = groupColumns.length;
    label.scope = 'row';
    row.append(label,
      textNode('td', groupedSummaryFormatNumber(result.totals.count)),
      textNode('td', groupedSummaryFormatNumber(result.totals.total)),
      textNode('td', groupedSummaryFormatNumber(result.totals.average)),
    );
    rows.push(row);
  }
  $('grouped-summary-rows').replaceChildren(...rows);
  const skippedRows = result.skipped_rows ?? 0;
  $('grouped-summary-meta').textContent = `CSV 共 ${groupedSummaryFormatNumber(result.row_count)} 行 · 汇总 ${groups.length} 组 · 跳过 ${groupedSummaryFormatNumber(skippedRows)} 行`;
  $('grouped-summary-result').hidden = false;
}

$('grouped-summary-file').onchange = async event => {
  groupedSummaryFile = event.target.files?.[0] || null;
  groupedSummaryColumns = [];
  groupedSummaryInvalidate(groupedSummaryFile ? '正在读取 CSV 列名…' : '选择 CSV 后读取列名。');
  $('grouped-summary-group').replaceChildren(textNode('option', '先选择 CSV'));
  groupedSummaryFillSelect('grouped-summary-group-2', [], -1, true);
  $('grouped-summary-metric').replaceChildren(textNode('option', '先选择 CSV'));
  $('grouped-summary-group').disabled = true;
  $('grouped-summary-metric').disabled = true;
  groupedSummaryUpdateControls();
  if (!groupedSummaryFile) return;

  const version = groupedSummaryRequestVersion;
  groupedSummaryBusy = true;
  groupedSummaryUpdateControls();
  try {
    const form = new FormData();
    form.append('file', groupedSummaryFile);
    const response = await api('/api/grouped-csv-summary/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== groupedSummaryRequestVersion) return;
    groupedSummaryColumns = groupedSummaryColumnNames(data);
    if (!groupedSummaryColumns.length) throw new Error('CSV 中没有可用的列名，请检查表头。');
    const suggested = groupedSummarySuggestedColumns(groupedSummaryColumns);
    groupedSummaryFillSelect('grouped-summary-group', groupedSummaryColumns, suggested.groupIndex);
    groupedSummaryFillSelect('grouped-summary-group-2', groupedSummaryColumns, -1, true);
    groupedSummaryFillSelect('grouped-summary-metric', groupedSummaryColumns, suggested.metricIndex);
    groupedSummarySetStatus(`已读取 ${groupedSummaryColumns.length} 个字段，请选择分组和数值字段。`);
  } catch (error) {
    if (version === groupedSummaryRequestVersion) {
      groupedSummaryColumns = [];
      $('grouped-summary-group').replaceChildren(textNode('option', '读取失败'));
      groupedSummaryFillSelect('grouped-summary-group-2', [], -1, true);
      $('grouped-summary-metric').replaceChildren(textNode('option', '读取失败'));
      groupedSummarySetStatus(`CSV 列名读取失败：${error.message || '请检查文件格式后重试。'}`, true);
    }
  } finally {
    if (version === groupedSummaryRequestVersion) {
      groupedSummaryBusy = false;
      groupedSummaryUpdateControls();
    }
  }
};

for (const id of ['grouped-summary-group', 'grouped-summary-group-2', 'grouped-summary-metric']) {
  $(id).onchange = () => {
    groupedSummaryInvalidate();
    if ($('grouped-summary-group-2').value && $('grouped-summary-group-2').value === $('grouped-summary-group').value) {
      groupedSummarySetStatus('两个分组字段不能相同，请选择其他字段或不使用第二分组。', true);
    }
    groupedSummaryUpdateControls();
  };
}

$('grouped-summary-run').onclick = async () => {
  if (!groupedSummaryFile || !groupedSummaryColumns.length || groupedSummaryBusy) return;
  if ($('grouped-summary-group-2').value && $('grouped-summary-group-2').value === $('grouped-summary-group').value) {
    groupedSummarySetStatus('两个分组字段不能相同，请选择其他字段或不使用第二分组。', true);
    groupedSummaryUpdateControls();
    return;
  }
  const version = ++groupedSummaryRequestVersion;
  groupedSummaryBusy = true;
  groupedSummaryClearResult();
  groupedSummarySetStatus('正在生成分组汇总…');
  groupedSummaryUpdateControls();
  try {
    const response = await api('/api/grouped-csv-summary', {method: 'POST', body: groupedSummaryForm()});
    const result = await response.json();
    if (version !== groupedSummaryRequestVersion) return;
    groupedSummaryRender(result);
    groupedSummaryResult = result;
    groupedSummarySetStatus('分组汇总已生成。');
  } catch (error) {
    if (version === groupedSummaryRequestVersion) groupedSummarySetStatus(`分组汇总失败：${error.message || '请检查所选字段及 CSV 数据。'}`, true);
  } finally {
    if (version === groupedSummaryRequestVersion) {
      groupedSummaryBusy = false;
      groupedSummaryUpdateControls();
    }
  }
};

async function groupedSummaryExport(format) {
  if (!groupedSummaryResult || !groupedSummaryFile || groupedSummaryBusy) return;
  const isXlsx = format === 'xlsx';
  const isPdf = format === 'pdf';
  const isMarkdown = format === 'md';
  const isHtml = format === 'html';
  const label = isXlsx ? 'Excel' : isPdf ? 'PDF' : isMarkdown ? 'Markdown' : isHtml ? '独立 HTML' : 'CSV';
  const version = ++groupedSummaryRequestVersion;
  groupedSummaryBusy = true;
  groupedSummarySetStatus(`正在准备 ${label} 下载…`);
  groupedSummaryUpdateControls();
  try {
    const path = isXlsx
      ? '/api/grouped-csv-summary/export.xlsx'
      : isPdf ? '/api/grouped-csv-summary/export.pdf'
      : isMarkdown ? '/api/grouped-csv-summary/export.md'
      : isHtml ? '/api/grouped-csv-summary/export.html' : '/api/grouped-csv-summary/export';
    const response = await api(path, {method: 'POST', body: groupedSummaryForm()});
    const blob = await response.blob();
    if (version !== groupedSummaryRequestVersion) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `CSV分组汇总.${isXlsx ? 'xlsx' : isPdf ? 'pdf' : isMarkdown ? 'md' : isHtml ? 'html' : 'csv'}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    groupedSummarySetStatus(`${label} 汇总文件已下载。`);
  } catch (error) {
    if (version === groupedSummaryRequestVersion) groupedSummarySetStatus(`${label} 下载失败：${error.message || '请稍后重试。'}`, true);
  } finally {
    if (version === groupedSummaryRequestVersion) {
      groupedSummaryBusy = false;
      groupedSummaryUpdateControls();
    }
  }
}

$('grouped-summary-export').onclick = () => groupedSummaryExport('csv');
$('grouped-summary-export-markdown').onclick = () => groupedSummaryExport('md');
$('grouped-summary-export-xlsx').onclick = () => groupedSummaryExport('xlsx');
$('grouped-summary-export-pdf').onclick = () => groupedSummaryExport('pdf');
$('grouped-summary-export-html').onclick = () => groupedSummaryExport('html');

groupedSummaryUpdateControls();

let csvCrosstabFile = null;
let csvCrosstabColumns = [];
let csvCrosstabResult = null;
let csvCrosstabRequestVersion = 0;
let csvCrosstabBusy = false;

function csvCrosstabSetStatus(message, isError = false) {
  const status = $('csv-crosstab-status');
  status.textContent = message;
  status.dataset.error = isError ? 'true' : 'false';
}

function csvCrosstabFillValueColumn(selectedColumn = '') {
  const selectedIndex = csvCrosstabColumns.indexOf(selectedColumn);
  groupedSummaryFillSelect('csv-crosstab-value-column', csvCrosstabColumns, selectedIndex < 0 ? Math.min(2, csvCrosstabColumns.length - 1) : selectedIndex);
  if (!csvCrosstabColumns.length) {
    $('csv-crosstab-value-column').replaceChildren(textNode('option', '没有可用字段'));
    $('csv-crosstab-value-column').disabled = true;
  }
}

function csvCrosstabUpdateControls() {
  const rowColumn = $('csv-crosstab-row-column').value;
  const columnColumn = $('csv-crosstab-column-column').value;
  const isSum = $('csv-crosstab-aggregation').value === 'sum';
  const hasFields = Boolean(csvCrosstabFile && csvCrosstabColumns.length && rowColumn && columnColumn && rowColumn !== columnColumn);
  const hasValueColumn = !isSum || Boolean($('csv-crosstab-value-column').value);
  $('csv-crosstab-value-column').disabled = !isSum || !csvCrosstabColumns.length;
  $('csv-crosstab-run').disabled = !hasFields || !hasValueColumn || csvCrosstabBusy;
  $('csv-crosstab-export').disabled = !csvCrosstabResult || csvCrosstabBusy;
}

function csvCrosstabClearResult() {
  csvCrosstabResult = null;
  $('csv-crosstab-result').hidden = true;
  $('csv-crosstab-meta').textContent = '';
  $('csv-crosstab-head').replaceChildren();
  $('csv-crosstab-rows').replaceChildren();
  csvCrosstabUpdateControls();
}

function csvCrosstabInvalidate(message = '') {
  csvCrosstabRequestVersion++;
  csvCrosstabBusy = false;
  const hadResult = Boolean(csvCrosstabResult);
  csvCrosstabClearResult();
  csvCrosstabSetStatus(message || (hadResult ? '文件或字段已修改，请重新生成交叉汇总。' : ''));
}

function csvCrosstabForm() {
  const form = new FormData();
  form.append('file', csvCrosstabFile);
  form.append('row_column', $('csv-crosstab-row-column').value);
  form.append('column_column', $('csv-crosstab-column-column').value);
  form.append('aggregation', $('csv-crosstab-aggregation').value);
  form.append('value_column', $('csv-crosstab-value-column').value);
  return form;
}

function csvCrosstabDisplayValue(value) {
  if (value === null || value === undefined || value === '') return '0';
  return typeof value === 'number' ? groupedSummaryFormatNumber(value) : String(value);
}

function csvCrosstabRender(result) {
  if (!Array.isArray(result.column_values) || !Array.isArray(result.rows)) {
    throw new Error('服务器未返回有效的交叉汇总结果。');
  }
  const heading = document.createElement('tr');
  heading.append(textNode('th', `${result.row_column} / ${result.column_column}`));
  result.column_values.forEach(value => heading.append(textNode('th', value === '' ? '（空白）' : String(value))));
  heading.append(textNode('th', '总计'));
  $('csv-crosstab-head').replaceChildren(heading);

  const bodyRows = result.rows.map(item => {
    const row = document.createElement('tr');
    row.append(textNode('td', item.row_value === null || item.row_value === '' ? '（空白）' : String(item.row_value)));
    item.cells.forEach(value => row.append(textNode('td', csvCrosstabDisplayValue(value))));
    row.append(textNode('td', csvCrosstabDisplayValue(item.total)));
    return row;
  });
  const totalsRow = document.createElement('tr');
  totalsRow.className = 'csv-crosstab-total-row';
  totalsRow.append(textNode('th', '总计'));
  result.column_totals.forEach(value => totalsRow.append(textNode('td', csvCrosstabDisplayValue(value))));
  totalsRow.append(textNode('td', csvCrosstabDisplayValue(result.grand_total)));
  $('csv-crosstab-rows').replaceChildren(...bodyRows, totalsRow);
  const rowCount = Number(result.row_count) || 0;
  const skippedRows = Number(result.skipped_rows) || 0;
  const method = $('csv-crosstab-aggregation').value === 'sum' ? `合计 · ${$('csv-crosstab-value-column').value}` : '数量';
  $('csv-crosstab-meta').textContent = `${method} · ${rowCount.toLocaleString()} 行 · 跳过 ${skippedRows.toLocaleString()} 行`;
  $('csv-crosstab-result').hidden = false;
}

$('csv-crosstab-file').onchange = async event => {
  csvCrosstabFile = event.target.files?.[0] || null;
  csvCrosstabColumns = [];
  csvCrosstabInvalidate(csvCrosstabFile ? '正在读取 CSV 列名…' : '选择 CSV 后读取列名。');
  for (const id of ['csv-crosstab-row-column', 'csv-crosstab-column-column']) {
    $(id).replaceChildren(textNode('option', '先选择 CSV'));
    $(id).disabled = true;
  }
  $('csv-crosstab-value-column').replaceChildren(textNode('option', '数量模式无需选择'));
  $('csv-crosstab-value-column').disabled = true;
  csvCrosstabUpdateControls();
  if (!csvCrosstabFile) return;

  const version = csvCrosstabRequestVersion;
  csvCrosstabBusy = true;
  csvCrosstabUpdateControls();
  try {
    const form = new FormData();
    form.append('file', csvCrosstabFile);
    const response = await api('/api/csv-crosstab/columns', {method: 'POST', body: form});
    const data = await response.json();
    if (version !== csvCrosstabRequestVersion) return;
    if (!Array.isArray(data.columns) || !data.columns.length) throw new Error('CSV 中没有可用的列名，请检查表头。');
    csvCrosstabColumns = data.columns;
    groupedSummaryFillSelect('csv-crosstab-row-column', csvCrosstabColumns, 0);
    groupedSummaryFillSelect('csv-crosstab-column-column', csvCrosstabColumns, Math.min(1, csvCrosstabColumns.length - 1));
    csvCrosstabFillValueColumn();
    csvCrosstabSetStatus(`已读取 ${csvCrosstabColumns.length} 个字段，请选择行、列和汇总方式。`);
  } catch (error) {
    if (version === csvCrosstabRequestVersion) {
      csvCrosstabColumns = [];
      $('csv-crosstab-row-column').replaceChildren(textNode('option', '读取失败'));
      $('csv-crosstab-column-column').replaceChildren(textNode('option', '读取失败'));
      csvCrosstabSetStatus(`CSV 列名读取失败：${error.message || '请检查文件格式后重试。'}`, true);
    }
  } finally {
    if (version === csvCrosstabRequestVersion) {
      csvCrosstabBusy = false;
      csvCrosstabUpdateControls();
    }
  }
};

for (const id of ['csv-crosstab-row-column', 'csv-crosstab-column-column']) {
  $(id).onchange = () => {
    csvCrosstabInvalidate();
    csvCrosstabUpdateControls();
  };
}

$('csv-crosstab-aggregation').onchange = () => {
  csvCrosstabInvalidate();
  const selectedValueColumn = $('csv-crosstab-value-column').value;
  csvCrosstabFillValueColumn(selectedValueColumn);
  csvCrosstabUpdateControls();
};

$('csv-crosstab-value-column').onchange = () => {
  csvCrosstabInvalidate();
  csvCrosstabUpdateControls();
};

$('csv-crosstab-run').onclick = async () => {
  if (!csvCrosstabFile || !csvCrosstabColumns.length) return;
  const version = ++csvCrosstabRequestVersion;
  csvCrosstabBusy = true;
  csvCrosstabClearResult();
  csvCrosstabSetStatus('正在生成交叉汇总…');
  csvCrosstabUpdateControls();
  try {
    const response = await api('/api/csv-crosstab', {method: 'POST', body: csvCrosstabForm()});
    const result = await response.json();
    if (version !== csvCrosstabRequestVersion) return;
    csvCrosstabRender(result);
    csvCrosstabResult = result;
    csvCrosstabSetStatus('交叉汇总已生成。');
  } catch (error) {
    if (version === csvCrosstabRequestVersion) csvCrosstabSetStatus(`交叉汇总失败：${error.message || '请检查所选字段及 CSV 数据。'}`, true);
  } finally {
    if (version === csvCrosstabRequestVersion) {
      csvCrosstabBusy = false;
      csvCrosstabUpdateControls();
    }
  }
};

$('csv-crosstab-export').onclick = async () => {
  if (!csvCrosstabResult || !csvCrosstabFile) return;
  const version = ++csvCrosstabRequestVersion;
  csvCrosstabBusy = true;
  csvCrosstabSetStatus('正在准备 CSV 下载…');
  csvCrosstabUpdateControls();
  try {
    const response = await api('/api/csv-crosstab/export', {method: 'POST', body: csvCrosstabForm()});
    const blob = await response.blob();
    if (version !== csvCrosstabRequestVersion) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'CSV交叉汇总.csv';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    csvCrosstabSetStatus('CSV 交叉汇总文件已下载。');
  } catch (error) {
    if (version === csvCrosstabRequestVersion) csvCrosstabSetStatus(`CSV 下载失败：${error.message || '请稍后重试。'}`, true);
  } finally {
    if (version === csvCrosstabRequestVersion) {
      csvCrosstabBusy = false;
      csvCrosstabUpdateControls();
    }
  }
};

csvCrosstabUpdateControls();
