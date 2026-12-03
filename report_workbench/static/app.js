"use strict";
const $ = id => document.getElementById(id);
let workspace = localStorage.getItem("report-workspace") || crypto.randomUUID();
localStorage.setItem("report-workspace", workspace);
let sources = [], activeId = null, stream = null, activeJob = null;
let selectionVersion = 0, historyVersion = 0;
let activeBatchId = null, batchVersion = 0, batchHistoryVersion = 0, compareVersion = 0;
const templateNames = {study:'学习复盘', comparison:'数据对比', overview:'资料综述'};
const statusNames = {queued:"等待中", running:"生成中", completed:"已完成", failed:"失败", cancelled:"已取消"};
const modeNames = {rules:"规则模式", model:"直接模型解读", agent:"报告 Agent"};

function notice(message = "") { $("notice").textContent = message; $("notice").hidden = !message; }
function textNode(tag, text, className) { const node=document.createElement(tag);node.textContent=text;if(className)node.className=className;return node; }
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
$("add-paste").onclick = () => { try {
  const kind = $("paste-kind").value;
  let name = $("paste-name").value.trim() || `粘贴资料-${sources.length+1}.${kind}`;
  if (!name.toLowerCase().endsWith(`.${kind}`)) name += `.${kind}`;
  addSource({name,kind,content:$("paste").value}); $("paste").value=""; $("paste-name").value="";
} catch(error) {notice(error.message);} };
$("sample-csv").onclick = () => { try { addSource({name:"合成样例-学习记录.csv",kind:"csv",content:"日期,主题,投入分钟,练习数\n2026-01-05,Python,45,3\n2026-01-06,数据分析,60,4\n2026-01-07,Python,30,2\n2026-01-08,开源阅读,50,1\n2026-01-09,数据分析,75,5\n"}); } catch(e){notice(e.message);} };
$("sample-notes").onclick = () => { try { addSource({name:"合成样例-开源项目笔记.md",kind:"md",content:"# 开源项目学习记录\n\n本周阅读了一个命令行工具的源码，重点追踪参数解析和错误处理。这里的内容是演示用合成笔记。\n\n## 已完成\n\n整理了三个使用示例，运行了项目自带的单元测试，并记录了安装步骤。\n\n## 待验证\n\n尚未验证 Windows 路径包含空格时的行为；下周计划增加一个最小复现场景。\n\n## 个人观察\n\n本周学习以阅读和小规模实验为主，尚不能据此评价项目整体质量。\n"}); } catch(e){notice(e.message);} };
$("mode").onchange = () => {$("mode-note").textContent = ({model:"模型模式会将统计与有限摘录发往已配置的接口；连接失败会明确报错。",agent:"Agent 自主选择检查资料或比较指标，最多 6 轮；动作可追溯，随时可取消。",rules:"规则模式生成真实统计和原文摘录，不推断全文含义。"})[$("mode").value];};

async function refreshHistory() {
  const version = ++historyVersion, requestedWorkspace = workspace;
  const current = () => version === historyVersion && requestedWorkspace === workspace;
  let jobs;
  try { jobs = await (await api("/api/jobs")).json(); }
  catch (error) { if (current()) throw error; return; }
  if (!current()) return;
  for(const id of ['compare-left','compare-right']) {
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
}
function renderJob(job) {
  activeJob=job;
  const running=["queued","running"].includes(job.status), done=job.status==="completed";
  $("progress-panel").hidden=false;$("progress").value=job.progress;$("stage").textContent=job.stage;$("cancel").hidden=!running;
  $("generate").disabled=running;$("result-empty").hidden=true;
  $("result-meta").hidden=!done;
  $("result-meta").textContent=`${job.title} · ${modeNames[job.mode]} · ${job.sources.length} 份输入 · ${new Date(job.created_at).toLocaleString("zh-CN")}`;
  $("agent-trace").hidden=job.mode!=="agent";$("trace-list").replaceChildren();
  (job.trace||[]).forEach(entry=>{const li=document.createElement("li");li.dataset.status=entry.status;const round=document.createElement("span");round.textContent=`第 ${entry.round} 轮`;const summary=document.createElement("span");summary.textContent=entry.summary+(entry.arguments?' · 参数 '+JSON.stringify(entry.arguments):'')+(entry.duration_ms!==undefined?` · ${entry.duration_ms} ms`:'')+(entry.kind==='model'&&entry.status==='completed'?' · tokens '+(entry.usage?JSON.stringify(entry.usage):'未提供'):'');li.append(round,summary);$("trace-list").append(li);});
  $("failure").hidden=done||running;$("failure").textContent=job.status==="cancelled"?"任务已取消，没有保存不完整报告。":job.error||"";
  ["export-md","export-html","print"].forEach(id=>$(id).disabled=!done);
  $("preview").hidden=!done;
  if(done) { const url=`/api/jobs/${job.id}/preview?workspace=${encodeURIComponent(workspace)}`;if($("preview").getAttribute("src")!==url) $("preview").src=url; }
}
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
  const version = ++selectionVersion, requestedWorkspace = workspace;
  const current = () => version === selectionVersion && activeId === id && requestedWorkspace === workspace;
  activeId=id;notice();if(stream){stream.close();stream=null;}
  activeJob=null;["preview","result-meta","cancel","progress-panel","agent-trace","failure"].forEach(panel=>$(panel).hidden=true);
  ["export-md","export-html","print"].forEach(button=>$(button).disabled=true);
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
    const data=await(await api("/api/jobs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({title:$("title").value.trim(),mode:$("mode").value,template:$("template").value || 'study',instruction:$("instruction").value,sources})})).json();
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
async function download(format) {
  if(activeJob?.id!==activeId || activeJob?.status!=="completed")return;
  const id=activeId, requestedWorkspace=workspace;
  try {
    const response=await api(`/api/jobs/${id}/export/${format}`), blob=await response.blob();
    if(workspace!==requestedWorkspace)return;
    const url=URL.createObjectURL(blob), link=document.createElement("a");link.href=url;link.download=`报告-${id.slice(0,8)}.${format}`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){if(workspace===requestedWorkspace)notice(e.message);}
}
$("export-md").onclick=()=>download("md");$("export-html").onclick=()=>download("html");
$("print").onclick=()=>{if(activeJob?.id===activeId && activeJob?.status==="completed")window.open(`/api/jobs/${activeId}/preview?workspace=${encodeURIComponent(workspace)}`,"_blank","noopener,noreferrer");};
function resetEditor() {
  selectionVersion++;
  batchVersion++;activeBatchId=null;compareVersion++;$('batch-panel').hidden=true;$('comparison').hidden=true;
  if(stream){stream.close();stream=null;}activeId=null;activeJob=null;sources=[];renderSources();notice();
  $("generate").disabled=false;$("progress-panel").hidden=true;$("result-empty").hidden=false;$("preview").hidden=true;$("failure").hidden=true;$("result-meta").hidden=true;$("agent-trace").hidden=true;
  ["export-md","export-html","print"].forEach(id=>$(id).disabled=true);$("title").focus();
}
$("new-report").onclick=()=>{resetEditor();refreshHistory().catch(e=>notice(e.message));};
$("refresh").onclick=()=>{if(activeId)selectJob(activeId).catch(e=>notice(e.message));else refreshHistory().catch(e=>notice(e.message));};
$("switch-workspace").onclick=()=>{workspace=crypto.randomUUID();localStorage.setItem("report-workspace",workspace);$("workspace-id").textContent=workspace.slice(0,8);resetEditor();$("history").replaceChildren();$('batch-history').replaceChildren();refreshHistory().catch(e=>notice(e.message));refreshBatches().catch(e=>notice(e.message));};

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
    const batch=await(await api('/api/batches',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:$('title').value.trim(),mode:$('mode').value,instruction:$('instruction').value,sources,templates,dependencies,retries:Number($('batch-retries').value)})})).json();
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
  }
}
$('weekly-file').onchange = async event => {
  const file = event.target.files[0];
  const version = ++weeklyLoadVersion;
  weeklyFile = null;
  weeklyBrief = null;
  weeklyDirty = false;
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
    notice();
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
function downloadWeeklyBrief(format) {
  if (!weeklyBrief || weeklyDirty) return;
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
