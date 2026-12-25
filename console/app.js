/* CNC 集成终端 — 无构建步骤的原生 JS 控制台 */
'use strict';

const $ = (id) => document.getElementById(id);

const MODE_LABEL = {
  freecad: '外部 · FreeCAD CAM',
  opencamlib: '外部 · OpenCAMLib',
  hybrid_freecad: '混合 · AICNC + FreeCAD',
  hybrid_ocl: '混合 · AICNC + OpenCAMLib',
  extrusion: '型材 · 多面加工（调转装夹）',
  autocam: '实件 · 自动编程（参考 NC）',
  builtin: '原生 · AICNC Studio',
};

const state = {
  examples: [],
  currentId: null,
  machines: [],
  engines: null,
  lastResult: null,
  lastPayload: null,
  lastMode: null,
  extrusion: null,
  extrusionIndex: 0,
  extrusionElapsed: 0,
  autocam: null,
  autocamIndex: 0,
  autocamElapsed: 0,
  gcodeFiles: [],
  currentGcode: 0,
  glineEls: new Map(),
  gcodeSegMap: null,
  gcodeLastSeg: null,
  gcodeActiveKey: null,
  gcodeActiveEl: null,
  gcodeWindowStart: 0,
  gcodeWindowSize: 4000,
  gcodeTotalLines: 0,
  running: false,
  lastProbe: null,
  _rt: null,
};

let EMPTY_HTML = '';

function esc(v) {
  return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

function ts() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function log(message, kind) {
  const pre = $('log');
  const line = document.createElement('span');
  line.className = 'line ' + (kind || 'info');
  const stamp = document.createElement('span');
  stamp.className = 'ts';
  stamp.textContent = ts();
  line.appendChild(stamp);
  line.appendChild(document.createTextNode(String(message)));
  pre.appendChild(line);
  pre.scrollTop = pre.scrollHeight;
}

function setConn(ok, text) {
  const el = $('connBadge');
  el.className = 'chip ' + (ok ? 'ok' : 'err');
  el.textContent = text;
}

function setRunStatus(text, kind) {
  const el = $('runStatus');
  el.textContent = text || '';
  el.style.color = kind === 'err' ? 'var(--red)' : kind === 'ok' ? 'var(--teal)' : 'var(--muted)';
}

function detailText(detail) {
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    if (detail.message) {
      return [detail.message, detail.error, ...(detail.warnings || [])].filter(Boolean).join('\n');
    }
    try { return JSON.stringify(detail, null, 2); } catch (e) { return String(detail); }
  }
  return String(detail === undefined ? '' : detail);
}

async function api(path, options) {
  const res = await fetch(path, options || {});
  let data;
  const text = await res.text();
  try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text }; }
  if (!res.ok) {
    const msg = data && data.detail !== undefined ? detailText(data.detail) : (text || ('HTTP ' + res.status));
    throw new Error('HTTP ' + res.status + ': ' + msg);
  }
  return data;
}

function fmtTime(sec) {
  const n = Number(sec);
  if (!isFinite(n)) return '—';
  if (n >= 3600) return (n / 3600).toFixed(2) + ' 小时';
  if (n >= 60) return Math.floor(n / 60) + ' 分 ' + (n % 60).toFixed(1) + ' 秒';
  return n.toFixed(1) + ' 秒';
}

/* ---------------- engines ---------------- */

async function loadEngines() {
  try {
    const data = await api('/api/integration/engines');
    state.engines = data.engines || {};
    renderEngines(data.engines || {});
    setConn(true, 'API 已连接');
  } catch (e) {
    setConn(false, 'API 未连接');
    $('engineStrip').innerHTML = '<div class="engine-loading">无法获取引擎状态：' + esc(e.message) + '</div>';
    log('引擎状态获取失败: ' + e.message, 'err');
  }
}

function renderEngines(engines) {
  const meta = [
    ['builtin', 'AICNC 原生', 'MIT'],
    ['freecad', 'FreeCAD CAM', 'LGPL-2.1'],
    ['opencamlib', 'OpenCAMLib', 'LGPL-2.1'],
    ['hybrid', '混合引擎', 'AICNC + 外部'],
  ];
  $('engineStrip').innerHTML = meta.map(([key, name, tag]) => {
    const info = engines[key] || {};
    const on = !!info.available;
    let detail = info.info || info.description || '';
    if (key === 'freecad' && info.command) {
      detail = (info.info ? info.info + ' · ' : '') + info.command;
    } else if (key === 'opencamlib' && info.python) {
      detail = (info.info ? info.info + ' · ' : '') + info.python;
    }
    return '<div class="engine-card ' + (on ? 'on' : 'off') + '">' +
      '<span class="dot"></span><div style="min-width:0">' +
      '<div class="engine-name">' + esc(name) + ' <span class="engine-tag">' + esc(tag) + '</span> ' +
      '<span class="hint">' + (on ? '● 可用' : '○ 不可用') + '</span></div>' +
      '<div class="engine-info" title="' + esc(detail) + '">' + esc(detail) + '</div>' +
      '</div></div>';
  }).join('');
}

/* ---------------- presets / examples ---------------- */

async function loadPresets() {
  try {
    const data = await api('/api/presets');
    state.machines = data.machines || [];
    const sel = $('machineSelect');
    sel.innerHTML = state.machines.map((m) =>
      '<option value="' + esc(m.id) + '">' + esc(m.short_name || m.name || m.id) + '</option>'
    ).join('');
    syncMachineFromPlan();
  } catch (e) {
    log('读取 /api/presets 失败（机床下拉不可用，可直接编辑 JSON 中的 machine_id）: ' + e.message, 'warn');
  }
}

function syncMachineFromPlan() {
  const mode = $('modeSelect').value;
  const ta = (mode === 'extrusion' || mode === 'autocam') ? $('specInput') : $('planInput');
  let p;
  try { p = JSON.parse(ta.value); } catch (e) { return; }
  const sel = $('machineSelect');
  if (!p.machine_id) return;
  if (!Array.from(sel.options).some((o) => o.value === p.machine_id)) {
    const opt = document.createElement('option');
    opt.value = p.machine_id;
    opt.textContent = p.machine_id;
    sel.appendChild(opt);
  }
  sel.value = p.machine_id;
}

async function loadExamples() {
  try {
    const [stdRes, extRes, autoRes] = await Promise.allSettled([
      api('/api/integration/examples'),
      api('/api/extrusion/examples'),
      api('/api/autocam/examples'),
    ]);
    const list = [];
    if (stdRes.status === 'fulfilled') list.push(...(stdRes.value.examples || []));
    else log('读取标准示例失败: ' + (stdRes.reason && stdRes.reason.message), 'warn');
    if (extRes.status === 'fulfilled') list.push(...(extRes.value.examples || []));
    else log('读取型材示例失败: ' + (extRes.reason && extRes.reason.message), 'warn');
    if (autoRes.status === 'fulfilled') list.push(...(autoRes.value.examples || []));
    else log('读取实件自动编程案例失败: ' + (autoRes.reason && autoRes.reason.message), 'warn');
    state.examples = list;
    const sel = $('exampleSelect');
    sel.innerHTML = state.examples.map((x) =>
      '<option value="' + esc(x.id) + '">' + esc(x.title) + '</option>'
    ).join('');
    if (!state.examples.length) {
      log('后端没有返回示例，可直接粘贴 JSON 使用。', 'warn');
      return;
    }
    const preferred = state.examples.find((x) => x.id === 'autocam_lower_aluminum') || state.examples.find((x) => x.id === 'ocl_parallel') || state.examples[0];
    applyExample(preferred.id);
  } catch (e) {
    log('读取示例失败: ' + e.message, 'err');
  }
}

function applyModeUI(mode) {
  const isBuiltin = mode === 'builtin';
  const isExtrusion = mode === 'extrusion';
  const isAutocam = mode === 'autocam';
  $('modeSelect').value = mode;
  $('modeBadge').textContent = MODE_LABEL[mode] || mode;
  $('specInput').disabled = isBuiltin || isAutocam;
  $('uploadBtn').disabled = isBuiltin || isAutocam;
  $('uploadBtn').textContent = isExtrusion ? '⇪ 上传 DXF 截面' : '⇪ 上传模型';
  $('probeBtn').disabled = isBuiltin || isExtrusion || isAutocam;
  $('formatSpecBtn').disabled = isBuiltin || isAutocam;
  $('machineSelect').disabled = isAutocam;
  const specTab = document.querySelector('.tab[data-tab="spec"]');
  const planTab = document.querySelector('.tab[data-tab="plan"]');
  specTab.disabled = isBuiltin;
  planTab.disabled = isExtrusion || isAutocam;
  specTab.textContent = isExtrusion ? '① 型材作业 JSON' : (isAutocam ? '① 实件案例信息（只读）' : '① 外部引擎 spec');
  $('specFieldTitle').textContent = isExtrusion
    ? '型材多面加工作业（JSON）'
    : (isAutocam ? '实件自动编程案例 · 只读信息' : 'worker 作业规格（JSON）');
  $('specFieldHint').textContent = isExtrusion
    ? 'profile 截面 + length + tools + setups[{face, operations}]'
    : (isAutocam ? '下铝件 AL6063-T5 · 806.99 mm · S1/S2 参考 NC' : 'FreeCAD / OCL 输入：刀具、工序、模型路径');
  if (isBuiltin) switchTab('plan');
  else switchTab('spec');
}

function applyExample(id) {
  const c = state.examples.find((x) => x.id === id);
  if (!c) return;
  state.currentId = id;
  $('exampleSelect').value = id;
  applyModeUI(c.mode);
  $('exampleDesc').textContent = c.description || '';
  const isBuiltin = c.mode === 'builtin';
  const isExtrusion = c.mode === 'extrusion';
  const isAutocam = c.mode === 'autocam';
  if (isExtrusion || isAutocam) {
    $('specInput').value = JSON.stringify(c.spec, null, 2);
    $('planInput').value = '{}';
  } else {
    $('planInput').value = JSON.stringify(c.plan_request, null, 2);
    $('specInput').value = isBuiltin
      ? '// 原生 AICNC 模式：不需要外部引擎 spec。\n// 请编辑 plan_request，然后点击“运行计划”。'
      : JSON.stringify(c.spec, null, 2);
  }
  $('probeBox').classList.add('hidden');
  $('probeBox').innerHTML = '';
  state.lastProbe = null;
  syncMachineFromPlan();
  clearResult();
  log('已载入示例 [' + c.title + '] · 模式 ' + (MODE_LABEL[c.mode] || c.mode), 'info');
  if (isAutocam) {
    runAutocamCase(c.spec && c.spec.case_id);
  }
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
  $('tab-spec').classList.toggle('hidden', name !== 'spec');
  $('tab-plan').classList.toggle('hidden', name !== 'plan');
}

function clearResult() {
  state.lastResult = null;
  state.extrusion = null;
  state.extrusionIndex = 0;
  state.autocam = null;
  state.autocamIndex = 0;
  state.gcodeFiles = [];
  state.currentGcode = 0;
  state.gcodeSegMap = null;
  state.gcodeLastSeg = null;
  state.gcodeActiveKey = null;
  state.gcodeActiveEl = null;
  state.glineEls = new Map();
  if (state.gl) {
    dispose3D();
    $('tp3dStatus').textContent = '加载三维引擎…';
  }
  $('resultBody').classList.add('hidden');
  $('emptyState').classList.remove('hidden');
  $('emptyState').innerHTML = EMPTY_HTML;
  $('resultMeta').textContent = '';
  $('extrusionBanner').classList.add('hidden');
  $('extrusionBanner').innerHTML = '';
  $('setupTabs').classList.add('hidden');
  $('setupTabs').innerHTML = '';
  $('showModelMeshWrap').classList.add('hidden');
  $('showModelMesh').checked = true;
  $('showStockVoxels').parentElement.classList.add('hidden');
}

function formatJsonField(id) {
  const ta = $(id);
  try {
    const obj = JSON.parse(ta.value);
    ta.value = JSON.stringify(obj, null, 2);
    log('JSON 已格式化', 'info');
  } catch (e) {
    log('JSON 解析失败: ' + e.message, 'err');
  }
}

/* ---------------- run ---------------- */

async function runPlan() {
  if (state.running) return;
  const mode = $('modeSelect').value;
  if (mode === 'extrusion') {
    await runExtrusionJob();
    return;
  }
  if (mode === 'autocam') {
    await runAutocamCase();
    return;
  }
  let plan;
  try {
    plan = JSON.parse($('planInput').value);
  } catch (e) {
    setRunStatus('plan_request JSON 解析失败', 'err');
    log('plan_request JSON 解析失败: ' + e.message, 'err');
    return;
  }
  let url;
  let payload;
  if (mode === 'builtin') {
    url = '/api/plan';
    payload = plan;
  } else {
    let spec;
    try {
      spec = JSON.parse($('specInput').value);
    } catch (e) {
      setRunStatus('spec JSON 解析失败', 'err');
      log('spec JSON 解析失败: ' + e.message, 'err');
      switchTab('spec');
      return;
    }
    if (mode === 'freecad') {
      url = '/api/integration/plan';
      payload = { engine: 'freecad', spec: spec, plan_request: plan };
    } else if (mode === 'opencamlib') {
      url = '/api/integration/plan';
      payload = { engine: 'opencamlib', spec: spec, plan_request: plan };
    } else if (mode === 'hybrid_freecad') {
      url = '/api/integration/hybrid/plan';
      payload = { external_engine: 'freecad', spec: spec, plan_request: plan };
    } else if (mode === 'hybrid_ocl') {
      url = '/api/integration/hybrid/plan';
      payload = { external_engine: 'opencamlib', spec: spec, plan_request: plan };
    } else {
      log('未知运行方式: ' + mode, 'err');
      return;
    }
  }

  state.running = true;
  $('runBtn').disabled = true;
  $('runBtn').textContent = '⏳ 运行中…';
  setRunStatus('运行中，FreeCAD 自适应等大作业可能需要数秒…', '');
  log('$ POST ' + url + '   mode=' + mode, 'cmd');
  const t0 = performance.now();
  try {
    const data = await api(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const dt = ((performance.now() - t0) / 1000).toFixed(2);
    state.lastResult = data;
    state.lastPayload = payload;
    state.lastMode = mode;
    renderResult(data, mode, dt);
    log('✔ 完成 [' + (MODE_LABEL[mode] || mode) + '] · 工序 ' + (data.operations || []).length +
      ' · 仿真段 ' + (data.toolpath_segments || []).length + ' · NC 文件 ' + (data.gcode_files || []).length +
      ' · 用时 ' + dt + 's', 'ok');
    setRunStatus('完成 · ' + dt + 's', 'ok');
  } catch (e) {
    log('✘ 运行失败: ' + e.message, 'err');
    setRunStatus('运行失败，详见终端日志', 'err');
    state.lastResult = null;
    $('resultBody').classList.add('hidden');
    $('emptyState').classList.remove('hidden');
    $('emptyState').innerHTML = '<div class="error-box">' + esc(e.message) + '</div>';
  } finally {
    state.running = false;
    $('runBtn').disabled = false;
    $('runBtn').textContent = '▶ 运行计划';
  }
}

async function runExtrusionJob() {
  if (state.running) return;
  let job;
  try {
    job = JSON.parse($('specInput').value);
  } catch (e) {
    setRunStatus('型材作业 JSON 解析失败', 'err');
    log('型材作业 JSON 解析失败: ' + e.message, 'err');
    return;
  }
  if (!job || typeof job !== 'object' || Array.isArray(job)) {
    setRunStatus('型材作业 JSON 必须是对象', 'err');
    log('型材作业 JSON 必须是对象（包含 profile / length / setups）', 'err');
    return;
  }
  const payload = { job: job };
  state.running = true;
  $('runBtn').disabled = true;
  $('runBtn').textContent = '⏳ 多序 CAM + 仿真中…';
  setRunStatus('运行中：多序 CAM + 后处理 + 体素材料去除仿真…', '');
  const prof = (job.profile && (job.profile.preset || job.profile.name)) || 'custom';
  log('$ POST /api/extrusion/plan   profile=' + prof + ' · setups=' + ((job.setups || []).length), 'cmd');
  const t0 = performance.now();
  try {
    const data = await api('/api/extrusion/plan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    });
    const dt = ((performance.now() - t0) / 1000).toFixed(2);
    state.extrusion = data;
    state.extrusionElapsed = dt;
    state.lastMode = 'extrusion';
    state.lastPayload = payload;
    state.lastResult = null;
    renderExtrusionResult(data, dt);
    log('✔ 完成 [型材多面加工] · ' + (data.setups || []).length + ' 道装夹序 · 体素 ' +
      (data.simulation && data.simulation.voxel_mm) + ' mm · 用时 ' + dt + 's', 'ok');
    setRunStatus('完成 · ' + dt + 's', 'ok');
  } catch (e) {
    log('✘ 运行失败: ' + e.message, 'err');
    setRunStatus('运行失败，详见终端日志', 'err');
    state.extrusion = null;
    $('resultBody').classList.add('hidden');
    $('emptyState').classList.remove('hidden');
    $('emptyState').innerHTML = '<div class="error-box">' + esc(e.message) + '</div>';
  } finally {
    state.running = false;
    $('runBtn').disabled = false;
    $('runBtn').textContent = '▶ 运行计划';
  }
}

function extrusionStockBox(s) {
  return {
    minX: 0, maxX: Number(s.extents.x),
    minY: 0, maxY: Number(s.extents.y),
    minZ: -Number(s.extents.z), maxZ: 0,
  };
}

function renderExtrusionBanner(data, index) {
  const s = data.setups[index];
  const p = data.profile || {};
  const bb = p.bbox || [0, 0];
  const simInfo = data.simulation || {};
  let html = '<div class="ext-title">' + esc(data.project || '型材多面加工') + ' · 共 ' + data.setups.length + ' 道装夹序</div>' +
    '<div class="ext-grid">' +
    '<span><b>截面</b> ' + esc(p.name || 'custom') + ' · ' + Number(bb[0]).toFixed(1) + ' × ' + Number(bb[1]).toFixed(1) + ' mm × 长 ' + Number(data.length).toFixed(1) + ' mm</span>' +
    '<span><b>材料</b> ' + esc((data.material && data.material.name) || '') + '</span>' +
    '<span><b>机床</b> ' + esc((data.machine && data.machine.short_name) || '') + '</span>' +
    '<span><b>体素仿真</b> ' + esc(simInfo.voxel_mm) + ' mm · ' + esc(simInfo.initial_voxels) + ' → ' + esc(simInfo.final_voxels) + ' 体素</span>' +
    '</div>';
  if (s) {
    html += '<div class="ext-active">' +
      '<div class="ext-active-title">当前装夹序 ' + esc(s.id) + ' · ' + esc(s.label) + ' · ' + esc(s.face_name) + '</div>' +
      '<div class="ext-line">调转说明：' + esc(s.rotation_desc) + '</div>' +
      '<div class="ext-line">坐标基准：' + esc((s.wcs && s.wcs.origin) || '') + '</div>' +
      '<div class="ext-line">本序毛坯包络：X ' + Number(s.extents.x).toFixed(1) + ' × Y ' + Number(s.extents.y).toFixed(1) + ' × Z ' + Number(s.extents.z).toFixed(1) + ' mm（G54 每序重新找正）</div>' +
      '<div class="ext-line">旋转矩阵 R = ' + esc(JSON.stringify(s.rotation_rows)) + '，平移 T = ' + esc(JSON.stringify(s.translation)) + '</div>';
    if (s.warnings && s.warnings.length) {
      html += '<div class="ext-line ext-warn">提示：' + esc(s.warnings.slice(0, 4).join('；')) + '</div>';
    }
    html += '<div class="ext-line">下方 3D 显示本序加工后的剩余毛坯体素（' + esc(s.simulation && s.simulation.filled) + ' 个）；切换装夹序页签可查看各序刀路、NC 与装夹说明。</div></div>';
  }
  if (data.notes && data.notes.length) {
    html += '<div class="ext-notes">' + data.notes.slice(0, 4).map((x) => '• ' + esc(x)).join('<br>') + '</div>';
  }
  $('extrusionBanner').innerHTML = html;
  $('extrusionBanner').classList.remove('hidden');
}

function renderSetupTabs(data) {
  const box = $('setupTabs');
  box.innerHTML = data.setups.map((s, i) =>
    '<button type="button" class="setup-tab' + (i === state.extrusionIndex ? ' active' : '') + '" data-index="' + i + '">' +
    '<span class="sid">' + esc(s.id) + '</span>' + esc(s.label) + ' <span class="sface">' + esc(s.face_name) + '</span></button>'
  ).join('');
  box.classList.remove('hidden');
  box.querySelectorAll('.setup-tab').forEach((btn) => {
    btn.addEventListener('click', () => selectExtrusionSetup(Number(btn.dataset.index)));
  });
}

function renderExtrusionResult(data, dt) {
  state.extrusion = data;
  state.extrusionIndex = 0;
  state.extrusionElapsed = dt;
  renderSetupTabs(data);
  selectExtrusionSetup(0);
}

function selectExtrusionSetup(index) {
  const data = state.extrusion;
  if (!data || !data.setups || !data.setups[index]) return;
  state.extrusionIndex = index;
  document.querySelectorAll('.setup-tab').forEach((b) => b.classList.toggle('active', Number(b.dataset.index) === index));
  renderExtrusionBanner(data, index);
  const s = data.setups[index];
  state.lastResult = s.plan;
  const opts = {
    label: s.id + ' ' + s.label,
    voxels: s.simulation,
    stockBox: extrusionStockBox(s),
    setup: s,
    isExtrusion: true,
  };
  renderResult(s.plan, 'extrusion', state.extrusionElapsed, opts);
}

async function runAutocamCase(caseId) {
  if (state.running) return;
  let cid = caseId;
  if (!cid) {
    const ex = state.examples.find((x) => x.id === state.currentId && x.mode === 'autocam')
      || state.examples.find((x) => x.mode === 'autocam');
    cid = ex ? ((ex.spec && ex.spec.case_id) || String(ex.id).replace(/^autocam_/, '')) : 'lower_aluminum';
  }
  state.running = true;
  $('runBtn').disabled = true;
  $('runBtn').textContent = '⏳ 载入实件案例…';
  setRunStatus('正在载入实件案例刀路与 NC…', '');
  log('$ GET /api/autocam/cases/' + cid, 'cmd');
  const t0 = performance.now();
  try {
    const res = await fetch('/api/autocam/cases/' + encodeURIComponent(cid));
    if (!res.ok) {
      const txt = await res.text();
      throw new Error('HTTP ' + res.status + ': ' + txt.slice(0, 300));
    }
    const data = await res.json();
    const dt = ((performance.now() - t0) / 1000).toFixed(2);
    state.autocam = data;
    state.autocamIndex = 0;
    state.autocamElapsed = dt;
    state.lastMode = 'autocam';
    state.lastPayload = null;
    state.lastResult = null;
    renderAutocamResult(data, dt);
    log('✔ 已载入实件案例 [' + (data.project || cid) + '] · ' + (data.setups || []).length +
      ' 道装夹序 · 载入 ' + dt + 's', 'ok');
    setRunStatus('完成 · ' + dt + 's', 'ok');
  } catch (e) {
    log('✘ 载入实件案例失败: ' + e.message, 'err');
    setRunStatus('载入实件案例失败，详见终端日志', 'err');
    state.autocam = null;
    $('resultBody').classList.add('hidden');
    $('emptyState').classList.remove('hidden');
    $('emptyState').innerHTML = '<div class="error-box">' + esc(e.message) + '</div>';
  } finally {
    state.running = false;
    $('runBtn').disabled = false;
    $('runBtn').textContent = '▶ 运行计划';
  }
}

function renderAutocamTabs(data) {
  const box = $('setupTabs');
  box.innerHTML = (data.setups || []).map((s, i) =>
    '<button type="button" class="setup-tab' + (i === state.autocamIndex ? ' active' : '') + '" data-index="' + i + '">' +
    '<span class="sid">' + esc(s.id) + '</span>' + esc(s.label) + ' <span class="sface">' + esc(s.program_no || s.face_name || '') + '</span></button>'
  ).join('');
  box.classList.remove('hidden');
  box.querySelectorAll('.setup-tab').forEach((btn) => {
    btn.addEventListener('click', () => selectAutocamSetup(Number(btn.dataset.index)));
  });
}

function renderAutocamBanner(data, index) {
  const s = (data.setups || [])[index];
  const v = data.validation || {};
  const bb = (data.profile && data.profile.bbox) || [0, 0];
  let html = '<div class="ext-title">' + esc(data.project || '实件自动编程案例') + ' · 共 ' + ((data.setups || []).length) + ' 道装夹序</div>' +
    '<div class="ext-grid">' +
    '<span><b>毛坯</b> 直挤出 ' + esc(data.length) + ' × ' + esc(bb[0]) + ' × ' + esc(bb[1]) + ' mm · ' + esc(v.stock_volume_cm3) + ' cm³</span>' +
    '<span><b>成品</b> ' + esc(v.finished_volume_cm3) + ' cm³ · 去材 ' + esc(v.removed_volume_cm3) + ' cm³（' + esc(v.removed_solid_count) + ' 个去除体）</span>' +
    '<span><b>机床</b> ' + esc((data.machine && data.machine.short_name) || '') + '</span>' +
    '<span><b>材料</b> ' + esc((data.material && data.material.code) || '') + '</span>' +
    '</div>';
  if (data.sequence_note) {
    html += '<div class="ext-line" style="color:#ffd54f;font-weight:600">加工顺序：' + esc(data.sequence_note) + '</div>';
  }
  if (s) {
    html += '<div class="ext-active">' +
      '<div class="ext-active-title">当前装夹序 ' + esc(s.id) + ' · ' + esc(s.label) + ' · 程序 ' + esc(s.program_no) + ' · ' + esc(s.program_file) + ' · 约 ' + esc(s.estimated_min) + ' min</div>' +
      '<div class="ext-line">装夹 / 调转：' + esc(s.rotation_desc) + '</div>' +
      '<div class="ext-line">G54 零点：' + esc(s.wcs_origin) + '</div>' +
      '<div class="ext-line">坐标换算：' + esc(s.coordinate_note) + '</div>' +
      '<div class="ext-line">刀具：' + esc(s.tool_summary) + '</div>' +
      '<div class="ext-line">覆盖校验：' + esc(s.coverage_note) + '</div>';
    if (s.notes && s.notes.length) {
      html += '<div class="ext-line">注意：' + s.notes.map((x) => esc(x)).join('；') + '</div>';
    }
    html += '<div class="ext-line">下方显示本序刀路三维预览（毛坯参考框为旋转后包络；夹具/刀柄未建模）；切换装夹序页签可查看各序工序、G 代码、安检与作业单提醒。</div></div>';
  }
  if (data.notes && data.notes.length) {
    html += '<div class="ext-notes">' + data.notes.map((x) => '• ' + esc(x)).join('<br>') + '</div>';
  }
  $('extrusionBanner').innerHTML = html;
  $('extrusionBanner').classList.remove('hidden');
}

function renderAutocamResult(data, dt) {
  state.autocam = data;
  state.autocamIndex = 0;
  state.autocamElapsed = dt;
  renderAutocamTabs(data);
  selectAutocamSetup(0);
}

function selectAutocamSetup(index) {
  const data = state.autocam;
  if (!data || !data.setups || !data.setups[index]) return;
  state.autocamIndex = index;
  document.querySelectorAll('.setup-tab').forEach((b) => b.classList.toggle('active', Number(b.dataset.index) === index));
  renderAutocamBanner(data, index);
  const s = data.setups[index];
  state.lastResult = s.plan;
  const opts = {
    label: '实件 · 下铝件 · ' + s.id + ' ' + s.label + '（' + s.program_no + '）',
    stockBox: { minX: 0, maxX: Number(s.extents.x), minY: 0, maxY: Number(s.extents.y), minZ: -Number(s.extents.z), maxZ: 0 },
    setup: s,
    modelMesh: s.model_mesh || null,
    initialView: { theta: -0.78, phi: 1.16, zoom: 0.66 },
  };
  renderResult(s.plan, 'autocam', state.autocamElapsed, opts);
}

/* ---------------- render result ---------------- */

function renderResult(data, mode, dt, opts) {
  opts = opts || {};
  $('emptyState').classList.add('hidden');
  $('resultBody').classList.remove('hidden');
  $('resultMeta').textContent = (opts.label || MODE_LABEL[mode] || mode) + ' · ' + dt + 's';
  if (mode !== 'extrusion' && mode !== 'autocam') {
    state.extrusion = null;
    state.autocam = null;
    $('extrusionBanner').classList.add('hidden');
    $('extrusionBanner').innerHTML = '';
    $('setupTabs').classList.add('hidden');
    $('setupTabs').innerHTML = '';
  }

  const ops = data.operations || [];
  const segs = data.toolpath_segments || [];
  const files = data.gcode_files || [];
  const checks = data.safety_checks || [];
  const totalLines = files.reduce((a, g) => a + (Number(g.line_count) || 0), 0);
  const provenance = checks.find((s) => s.id === 'ext_engine_provenance');
  const provText = provenance
    ? String(provenance.title || '').replace('刀路来源：', '')
    : (mode === 'builtin' ? 'AICNC 原生' : ((data.machine && (data.machine.short_name || data.machine.name)) || '—'));

  const stats = [
    ['工序数', String(ops.length), ''],
    ['仿真段', String(segs.length), ''],
    ['NC 文件 / 行数', files.length + ' / ' + totalLines, ''],
    ['预计节拍', fmtTime(data.total_estimated_seconds), ''],
    ['可导出', data.can_export ? '是' : '否', data.can_export ? 'ok' : 'err'],
    ['换刀次数', String(data.tool_changes_count === undefined ? 0 : data.tool_changes_count), ''],
    ['刀路来源', provText, ''],
  ];
  $('summary').innerHTML = stats.map(([k, v, cls]) =>
    '<div class="stat"><div class="k">' + esc(k) + '</div><div class="v ' + cls + '">' + esc(v) + '</div></div>'
  ).join('');

  $('opsCount').textContent = ops.length + ' 道';
  const tbody = $('opsTable').querySelector('tbody');
  tbody.innerHTML = ops.map((o, i) => {
    const tool = o.tool_number
      ? 'T' + String(o.tool_number).padStart(2, '0') + ' ' + (o.tool_name || '') + (o.tool_diameter ? ' · D' + o.tool_diameter : '')
      : (o.tool_name || '—');
    const ap = Number.isFinite(Number(o.step_down)) ? Number(o.step_down).toFixed(2) : '—';
    return '<tr>' +
      '<td class="mono">' + (i + 1) + '</td>' +
      '<td class="id">' + esc(o.id) + '</td>' +
      '<td class="name"><span class="mono">' + esc(o.op_type) + '</span><br><span class="hint">' + esc(o.op_label || o.feature_name || '') + '</span></td>' +
      '<td class="name">' + esc(tool) + '</td>' +
      '<td class="num">' + esc(o.rpm) + '</td>' +
      '<td class="num">' + esc(o.feed_xy) + '</td>' +
      '<td class="num">' + esc(ap) + '</td>' +
      '<td class="num">' + esc(fmtTime(o.estimated_seconds)) + '</td>' +
      '</tr>';
  }).join('');

  // G-code
  state.gcodeFiles = files;
  state.currentGcode = 0;
  state.gcodeSegMap = null;
  state.gcodeLastSeg = null;
  state.glineEls = new Map();
  state.gcodeActiveKey = null;
  state.gcodeActiveEl = null;
  renderGcodeTabs();
  showGcode(0);

  // Safety checks
  const okN = checks.filter((c) => c.status === 'ok').length;
  const warnN = checks.filter((c) => c.status === 'warn').length;
  const errN = checks.filter((c) => c.status === 'error').length;
  $('safetyStats').textContent = okN + ' 通过 / ' + warnN + ' 警告 / ' + errN + ' 错误';
  $('safetyList').innerHTML = checks.length ? checks.map((c) => {
    const label = c.status === 'ok' ? '通过' : c.status === 'warn' ? '警告' : '错误';
    const cls = c.status === 'ok' ? 'ok' : c.status === 'warn' ? 'warn' : 'error';
    const detail = (c.detail || '') + (c.suggestion ? '\n建议: ' + c.suggestion : '');
    return '<div class="safety-item"><span class="status-badge ' + cls + '">' + label + '</span>' +
      '<div style="min-width:0"><div class="safety-title">' + esc(c.title || c.id) + '</div>' +
      '<div class="safety-detail">' + esc(detail) + '</div></div></div>';
  }).join('') : '<div class="hint">无安全检查项</div>';

  // Raw JSON preview (omit heavy arrays)
  try {
    const compact = Object.assign({}, data, {
      toolpath_segments: '[omitted ' + segs.length + ' segments — 下载 plan.json 查看全部]',
      gcode_files: files.map((g) => Object.assign({}, g, { content: '[omitted ' + ((g.content || '').length) + ' chars]' })),
    });
    $('rawJson').textContent = JSON.stringify(compact, null, 2);
  } catch (e) {
    $('rawJson').textContent = '（无法序列化响应）';
  }

  drawToolpath();
  build3D(data, opts);
}

function renderGcodeTabs() {
  const files = state.gcodeFiles;
  if (!files.length) {
    $('gcodeTabs').innerHTML = '<span class="hint">无 G 代码文件</span>';
    return;
  }
  $('gcodeTabs').innerHTML = files.map((f, i) =>
    '<button type="button" class="gcode-tab' + (i === 0 ? ' active' : '') + '" data-index="' + i + '" title="' + esc(f.filename) + '">' +
    esc(f.filename) + ' <span class="hint">(' + esc(f.line_count || 0) + ' 行)</span></button>'
  ).join('');
  $('gcodeTabs').querySelectorAll('.gcode-tab').forEach((btn) => {
    btn.addEventListener('click', () => showGcode(Number(btn.dataset.index)));
  });
}

function showGcode(index, startLine) {
  state.currentGcode = index;
  document.querySelectorAll('.gcode-tab').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.index) === index);
  });
  const f = state.gcodeFiles[index];
  if (!f) {
    $('gcodeView').textContent = '（无 G 代码输出：安检未通过或引擎未生成程序）';
    $('gcodeStats').textContent = '';
    $('gcodeCurrentLine').textContent = '';
    state.glineEls = new Map();
    state.gcodeActiveKey = null;
    state.gcodeActiveEl = null;
    state.gcodeWindowStart = 0;
    state.gcodeTotalLines = 0;
    $('copyGcodeBtn').disabled = true;
    $('downloadGcodeBtn').disabled = true;
    return;
  }
  $('copyGcodeBtn').disabled = false;
  $('downloadGcodeBtn').disabled = false;
  const content = f.content || '';
  const lines = content.split('\n');
  const total = lines.length;
  const maxPreview = 4000;
  state.gcodeWindowSize = maxPreview;
  state.gcodeTotalLines = total;
  let start = (typeof startLine === 'number' && isFinite(startLine)) ? Math.max(0, Math.floor(startLine)) : 0;
  // If the tool marker is already mapped into this file, keep its line inside the window.
  const last = state.gcodeLastSeg;
  let mappedLine = null;
  if (last !== null && last !== undefined && state.gcodeSegMap && state.gcodeSegMap.segMap) {
    const lm = state.gcodeSegMap.segMap[last];
    if (lm && lm.file === index) {
      mappedLine = lm.line;
      if (mappedLine < start + 1 || mappedLine > start + maxPreview) {
        start = Math.max(0, mappedLine - 1 - Math.floor(maxPreview * 0.35));
      }
    }
  }
  start = Math.min(start, Math.max(0, total - maxPreview));
  const end = Math.min(total, start + maxPreview);
  state.gcodeWindowStart = start;
  let html = '';
  if (start > 0) {
    html += '<span class="gline gmore">… 前 ' + start + ' 行已折叠（共 ' + total + ' 行；播放/拖动进度条会自动跟随当前行）</span>';
  }
  for (let i = start; i < end; i++) {
    html += '<span class="gline" data-line="' + (i + 1) + '">' + (esc(lines[i]) || ' ') + '</span>';
  }
  if (end < total) {
    html += '<span class="gline gmore">… 后 ' + (total - end) + ' 行未显示（共 ' + total + ' 行；播放/拖动进度条会自动跟随当前行）</span>';
  }
  const gv = $('gcodeView');
  gv.innerHTML = html;
  gv.scrollTop = 0;
  const elMap = new Map();
  gv.querySelectorAll('.gline[data-line]').forEach((el) => elMap.set(Number(el.dataset.line), el));
  state.glineEls = elMap;
  state.gcodeActiveKey = null;
  state.gcodeActiveEl = null;
  $('gcodeStats').textContent = (f.filename || '') + ' · ' + (f.line_count || lines.length) + ' 行' +
    (f.program_number ? ' · ' + f.program_number : '') + (f.tool_name ? ' · ' + f.tool_name : '');
  if (mappedLine !== null && elMap.has(mappedLine)) applyGcodeLineHighlight(index, mappedLine);
  else $('gcodeCurrentLine').textContent = '';
}

/* ---------------- G-code line highlight synced with 3D tool marker ---------------- */

function applyGcodeLineHighlight(fileIndex, lineNo) {
  const key = fileIndex + ':' + lineNo;
  if (state.gcodeActiveKey === key && state.gcodeActiveEl) return;
  if (state.gcodeActiveEl) {
    state.gcodeActiveEl.classList.remove('active');
    state.gcodeActiveEl = null;
  }
  state.gcodeActiveKey = null;
  const el = state.glineEls.get(lineNo);
  if (!el) {
    $('gcodeCurrentLine').textContent = '';
    return;
  }
  el.classList.add('active');
  state.gcodeActiveEl = el;
  state.gcodeActiveKey = key;
  const fname = (state.gcodeFiles[fileIndex] && state.gcodeFiles[fileIndex].filename) || '';
  $('gcodeCurrentLine').textContent = '▶ 当前第 ' + lineNo + ' 行' + (fname ? ' · ' + fname : '');
  const view = $('gcodeView');
  if (view) {
    const cr = view.getBoundingClientRect();
    const er = el.getBoundingClientRect();
    if (er.top < cr.top + 6 || er.bottom > cr.bottom - 6) {
      view.scrollTop += (er.top - cr.top) - Math.max(18, cr.height * 0.36);
    }
  }
}

function clearGcodeHighlight() {
  if (state.gcodeActiveEl) {
    state.gcodeActiveEl.classList.remove('active');
    state.gcodeActiveEl = null;
  }
  state.gcodeActiveKey = null;
  $('gcodeCurrentLine').textContent = '';
}

function parseGcodeMotionLines(content) {
  const out = [];
  let mode = null;
  const lines = String(content || '').split('\n');
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i].replace(/\r$/, '').trim();
    if (!raw || raw.startsWith('%') || raw.startsWith('(')) continue;
    const code = raw.replace(/\([^)]*\)/g, '').trim().toUpperCase();
    if (!code) continue;
    const toks = code.replace(/,/g, ' ').split(/\s+/);
    let skip = false;
    const words = {};
    let hasAxis = false;
    for (const t of toks) {
      let m = /^G0*(\d+)(?:\.\d+)?$/.exec(t);
      if (m) {
        const gn = parseInt(m[1], 10);
        if (gn >= 0 && gn <= 3) mode = 'G0' + gn;
        else if ([28, 43, 44, 49, 53, 80, 92].indexOf(gn) >= 0) skip = true;
        continue;
      }
      m = /^([XYZIJF])([-+]?(?:\d+\.?\d*|\.\d+))$/.exec(t);
      if (m) {
        words[m[1]] = parseFloat(m[2]);
        if (m[1] === 'X' || m[1] === 'Y' || m[1] === 'Z') hasAxis = true;
      }
    }
    if (skip || !mode || !hasAxis) continue;
    out.push({
      line: i + 1, mode,
      x: (words.X !== undefined ? words.X : null),
      y: (words.Y !== undefined ? words.Y : null),
      z: (words.Z !== undefined ? words.Z : null),
    });
  }
  return out;
}

function gcodeInstructionMatches(inst, tgt, seg) {
  const k = seg.kind;
  const okMode = (inst.mode === 'G00' && k === 'rapid') ||
    (inst.mode === 'G01' && (k === 'cut' || k === 'plunge' || k === 'helix')) ||
    (inst.mode === 'G02' && k === 'arc_cw') ||
    (inst.mode === 'G03' && k === 'arc_ccw');
  if (!okMode) return false;
  // XY must match tightly; Z tolerance is looser because G-code rounds Z to 3 decimals
  // while plan segments keep more precision on curved surfaces (e.g. OCL drop-cutter paths).
  return Math.abs(tgt.x - Number(seg.x2)) <= 0.002 &&
    Math.abs(tgt.y - Number(seg.y2)) <= 0.002 &&
    Math.abs(tgt.z - Number(seg.z2)) <= 0.012;
}

function buildGcodeSegmentMap() {
  const data = state.lastResult;
  const files = state.gcodeFiles || [];
  if (!data || !files.length) return null;
  const segs = data.toolpath_segments || [];
  if (!segs.length) return { segMap: [] };
  const segMap = new Array(segs.length).fill(null);
  const used = new Set();
  // zero-length segments have no G-code motion line; exclude them from alignment candidates
  const allIdx = segs.map((_, i) => i).filter((i) =>
    Math.hypot(segs[i].x2 - segs[i].x1, segs[i].y2 - segs[i].y1, segs[i].z2 - segs[i].z1) > 1e-4);
  for (let fi = 0; fi < files.length; fi++) {
    const f = files[fi];
    let cand;
    if (files.length === 1) {
      cand = allIdx;
    } else if (f.tool_number !== undefined && f.tool_number !== null) {
      cand = allIdx.filter((i) => segs[i].tool_number === f.tool_number && !used.has(i));
    } else {
      cand = allIdx.filter((i) => !used.has(i));
    }
    if (!cand.length) continue;
    const insts = parseGcodeMotionLines(f.content || '');
    let cur = 0;
    const first = segs[cand[0]];
    let pos = { x: Number(first.x1), y: Number(first.y1), z: Number(first.z1) };
    for (const inst of insts) {
      const tgt = { x: pos.x, y: pos.y, z: pos.z };
      if (inst.x !== null) tgt.x = inst.x;
      if (inst.y !== null) tgt.y = inst.y;
      if (inst.z !== null) tgt.z = inst.z;
      if (cur < cand.length && gcodeInstructionMatches(inst, tgt, segs[cand[cur]])) {
        segMap[cand[cur]] = { file: fi, line: inst.line };
        used.add(cand[cur]);
        cur++;
      }
      pos = tgt;
    }
  }
  return { segMap };
}

function syncGcodeToSegment(segIdx) {
  state.gcodeLastSeg = (segIdx === undefined) ? null : segIdx;
  if (!state.lastResult || !state.gcodeFiles.length || state.gcodeLastSeg === null) {
    clearGcodeHighlight();
    return;
  }
  if (!state.gcodeSegMap) state.gcodeSegMap = buildGcodeSegmentMap();
  const m = (state.gcodeSegMap && state.gcodeSegMap.segMap) ? state.gcodeSegMap.segMap[state.gcodeLastSeg] : null;
  if (!m) {
    clearGcodeHighlight();
    return;
  }
  if (state.currentGcode !== m.file) showGcode(m.file);
  if (!state.glineEls.has(m.line)) {
    showGcode(m.file, Math.max(0, m.line - 1 - Math.floor((state.gcodeWindowSize || 4000) * 0.35)));
  }
  applyGcodeLineHighlight(m.file, m.line);
}

/* ---------------- toolpath preview (XY canvas) ---------------- */

function drawToolpath() {
  const data = state.lastResult;
  const canvas = $('tpCanvas');
  const info = $('tpInfo');
  if (!data || !canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(320, Math.round(rect.width || 640));
  const h = 300;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = '#070c11';
  ctx.fillRect(0, 0, w, h);

  const segs = data.toolpath_segments || [];
  if (!segs.length) {
    ctx.fillStyle = '#7f95a6';
    ctx.font = '13px Consolas, monospace';
    ctx.fillText('无刀路段', 16, 26);
    info.textContent = '';
    return;
  }

  let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
  let zmin = Infinity, zmax = -Infinity;
  for (const s of segs) {
    xmin = Math.min(xmin, s.x1, s.x2); xmax = Math.max(xmax, s.x1, s.x2);
    ymin = Math.min(ymin, s.y1, s.y2); ymax = Math.max(ymax, s.y1, s.y2);
    if (s.kind !== 'rapid') {
      zmin = Math.min(zmin, s.z1, s.z2);
      zmax = Math.max(zmax, s.z1, s.z2);
    }
  }
  if (!isFinite(zmin)) { zmin = 0; zmax = 0; }
  const pad = 26;
  const spanX = Math.max(1e-6, xmax - xmin);
  const spanY = Math.max(1e-6, ymax - ymin);
  const scale = Math.min((w - 2 * pad) / spanX, (h - 2 * pad) / spanY);
  const offX = (w - spanX * scale) / 2;
  const offY = (h - spanY * scale) / 2;
  const X = (x) => offX + (x - xmin) * scale;
  const Y = (y) => h - offY - (y - ymin) * scale;

  ctx.strokeStyle = 'rgba(127,149,166,.16)';
  ctx.lineWidth = 1;
  ctx.strokeRect(offX, offY, spanX * scale, spanY * scale);
  // corner labels
  ctx.fillStyle = 'rgba(127,149,166,.75)';
  ctx.font = '11px Consolas, monospace';
  ctx.fillText('X ' + xmin.toFixed(1), offX, h - 8);
  ctx.fillText(xmax.toFixed(1) + ' mm', offX + spanX * scale - 48, h - 8);
  ctx.fillText('Y ' + ymax.toFixed(1), 6, 16);

  const colors = ['#7df9ff', '#4fe3c1', '#8be28b', '#d5e36b', '#f5b942', '#ff9b54', '#ff6b6b'];
  const buckets = colors.map(() => new Path2D());
  const rapid = new Path2D();
  const showRapid = $('showRapid').checked;
  let drawn = 0;
  const stride = segs.length > 60000 ? Math.ceil(segs.length / 60000) : 1;
  for (let i = 0; i < segs.length; i += stride) {
    const s = segs[i];
    if (s.kind === 'rapid') {
      if (showRapid) {
        rapid.moveTo(X(s.x1), Y(s.y1));
        rapid.lineTo(X(s.x2), Y(s.y2));
      }
      continue;
    }
    const z = Math.min(s.z1, s.z2);
    const t = (zmax - zmin) > 1e-6 ? (z - zmin) / (zmax - zmin) : 0.5;
    const idx = Math.max(0, Math.min(colors.length - 1, Math.round((1 - t) * (colors.length - 1))));
    const p = buckets[idx];
    p.moveTo(X(s.x1), Y(s.y1));
    p.lineTo(X(s.x2), Y(s.y2));
    drawn++;
  }
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  if (showRapid) {
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = 'rgba(160,180,200,.26)';
    ctx.lineWidth = 0.7;
    ctx.stroke(rapid);
    ctx.setLineDash([]);
  }
  colors.forEach((c, i) => {
    ctx.strokeStyle = c;
    ctx.lineWidth = 1;
    ctx.stroke(buckets[i]);
  });
  info.textContent = 'X ' + xmin.toFixed(2) + ' … ' + xmax.toFixed(2) + ' mm · Y ' + ymin.toFixed(2) + ' … ' + ymax.toFixed(2) +
    ' mm · 切削 Z ' + zmin.toFixed(2) + ' … ' + zmax.toFixed(2) + ' mm · 绘制 ' + drawn + ' 段' +
    (stride > 1 ? '（超大刀路仅抽样预览）' : '');
}

/* ---------------- 3D toolpath preview (three.js r149, vendored offline) ---------------- */

const GL_PALETTE = ['#7df9ff', '#4fe3c1', '#8be28b', '#d5e36b', '#f5b942', '#ff9b54', '#ff6b6b'];

function glState() {
  if (!state.gl) {
    state.gl = {
      renderer: null, scene: null, camera: null, ready: false, failed: false,
      disposables: [], rapidLines: null, cutLines: null, marker: null,
      bounds: null, cutBounds: null, target: null, radius: 100, fitRadius: 50,
      minRadius: 5, maxRadius: 5000, theta: -0.9, phi: 1.02, fov: 40,
      anim: {
        points: [], cumulative: null, total: 0, elapsed: 0, duration: 14, baseDuration: 14,
        speed: 1, playing: false, raf: 0, lastTs: 0, ready: false,
      },
    };
  }
  return state.gl;
}

function stopAnim() {
  const g = state.gl;
  if (!g || !g.anim) return;
  if (g.anim.raf) cancelAnimationFrame(g.anim.raf);
  g.anim.raf = 0;
  g.anim.playing = false;
}

function ensureRenderer() {
  const g = glState();
  if (g.renderer) return true;
  if (typeof THREE === 'undefined') { g.failed = true; return false; }
  try {
    const renderer = new THREE.WebGLRenderer({ canvas: $('glCanvas'), antialias: true, alpha: false });
    renderer.setClearColor(0x070c11, 1);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    g.renderer = renderer;
    g.scene = new THREE.Scene();
    g.camera = new THREE.PerspectiveCamera(g.fov, 1, 0.05, 1000000);
    return true;
  } catch (e) {
    g.failed = true;
    g.renderer = null;
    return false;
  }
}

function dispose3D() {
  const g = state.gl;
  if (!g) return;
  stopAnim();
  if (g.disposables && g.disposables.length) {
    g.disposables.forEach((d) => {
      try { if (d && typeof d.dispose === 'function') d.dispose(); } catch (e) { /* ignore */ }
    });
  }
  g.disposables = [];
  if (g.scene) {
    for (let i = g.scene.children.length - 1; i >= 0; i--) g.scene.remove(g.scene.children[i]);
  }
  g.ready = false;
  g.rapidLines = null;
  g.cutLines = null;
  g.marker = null;
  g.bounds = null;
  g.cutBounds = null;
  g.target = null;
  g.voxelMesh = null;
  g.hasVoxels = false;
  g.modelMesh = null;
  g.hasModelMesh = false;
  g.initialView = null;
  if (g.anim) {
    g.anim.ready = false;
    g.anim.playing = false;
    g.anim.points = [];
    g.anim.cumulative = null;
    g.anim.total = 0;
    g.anim.elapsed = 0;
  }
  $('playBtn').textContent = '▶ 播放刀路';
  $('animSlider').value = '0';
  $('animPct').textContent = '0%';
  $('tp3dInfo').textContent = '';
}

function clampRadius(r) {
  const g = state.gl;
  if (!g) return r;
  return Math.max(g.minRadius, Math.min(g.maxRadius, r));
}

function updateCamera3D() {
  const g = state.gl;
  if (!g || !g.camera || !g.target) return;
  const sp = Math.sin(g.phi);
  const cp = Math.cos(g.phi);
  g.camera.position.set(
    g.target.x + g.radius * sp * Math.cos(g.theta),
    g.target.y + g.radius * sp * Math.sin(g.theta),
    g.target.z + g.radius * cp
  );
  g.camera.up.set(0, 0, 1);
  g.camera.near = Math.max(0.01, g.radius * 0.01);
  g.camera.far = Math.max(1000, g.radius * 60);
  g.camera.updateProjectionMatrix();
  g.camera.lookAt(g.target);
  g.camera.updateMatrixWorld();
  render3D();
}

function render3D() {
  const g = state.gl;
  if (!g || !g.ready || !g.renderer || !g.scene || !g.camera) return;
  try { g.renderer.render(g.scene, g.camera); } catch (e) { /* ignore transient WebGL errors */ }
}

function resize3D() {
  const g = state.gl;
  if (!g || !g.renderer || !g.camera) return;
  const wrap = $('glCanvas').parentElement;
  if (!wrap) return;
  const w = wrap.clientWidth;
  const h = wrap.clientHeight;
  if (w <= 0 || h <= 0) return;
  g.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  g.renderer.setSize(w, h, false);
  g.camera.aspect = w / h;
  g.camera.updateProjectionMatrix();
  render3D();
}

function resetView3D() {
  const g = state.gl;
  if (!g || !g.bounds) return;
  const b = g.bounds;
  const cx = (b.minX + b.maxX) / 2;
  const cy = (b.minY + b.maxY) / 2;
  const cz = (b.minZ + b.maxZ) / 2;
  if (!g.target) g.target = new THREE.Vector3();
  g.target.set(cx, cy, cz);
  const iv = g.initialView || {};
  g.theta = (typeof iv.theta === 'number') ? iv.theta : -0.9;
  g.phi = (typeof iv.phi === 'number') ? iv.phi : 1.02;
  g.radius = clampRadius(g.fitRadius / Math.sin((g.fov * Math.PI / 180) / 2) * ((typeof iv.zoom === 'number') ? iv.zoom : 0.78));
  updateCamera3D();
}

function arcPreviewPoints(s) {
  const cx = s.x1 + (s.i || 0);
  const cy = s.y1 + (s.j || 0);
  const r = Math.hypot(s.i || 0, s.j || 0);
  if (r < 1e-6) return [[s.x2, s.y2, s.z2]];
  const a1 = Math.atan2(s.y1 - cy, s.x1 - cx);
  let a2 = Math.atan2(s.y2 - cy, s.x2 - cx);
  const full = Math.abs(s.x2 - s.x1) < 1e-4 && Math.abs(s.y2 - s.y1) < 1e-4;
  if (s.kind === 'arc_ccw') {
    if (full) a2 = a1 + Math.PI * 2;
    else { while (a2 <= a1 + 1e-9) a2 += Math.PI * 2; }
  } else {
    if (full) a2 = a1 - Math.PI * 2;
    else { while (a2 >= a1 - 1e-9) a2 -= Math.PI * 2; }
  }
  const sweep = a2 - a1;
  const n = Math.max(4, Math.min(40, Math.ceil(Math.abs(sweep) / (Math.PI / 14))));
  const out = [];
  for (let k = 1; k <= n; k++) {
    const t = k / n;
    const ang = a1 + sweep * t;
    const last = k === n;
    out.push([
      last ? s.x2 : cx + r * Math.cos(ang),
      last ? s.y2 : cy + r * Math.sin(ang),
      s.z1 + (s.z2 - s.z1) * t,
    ]);
  }
  return out;
}

function buildVoxelMesh(vox) {
  const nx = Number(vox.nx) || 0, ny = Number(vox.ny) || 0, nz = Number(vox.nz) || 0;
  const res = Number(vox.res) || 1;
  if (!nx || !ny || !nz) return null;
  let raw;
  try { raw = atob(vox.occupancy || ''); } catch (e) { return null; }
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  const total = nx * ny * nz;
  let count = 0;
  for (let b = 0; b < total; b++) {
    if ((bytes[b >> 3] >> (7 - (b & 7))) & 1) count++;
  }
  if (!count) return null;
  if (count > 260000) {
    log('体素数 ' + count + ' 超过 3D 实例显示上限（260000），已跳过体素显示；刀路仍可正常查看。', 'warn');
    return null;
  }
  const origin = vox.origin || [0, 0, -nz * res];
  const size = res * 0.96;
  const geom = new THREE.BoxGeometry(size, size, size);
  const mat = new THREE.MeshLambertMaterial({ color: 0x9dbbcd });
  const mesh = new THREE.InstancedMesh(geom, mat, count);
  const m4 = new THREE.Matrix4();
  let n = 0, b = 0;
  const ox = Number(origin[0]) || 0, oy = Number(origin[1]) || 0, oz = Number(origin[2]) || 0;
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      for (let k = 0; k < nz; k++, b++) {
        if ((bytes[b >> 3] >> (7 - (b & 7))) & 1) {
          m4.makeTranslation(ox + (i + 0.5) * res, oy + (j + 0.5) * res, oz + (k + 0.5) * res);
          mesh.setMatrixAt(n++, m4);
        }
      }
    }
  }
  mesh.instanceMatrix.needsUpdate = true;
  mesh.frustumCulled = false;
  return mesh;
}

function updateVoxelVisibility() {
  const g = state.gl;
  if (!g || !g.voxelMesh) return;
  g.voxelMesh.visible = $('showStockVoxels').checked;
  render3D();
}

function updateModelMeshVisibility() {
  const g = state.gl;
  if (!g || !g.modelMesh) return;
  g.modelMesh.visible = $('showModelMesh').checked;
  render3D();
}

function endView3D() {
  const g = state.gl;
  if (!g || !g.bounds || !g.camera) return;
  const b = g.bounds;
  if (!g.target) g.target = new THREE.Vector3();
  g.target.set(b.maxX, (b.minY + b.maxY) / 2, (b.minZ + b.maxZ) / 2);
  g.theta = 0.0;
  g.phi = Math.PI / 2;
  const aspect = g.camera.aspect || 1.6;
  const vf = (g.fov || 40) * Math.PI / 180;
  const hf = 2 * Math.atan(Math.tan(vf / 2) * aspect);
  const r1 = ((b.maxY - b.minY) / 2) / Math.tan(hf / 2) * 1.3;
  const r2 = ((b.maxZ - b.minZ) / 2) / Math.tan(vf / 2) * 1.3;
  g.radius = clampRadius(Math.max(r1, r2));
  updateCamera3D();
}

function build3D(data, opts) {
  opts = opts || {};
  const g = glState();
  dispose3D();
  const segs = data.toolpath_segments || [];
  if (!segs.length) {
    $('tp3dStatus').textContent = '无刀路段，无法预览';
    $('playBtn').disabled = true;
    $('resetAnimBtn').disabled = true;
    $('animSlider').disabled = true;
    return;
  }
  if (!ensureRenderer()) {
    $('tp3dStatus').textContent = '三维预览不可用：WebGL 初始化失败或 three.js 未加载';
    $('tp3dInfo').textContent = '';
    $('playBtn').disabled = true;
    $('resetAnimBtn').disabled = true;
    $('animSlider').disabled = true;
    return;
  }

  // Lights are only needed by the voxel stock material (MeshLambertMaterial).
  g.scene.add(new THREE.AmbientLight(0xffffff, 0.72));
  const dl1 = new THREE.DirectionalLight(0xffffff, 0.78);
  dl1.position.set(1, -1.4, 2.2);
  g.scene.add(dl1);
  const dl2 = new THREE.DirectionalLight(0x88bbff, 0.32);
  dl2.position.set(-1.6, 1.2, 0.8);
  g.scene.add(dl2);

  // --- bounds from cutting moves (fallback to all moves for rapid-only paths) ---
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  let zmin = Infinity, zmax = -Infinity;
  const expand = (s) => {
    minX = Math.min(minX, s.x1, s.x2); maxX = Math.max(maxX, s.x1, s.x2);
    minY = Math.min(minY, s.y1, s.y2); maxY = Math.max(maxY, s.y1, s.y2);
    zmin = Math.min(zmin, s.z1, s.z2);
    // A plunge may start at the rapid/safe height; only its end depth is a real cutting Z.
    const zhi = (s.kind === 'plunge' && s.z1 > s.z2 + 1e-6) ? s.z2 : Math.max(s.z1, s.z2);
    zmax = Math.max(zmax, zhi);
  };
  for (const s of segs) if (s.kind !== 'rapid') expand(s);
  if (!isFinite(minX)) for (const s of segs) expand(s);
  if (!isFinite(minX)) { minX = maxX = minY = maxY = 0; zmin = zmax = 0; }

  // --- gradient colours: shallow = teal, deep = red ---
  const palette = GL_PALETTE.map((h) => { const c = new THREE.Color(h); return [c.r, c.g, c.b]; });
  const colFor = (z) => {
    const t = (zmax - zmin) > 1e-6 ? (z - zmin) / (zmax - zmin) : 0.5;
    const idx = Math.max(0, Math.min(palette.length - 1, Math.round((1 - t) * (palette.length - 1))));
    return palette[idx];
  };
  const cutPos = [];
  const cutCol = [];
  const rapidPos = [];
  const animPts = [];
  const animSrc = [];
  const animJumps = [];
  let lastAnim = null;
  const pushAnim = (p, srcIdx, isJump) => {
    if (!lastAnim || Math.hypot(p[0] - lastAnim[0], p[1] - lastAnim[1], p[2] - lastAnim[2]) > 1e-4) {
      animPts.push(p);
      animSrc.push(srcIdx);
      animJumps.push(!!isJump);
      lastAnim = p;
    }
  };
  const pushCut = (a, b, col) => {
    cutPos.push(a[0], a[1], a[2], b[0], b[1], b[2]);
    cutCol.push(col[0], col[1], col[2], col[0], col[1], col[2]);
  };
  for (let si = 0; si < segs.length; si++) {
    const s = segs[si];
    const a = [s.x1, s.y1, s.z1];
    const b = [s.x2, s.y2, s.z2];
    // Discontinuity between operations (rapid repositioning not represented by plan segments):
    // mark the jump point so animation snaps instantly instead of flying through the part.
    const isJump = !!(lastAnim && Math.hypot(a[0] - lastAnim[0], a[1] - lastAnim[1], a[2] - lastAnim[2]) > 1e-4);
    if (s.kind === 'rapid') {
      rapidPos.push(a[0], a[1], a[2], b[0], b[1], b[2]);
      pushAnim(a, si, isJump);
      pushAnim(b, si);
      continue;
    }
    if ((s.kind === 'arc_cw' || s.kind === 'arc_ccw') && s.i !== null && s.i !== undefined && s.j !== null && s.j !== undefined) {
      pushAnim(a, si, isJump);
      let prev = a;
      for (const p of arcPreviewPoints(s)) {
        pushCut(prev, p, colFor((prev[2] + p[2]) * 0.5));
        pushAnim(p, si);
        prev = p;
      }
      continue;
    }
    pushCut(a, b, colFor((a[2] + b[2]) * 0.5));
    pushAnim(a, si, isJump);
    pushAnim(b, si);
  }

  // --- cutting lines (depth-gradient vertex colours) ---
  if (cutPos.length) {
    const cutGeo = new THREE.BufferGeometry();
    cutGeo.setAttribute('position', new THREE.Float32BufferAttribute(cutPos, 3));
    cutGeo.setAttribute('color', new THREE.Float32BufferAttribute(cutCol, 3));
    const cutMat = new THREE.LineBasicMaterial({ vertexColors: true });
    g.cutLines = new THREE.LineSegments(cutGeo, cutMat);
    g.cutLines.frustumCulled = false;
    g.scene.add(g.cutLines);
    g.disposables.push(cutGeo, cutMat);
  }
  // --- rapid lines (dimmed; visibility follows the "showRapid" checkbox) ---
  if (rapidPos.length) {
    const rapidGeo = new THREE.BufferGeometry();
    rapidGeo.setAttribute('position', new THREE.Float32BufferAttribute(rapidPos, 3));
    const rapidMat = new THREE.LineBasicMaterial({ color: 0x9fb4c5, transparent: true, opacity: 0.26, depthWrite: false });
    g.rapidLines = new THREE.LineSegments(rapidGeo, rapidMat);
    g.rapidLines.frustumCulled = false;
    g.rapidLines.visible = $('showRapid').checked;
    g.scene.add(g.rapidLines);
    g.disposables.push(rapidGeo, rapidMat);
  }

  // --- stock reference box: dimensions from setup_sheet (AICNC) if available, else toolpath envelope ---
  let box = null;
  const sheet = data.setup_sheet || {};
  const sm = opts.stockBox ? null : /([\d.]+)\s*[×xX*]\s*([\d.]+)\s*[×xX*]\s*([\d.]+)/.exec(String(sheet.stock_size_text || ''));
  if (opts.stockBox) {
    const sb = opts.stockBox;
    box = {
      minX: Number(sb.minX), maxX: Number(sb.maxX),
      minY: Number(sb.minY), maxY: Number(sb.maxY),
      minZ: Number(sb.minZ), maxZ: Number(sb.maxZ),
    };
  } else if (sm) {
    const sx0 = Number(sm[1]), sy0 = Number(sm[2]), sz0 = Number(sm[3]);
    if (sx0 > 0 && sy0 > 0 && sz0 > 0) {
      const ccx = (minX + maxX) / 2;
      const ccy = (minY + maxY) / 2;
      const top = Math.max(0, zmax);
      const sx = Math.max(sx0, (maxX - minX) + 0.5);
      const sy = Math.max(sy0, (maxY - minY) + 0.5);
      const sz = Math.max(sz0, top - zmin + 0.5);
      box = { minX: ccx - sx / 2, maxX: ccx + sx / 2, minY: ccy - sy / 2, maxY: ccy + sy / 2, minZ: top - sz, maxZ: top };
    }
  }
  if (!box) {
    const pad = Math.max(0.5, Math.min(2, Math.max(maxX - minX, maxY - minY, zmax - zmin) * 0.05));
    box = { minX: minX - pad, maxX: maxX + pad, minY: minY - pad, maxY: maxY + pad, minZ: zmin - pad, maxZ: zmax + pad };
  }
  g.bounds = box;
  g.cutBounds = { minX: minX, maxX: maxX, minY: minY, maxY: maxY, minZ: zmin, maxZ: zmax };
  const bw = box.maxX - box.minX, bd = box.maxY - box.minY, bh = box.maxZ - box.minZ;
  const bcx = (box.minX + box.maxX) / 2, bcy = (box.minY + box.maxY) / 2, bcz = (box.minZ + box.maxZ) / 2;

  const tmpBox = new THREE.BoxGeometry(bw, bd, bh);
  const boxMat = new THREE.MeshBasicMaterial({ color: 0x1c6a86, transparent: true, opacity: opts.modelMesh ? 0.035 : 0.09, depthWrite: false, side: THREE.DoubleSide });
  const boxMesh = new THREE.Mesh(tmpBox, boxMat);
  boxMesh.position.set(bcx, bcy, bcz);
  g.scene.add(boxMesh);
  const edgeGeo = new THREE.EdgesGeometry(tmpBox);
  const edgeMat = new THREE.LineBasicMaterial({ color: 0x5aa7c7, transparent: true, opacity: 0.55 });
  const edges = new THREE.LineSegments(edgeGeo, edgeMat);
  edges.position.set(bcx, bcy, bcz);
  g.scene.add(edges);
  g.disposables.push(tmpBox, boxMat, edgeGeo, edgeMat);

  // --- ground grid on the XY plane + XYZ axes at the stock corner ---
  const span = Math.max(bw, bd, bh, 1);
  const grid = new THREE.GridHelper(span * 1.7, 14, 0x1f4f5c, 0x12303a);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(bcx, bcy, box.minZ - span * 0.002);
  if (grid.material) {
    grid.material.transparent = true;
    grid.material.opacity = 0.5;
    grid.material.depthWrite = false;
  }
  g.scene.add(grid);
  g.disposables.push(grid.geometry, grid.material);
  const axLen = Math.max(1, Math.min(bw, bd, bh) * 0.38);
  const axes = new THREE.AxesHelper(axLen);
  axes.position.set(box.minX, box.minY, box.minZ);
  g.scene.add(axes);
  g.disposables.push(axes.geometry, axes.material);

  // --- optional remaining-stock voxels (extrusion multi-setup simulation) ---
  g.voxelMesh = null;
  g.hasVoxels = false;
  if (opts.voxels && opts.voxels.occupancy) {
    const vm = buildVoxelMesh(opts.voxels);
    if (vm) {
      vm.visible = $('showStockVoxels').checked;
      g.scene.add(vm);
      g.voxelMesh = vm;
      g.hasVoxels = true;
      g.disposables.push(vm.geometry, vm.material);
    }
  }
  $('showStockVoxels').parentElement.classList.toggle('hidden', !g.hasVoxels);

  // --- optional real part mesh (autocam real-part cases) ---
  g.modelMesh = null;
  g.hasModelMesh = false;
  if (opts.modelMesh && opts.modelMesh.positions && opts.modelMesh.positions.length >= 9) {
    try {
      const mg = new THREE.BufferGeometry();
      mg.setAttribute('position', new THREE.Float32BufferAttribute(opts.modelMesh.positions, 3));
      mg.computeVertexNormals();
      const mm = new THREE.MeshLambertMaterial({
        color: 0x8fb6cf, side: THREE.DoubleSide,
        polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
      });
      const mesh = new THREE.Mesh(mg, mm);
      mesh.visible = $('showModelMesh').checked;
      mesh.frustumCulled = false;
      g.scene.add(mesh);
      g.modelMesh = mesh;
      g.hasModelMesh = true;
      g.disposables.push(mg, mm);
    } catch (e) {
      console.warn('part mesh build failed', e);
    }
  }
  $('showModelMeshWrap').classList.toggle('hidden', !g.hasModelMesh);

  // --- moving tool marker (ball + stem) ---
  const markerR = Math.max(0.22, Math.min(bw, bd, bh) * 0.018);
  const sphereGeo = new THREE.SphereGeometry(markerR, 18, 12);
  const sphereMat = new THREE.MeshBasicMaterial({ color: 0xfff59d });
  const marker = new THREE.Mesh(sphereGeo, sphereMat);
  const stemGeo = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, markerR * 7)]);
  const stemMat = new THREE.LineBasicMaterial({ color: 0xffd54f });
  const stem = new THREE.Line(stemGeo, stemMat);
  marker.add(stem);
  g.scene.add(marker);
  g.disposables.push(sphereGeo, sphereMat, stemGeo, stemMat);
  g.marker = marker;

  // --- camera fit ---
  const diag = Math.sqrt(bw * bw + bd * bd + bh * bh);
  g.fitRadius = Math.max(1, diag / 2);
  g.minRadius = g.fitRadius * 0.08;
  g.maxRadius = g.fitRadius * 40;
  g.initialView = opts.initialView || null;
  const iv = opts.initialView || {};
  g.theta = (typeof iv.theta === 'number') ? iv.theta : -0.9;
  g.phi = (typeof iv.phi === 'number') ? iv.phi : 1.02;
  g.radius = clampRadius(g.fitRadius / Math.sin((g.fov * Math.PI / 180) / 2) * ((typeof iv.zoom === 'number') ? iv.zoom : 0.78));
  g.target = new THREE.Vector3(bcx, bcy, bcz);
  g.ready = true;
  resize3D();
  updateCamera3D();

  // --- animation ---
  initAnimation(animPts, animSrc, animJumps);
  $('tp3dStatus').textContent = '刀路已就绪 · 左键旋转 / 右键平移 / 滚轮缩放 / 双击复位';
  const approx = opts.stockBox ? '（毛坯=旋转后型材包络）' : (sm ? '' : '（毛坯参考框为刀路包络估计）');
  $('tp3dInfo').textContent = '切削范围 X ' + minX.toFixed(2) + ' … ' + maxX.toFixed(2) + ' · Y ' + minY.toFixed(2) + ' … ' + maxY.toFixed(2) +
    ' · Z ' + zmin.toFixed(2) + ' … ' + zmax.toFixed(2) + ' mm' + approx;
}

function initAnimation(points, srcIdx, jumps) {
  const g = glState();
  const anim = g.anim;
  stopAnim();
  anim.raf = 0;
  anim.playing = false;
  anim.points = points;
  anim.ready = points.length > 0;
  anim.segIdx = srcIdx || null;
  anim.jumps = jumps || null;
  anim.lastSeg = null;
  const cum = new Array(points.length);
  let total = 0;
  for (let i = 0; i < points.length; i++) {
    if (i > 0 && !(anim.jumps && anim.jumps[i])) {
      const a = points[i - 1], b = points[i];
      total += Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
    }
    cum[i] = total;
  }
  anim.cumulative = cum;
  anim.total = total;
  anim.elapsed = 0;
  anim.speed = Number($('animSpeed').value) || 1;
  anim.baseDuration = 14;
  anim.duration = anim.baseDuration / anim.speed;
  $('animSlider').value = '0';
  $('animSlider').disabled = !anim.ready;
  $('playBtn').disabled = !anim.ready;
  $('resetAnimBtn').disabled = !anim.ready;
  $('playBtn').textContent = '▶ 播放刀路';
  $('animPct').textContent = '0%';
  updateMarkerAt(0);
}

function updateMarkerAt(frac) {
  const g = state.gl;
  if (!g || !g.anim) return;
  const anim = g.anim;
  if (!anim.ready || !anim.points.length) {
    if (g.marker) g.marker.visible = false;
    return;
  }
  frac = Math.max(0, Math.min(1, frac));
  const dist = frac * anim.total;
  let lo = 0, hi = anim.cumulative.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (anim.cumulative[mid] < dist) lo = mid + 1; else hi = mid;
  }
  const idx = lo;
  let p = anim.points[idx];
  if (idx > 0) {
    const segLen = anim.cumulative[idx] - anim.cumulative[idx - 1];
    const t = segLen > 1e-9 ? (dist - anim.cumulative[idx - 1]) / segLen : 0;
    const a = anim.points[idx - 1], b = anim.points[idx];
    p = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  }
  if (g.marker) {
    g.marker.position.set(p[0], p[1], p[2]);
    g.marker.visible = true;
  }
  $('animSlider').value = String(Math.round(frac * 1000));
  $('animPct').textContent = Math.round(frac * 100) + '%';
  const posText = 'X ' + p[0].toFixed(2) + ' · Y ' + p[1].toFixed(2) + ' · Z ' + p[2].toFixed(2) + ' mm';
  if (anim.playing) {
    $('tp3dStatus').textContent = '▶ 播放中 · ' + posText + ' · 进度 ' + (frac * 100).toFixed(0) + '%';
    $('tp3dInfo').textContent = posText + ' · 总行程 ' + (anim.total / 1000).toFixed(2) + ' m';
  } else if (frac > 0) {
    $('tp3dStatus').textContent = '刀路回放 · ' + posText + ' · 进度 ' + (frac * 100).toFixed(0) + '%';
    $('tp3dInfo').textContent = posText + ' · 总行程 ' + (anim.total / 1000).toFixed(2) + ' m';
  }
  const src = (anim.segIdx && idx < anim.segIdx.length) ? anim.segIdx[idx] : null;
  anim.lastFrac = frac;
  syncGcodeToSegment(src);
  render3D();
}

function togglePlayback() {
  const g = state.gl;
  if (!g || !g.anim || !g.anim.ready) return;
  const anim = g.anim;
  if (anim.playing) {
    stopAnim();
    $('playBtn').textContent = '▶ 继续播放';
    updateMarkerAt(anim.duration > 0 ? anim.elapsed / anim.duration : 0);
    return;
  }
  if (anim.elapsed >= anim.duration - 1e-6) anim.elapsed = 0;
  anim.playing = true;
  anim.lastTs = performance.now();
  $('playBtn').textContent = '⏸ 暂停';
  const tick = (ts) => {
    if (!g.anim.playing) return;
    const dt = Math.min(0.1, (ts - (g.anim.lastTs || ts)) / 1000);
    g.anim.lastTs = ts;
    g.anim.elapsed += dt;
    const frac = Math.min(1, g.anim.elapsed / g.anim.duration);
    updateMarkerAt(frac);
    if (frac >= 1) {
      g.anim.playing = false;
      g.anim.raf = 0;
      $('playBtn').textContent = '▶ 重新播放';
      return;
    }
    g.anim.raf = requestAnimationFrame(tick);
  };
  g.anim.raf = requestAnimationFrame(tick);
}

function resetAnimation() {
  const g = state.gl;
  if (!g || !g.anim || !g.anim.ready) return;
  stopAnim();
  g.anim.elapsed = 0;
  $('playBtn').textContent = '▶ 播放刀路';
  updateMarkerAt(0);
  $('tp3dStatus').textContent = '刀路已就绪 · 左键旋转 / 右键平移 / 滚轮缩放 / 双击复位';
}

function updateRapidVisibility() {
  const g = state.gl;
  if (!g || !g.rapidLines) return;
  g.rapidLines.visible = $('showRapid').checked;
  render3D();
}

function setView(view) {
  document.querySelectorAll('.view-tab').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  $('view-3d').classList.toggle('hidden', view !== '3d');
  $('view-2d').classList.toggle('hidden', view !== '2d');
  if (view === '3d') {
    if (state.gl && state.gl.ready) {
      resize3D();
      updateCamera3D();
    }
  } else {
    drawToolpath();
  }
}

function bind3DControls() {
  document.querySelectorAll('.view-tab').forEach((btn) => {
    btn.addEventListener('click', () => setView(btn.dataset.view));
  });
  $('playBtn').addEventListener('click', togglePlayback);
  $('resetAnimBtn').addEventListener('click', resetAnimation);
  $('resetViewBtn').addEventListener('click', resetView3D);
  $('endViewBtn').addEventListener('click', endView3D);
  $('animSpeed').addEventListener('change', (e) => {
    const g = state.gl;
    if (!g || !g.anim || !g.anim.ready) return;
    const anim = g.anim;
    const frac = anim.duration > 0 ? anim.elapsed / anim.duration : 0;
    anim.speed = Number(e.target.value) || 1;
    anim.duration = anim.baseDuration / anim.speed;
    anim.elapsed = frac * anim.duration;
    updateMarkerAt(frac);
  });
  $('animSlider').addEventListener('input', (e) => {
    const g = state.gl;
    if (!g || !g.anim || !g.anim.ready) return;
    const frac = Number(e.target.value) / 1000;
    g.anim.elapsed = frac * g.anim.duration;
    updateMarkerAt(frac);
  });

  const canvas = $('glCanvas');
  const pointers = new Map();
  let drag = null;
  const pointerDist = () => {
    const pts = Array.from(pointers.values());
    if (pts.length < 2) return 1;
    return Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y));
  };
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    const g = state.gl;
    if (!g || !g.ready) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    try { canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    if (pointers.size === 1) {
      drag = { mode: (e.button === 2 || e.shiftKey) ? 'pan' : 'rotate', x: e.clientX, y: e.clientY };
    } else if (pointers.size === 2) {
      drag = { mode: 'pinch', dist: pointerDist() };
    }
    e.preventDefault();
  });
  canvas.addEventListener('pointermove', (e) => {
    const g = state.gl;
    if (!g || !g.ready || !pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (!drag) return;
    if (drag.mode === 'pinch') {
      const d = pointerDist();
      if (drag.dist > 0) g.radius = clampRadius(g.radius * drag.dist / d);
      drag.dist = d;
      updateCamera3D();
      return;
    }
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    drag.x = e.clientX;
    drag.y = e.clientY;
    if (drag.mode === 'rotate') {
      g.theta -= dx * 0.008;
      g.phi = Math.max(0.08, Math.min(Math.PI - 0.08, g.phi - dy * 0.008));
      updateCamera3D();
    } else if (drag.mode === 'pan') {
      const factor = 2 * g.radius * Math.tan((g.fov * Math.PI / 180) / 2) / Math.max(1, canvas.clientHeight);
      const right = new THREE.Vector3().setFromMatrixColumn(g.camera.matrix, 0);
      const up = new THREE.Vector3().setFromMatrixColumn(g.camera.matrix, 1);
      g.target.addScaledVector(right, -dx * factor);
      g.target.addScaledVector(up, dy * factor);
      updateCamera3D();
    }
  });
  const endPointer = (e) => {
    pointers.delete(e.pointerId);
    if (pointers.size === 0) drag = null;
    else if (drag && drag.mode === 'pinch') drag = null;
    try { canvas.releasePointerCapture(e.pointerId); } catch (err) { /* ignore */ }
  };
  canvas.addEventListener('pointerup', endPointer);
  canvas.addEventListener('pointercancel', endPointer);
  canvas.addEventListener('lostpointercapture', (e) => { pointers.delete(e.pointerId); if (pointers.size === 0) drag = null; });
  canvas.addEventListener('wheel', (e) => {
    const g = state.gl;
    if (!g || !g.ready) return;
    e.preventDefault();
    g.radius = clampRadius(g.radius * Math.exp(e.deltaY * 0.0012));
    updateCamera3D();
  }, { passive: false });
  canvas.addEventListener('dblclick', resetView3D);
}

/* ---------------- gcode copy/download ---------------- */

async function copyGcode() {
  const f = state.gcodeFiles[state.currentGcode];
  if (!f) return;
  const text = f.content || '';
  try {
    await navigator.clipboard.writeText(text);
    log('已复制 ' + f.filename + ' 到剪贴板', 'ok');
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand('copy');
      log('已复制 ' + f.filename + ' 到剪贴板', 'ok');
    } catch (err) {
      log('复制失败: ' + e.message, 'warn');
    }
    document.body.removeChild(ta);
  }
}

function downloadText(filename, text, mime) {
  const blob = new Blob([text], { type: (mime || 'text/plain') + ';charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

/* ---------------- upload & probe ---------------- */

function switchToTemplate(mode, exampleId, path, kind) {
  const ex = state.examples.find((x) => x.id === exampleId);
  if (!ex || !ex.spec) return false;
  const spec = JSON.parse(JSON.stringify(ex.spec));
  if (kind === 'stl') {
    spec.stl_path = path;
  } else {
    spec.model = spec.model || {};
    spec.model.path = path;
  }
  $('specInput').value = JSON.stringify(spec, null, 2);
  applyModeUI(mode);
  switchTab('spec');
  if (mode.startsWith('hybrid_')) {
    try {
      const plan = JSON.parse($('planInput').value);
      if (plan.part) {
        plan.part.features = [];
        $('planInput').value = JSON.stringify(plan, null, 2);
      }
    } catch (e) { /* keep invalid JSON untouched; run will report it */ }
  }
  log('已自动切换到 ' + (MODE_LABEL[mode] || mode) + '，并使用 ' + exampleId + ' 模板；请按需修改工序/刀具后再运行。', 'info');
  return true;
}

function updatePlanDimsFromProbe(p) {
  const bb = p && p.bbox;
  if (!bb || bb.length < 6) return;
  const dx = Number(bb[1]) - Number(bb[0]);
  const dy = Number(bb[3]) - Number(bb[2]);
  const dz = Number(bb[5]) - Number(bb[4]);
  if (!(dx > 0 && dy > 0 && dz > 0)) return;
  try {
    const plan = JSON.parse($('planInput').value);
    if (!plan.part) return;
    const r2 = (v) => Math.round(v * 100) / 100;
    plan.part.length_x = r2(dx);
    plan.part.width_y = r2(dy);
    plan.part.thickness_z = r2(dz);
    plan.part.stock_x = r2(dx + 4);
    plan.part.stock_y = r2(dy + 4);
    plan.part.stock_z = r2(dz + 1);
    plan.part.stock_top_allowance = 1.0;
    $('planInput').value = JSON.stringify(plan, null, 2);
    log('已按 STEP 包围盒更新 plan_request 毛坯尺寸: 工件 ' + dx.toFixed(1) + ' × ' + dy.toFixed(1) + ' × ' + dz.toFixed(1) +
      ' mm（毛坯各留余量；坐标仍为模型原坐标系，按需手动改回）', 'info');
  } catch (e) { /* invalid plan JSON */ }
}

function uploadBtnLabel() {
  return $('modeSelect').value === 'extrusion' ? '⇪ 上传 DXF 截面' : '⇪ 上传模型';
}

async function handleExtrusionDxfUpload(file) {
  if (!/\.dxf$/i.test(file.name)) {
    log('型材模式请上传 .dxf 截面文件（DXF 单位 mm，闭合多段线/圆）', 'warn');
    $('fileInput').value = '';
    return;
  }
  const fd = new FormData();
  fd.append('file', file, file.name);
  log('$ POST /api/extrusion/profile-from-dxf  file=' + file.name + ' (' + (file.size / 1024).toFixed(1) + ' KB)', 'cmd');
  const btn = $('uploadBtn');
  btn.disabled = true;
  btn.textContent = '解析 DXF…';
  try {
    const res = await fetch('/api/extrusion/profile-from-dxf', { method: 'POST', body: fd });
    const text = await res.text();
    let data;
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text }; }
    if (!res.ok) throw new Error('HTTP ' + res.status + ': ' + detailText(data.detail));
    const profile = data.profile;
    let job;
    try { job = JSON.parse($('specInput').value); } catch (e) { throw new Error('作业 JSON 无效: ' + e.message); }
    job.profile = { name: profile.name, outer: profile.outer, holes: profile.holes };
    $('specInput').value = JSON.stringify(job, null, 2);
    log('✔ DXF 截面已写入 job.profile：外轮廓 ' + profile.outer.length + ' 点 / ' + profile.holes.length +
      ' 个内孔 · 包围盒 ' + profile.bbox[0] + ' × ' + profile.bbox[1] + ' mm', 'ok');
    log('提示：截面已替换，请核对 length、刀具直径与各序 operations 的局部坐标（旋转后以毛坯最小角/顶面为基准）。', 'info');
    $('probeBox').classList.add('hidden');
  } catch (e) {
    log('✘ DXF 解析失败: ' + e.message, 'err');
  } finally {
    btn.disabled = $('specInput').disabled;
    btn.textContent = '⇪ 上传 DXF 截面';
    $('fileInput').value = '';
  }
}

async function handleUpload(file) {
  if (!file) return;
  if ($('modeSelect').value === 'extrusion') {
    await handleExtrusionDxfUpload(file);
    return;
  }
  const fd = new FormData();
  fd.append('file', file, file.name);
  log('$ POST /api/integration/upload  file=' + file.name + ' (' + (file.size / 1024).toFixed(1) + ' KB)', 'cmd');
  const btn = $('uploadBtn');
  btn.disabled = true;
  btn.textContent = '上传中…';
  try {
    const res = await fetch('/api/integration/upload', { method: 'POST', body: fd });
    const text = await res.text();
    let data;
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text }; }
    if (!res.ok) throw new Error('HTTP ' + res.status + ': ' + detailText(data.detail));
    log('✔ 上传成功: ' + data.filename + ' → ' + data.stored_path, 'ok');
    const modeBefore = $('modeSelect').value;
    if (data.kind === 'step') {
      // If the current mode expects an STL, switch to the matching FreeCAD template.
      let switched = false;
      if (modeBefore === 'opencamlib') switched = switchToTemplate('freecad', 'freecad_profile', data.stored_path, 'step');
      else if (modeBefore === 'hybrid_ocl') switched = switchToTemplate('hybrid_freecad', 'freecad_profile', data.stored_path, 'step');
      if (!switched) {
        try {
          const spec = JSON.parse($('specInput').value);
          spec.model = spec.model || {};
          spec.model.path = data.stored_path;
          $('specInput').value = JSON.stringify(spec, null, 2);
          log('已写入 spec.model.path（FreeCAD 用）', 'info');
        } catch (e) { log('spec JSON 无效，未自动写入模型路径: ' + e.message, 'warn'); }
      }
      if (!$('specInput').disabled) {
        const p = await probeModel();
        if (p) updatePlanDimsFromProbe(p);
      }
    } else {
      // STL is consumed by the OpenCAMLib worker.
      let switched = false;
      if (modeBefore === 'freecad') switched = switchToTemplate('opencamlib', 'ocl_parallel', data.stored_path, 'stl');
      else if (modeBefore === 'hybrid_freecad') switched = switchToTemplate('hybrid_ocl', 'ocl_parallel', data.stored_path, 'stl');
      if (!switched) {
        try {
          const spec = JSON.parse($('specInput').value);
          spec.stl_path = data.stored_path;
          $('specInput').value = JSON.stringify(spec, null, 2);
          log('已写入 spec.stl_path（OpenCAMLib 用）', 'info');
        } catch (e) { log('spec JSON 无效，未自动写入模型路径: ' + e.message, 'warn'); }
      }
      log('提示：STL 的 plan_request.part 毛坯尺寸不会自动识别，请按实际尺寸修改后再运行。', 'info');
    }
  } catch (e) {
    log('✘ 上传失败: ' + e.message, 'err');
  } finally {
    btn.disabled = $('specInput').disabled;
    btn.textContent = uploadBtnLabel();
    $('fileInput').value = '';
  }
}

async function probeModel() {
  let spec;
  try { spec = JSON.parse($('specInput').value); } catch (e) { log('spec JSON 解析失败: ' + e.message, 'err'); return; }
  const path = spec && spec.model && spec.model.path;
  if (!path) {
    log('probe 需要 spec.model.path（仅 STEP/IGES；可先上传模型或填写示例路径）', 'warn');
    return;
  }
  $('probeBtn').disabled = true;
  log('$ POST /api/integration/probe  model=' + path, 'cmd');
  try {
    const data = await api('/api/integration/probe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_path: path }),
    });
    const p = data.probe || {};
    state.lastProbe = p;
    log('✔ 探测完成: top_face=' + (p.top_face || '—') + ' · faces=' + ((p.faces || []).length) +
      ' · bbox=[' + (p.bbox || []).map((n) => Number(n).toFixed(1)).join(', ') + '] · FreeCAD ' + (data.freecad_version || ''), 'ok');
    renderProbe(p);
    return p;
  } catch (e) {
    log('✘ 探测失败: ' + e.message, 'err');
  } finally {
    $('probeBtn').disabled = $('specInput').disabled;
  }
}

function renderProbe(p) {
  const box = $('probeBox');
  if (!p) { box.classList.add('hidden'); return; }
  const all = (p.faces || []).slice().sort((a, b) => Number(a.index) - Number(b.index));
  const faces = all.slice(0, 120);
  const rows = faces.map((f) =>
    '<tr><td>' + esc(f.name) + '</td><td>' + Number(f.area).toFixed(2) + '</td><td>[' +
    (f.normal || []).map((n) => Number(n).toFixed(2)).join(', ') + ']</td><td>' +
    (f.bbox ? Number(f.bbox[4]).toFixed(2) + ' … ' + Number(f.bbox[5]).toFixed(2) : '—') + '</td><td>' +
    esc(f.surface || '') + '</td></tr>'
  ).join('');
  box.innerHTML = '<h4>探测结果</h4>' +
    '<div class="hint">top_face = <strong>' + esc(p.top_face || '—') + '</strong> · bbox = [' +
    (p.bbox || []).map((n) => Number(n).toFixed(2)).join(', ') + '] · 共 ' + all.length +
    ' 个面（显示前 ' + faces.length + ' 个）</div>' +
    '<table><thead><tr><th>Face</th><th>面积 mm²</th><th>法向</th><th>Z 范围 mm</th><th>类型</th></tr></thead><tbody>' +
    rows + '</tbody></table>' +
    '<div class="face-note">在 spec 的工序 base.faces 中填入对应 Face 名称（例如 "Face45"）。</div>';
  box.classList.remove('hidden');
}

/* ---------------- events & init ---------------- */

function onModeChange() {
  const mode = $('modeSelect').value;
  let cur = null;
  try { cur = JSON.parse($('specInput').value); } catch (e) { cur = null; }
  const isExtJob = !!(cur && cur.profile && cur.setups);
  const isAutoCase = !!(cur && cur.case_id);
  if (mode === 'autocam' && !isAutoCase) {
    const ex = state.examples.find((x) => x.mode === 'autocam');
    if (ex) { applyExample(ex.id); return; }
  }
  if (mode !== 'autocam' && mode !== 'extrusion' && isAutoCase) {
    const prefId = (mode === 'freecad' || mode === 'hybrid_freecad') ? 'freecad_profile' : (mode === 'builtin' ? 'builtin' : 'ocl_parallel');
    const ex = state.examples.find((x) => x.id === prefId) || state.examples.find((x) => x.mode === mode);
    if (ex) { applyExample(ex.id); return; }
  }
  if (mode === 'extrusion' && !isExtJob) {
    const ex = state.examples.find((x) => x.mode === 'extrusion');
    if (ex) { applyExample(ex.id); return; }
  }
  if (mode !== 'extrusion' && isExtJob) {
    const prefId = (mode === 'freecad' || mode === 'hybrid_freecad') ? 'freecad_profile' : (mode === 'builtin' ? 'builtin' : 'ocl_parallel');
    const ex = state.examples.find((x) => x.id === prefId) || state.examples.find((x) => x.mode === mode);
    if (ex) { applyExample(ex.id); return; }
  }
  const prevDisabled = $('specInput').disabled;
  applyModeUI(mode);
  const isBuiltin = mode === 'builtin';
  const isExtrusion = mode === 'extrusion';
  if (!isBuiltin && !isExtrusion && prevDisabled && $('specInput').value.trim().startsWith('//')) {
    $('specInput').value = '{}';
    log('已切换到外部引擎模式：请粘贴/编辑外部引擎 spec，或重新选择示例。', 'warn');
  }
  if (isExtrusion && (prevDisabled || !$('specInput').value.trim() || $('specInput').value.trim().startsWith('//'))) {
    const ex = state.examples.find((x) => x.mode === 'extrusion');
    $('specInput').value = ex ? JSON.stringify(ex.spec, null, 2) : '{}';
    log('已切换到型材多面加工：已载入型材示例 JSON（可继续编辑或重新选择示例）。', 'info');
  }
  syncMachineFromPlan();
  log('运行方式 → ' + (MODE_LABEL[mode] || mode) + '（当前 JSON 内容保持不变）', 'info');
}

function bindEvents() {
  $('runBtn').addEventListener('click', runPlan);
  $('exampleSelect').addEventListener('change', (e) => applyExample(e.target.value));
  $('modeSelect').addEventListener('change', onModeChange);
  $('machineSelect').addEventListener('change', (e) => {
    const isExt = $('modeSelect').value === 'extrusion';
    const ta = isExt ? $('specInput') : $('planInput');
    try {
      const p = JSON.parse(ta.value);
      p.machine_id = e.target.value;
      ta.value = JSON.stringify(p, null, 2);
      log('machine_id → ' + e.target.value, 'info');
    } catch (err) {
      log('作业 JSON 无效，无法切换机床: ' + err.message, 'warn');
    }
  });
  document.querySelectorAll('.tab').forEach((t) => t.addEventListener('click', () => switchTab(t.dataset.tab)));
  $('formatSpecBtn').addEventListener('click', () => formatJsonField('specInput'));
  $('formatPlanBtn').addEventListener('click', () => formatJsonField('planInput'));
  $('resetBtn').addEventListener('click', () => { if (state.currentId) applyExample(state.currentId); });
  $('clearLogBtn').addEventListener('click', () => { $('log').textContent = ''; });
  $('refreshEnginesBtn').addEventListener('click', async () => { log('刷新引擎状态…', 'cmd'); await loadEngines(); });
  $('uploadBtn').addEventListener('click', () => $('fileInput').click());
  $('fileInput').addEventListener('change', (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) handleUpload(f);
  });
  $('probeBtn').addEventListener('click', probeModel);
  $('showRapid').addEventListener('change', () => { drawToolpath(); updateRapidVisibility(); });
  $('showStockVoxels').addEventListener('change', updateVoxelVisibility);
  $('showModelMesh').addEventListener('change', updateModelMeshVisibility);
  $('copyGcodeBtn').addEventListener('click', copyGcode);
  $('downloadGcodeBtn').addEventListener('click', () => {
    const f = state.gcodeFiles[state.currentGcode];
    if (!f) return;
    downloadText(f.filename || 'program.nc', f.content || '', 'text/plain');
    log('下载 ' + (f.filename || 'program.nc'), 'info');
  });
  $('downloadPlanBtn').addEventListener('click', () => {
    if (!state.lastResult) return;
    if (state.lastMode === 'extrusion' && state.extrusion) {
      downloadText('extrusion_plan.json', JSON.stringify(state.extrusion, null, 2), 'application/json');
      log('下载 extrusion_plan.json（全部装夹序）', 'info');
      return;
    }
    if (state.lastMode === 'autocam' && state.autocam) {
      downloadText('autocam_lower_aluminum.json', JSON.stringify(state.autocam, null, 2), 'application/json');
      log('下载 autocam_lower_aluminum.json（全部装夹序）', 'info');
      return;
    }
    downloadText('plan_' + (state.lastMode || 'result') + '.json', JSON.stringify(state.lastResult, null, 2), 'application/json');
    log('下载 plan_' + (state.lastMode || 'result') + '.json', 'info');
  });
  bind3DControls();
  window.addEventListener('resize', () => {
    clearTimeout(state._rt);
    state._rt = setTimeout(() => { drawToolpath(); resize3D(); }, 150);
  });
}

(async function init() {
  EMPTY_HTML = $('emptyState').innerHTML;
  bindEvents();
  log('CNC 集成终端已就绪 · AICNC Studio × FreeCAD CAM × OpenCAMLib', 'ok');
  log('正在连接后端并读取引擎状态…', 'info');
  await Promise.allSettled([loadEngines(), loadPresets(), loadExamples()]);
  if (state.examples.length) {
    log('提示：选择示例 → 必要时编辑 JSON → 点击“运行计划”；“机床 / 控制器”下拉可快速切换 machine_id。', 'info');
  }
})();
