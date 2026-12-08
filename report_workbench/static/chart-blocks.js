(function (global) {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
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

  function renderChart(host, rows, type, unit) {
    host.replaceChildren();
    const chartRows = rows.slice(0, 30);
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 720 300');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', type === 'line' ? '折线图预览' : '柱状图预览');
    const left = 56, right = 18, top = 20, bottom = 76;
    const width = 720 - left - right, height = 300 - top - bottom;
    const values = chartRows.map(row => Number(row.value));
    const maximum = Math.max(0, ...values), minimum = Math.min(0, ...values);
    const spread = maximum - minimum || 1;
    const y = value => top + (maximum - value) / spread * height;
    const zero = y(0);
    const axis = document.createElementNS(SVG, 'line');
    axis.setAttribute('x1', left); axis.setAttribute('x2', 702);
    axis.setAttribute('y1', zero); axis.setAttribute('y2', zero);
    axis.setAttribute('class', 'chart-block-axis'); svg.append(axis);
    if (type === 'line' && chartRows.length > 0) {
      const line = document.createElementNS(SVG, 'polyline');
      const gap = chartRows.length > 1 ? width / (chartRows.length - 1) : 0;
      line.setAttribute('points', chartRows.map((row, index) => `${left + gap * index},${y(Number(row.value))}`).join(' '));
      line.setAttribute('class', 'chart-block-line'); svg.append(line);
      chartRows.forEach((row, index) => {
        const point = document.createElementNS(SVG, 'circle');
        point.setAttribute('cx', left + gap * index); point.setAttribute('cy', y(Number(row.value)));
        point.setAttribute('r', 4); point.setAttribute('class', 'chart-block-point'); svg.append(point);
      });
    } else if (chartRows.length > 0) {
      const slot = width / chartRows.length, barWidth = Math.min(42, slot * .58);
      chartRows.forEach((row, index) => {
        const value = Number(row.value), bar = document.createElementNS(SVG, 'rect');
        const end = y(value), start = y(0);
        bar.setAttribute('x', left + slot * index + (slot - barWidth) / 2);
        bar.setAttribute('y', Math.min(start, end)); bar.setAttribute('width', barWidth);
        bar.setAttribute('height', Math.max(1, Math.abs(end - start))); bar.setAttribute('rx', 3);
        bar.setAttribute('class', 'chart-block-bar'); svg.append(bar);
      });
    }
    const slot = chartRows.length ? width / chartRows.length : width;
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
    if (!chartRows.length) {
      const label = document.createElementNS(SVG, 'text');
      label.setAttribute('x', 360); label.setAttribute('y', 150); label.setAttribute('text-anchor', 'middle');
      label.setAttribute('class', 'chart-block-label'); label.textContent = '选择 CSV 并设置字段以预览图表'; svg.append(label);
    }
    host.append(svg);
    if (rows.length > 30) host.append(element('p', 'chart-block-chart-note', '图形显示前 30 项，完整数据见底层汇总表。'));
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
    if (block.description) card.append(element('p', 'chart-block-description', block.description));
    const chart = element('div', 'chart-block-chart');
    renderChart(chart, block.rows || [], block.chart_type || 'bar', block.unit || ''); card.append(chart);
    const details = document.createElement('details');
    const summary = document.createElement('summary'); summary.textContent = '查看底层汇总表'; details.append(summary);
    const wrap = element('div', 'chart-block-table-wrap');
    const table = document.createElement('table');
    const thead = document.createElement('thead'), header = document.createElement('tr');
    [block.category_column || '分类', `${block.aggregation === 'count' ? '记录数' : (block.value_column || '数值')}${block.unit ? `（${block.unit}）` : ''}`].forEach(value => {
      const th = document.createElement('th'); th.textContent = value; header.append(th);
    });
    thead.append(header); table.append(thead);
    const body = document.createElement('tbody');
    (block.rows || []).forEach(row => {
      const tr = document.createElement('tr');
      [row.category, row.value].forEach(value => { const td = document.createElement('td'); td.textContent = String(value); tr.append(td); });
      body.append(tr);
    });
    table.append(body); wrap.append(table); details.append(wrap); card.append(details);
    return card;
  }

  function mount(root, options) {
    if (!(root instanceof Element)) throw new TypeError('图表编辑器需要一个容器元素');
    if (typeof options?.onPreview !== 'function') throw new TypeError('图表编辑器需要 onPreview 回调');
    const state = { blocks: clone(options.blocks), file: null, sourceName: '', rows: [], columns: [], numericColumns: [], editingId: null, request: 0, rowCount: 0 };
    const form = element('div', 'chart-block-form');
    const uploadLabel = element('label', 'chart-block-upload', '上传 CSV 文件');
    const fileInput = document.createElement('input'); fileInput.type = 'file'; fileInput.accept = '.csv,text/csv'; uploadLabel.append(fileInput);
    const controls = element('div', 'chart-block-controls');
    const category = document.createElement('select'), value = document.createElement('select');
    const aggregate = document.createElement('select'); option(aggregate, 'sum', '求和'); option(aggregate, 'count', '计数');
    const sort = document.createElement('select');
    [['value_desc', '数值从高到低'], ['value_asc', '数值从低到高'], ['category_asc', '分类升序'], ['category_desc', '分类降序']].forEach(([key, label]) => option(sort, key, label));
    const chartType = document.createElement('select'); option(chartType, 'bar', '柱状图'); option(chartType, 'line', '折线图');
    const field = (label, input) => { const wrapper = element('label', '', label); wrapper.append(input); return wrapper; };
    controls.append(field('分类列', category), field('数值列', value), field('汇总方式', aggregate), field('排序', sort), field('图表类型', chartType));
    const title = document.createElement('input'); title.maxLength = 200; title.placeholder = '例如：各分类销售额';
    const unit = document.createElement('input'); unit.maxLength = 40; unit.placeholder = '例如：元';
    const description = document.createElement('textarea'); description.rows = 3; description.maxLength = 2000; description.placeholder = '补充数据范围或口径说明';
    const textFields = element('div', 'chart-block-text-fields');
    textFields.append(field('图表标题', title), field('单位', unit), field('数据说明', description));
    const status = element('p', 'chart-block-status'); status.setAttribute('role', 'status');
    const preview = element('div', 'chart-block-chart');
    const tableDetails = document.createElement('details');
    const tableSummary = document.createElement('summary'); tableSummary.textContent = '预览底层汇总表'; tableDetails.append(tableSummary);
    const tableWrap = element('div', 'chart-block-table-wrap'); tableDetails.append(tableWrap);
    const insert = element('button', 'button primary', '插入当前报告'); insert.type = 'button'; insert.disabled = true;
    const cancel = element('button', 'button secondary', '取消编辑'); cancel.type = 'button'; cancel.hidden = true;
    const actions = element('div', 'chart-block-actions'); actions.append(insert, cancel);
    form.append(uploadLabel, controls, textFields, preview, tableDetails, status, actions);
    const list = element('div', 'chart-block-list');
    root.replaceChildren(form, list);

    function renderRowsTable(rows, config) {
      tableWrap.replaceChildren();
      if (!rows?.length) { tableWrap.append(element('p', 'chart-block-empty', '暂无汇总数据。')); return; }
      const table = document.createElement('table'), head = document.createElement('thead'), headRow = document.createElement('tr');
      [config.category_column || '分类', config.aggregation === 'count' ? '记录数' : (config.value_column || '数值')].forEach(text => {
        const th = document.createElement('th'); th.textContent = text; headRow.append(th);
      });
      head.append(headRow); table.append(head);
      const body = document.createElement('tbody');
      rows.forEach(row => { const tr = document.createElement('tr'); [row.category, row.value].forEach(text => { const td = document.createElement('td'); td.textContent = String(text); tr.append(td); }); body.append(tr); });
      table.append(body); tableWrap.append(table);
    }

    function currentConfig() {
      return { category_column: category.value, value_column: value.value, aggregation: aggregate.value, sort_order: sort.value, chart_type: chartType.value };
    }

    function sortedRows(rows, order) {
      return rows.slice().sort((left, right) => {
        if (order === 'category_asc' || order === 'category_desc') {
          const result = String(left.category).localeCompare(String(right.category), 'zh-CN');
          return order === 'category_desc' ? -result : result;
        }
        const result = Number(left.value) - Number(right.value);
        return order === 'value_asc' ? result : -result;
      });
    }

    function blockPayload(rows) {
      return { id: state.editingId || (global.crypto?.randomUUID ? global.crypto.randomUUID() : `chart-${Date.now()}-${Math.random().toString(36).slice(2)}`), row_count: state.rowCount,
        ...currentConfig(), source_name: state.sourceName, title: title.value.trim() || '数据图表', unit: unit.value.trim(),
        description: description.value.trim(), rows: clone(rows) };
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

    function resetForm() {
      state.editingId = null; state.file = null; state.sourceName = ''; state.rows = [];
      state.rowCount = 0;
      fileInput.value = ''; title.value = ''; unit.value = ''; description.value = '';
      category.replaceChildren(); value.replaceChildren();
      category.disabled = true; value.disabled = true; aggregate.disabled = false; sort.disabled = false;
      chartType.value = 'bar'; aggregate.value = 'sum'; sort.value = 'value_desc';
      insert.textContent = '插入当前报告'; insert.disabled = true; cancel.hidden = true; status.textContent = '';
      renderChart(preview, [], 'bar', ''); renderRowsTable([], {});
    }

    function loadBlock(block) {
      state.editingId = block.id; state.file = null; state.sourceName = block.source_name || '';
      state.rows = clone(block.rows || []); state.columns = []; state.rowCount = block.row_count || 0;
      category.replaceChildren(); option(category, block.category_column || '', block.category_column || '分类');
      value.replaceChildren(); option(value, block.value_column || '', block.value_column || '数值');
      category.disabled = true; value.disabled = true; aggregate.disabled = true; sort.disabled = false; aggregate.value = block.aggregation || 'sum';
      sort.value = block.sort_order || 'value_desc'; chartType.value = block.chart_type || 'bar';
      title.value = block.title || ''; unit.value = block.unit || ''; description.value = block.description || '';
      insert.textContent = '保存图表修改'; insert.disabled = false; cancel.hidden = false; status.textContent = '正在编辑已保存图表。';
      renderChart(preview, block.rows || [], chartType.value, unit.value); renderRowsTable(block.rows || [], block);
      form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    async function requestPreview() {
      if (!state.file) {
        if (state.editingId) {
          renderChart(preview, state.rows, chartType.value, unit.value);
          renderRowsTable(state.rows, currentConfig());
        }
        return;
      }
      const file = state.file;
      const request = ++state.request;
      insert.disabled = true; status.textContent = '正在计算汇总…';
      try {
        const result = await options.onPreview(file, currentConfig());
        if (request !== state.request || state.file !== file) return;
        if (result.columns) populateColumns(result.columns, result.numeric_columns || result.numericColumns || numericColumnsFromSample(result.preview, result.columns));
        state.rowCount = result.row_count || 0;
        const block = result.block || {};
        state.rows = clone(block.rows || result.rows || result.data || []);
        renderChart(preview, state.rows, chartType.value, unit.value);
        renderRowsTable(state.rows, currentConfig());
        status.textContent = state.rows.length ? `已读取 ${state.rowCount} 行，汇总为 ${state.rows.length} 个分类。` : `已读取 ${state.rowCount} 行，请检查所选列。`;
        insert.disabled = state.rows.length === 0;
      } catch (error) {
        if (request !== state.request) return;
        status.textContent = error.message || '无法读取 CSV。'; insert.disabled = true;
      }
    }

    function populateColumns(columns, numericColumns) {
      const currentCategory = category.value, currentValue = value.value;
      state.columns = columns.slice(); state.numericColumns = numericColumns.slice();
      category.replaceChildren(); value.replaceChildren();
      columns.forEach(column => option(category, column, column));
      const candidates = numericColumns.length ? numericColumns : columns;
      candidates.forEach(column => option(value, column, column));
      category.disabled = false; value.disabled = false;
      if (columns.includes(currentCategory)) category.value = currentCategory;
      else category.value = columns[0] || '';
      if (candidates.includes(currentValue)) value.value = currentValue;
      else value.value = candidates.find(column => column !== category.value) || candidates[0] || '';
    }

    function numericColumnsFromSample(sample, columns) {
      if (!Array.isArray(sample) || !sample.length) return [];
      return columns.filter(column => sample.some(row => row?.[column] !== '' && row?.[column] != null) &&
        sample.filter(row => row?.[column] !== '' && row?.[column] != null).every(row => Number.isFinite(Number(row[column]))));
    }

    fileInput.addEventListener('change', async () => {
      const file = fileInput.files?.[0]; if (!file) return;
      state.request += 1; state.rows = [];
      state.file = file; state.sourceName = file.name; state.editingId = null;
      title.value = file.name.replace(/\.csv$/i, ''); unit.value = ''; description.value = '';
      insert.textContent = '插入当前报告'; insert.disabled = true; cancel.hidden = true;
      aggregate.disabled = false; sort.disabled = false;
      category.disabled = true; value.disabled = true; category.replaceChildren(); value.replaceChildren();
      try {
        const result = await options.onPreview(file, null);
        if (state.file !== file) return;
        state.rowCount = result.row_count || 0;
        populateColumns(result.columns || [], result.numeric_columns || result.numericColumns || numericColumnsFromSample(result.preview, result.columns || []));
        status.textContent = `已读取 ${state.rowCount} 行、${result.columns?.length || 0} 列，请设置分类和数值。`;
        await requestPreview();
      } catch (error) { status.textContent = error.message || '无法读取 CSV。'; }
    });
    [category, value, aggregate, sort].forEach(control => control.addEventListener('change', () => {
      if (state.file) requestPreview();
      else if (state.editingId) {
        state.rows = sortedRows(state.rows, sort.value);
        renderChart(preview, state.rows, chartType.value, unit.value); renderRowsTable(state.rows, currentConfig());
      }
    }));
    chartType.addEventListener('change', () => {
      if (state.file) requestPreview();
      else { renderChart(preview, state.rows, chartType.value, unit.value); }
    });
    [title, unit, description].forEach(control => control.addEventListener('input', () => renderChart(preview, state.rows, chartType.value, unit.value)));
    insert.addEventListener('click', () => {
      if (!state.rows.length) return;
      const block = blockPayload(state.rows);
      const index = state.blocks.findIndex(item => item.id === state.editingId);
      if (index >= 0) state.blocks[index] = block; else state.blocks.push(block);
      const message = index >= 0 ? '图表修改已更新，保存报告后生效。' : '图表已插入当前报告，请保存报告以保留修改。';
      notify(); renderSaved(); resetForm(); status.textContent = message;
    });
    cancel.addEventListener('click', resetForm);
    renderChart(preview, [], 'bar', ''); renderRowsTable([], {}); renderSaved();
    return { getBlocks: () => clone(state.blocks), setBlocks: blocks => { state.blocks = clone(blocks); renderSaved(); }, reset: resetForm };
  }

  global.ReportChartBlocks = { mount };
})(window);
