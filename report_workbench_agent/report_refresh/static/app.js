const fileInput = document.querySelector('#csv-file');
const fileLabel = document.querySelector('#file-label');
const previewButton = document.querySelector('#preview-button');
const mappingPanel = document.querySelector('#mapping-panel');
const mappingFields = document.querySelector('#mapping-fields');
const columnPreview = document.querySelector('#column-preview');
const previewPanel = document.querySelector('#preview-panel');
const statusMessage = document.querySelector('#status');
const confirmStatus = document.querySelector('#confirm-status');
let savedTemplate;
let previewToken;

function setStatus(element, message, isError = false) {
  element.textContent = message;
  element.classList.toggle('error', isError);
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail || 'The request could not be completed.');
  return body;
}

function semanticFields(mapping) {
  return [
    ...Object.entries(mapping.dimensions || {}).map(([semantic, column]) => ({ kind: 'Dimension', semantic, column })),
    ...Object.entries(mapping.metrics || {}).map(([semantic, column]) => ({ kind: 'Metric', semantic, column })),
  ];
}

function selectedMapping() {
  const mapping = { dimensions: {}, metrics: {} };
  for (const select of mappingFields.querySelectorAll('select')) {
    mapping[select.dataset.group][select.dataset.semantic] = select.value;
  }
  return mapping;
}

function mappingIsComplete() {
  return [...mappingFields.querySelectorAll('select')].every(select => select.value);
}

function showColumnChanges(columns, changed) {
  const added = changed.added || [];
  const removed = changed.removed || [];
  columnPreview.replaceChildren();
  const label = document.createElement('strong');
  label.textContent = 'Columns';
  const details = document.createElement('span');
  details.textContent = `Current file: ${columns.current.join(', ') || 'none'}`;
  columnPreview.append(label, details);
  if (added.length || removed.length) {
    const change = document.createElement('span');
    change.className = 'changed';
    change.textContent = `Added: ${added.join(', ') || 'none'} · Removed: ${removed.join(', ') || 'none'}`;
    columnPreview.append(change);
  } else {
    const unchanged = document.createElement('span');
    unchanged.textContent = 'No column changes';
    columnPreview.append(unchanged);
  }
  columnPreview.hidden = false;
}

function showMapping(columns) {
  mappingFields.replaceChildren();
  for (const field of semanticFields(savedTemplate.source_mapping)) {
    const wrapper = document.createElement('div');
    wrapper.className = 'mapping-field';
    const label = document.createElement('label');
    const select = document.createElement('select');
    label.textContent = `${field.kind}: ${field.semantic}`;
    select.dataset.group = `${field.kind.toLowerCase()}s`;
    select.dataset.semantic = field.semantic;

    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = 'Select a source column';
    select.append(placeholder);
    for (const column of columns.current) {
      const option = document.createElement('option');
      option.value = column;
      option.textContent = column;
      select.append(option);
    }
    if (columns.current.includes(field.column)) select.value = field.column;
    select.addEventListener('change', () => {
      previewButton.disabled = !mappingIsComplete();
      previewPanel.hidden = true;
    });
    wrapper.append(label, select);
    mappingFields.append(wrapper);
  }
  mappingPanel.hidden = mappingFields.childElementCount === 0;
  previewButton.disabled = !mappingIsComplete();
}

function renderKpis(kpis) {
  const grid = document.querySelector('#kpi-comparison');
  grid.replaceChildren();
  for (const kpi of kpis) {
    const card = document.createElement('article');
    card.className = 'kpi-card';
    const title = document.createElement('h3');
    title.textContent = kpi.label;
    const values = document.createElement('div');
    values.className = 'kpi-values';
    for (const [label, value] of [['Prior', kpi.previous], ['Current', kpi.current]]) {
      const block = document.createElement('div');
      const caption = document.createElement('span');
      caption.textContent = label;
      const amount = document.createElement('strong');
      amount.textContent = value ?? '—';
      block.append(caption, amount);
      values.append(block);
    }
    const change = document.createElement('div');
    change.className = 'kpi-change';
    change.textContent = `Change ${kpi.delta ?? '—'}${kpi.delta_percent == null ? '' : ` · ${kpi.delta_percent}%`}`;
    card.append(title, values, change);
    grid.append(card);
  }
}

async function loadHistory() {
  const history = await requestJson('/api/history');
  const list = document.querySelector('#history-list');
  list.replaceChildren();
  if (!history.length) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = 'No confirmed refreshes yet.';
    list.append(empty);
    return;
  }
  for (const version of history) {
    const row = document.createElement('article');
    row.className = 'history-item';
    const description = document.createElement('div');
    const name = document.createElement('strong');
    name.textContent = version.source_name;
    const time = document.createElement('small');
    time.textContent = new Date(version.committed_at).toLocaleString();
    description.append(name, time);
    const links = document.createElement('div');
    links.className = 'history-links';
    for (const [label, url] of [['HTML', version.html_url], ['PDF', version.pdf_url]]) {
      const link = document.createElement('a');
      link.href = url;
      link.textContent = label;
      if (label === 'HTML') {
        link.target = '_blank';
        link.rel = 'noopener';
      }
      links.append(link);
    }
    row.append(description, links);
    list.append(row);
  }
}

fileInput.addEventListener('change', async () => {
  const file = fileInput.files[0];
  previewPanel.hidden = true;
  mappingPanel.hidden = true;
  columnPreview.hidden = true;
  previewButton.disabled = true;
  if (!file) {
    fileLabel.textContent = 'Choose a CSV file';
    return;
  }
  fileLabel.textContent = file.name;
  setStatus(statusMessage, 'Reading CSV columns…');
  try {
    const form = new FormData();
    form.append('file', file);
    const inspection = await requestJson('/api/inspect', { method: 'POST', body: form });
    const previous = new Set(savedTemplate.prior_columns || []);
    const current = new Set(inspection.columns);
    showColumnChanges(
      { current: inspection.columns },
      {
        added: inspection.columns.filter(column => !previous.has(column)),
        removed: (savedTemplate.prior_columns || []).filter(column => !current.has(column)),
      },
    );
    showMapping({ current: inspection.columns });
    setStatus(statusMessage, `${inspection.row_count} data rows ready for mapping.`);
  } catch (error) {
    setStatus(statusMessage, error.message, true);
  }
});

previewButton.addEventListener('click', async () => {
  const file = fileInput.files[0];
  if (!file) return;
  previewButton.disabled = true;
  setStatus(statusMessage, 'Calculating KPI and chart changes…');
  try {
    const form = new FormData();
    form.append('file', file);
    form.append('current_mapping_json', JSON.stringify(selectedMapping()));
    const preview = await requestJson('/api/preview', { method: 'POST', body: form });
    previewToken = preview.token;
    showColumnChanges(preview.columns, preview.changed_columns);
    renderKpis(preview.kpis);
    document.querySelector('#html-link').href = preview.html_url;
    document.querySelector('#pdf-link').href = preview.pdf_url;
    document.querySelector('#report-frame').src = preview.html_url;
    document.querySelector('#confirm-button').disabled = false;
    confirmStatus.textContent = '';
    previewPanel.hidden = false;
    setStatus(statusMessage, 'Review the comparison and confirm to replace the saved baseline.');
  } catch (error) {
    setStatus(statusMessage, error.message, true);
  } finally {
    previewButton.disabled = !mappingIsComplete();
  }
});

document.querySelector('#confirm-button').addEventListener('click', async event => {
  if (!previewToken) return;
  const button = event.currentTarget;
  button.disabled = true;
  setStatus(confirmStatus, 'Saving this report version…');
  try {
    const form = new FormData();
    form.append('token', previewToken);
    const saved = await requestJson('/api/confirm', { method: 'POST', body: form });
    document.querySelector('#html-link').href = saved.html_url;
    document.querySelector('#pdf-link').href = saved.pdf_url;
    document.querySelector('#report-frame').src = saved.html_url;
    previewToken = undefined;
    setStatus(confirmStatus, saved.message);
    await loadHistory();
  } catch (error) {
    setStatus(confirmStatus, error.message, true);
    button.disabled = false;
  }
});

async function start() {
  try {
    savedTemplate = await requestJson('/api/template');
    document.querySelector('#report-name').textContent = savedTemplate.name;
    await loadHistory();
  } catch (error) {
    setStatus(statusMessage, error.message, true);
  }
}

start();
