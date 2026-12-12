(function (global) {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const MAX_CHART_ROWS = 30;
  const clone = value => JSON.parse(JSON.stringify(value || []));

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function option(select, value, label) {
    const item = document.createElement('option');
    item.value = value;
    item.textContent = label;
    select.append(item);
  }

  function validValue(row) {
    if (row?.value === null || row?.value === undefined || row?.value === '') return null;
    const value = Number(row.value);
    return Number.isFinite(value) ? value : null;
  }

  function renderChart(host, rows, type, unit, emptyMessage = '请选择报告中的表格或上传 CSV 文件。') {
    host.replaceChildren();
    const chartRows = rows.slice(0, MAX_CHART_ROWS);
    const points = chartRows.map(row => validValue(row));
    const values = points.filter(value => value !== null);
    if (!values.length) {
      const hasLaterValues = rows.length > chartRows.length && rows.some(row => validValue(row) !== null);
      const message = hasLaterValues ? `前 ${chartRows.length} 项没有可绘制的数值，请查看底层汇总表或按数值排序。` : emptyMessage;
      host.append(element('p', 'chart-block-empty-state', message));
      return;
    }
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 720 300');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', type === 'line' ? '折线图预览' : '柱状图预览');
    const left = 56, right = 18, top = 20, bottom = 76;
    const width = 720 - left - right, height = 300 - top - bottom;
    const maximum = Math.max(0, ...values);
    const minimum = Math.min(0, ...values);
    const spread = maximum - minimum || 1;
    const y = value => top + (maximum - value) / spread * height;
    const zero = y(0);
    const axis = document.createElementNS(SVG, 'line');
    axis.setAttribute('x1', left); axis.setAttribute('x2', 702);
    axis.setAttribute('y1', zero); axis.setAttribute('y2', zero);
    axis.setAttribute('class', 'chart-block-axis'); svg.append(axis);
    const slot = width / chartRows.length;
    if (type === 'line') {
      const gap = chartRows.length > 1 ? width / (chartRows.length - 1) : 0;
      let segment = [];
      const drawSegment = () => {
        if (!segment.length) return;
        if (segment.length > 1) {
          const line = document.createElementNS(SVG, 'polyline');
          line.setAttribute('points', segment.map(point => `${point.x},${point.y}`).join(' '));
          line.setAttribute('class', 'chart-block-line'); svg.append(line);
        }
        segment.forEach(point => {
          const circle = document.createElementNS(SVG, 'circle');
          circle.setAttribute('cx', point.x); circle.setAttribute('cy', point.y);
          circle.setAttribute('r', 4); circle.setAttribute('class', 'chart-block-point'); svg.append(circle);
        });
        segment = [];
      };
      chartRows.forEach((row, index) => {
        const value = points[index];
        if (value === null) { drawSegment(); return; }
        segment.push({x: chartRows.length > 1 ? left + gap * index : left + width / 2, y: y(value)});
      });
      drawSegment();
    } else {
      const barWidth = Math.min(42, slot * .58);
      chartRows.forEach((row, index) => {
        const value = points[index];
        if (value === null) return;
        const bar = document.createElementNS(SVG, 'rect');
        const end = y(value), start = y(0);
        bar.setAttribute('x', left + slot * index + (slot - barWidth) / 2);
        bar.setAttribute('y', Math.min(start, end)); bar.setAttribute('width', barWidth);
        bar.setAttribute('height', Math.max(1, Math.abs(end - start))); bar.setAttribute('rx', 3);
        bar.setAttribute('class', 'chart-block-bar'); svg.append(bar);
      });
    }
    chartRows.forEach((row, index) => {
      const label = document.createElementNS(SVG, 'text');
      const x = type === 'line' && chartRows.length > 1 ? left + width * index / (chartRows.length - 1) : left + slot * (index + .5);
      label.setAttribute('x', x); label.setAttribute('y', 270);
      label.setAttribute('text-anchor', 'middle'); label.setAttribute('class', 'chart-block-label');
      label.textContent = String(row.category).slice(0, 24); svg.append(label);
    });
    if (unit) {
      const label = document.createElementNS(SVG, 'text');
      label.setAttribute('x', left); label.setAttribute('y', 14);
      label.setAttribute('class', 'chart-block-unit'); label.textContent = unit; svg.append(label);
    }
    host.append(svg);
    if (rows.length > chartRows.length) host.append(element('p', 'chart-block-chart-note', `图形显示前 ${chartRows.length} 项，共 ${rows.length} 项，完整数据见底层汇总表。`));
    if (rows.some(row => validValue(row) === null)) {
      const gap = type === 'line' && points.includes(null) ? '折线在缺失处断开。' : '';
      host.append(element('p', 'chart-block-chart-note', `汇总表中的缺失值以“—”显示，不补零。${gap}`));
    }
  }

  function valueColumnLabel(config, unit = config.unit || '') {
    if (config.aggregation === 'count') return '有效记录数（条）';
    const name = config.value_column || '数值';
    return unit && !name.endsWith(`（${unit}）`) && !name.endsWith(`(${unit})`) ? `${name}（${unit}）` : name;
  }

  function tableSourceError(table, config) {
    if (!table) return '来源表格不存在或已被移除，请重新选择报告表格。';
    if (table.error) return table.error;
    if (!table.columns.includes(config.category_column)) return '请选择存在的分类列';
    if (!table.columns.includes(config.value_column)) return '请选择存在的数值列';
    return Object.hasOwn(table.numeric_errors || {}, config.value_column) ? table.numeric_errors[config.value_column] : '';
  }

  function createCard(block, index, onEdit, onRemove) {
    const card = element('article', 'chart-block-saved');
    if (block.id) card.dataset.blockId = String(block.id);
    const heading = element('div', 'chart-block-saved-heading');
    const title = element('h4', '', block.title || `数据图表 ${index + 1}`);
    const controls = element('div', 'chart-block-card-actions');
    const edit = element('button', 'button secondary', '编辑'); edit.type = 'button'; edit.onclick = onEdit;
    const remove = element('button', 'button secondary', '移除'); remove.type = 'button'; remove.onclick = onRemove;
    controls.append(edit, remove); heading.append(title, controls); card.append(heading);
    if (block.source_name) card.append(element('p', 'chart-block-source', `来源：${block.source_name}${block.source_table_id ? `（报告表格）` : ''}`));
    if (block.source_error) card.append(element('p', 'chart-block-source-error', block.source_error));
    (block.warnings || []).forEach(warning => card.append(element('p', 'chart-block-chart-note', warning)));
    if (block.description) card.append(element('p', 'chart-block-description', block.description));
    const chart = element('div', 'chart-block-chart');
    const unit = block.aggregation === 'count' ? '条' : block.unit || '';
    renderChart(chart, block.source_error ? [] : (block.rows || []), block.chart_type || 'bar', unit, block.source_error || '暂无可绘制的有效数值，请检查数值列。'); card.append(chart);
    const details = document.createElement('details');
    const summary = document.createElement('summary'); summary.textContent = '查看底层汇总表'; details.append(summary);
    const wrap = element('div', 'chart-block-table-wrap');
    const table = document.createElement('table');
    const thead = document.createElement('thead'), header = document.createElement('tr');
    [block.category_column || '分类', valueColumnLabel(block)].forEach(value => {
      const th = document.createElement('th'); th.textContent = value; header.append(th);
    });
    thead.append(header); table.append(thead);
    const body = document.createElement('tbody');
    (block.rows || []).forEach(row => {
      const tr = document.createElement('tr');
      [row.category, row.value == null ? '—' : row.value].forEach(value => { const td = document.createElement('td'); td.textContent = String(value); tr.append(td); });
      body.append(tr);
    });
    table.append(body); wrap.append(table); details.append(wrap); card.append(details);
    return card;
  }

  function mount(root, options) {
    if (!(root instanceof Element)) throw new TypeError('图表编辑器需要一个容器元素');
    if (typeof options?.onPreview !== 'function') throw new TypeError('图表编辑器需要 onPreview 回调');
    const state = { blocks: clone(options.blocks), file: null, sourceName: '', sourceTableId: '', rows: [], columns: [], numericColumns: [], editingId: null, request: 0, rowCount: 0, tables: [], sourceRequest: 0, sourceError: '', warnings: [] };
    const form = element('div', 'chart-block-form');
    const sourceTools = element('div', 'chart-block-source-tools');
    const tableSelect = document.createElement('select'); tableSelect.setAttribute('aria-label', '报告中的表格');
    const refresh = element('button', 'button secondary', '刷新表格与图表'); refresh.type = 'button';
    sourceTools.append(field('报告中的表格', tableSelect), refresh);
    const uploadLabel = element('label', 'chart-block-upload', '上传 CSV 文件（也可从报告正文表格创建图表）');
    const fileInput = document.createElement('input'); fileInput.type = 'file'; fileInput.accept = '.csv,text/csv'; uploadLabel.append(fileInput);
    const controls = element('div', 'chart-block-controls');
    const category = document.createElement('select'), value = document.createElement('select');
    const aggregate = document.createElement('select'); option(aggregate, 'sum', '求和'); option(aggregate, 'count', '计数');
    const sort = document.createElement('select');
    [['source', '原始顺序（适合折线图）'], ['value_desc', '数值从高到低'], ['value_asc', '数值从低到高'], ['category_asc', '分类升序'], ['category_desc', '分类降序']].forEach(([key, label]) => option(sort, key, label));
    const chartType = document.createElement('select'); option(chartType, 'bar', '柱状图'); option(chartType, 'line', '折线图');
    controls.append(field('分类列', category), field('数值列', value), field('汇总方式', aggregate), field('排序', sort), field('图表类型', chartType));
    const numericHint = element('p', 'chart-block-numeric-hint', ''); numericHint.hidden = true;
    const title = document.createElement('input'); title.maxLength = 200; title.placeholder = '例如：各分类销售额';
    const unit = document.createElement('input'); unit.maxLength = 40; unit.placeholder = '例如：元';
    const description = document.createElement('textarea'); description.rows = 3; description.maxLength = 2000; description.placeholder = '补充数据范围或口径说明';
    const textFields = element('div', 'chart-block-text-fields');
    textFields.append(field('图表标题', title), field('单位', unit), field('数据说明', description));
    const status = element('p', 'chart-block-status'); status.setAttribute('role', 'status');
    const previewPanel = element('section', 'chart-block-preview');
    previewPanel.setAttribute('aria-label', '图表预览');
    const previewHeading = element('h4', 'chart-block-preview-title', '图表预览');
    const preview = element('div', 'chart-block-chart');
    previewPanel.append(previewHeading, preview);
    const tableDetails = document.createElement('details');
    const tableSummary = document.createElement('summary'); tableSummary.textContent = '预览底层汇总表'; tableDetails.append(tableSummary);
    const tableWrap = element('div', 'chart-block-table-wrap'); tableDetails.append(tableWrap);
    const insert = element('button', 'button primary', '插入当前报告'); insert.type = 'button'; insert.disabled = true;
    const cancel = element('button', 'button secondary', '取消编辑'); cancel.type = 'button'; cancel.hidden = true;
    const actions = element('div', 'chart-block-actions'); actions.append(insert, cancel);
    form.append(sourceTools, uploadLabel, controls, numericHint, textFields, previewPanel, tableDetails, status, actions);
    const list = element('div', 'chart-block-list');
    root.replaceChildren(form, list);

    function field(label, input) { const wrapper = element('label', '', label); wrapper.append(input); return wrapper; }

    function updatePreviewHeading() {
      previewHeading.textContent = title.value.trim() || '图表预览';
    }

    function setTextFields(block = {}) {
      title.value = block.title || ''; unit.value = block.unit || ''; description.value = block.description || '';
      updatePreviewHeading();
    }

    function previewUnit() {
      return aggregate.value === 'count' ? '条' : unit.value.trim();
    }

    function renderRowsTable(rows, config) {
      tableWrap.replaceChildren();
      if (!rows.length) return;
      const table = document.createElement('table'), head = document.createElement('thead'), headRow = document.createElement('tr');
      [config.category_column || '分类', valueColumnLabel(config, previewUnit())].forEach(text => {
        const th = document.createElement('th'); th.textContent = text; headRow.append(th);
      });
      head.append(headRow); table.append(head);
      const body = document.createElement('tbody');
      rows.forEach(row => { const tr = document.createElement('tr'); [row.category, row.value == null ? '—' : row.value].forEach(text => { const td = document.createElement('td'); td.textContent = String(text); tr.append(td); }); body.append(tr); });
      table.append(body); tableWrap.append(table);
    }

    function currentConfig() {
      return { category_column: category.value, value_column: value.value, aggregation: aggregate.value, sort_order: sort.value, chart_type: chartType.value };
    }

    function sortedRows(rows, order) {
      if (order === 'source') return rows.slice();
      return rows.slice().sort((left, right) => {
        if (order === 'category_asc' || order === 'category_desc') {
          const result = String(left.category).localeCompare(String(right.category), 'zh-CN');
          return order === 'category_desc' ? -result : result;
        }
        const leftValue = validValue(left), rightValue = validValue(right);
        if (leftValue === null || rightValue === null) return leftValue === rightValue ? 0 : (leftValue === null ? 1 : -1);
        const result = leftValue - rightValue;
        return order === 'value_asc' ? result : -result;
      });
    }

    function blockPayload(rows) {
      const result = { id: state.editingId || (global.crypto?.randomUUID ? global.crypto.randomUUID() : `chart-${Date.now()}-${Math.random().toString(36).slice(2)}`), row_count: state.rowCount,
        ...currentConfig(), source_name: state.sourceName, title: title.value.trim() || '数据图表', unit: unit.value.trim(),
        description: description.value.trim(), rows: clone(rows), warnings: clone(state.warnings) };
      if (state.sourceTableId) result.source_table_id = state.sourceTableId;
      return result;
    }

    function renderSaved() {
      list.replaceChildren();
      if (!state.blocks.length) { list.append(element('p', 'chart-block-empty', '尚未插入图表。')); return; }
      state.blocks.forEach((block, index) => {
        const card = createCard(block, index,
          () => loadBlock(block), () => { state.blocks.splice(index, 1); if (state.editingId === block.id) resetForm(); notify(); renderSaved(); });
        const reviewMarker = options.onReviewAnchor?.(block);
        if (reviewMarker) card.querySelector('.chart-block-saved-heading').append(reviewMarker);
        list.append(card);
      });
    }

    function notify() { options.onChange?.(clone(state.blocks)); }

    function setTableChoices(tables, selectedId = tableSelect.value) {
      state.tables = tables;
      tableSelect.replaceChildren(); option(tableSelect, '', tables.length ? '选择报告表格…' : '正文中未发现 Markdown 表格');
      tables.forEach(table => option(tableSelect, table.id, `${table.label || '报告表格'}（${table.row_count} 行）`));
      if (selectedId && !tables.some(table => table.id === selectedId)) option(tableSelect, selectedId, '当前来源表格已移除，请重新选择');
      tableSelect.value = selectedId;
      tableSelect.disabled = tables.length === 0;
    }

    function populateColumns(columns, numericColumns, selectedCategory = category.value, selectedValue = value.value) {
      state.columns = columns.slice(); state.numericColumns = numericColumns.slice();
      numericHint.hidden = !columns.length || numericColumns.length > 0;
      numericHint.textContent = numericHint.hidden ? '' : '未识别到有效数值列。请检查列中是否混入文字或单位，空值和“—”不会按 0 处理。';
      category.replaceChildren(); value.replaceChildren();
      columns.forEach(column => option(category, column, column));
      const candidates = numericColumns.length ? numericColumns : columns;
      candidates.forEach(column => option(value, column, column));
      if (selectedCategory && !columns.includes(selectedCategory)) option(category, selectedCategory, `${selectedCategory}（列已移除）`);
      if (selectedValue && !candidates.includes(selectedValue)) option(value, selectedValue, `${selectedValue}（无有效数值或列已移除）`);
      category.disabled = !columns.length; value.disabled = !columns.length;
      category.value = selectedCategory || columns[0] || '';
      value.value = selectedValue || candidates.find(column => column !== category.value) || candidates[0] || '';
    }

    function numericColumnsFromSample(sample, columns) {
      if (!Array.isArray(sample) || !sample.length) return [];
      return columns.filter(column => {
        const values = sample.map(row => row?.[column]).filter(value => value !== '' && value != null);
        return values.length > 0 && values.every(value => Number.isFinite(Number(value)));
      });
    }

    function resetForm() {
      state.sourceRequest += 1; state.request += 1; state.editingId = null; state.file = null; state.sourceName = ''; state.sourceTableId = ''; state.rows = []; state.sourceError = ''; state.warnings = []; state.rowCount = 0;
      fileInput.value = ''; tableSelect.value = ''; setTextFields();
      populateColumns([], [], '', ''); aggregate.disabled = false; sort.disabled = false;
      chartType.value = 'bar'; aggregate.value = 'sum'; sort.value = 'source';
      insert.textContent = '插入当前报告'; insert.disabled = true; cancel.hidden = true; status.textContent = '';
      renderChart(preview, [], 'bar', ''); renderRowsTable([], {});
    }

    function showSourceError(message) {
      state.rows = []; state.rowCount = 0; state.warnings = []; state.sourceError = message;
      renderChart(preview, [], chartType.value, previewUnit(), message); renderRowsTable([], currentConfig());
      status.textContent = message; insert.disabled = true;
    }

    async function requestTablePreview() {
      if (typeof options.onTablePreview !== 'function' || !state.sourceTableId) return;
      const request = ++state.request, sourceId = state.sourceTableId, config = currentConfig();
      const error = tableSourceError(state.tables.find(table => table.id === sourceId), config);
      if (error) return showSourceError(error);
      insert.disabled = true; status.textContent = '正在根据报告表格计算汇总…';
      try {
        const result = await options.onTablePreview(sourceId, config);
        if (result === null || request !== state.request || sourceId !== state.sourceTableId) return;
        const data = result?.block || result || {};
        const columns = result?.columns || data.columns;
        if (columns) populateColumns(columns, result.numeric_columns || data.numeric_columns || [], config.category_column, config.value_column);
        const rows = Array.isArray(data.rows) ? clone(data.rows) : [];
        if (data.source_error) { showSourceError(data.source_error); return; }
        state.rows = rows; state.rowCount = data.row_count || 0; state.sourceError = ''; state.warnings = clone(data.warnings || []);
        state.sourceName = data.source_name || state.tables.find(table => table.id === sourceId)?.label || '报告表格';
        renderChart(preview, rows, chartType.value, previewUnit(), '所选数值列没有可绘制的有效数值。');
        renderRowsTable(rows, currentConfig());
        const drawable = rows.some(row => validValue(row) !== null);
        insert.disabled = !drawable;
        status.textContent = drawable ? `已读取 ${state.rowCount} 行，汇总为 ${rows.length} 个分类。${state.warnings.join(' ')}` : '所选数值列没有可绘制的有效数值，请选择其他数值列。';
      } catch (error) {
        if (request === state.request && sourceId === state.sourceTableId) showSourceError(error.message || '无法读取来源表格。');
      }
    }

    function linkedBlockData(block, data, error = '') {
      const rows = Array.isArray(data.rows) ? clone(data.rows) : [];
      const message = error || data.source_error || (!rows.some(row => validValue(row) !== null) ? '所选数值列没有可绘制的有效数值，请选择其他数值列或补充数据。' : '');
      const result = {...block, rows: message ? [] : rows, row_count: data.row_count || 0,
        source_name: data.source_name || block.source_name, warnings: message ? [] : clone(data.warnings || [])};
      if (message) result.source_error = message; else delete result.source_error;
      return result;
    }

    function invalidateSources() {
      state.sourceRequest += 1;
      if (!state.sourceTableId) return;
      state.request += 1;
      state.rows = []; insert.disabled = true;
      status.textContent = '来源表格已更改，正在更新预览…';
      renderChart(preview, [], chartType.value, previewUnit(), status.textContent);
      renderRowsTable([], currentConfig());
    }

    async function refreshSources() {
      if (typeof options.onTables !== 'function') return;
      const request = ++state.sourceRequest;
      if (state.sourceTableId) { state.request += 1; insert.disabled = true; }
      try {
        const result = await options.onTables();
        if (result === null || request !== state.sourceRequest) return;
        const selected = state.sourceTableId || tableSelect.value;
        setTableChoices(result?.tables || [], selected);
        const tablesById = new Map(state.tables.map(table => [table.id, table]));
        const updates = await Promise.all(state.blocks.filter(block => block.source_table_id).map(async raw => {
          const block = clone(raw);
          const error = tableSourceError(tablesById.get(block.source_table_id), block);
          if (error) return {block, data: {}, error};
          if (typeof options.onTablePreview !== 'function') return null;
          try {
            const response = await options.onTablePreview(block.source_table_id, {
              category_column: block.category_column, value_column: block.value_column,
              aggregation: block.aggregation, sort_order: block.sort_order, chart_type: block.chart_type,
            });
            return response === null ? null : {block, data: response?.block || response || {}};
          } catch (error) {
            return {block, data: {}, error: error.message || '无法读取来源表格。'};
          }
        }));
        if (request !== state.sourceRequest) return;
        let changed = false;
        updates.forEach(update => {
          if (!update) return;
          const {block, data, error} = update;
          const index = state.blocks.findIndex(item => item.id === block.id);
          if (index < 0 || JSON.stringify(state.blocks[index]) !== JSON.stringify(block)) return;
          const next = linkedBlockData(block, data, error);
          if (JSON.stringify(next) !== JSON.stringify(block)) { state.blocks[index] = next; changed = true; }
        });
        if (changed) { renderSaved(); notify(); }
        if (state.sourceTableId) {
          const table = tablesById.get(state.sourceTableId);
          populateColumns(table?.columns || [], table?.numeric_columns || []);
          await requestTablePreview();
        }
        if (request === state.sourceRequest) return state.tables;
      } catch (error) {
        if (request !== state.sourceRequest) return;
        const message = error.message || '无法读取报告中的表格。';
        let changed = false;
        state.blocks = state.blocks.map(block => {
          if (!block.source_table_id) return block;
          const next = linkedBlockData(block, {}, message);
          if (JSON.stringify(next) !== JSON.stringify(block)) changed = true;
          return next;
        });
        if (changed) { renderSaved(); notify(); }
        if (state.sourceTableId) showSourceError(message);
        else if (!state.file && !state.editingId) status.textContent = message;
      }
    }

    async function loadBlock(block) {
      state.request += 1; state.editingId = block.id; state.file = null; state.sourceName = block.source_name || '';
      state.sourceTableId = block.source_table_id || ''; state.rows = block.source_error ? [] : clone(block.rows || []); state.rowCount = block.row_count || 0; state.sourceError = block.source_error || ''; state.warnings = clone(block.warnings || []);
      fileInput.value = '';
      aggregate.disabled = !state.sourceTableId; sort.disabled = false; aggregate.value = block.aggregation || 'sum';
      sort.value = block.sort_order || 'value_desc'; chartType.value = block.chart_type || 'bar';
      setTextFields(block);
      insert.textContent = '保存图表修改'; insert.disabled = !!block.source_error || !state.rows.some(row => validValue(row) !== null); cancel.hidden = false;
      renderChart(preview, state.rows, chartType.value, previewUnit(), state.sourceError || '暂无可绘制的有效数值。');
      renderRowsTable(state.rows, block);
      if (block.source_table_id) {
        setTableChoices(state.tables, block.source_table_id);
        const table = state.tables.find(item => item.id === block.source_table_id);
        populateColumns(table?.columns || [], table?.numeric_columns || [], block.category_column, block.value_column);
        await requestTablePreview();
      } else {
        tableSelect.value = '';
        populateColumns([], [], '', '');
        option(category, block.category_column || '', block.category_column || '分类');
        option(value, block.value_column || '', block.value_column || '数值');
        status.textContent = block.source_error || '正在编辑已保存的 CSV 汇总数据。若要更换列或汇总方式，请重新上传 CSV 文件。';
      }
      form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    async function requestPreview() {
      if (state.sourceTableId) { await requestTablePreview(); return; }
      if (!state.file) return;
      const file = state.file, request = ++state.request;
      insert.disabled = true; status.textContent = '正在计算汇总…';
      try {
        const result = await options.onPreview(file, currentConfig());
        if (request !== state.request || state.file !== file) return;
        if (result.columns) populateColumns(result.columns, result.numeric_columns || result.numericColumns || numericColumnsFromSample(result.preview, result.columns));
        state.rowCount = result.row_count || 0;
        const block = result.block || {};
        if (block.source_error) { showSourceError(block.source_error); return; }
        state.sourceError = ''; state.warnings = clone(block.warnings || result.warnings || []);
        state.rows = clone(block.rows || result.rows || result.data || []);
        renderChart(preview, state.rows, chartType.value, previewUnit(), '所选数值列没有可绘制的有效数值。');
        renderRowsTable(state.rows, currentConfig());
        const drawable = state.rows.some(row => validValue(row) !== null);
        status.textContent = drawable ? `已读取 ${state.rowCount} 行，汇总为 ${state.rows.length} 个分类。${state.warnings.join(' ')}` : `已读取 ${state.rowCount} 行，但所选数值列没有可绘制的有效数值。`;
        insert.disabled = !drawable;
      } catch (error) {
        if (request !== state.request) return;
        showSourceError(error.message || '无法读取 CSV。');
      }
    }

    async function selectTable(table) {
      if (!table) {
        if (state.editingId) tableSelect.value = state.sourceTableId;
        else resetForm();
        return;
      }
      state.request += 1; state.file = null; fileInput.value = '';
      tableSelect.value = table.id;
      state.sourceTableId = table.id; state.sourceError = ''; state.rows = []; state.rowCount = 0; state.warnings = [];
      aggregate.disabled = false; sort.disabled = false;
      if (state.editingId) {
        populateColumns(table.columns || [], table.numeric_columns || []);
      } else {
        aggregate.value = 'sum'; sort.value = 'source';
        setTextFields({title: table.label || '数据图表'});
        populateColumns(table.columns || [], table.numeric_columns || [], '', '');
      }
      state.sourceName = table.label || '报告表格';
      insert.disabled = true;
      renderChart(preview, [], chartType.value, previewUnit(), '正在根据报告表格计算汇总…'); renderRowsTable([], {});
      await requestTablePreview();
    }

    async function createFromTable(index, sourceTableId) {
      const editor = root.closest('details');
      if (editor) editor.open = true;
      resetForm();
      form.scrollIntoView({ behavior: 'smooth', block: 'start' });
      const request = state.request;
      const tables = await refreshSources();
      if (!tables || request !== state.request) return false;
      (tableSelect.disabled ? refresh : tableSelect).focus({ preventScroll: true });
      const table = sourceTableId ? tables.find(item => item.id === sourceTableId) : tables[index];
      if (!table) {
        showSourceError('报告表格已更改，请从下拉列表选择来源表格或先保存编辑。');
        return false;
      }
      await selectTable(table);
      return state.sourceTableId === table.id;
    }

    tableSelect.addEventListener('change', () => selectTable(state.tables.find(item => item.id === tableSelect.value)));
    refresh.addEventListener('click', () => refreshSources());

    fileInput.addEventListener('change', async () => {
      const file = fileInput.files?.[0]; if (!file) return;
      const request = ++state.request;
      state.sourceTableId = ''; tableSelect.value = ''; state.rows = []; state.rowCount = 0; state.sourceError = ''; state.warnings = [];
      state.file = file; state.sourceName = file.name; state.editingId = null;
      setTextFields({title: file.name.replace(/\.csv$/i, '')});
      insert.textContent = '插入当前报告'; insert.disabled = true; cancel.hidden = true;
      aggregate.disabled = false; sort.disabled = false;
      populateColumns([], [], '', '');
      status.textContent = '正在读取 CSV…';
      renderChart(preview, [], chartType.value, previewUnit(), '正在读取 CSV…'); renderRowsTable([], {});
      try {
        const result = await options.onPreview(file, null);
        if (state.file !== file || request !== state.request) return;
        state.rowCount = result.row_count || 0;
        populateColumns(result.columns || [], result.numeric_columns || result.numericColumns || numericColumnsFromSample(result.preview, result.columns || []), '', '');
        status.textContent = `已读取 ${state.rowCount} 行、${result.columns?.length || 0} 列，请设置分类和数值。`;
        await requestPreview();
      } catch (error) { if (state.file === file && request === state.request) showSourceError(error.message || '无法读取 CSV。'); }
    });
    [category, value, aggregate, sort].forEach(control => control.addEventListener('change', () => {
      if (state.file || state.sourceTableId) requestPreview();
      else if (state.editingId) {
        state.rows = sortedRows(state.rows, sort.value);
        renderChart(preview, state.rows, chartType.value, previewUnit()); renderRowsTable(state.rows, currentConfig());
      }
    }));
    chartType.addEventListener('change', () => {
      if (state.file || state.sourceTableId) requestPreview();
      else renderChart(preview, state.rows, chartType.value, previewUnit());
    });
    title.addEventListener('input', updatePreviewHeading);
    unit.addEventListener('input', () => {
      if (!state.rows.length) return;
      renderChart(preview, state.rows, chartType.value, previewUnit(), '暂无可绘制的有效数值。');
      renderRowsTable(state.rows, currentConfig());
    });
    insert.addEventListener('click', () => {
      if (insert.disabled || !state.rows.some(row => validValue(row) !== null)) return;
      const block = blockPayload(state.rows), index = state.blocks.findIndex(item => item.id === state.editingId);
      if (index >= 0) state.blocks[index] = block; else state.blocks.push(block);
      const message = index >= 0 ? '图表修改已更新，保存报告后生效。' : '图表已插入当前报告，请保存报告以保留修改。';
      notify(); renderSaved(); resetForm(); status.textContent = message;
    });
    cancel.addEventListener('click', resetForm);
    resetForm(); renderSaved();
    refreshSources();
    return { getBlocks: () => clone(state.blocks), setBlocks: blocks => { state.sourceRequest += 1; state.request += 1; state.blocks = clone(blocks); renderSaved(); refreshSources(); }, reset: resetForm, refreshSources, invalidateSources, createFromTable };
  }

  global.ReportChartBlocks = { mount };
})(window);
