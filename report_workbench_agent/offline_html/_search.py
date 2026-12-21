"""Self-contained controls and trusted script for offline report text search."""


SEARCH_TOOLBAR = """<section id="report-search-tools" class="report-search" role="search" aria-label="离线正文搜索">
<label for="report-search-input">搜索正文</label>
<input id="report-search-input" type="search" placeholder="输入关键词搜索正文" autocomplete="off" spellcheck="false" aria-describedby="report-search-status">
<span id="report-search-status" role="status" aria-live="polite">输入关键词搜索正文</span>
<div class="report-search-actions">
<button id="report-search-prev" type="button" disabled>上一处</button>
<button id="report-search-next" type="button" disabled>下一处</button>
<button id="report-search-clear" type="button" disabled>清空</button>
</div>
</section>
<noscript><p class="report-search-help">启用浏览器 JavaScript 后可在离线报告中搜索正文。</p></noscript>"""

SEARCH_CSS = """
.report-search{position:sticky;top:0;z-index:10;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:0 0 24px;padding:12px 16px;border:1px solid #cbd8dc;border-radius:10px;background:#f5faf9;color:#172a35;box-shadow:0 2px 8px #172a3512}
.report-search label{font-weight:700}
.report-search input{flex:1 1 180px;min-width:120px;max-width:100%;padding:7px 10px;border:1px solid #79928f;border-radius:6px;background:#fff;color:#172a35;font:inherit}
.report-search-actions{display:flex;gap:8px}
.report-search button{padding:6px 10px;border:1px solid #79928f;border-radius:6px;background:#fff;color:#176a61;font:inherit;cursor:pointer}
.report-search button:disabled{color:#647574;cursor:default;opacity:.65}
.report-search input:focus-visible,.report-search button:focus-visible{outline:2px solid #176a61;outline-offset:2px}
#report-search-status{font-size:.88rem}
.report-table-csv-download{display:block;margin:8px 0 20px;padding:6px 10px;border:1px solid #79928f;border-radius:6px;background:#fff;color:#176a61;font:inherit;cursor:pointer}
.report-table-csv-download:focus-visible{outline:2px solid #176a61;outline-offset:2px}
mark.report-search-match{background:#fff1a8;color:inherit;padding:0;scroll-margin-top:8rem}
mark.report-search-current{background:#ffbc66;outline:2px solid #a24800;outline-offset:1px}
@media print{
 .report-search,.report-search-help{display:none!important}
 .report-table-csv-download{display:none!important}
 mark.report-search-match,mark.report-search-current{background:transparent!important;color:inherit!important;outline:none!important}
}
"""

SEARCH_SCRIPT = r"""
(() => {
  "use strict";
  const input = document.getElementById("report-search-input");
  const status = document.getElementById("report-search-status");
  const previous = document.getElementById("report-search-prev");
  const next = document.getElementById("report-search-next");
  const clear = document.getElementById("report-search-clear");
  const root = document.querySelector("article") || document.querySelector("main") || document.body;
  if (!input || !status || !previous || !next || !clear || !root) return;

  const excluded = "script,style,noscript,template,svg,math,canvas,iframe,object,embed,input,textarea,select,button,.report-toc,#report-search-tools,.report-search-help,[hidden],[aria-hidden='true']";
  let replacements = [];
  let matches = [];
  let current = -1;
  let composing = false;

  function cellText(cell) {
    let text = "";
    function append(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        text += node.nodeValue || "";
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      if (node.tagName === "BR") {
        text += "\n";
        return;
      }
      for (const child of node.childNodes) append(child);
    }
    for (const child of cell.childNodes) append(child);
    return text;
  }

  function safeFilePart(value) {
    return value.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, "-").replace(/\s+/g, " ").trim();
  }

  function csvText(rows) {
    return rows.map(row => row.map(value => `"${value.replace(/"/g, '""')}"`).join(",")).join("\r\n");
  }

  function downloadTable(rows, fileName) {
    const blob = new Blob(["\uFEFF", csvText(rows)], {type: "text/csv;charset=utf-8"});
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = fileName;
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }

  let tableIndex = 0;
  let sectionName = "";
  for (const element of root.querySelectorAll("h1,h2,h3,h4,h5,h6,table")) {
    if (element.tagName !== "TABLE") {
      sectionName = element.textContent.replace(/\s+/g, " ").trim();
      continue;
    }
    tableIndex += 1;
    const rows = Array.from(element.rows, row => Array.from(row.cells, cellText));
    const safeSection = safeFilePart(sectionName);
    const fileName = `${safeSection ? `${safeSection}-` : ""}表格${tableIndex}.csv`;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "report-table-csv-download";
    button.textContent = "下载此表 CSV";
    button.addEventListener("click", () => downloadTable(rows, fileName));
    element.after(button);
  }

  function restore() {
    for (const replacement of replacements) {
      const first = replacement.nodes[0];
      first.before(replacement.original);
      for (const node of replacement.nodes) node.remove();
    }
    replacements = [];
    matches = [];
    current = -1;
  }

  function textRuns() {
    const runs = [];
    let text = "";
    let segments = [];

    function flush() {
      if (text.trim()) runs.push({text, segments});
      text = "";
      segments = [];
    }

    function visit(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        const start = text.length;
        text += node.data;
        segments.push({node, start, end: text.length});
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      if (node.matches(excluded)) {
        flush();
        return;
      }
      const style = window.getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse" || style.contentVisibility === "hidden") {
        flush();
        return;
      }
      const boundary = !["inline", "contents"].includes(style.display) || ["BR", "HR"].includes(node.tagName);
      if (boundary) flush();
      for (const child of node.childNodes) visit(child);
      if (boundary) flush();
    }

    visit(root);
    flush();
    return runs;
  }

  function activate(index) {
    if (!matches.length) return;
    if (current >= 0) {
      for (const mark of matches[current]) mark.classList.remove("report-search-current");
    }
    current = (index + matches.length) % matches.length;
    for (const mark of matches[current]) mark.classList.add("report-search-current");
    status.textContent = `第 ${current + 1} / ${matches.length} 处`;
    matches[current][0].scrollIntoView({block: "center", behavior: "auto"});
  }

  function search() {
    restore();
    const query = input.value;
    previous.disabled = true;
    next.disabled = true;
    clear.disabled = !query;
    if (!query.trim()) {
      status.textContent = "输入关键词搜索正文";
      return;
    }

    const expression = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu");
    const ranges = new Map();
    for (const run of textRuns()) {
      let segmentIndex = 0;
      for (const result of run.text.matchAll(expression)) {
        const start = result.index;
        const end = start + result[0].length;
        const group = [];
        matches.push(group);
        while (segmentIndex < run.segments.length && run.segments[segmentIndex].end <= start) segmentIndex += 1;
        for (let index = segmentIndex; index < run.segments.length && run.segments[index].start < end; index += 1) {
          const segment = run.segments[index];
          const nodeRanges = ranges.get(segment.node) || [];
          nodeRanges.push({start: Math.max(start, segment.start) - segment.start, end: Math.min(end, segment.end) - segment.start, group});
          ranges.set(segment.node, nodeRanges);
        }
      }
    }

    for (const [original, nodeRanges] of ranges) {
      const fragment = document.createDocumentFragment();
      let offset = 0;
      for (const range of nodeRanges) {
        if (range.start > offset) fragment.append(document.createTextNode(original.data.slice(offset, range.start)));
        const mark = document.createElement("mark");
        mark.className = "report-search-match";
        mark.textContent = original.data.slice(range.start, range.end);
        range.group.push(mark);
        fragment.append(mark);
        offset = range.end;
      }
      if (offset < original.data.length) fragment.append(document.createTextNode(original.data.slice(offset)));
      replacements.push({original, nodes: Array.from(fragment.childNodes)});
      original.replaceWith(fragment);
    }

    previous.disabled = !matches.length;
    next.disabled = !matches.length;
    if (matches.length) activate(0);
    else status.textContent = "未找到匹配内容（0 处）";
  }

  function reset() {
    input.value = "";
    search();
    input.focus({preventScroll: true});
  }

  input.addEventListener("input", () => {
    if (!composing) search();
  });
  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => {
    composing = false;
    search();
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing || composing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      activate(current + (event.shiftKey ? -1 : 1));
    } else if (event.key === "Escape") {
      event.preventDefault();
      reset();
    }
  });
  previous.addEventListener("click", () => activate(current - 1));
  next.addEventListener("click", () => activate(current + 1));
  clear.addEventListener("click", reset);
})();
"""
