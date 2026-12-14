const setText=(id,v)=>{const el=document.getElementById(id); if(el) el.textContent=v;};
const CH_COLORS = ['#e10600', '#1d4ed8', '#15803d', '#c8960a'];
const CH_LABELS = ['CH1','CH2','CH3','CH4'];

window.HTDA = window.HTDA || {};
HTDA.currentTab = 'home';
HTDA.lastLiveSensors = [null, null, null, null];

HTDA.switchTab = function(name) {
  HTDA.currentTab = name;
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tab === name);
  });
  const home = document.getElementById('page-home');
  const camera = document.getElementById('page-camera');
  const reader = document.getElementById('page-reader');
  const otentrons = document.getElementById('page-otentrons');
  const process = document.getElementById('page-process');
  const history = document.getElementById('page-history');
  const demo = document.getElementById('page-demo');
  if (home) home.classList.toggle('hidden', name !== 'home');
  if (camera) camera.classList.toggle('hidden', name !== 'camera');
  if (reader) reader.classList.toggle('hidden', name !== 'reader');
  if (otentrons) otentrons.classList.toggle('hidden', name !== 'otentrons');
  if (process) process.classList.toggle('hidden', name !== 'process');
  if (history) history.classList.toggle('hidden', name !== 'history');
  if (demo) demo.classList.toggle('hidden', name !== 'demo');
  if (name !== 'camera' && typeof HTDA.stopLivestream === 'function') HTDA.stopLivestream();
  placeTabIndicator();
  const activeBtn = document.querySelector(`.tab-btn[data-tab="${name}"]`);
  if (activeBtn && typeof activeBtn.scrollIntoView === 'function') {
    activeBtn.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
  }
  requestAnimationFrame(() => {
    placeTabIndicator();
    if (name === 'home') {
      drawMultiLinePlot('flowrate-plot', 'flow', true);
      drawMultiLinePlot('temperature-plot', 'temp', true);
    }
    if (name === 'process' && typeof HTDA.drawReleasePlot === 'function') HTDA.drawReleasePlot();
    if (name === 'history' && typeof HTDA.refreshHistory === 'function') HTDA.refreshHistory();
    if (name === 'demo' && typeof HTDA.refreshDemoTab === 'function') HTDA.refreshDemoTab();
  });
};

function fxLow() {
  return !window.HTDA_FX || window.HTDA_FX.isLow();
}

function setHTML(el, html) {
  if (!el || el._lastHTML === html) return;
  el._lastHTML = html;
  el.innerHTML = html;
}

function readChannelColors() {
  const style = getComputedStyle(document.documentElement);
  for (let i = 0; i < 4; i++) {
    const value = style.getPropertyValue('--ch' + (i + 1)).trim();
    if (value) CH_COLORS[i] = value;
  }
  if (typeof buildLegends === 'function') buildLegends();
  if (typeof relBuildLegends === 'function') relBuildLegends();
}

function placeTabIndicator() {
  const indicator = document.getElementById('tabIndicator');
  const strip = document.querySelector('.tab-strip');
  const active = document.querySelector('.tab-btn.active');
  if (!indicator || !strip || !active) return;
  const stripBox = strip.getBoundingClientRect();
  const activeBox = active.getBoundingClientRect();
  indicator.style.width = activeBox.width + 'px';
  indicator.style.transform = 'translateX(' + (activeBox.left - stripBox.left + strip.scrollLeft) + 'px)';
}

const tabStripEl = document.querySelector('.tab-strip');
if (tabStripEl) {
  tabStripEl.addEventListener('scroll', () => {
    requestAnimationFrame(placeTabIndicator);
  }, { passive: true });
}

const MAX_POINTS = 130;
let channelData = [0,1,2,3].map(()=>({flowValues:[],tempValues:[],times:[]}));
const pollInterval = 1000;
let plotStartTime = Date.now();
let expTargetMin = parseInt(localStorage.getItem('expTargetMin') || '60', 10);
let startAt = 'raised';
let lastPumpRunning = false;
let socketState = { ok: false, error: null, configured: false, outlets: [], timer: { active: false, remaining_s: 0, outlet_ids: [], names: [] } };
let timerSyncedRemain = 0;
let timerSyncedAt = 0;
let lastTimerActive = false;
let flowBoardOk = null;
let lastSensorStatus = [0, 1, 2, 3].map(() => ({ enabled: true, ok: false }));
const SOCKET_ROLES = [
  { v: 'spare', t: 'Spare' },
  { v: 'heater', t: 'Heater' },
  { v: 'pump', t: 'Syringe pump' },
  { v: 'usb', t: 'USB' }
];

function applyLocButtons(running) {
  document.querySelectorAll('.loc-btn').forEach(btn => {
    btn.classList.toggle('selected', btn.dataset.startAt === startAt);
    btn.disabled = !!running;
  });
}

async function setStartAt(value) {
  startAt = value === 'bottom' ? 'bottom' : 'raised';
  applyLocButtons(false);
  try {
    await pushSettings();
  } catch (e) {
    alert('Could not apply shared settings: ' + (e.message || 'dashboard request failed'));
  }
}

document.querySelectorAll('.loc-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    if (btn.disabled) return;
    setStartAt(btn.dataset.startAt);
  });
});

function buildLegends(){
  const fl = document.getElementById('flow-legend');
  const tl = document.getElementById('temp-legend');
  let flHtml = '', tlHtml = '';
  for (let i = 0; i < 4; i++) {
    flHtml += `<span><span class="sw" style="background:${CH_COLORS[i]}"></span>${CH_LABELS[i]}</span>`;
    tlHtml += `<span><span class="sw" style="background:${CH_COLORS[i]}"></span>${CH_LABELS[i]}</span>`;
  }
  fl.innerHTML = flHtml; tl.innerHTML = tlHtml;
}
buildLegends();
readChannelColors();

function addDataPoint(channelIndex, flowValue, tempValue) {
  const data = channelData[channelIndex];
  const currentTime = (Date.now() - plotStartTime) / 1000;
  data.flowValues.push(flowValue);
  data.tempValues.push(tempValue);
  data.times.push(currentTime);
  if (data.flowValues.length > MAX_POINTS) {
    data.flowValues.shift();
    data.tempValues.shift();
    data.times.shift();
  }
}

// Sizes the canvas backing store 1:1 with its actual rendered CSS box (times devicePixelRatio),
// then maps the drawing context back into CSS-pixel units. This is what lets the chart box grow
// to fill whatever space the layout gives it without the bitmap being stretched/blurred.
function setupCanvasHiDPI(canvas) {
  const raw = window.devicePixelRatio || 1;
  const dpr = fxLow() ? 1 : Math.min(2, raw);
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(1, Math.round(rect.width));
  const h = Math.max(1, Math.round(rect.height));
  if (canvas._cssW !== w || canvas._cssH !== h || canvas._dpr !== dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas._cssW = w; canvas._cssH = h; canvas._dpr = dpr;
    canvas._grads = null;
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

function cachedPlotGradient(canvas, ctx, color, top, bottom) {
  const key = color + ':' + top + ':' + bottom;
  if (!canvas._grads) canvas._grads = {};
  if (!canvas._grads[key]) {
    const gradient = ctx.createLinearGradient(0, top, 0, bottom);
    gradient.addColorStop(0, color);
    gradient.addColorStop(1, 'transparent');
    canvas._grads[key] = gradient;
  }
  return canvas._grads[key];
}

function plotTheme() {
  const s = getComputedStyle(document.documentElement);
  return {
    axis: s.getPropertyValue('--plot-axis').trim() || '#888',
    grid: s.getPropertyValue('--plot-grid').trim() || '#ddd',
    label: s.getPropertyValue('--plot-label').trim() || '#666',
    title: s.getPropertyValue('--plot-title').trim() || '#777',
    font: '"IBM Plex Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
  };
}

function drawMultiLinePlot(canvasId, dataType, force) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || document.hidden) return;
  const home = document.getElementById('page-home');
  if (home && home.classList.contains('hidden')) return;
  const { ctx, w, h } = setupCanvasHiDPI(canvas);
  const stamp = channelData.map(d => {
    const values = dataType === 'flow' ? d.flowValues : d.tempValues;
    return values.length + ':' + (values.length ? values[values.length - 1] : '');
  }).join('|') + '|' + w + 'x' + h + '|' + (fxLow() ? 'L' : 'H') + '|' + (canvas._hoverX || '');
  if (!force && canvas._stamp === stamp) return;
  canvas._stamp = stamp;
  ctx.clearRect(0, 0, w, h);

  const padL = 44, padR = 12, padT = 8, padB = 32;
  const plotWidth = w - padL - padR;
  const plotHeight = h - padT - padB;
  if (plotWidth <= 10 || plotHeight <= 10) return;

  let allValues = [];
  for (let ch = 0; ch < 4; ch++) {
    allValues = allValues.concat(dataType === 'flow' ? channelData[ch].flowValues : channelData[ch].tempValues);
  }
  if (allValues.length === 0) return;

  const allTimes = channelData.flatMap(d => d.times);
  const minVal = Math.min(...allValues) - 1;
  const maxVal = Math.max(...allValues) + 1;
  const valRange = maxVal - minVal || 1;
  const maxTime = Math.max(...allTimes, 0);
  const windowS = 120;
  const minTime = Math.max(0, maxTime - windowS);
  const theme = plotTheme();
  const labelFont = '10px ' + theme.font;

  // axes
  ctx.strokeStyle = theme.axis;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, padT);
  ctx.lineTo(padL, h - padB);
  ctx.lineTo(w - padR, h - padB);
  ctx.stroke();

  // gridlines
  ctx.strokeStyle = theme.grid;
  ctx.lineWidth = 0.5;
  if (!fxLow()) ctx.setLineDash([3, 4]);
  for (let i = 1; i <= 4; i++) {
    const y = padT + (i * plotHeight / 5);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
  }
  ctx.setLineDash([]);

  // y-axis value labels
  ctx.fillStyle = theme.label;
  ctx.font = labelFont;
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const val = maxVal - (valRange * i / 4);
    const y = padT + (i * plotHeight / 4);
    ctx.fillText(val.toFixed(1), padL - 6, y + 3);
  }

  // y-axis title
  ctx.save();
  ctx.translate(11, padT + plotHeight / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.textAlign = 'center';
  ctx.fillStyle = theme.title;
  ctx.font = labelFont;
  ctx.fillText(dataType === 'flow' ? 'Flow Rate (mL/min)' : 'Temperature (°C)', 0, 0);
  ctx.restore();

  // x-axis relative-time labels ("seconds ago", 0 = now) and title
  ctx.font = labelFont;
  ctx.fillStyle = theme.label;
  ctx.textAlign = 'center';
  for (let i = 0; i <= 4; i++) {
    const tAgo = -windowS + i * (windowS / 4);
    const x = padL + ((tAgo + windowS) / windowS) * plotWidth;
    ctx.fillText(tAgo === 0 ? 'now' : Math.round(tAgo) + 's', x, h - padB + 13);
  }
  ctx.fillStyle = theme.title;
  ctx.fillText('Time (s ago)', padL + plotWidth / 2, h - 4);

  // series
  for (let ch = 0; ch < 4; ch++) {
    const data = channelData[ch];
    const values = dataType === 'flow' ? data.flowValues : data.tempValues;
    if (values.length < 2) continue;

    ctx.strokeStyle = CH_COLORS[ch];
    ctx.lineWidth = fxLow() ? 1.75 : 2;
    ctx.lineJoin = 'round';
    const points = [];
    for (let i = 0; i < values.length; i++) {
      const rel = data.times[i] - minTime;
      if (rel < 0) continue;
      points.push({
        x: padL + (rel / windowS) * plotWidth,
        y: h - padB - ((values[i] - minVal) / valRange) * plotHeight
      });
    }
    let drawPoints = points;
    if (fxLow() && points.length > plotWidth * 2) {
      const stride = Math.ceil(points.length / (plotWidth * 2));
      drawPoints = points.filter((_, index) => index % stride === 0 || index === points.length - 1);
    }
    if (drawPoints.length < 2) continue;
    if (!fxLow()) {
      const gradient = cachedPlotGradient(canvas, ctx, CH_COLORS[ch], padT, h - padB);
      ctx.globalAlpha = 0.18;
      ctx.fillStyle = gradient;
      ctx.beginPath();
      drawPoints.forEach((point, index) => {
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.lineTo(drawPoints[drawPoints.length - 1].x, h - padB);
      ctx.lineTo(drawPoints[0].x, h - padB);
      ctx.closePath();
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.shadowColor = CH_COLORS[ch];
      ctx.shadowBlur = 8;
    }
    ctx.beginPath();
    drawPoints.forEach((point, index) => {
      if (index === 0) ctx.moveTo(point.x, point.y);
      else ctx.lineTo(point.x, point.y);
    });
    ctx.stroke();
    ctx.shadowBlur = 0;
  }
  if (canvas._hoverX != null && !fxLow() && canvas._hoverX >= padL && canvas._hoverX <= w - padR) {
    ctx.strokeStyle = theme.axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(canvas._hoverX, padT);
    ctx.lineTo(canvas._hoverX, h - padB);
    ctx.stroke();
  }
}

function redrawVisiblePlots(force) {
  if (document.hidden) return;
  if (HTDA.currentTab === 'home' || HTDA.currentTab === undefined) {
    drawMultiLinePlot('flowrate-plot', 'flow', force);
    drawMultiLinePlot('temperature-plot', 'temp', force);
  }
  if (HTDA.currentTab === 'process' && typeof HTDA.drawReleasePlot === 'function') HTDA.drawReleasePlot(force);
  if (HTDA.currentTab === 'history' && typeof HTDA.drawHistoryPlot === 'function') HTDA.drawHistoryPlot(force);
}

window.addEventListener('resize', () => {
  clearTimeout(window._resizeTimer);
  window._resizeTimer = setTimeout(() => {
    document.querySelectorAll('canvas').forEach(canvas => { canvas._cssW = 0; canvas._stamp = ''; });
    redrawVisiblePlots(true);
    placeTabIndicator();
  }, 150);
});

document.addEventListener('visibilitychange', () => {
  const backdrop = document.getElementById('fx-backdrop');
  if (backdrop) backdrop.classList.toggle('paused', document.hidden);
  if (!document.hidden) redrawVisiblePlots(true);
});

function fmtHMS(totalSeconds) {
  totalSeconds = Math.max(0, Math.round(totalSeconds || 0));
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  const p = n => String(n).padStart(2, '0');
  return h > 0 ? `${p(h)}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
}
function mean(arr) { return arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0; }
function sd(arr) { if (arr.length < 2) return 0; const m = mean(arr); return Math.sqrt(mean(arr.map(v => (v - m) * (v - m)))); }

let runPollGen = 0;
let runCommandBusy = false;

function setRunButtons(running) {
  const startBtn = document.getElementById('btnStartAll');
  const stopBtn = document.getElementById('btnStopAll');
  if (startBtn) {
    startBtn.disabled = running;
    startBtn.hidden = false;
    startBtn.classList.toggle('hidden', running);
  }
  if (stopBtn) {
    stopBtn.disabled = !running;
    stopBtn.hidden = false;
    stopBtn.classList.toggle('hidden', !running);
  }
}

function dotClass(kind) {
  if (kind === 'ok') return 'dot';
  if (kind === 'warn') return 'dot warn';
  if (kind === 'fail') return 'dot error';
  return 'dot stopped';
}

function applyLinkPills() {
  const flowDot = document.getElementById('flowLinkDot');
  const flowText = document.getElementById('flowLinkText');
  const flowPill = document.getElementById('flowLinkPill');
  if (flowBoardOk === true) {
    if (flowDot) flowDot.className = 'dot';
    if (flowText) {
      flowText.textContent = 'Flow OK';
      flowText.className = 'is-on';
    }
    if (flowPill) flowPill.title = 'Flow-sensor board is responding';
  } else if (flowBoardOk === false) {
    if (flowDot) flowDot.className = 'dot error';
    if (flowText) {
      flowText.textContent = 'Flow Offline';
      flowText.className = 'is-off';
    }
    if (flowPill) flowPill.title = 'Cannot reach the flow-sensor board. Check ESP power and Wi-Fi.';
  } else {
    if (flowDot) flowDot.className = 'dot stopped';
    if (flowText) {
      flowText.textContent = 'Flow …';
      flowText.className = 'is-off';
    }
    if (flowPill) flowPill.title = 'Waiting for first flow-board status';
  }

  let okN = 0, failN = 0, offN = 0;
  const titles = [];
  for (let i = 0; i < 4; i++) {
    const el = document.getElementById('sensorDot' + (i + 1));
    const s = lastSensorStatus[i] || { enabled: true, ok: false };
    let kind = 'off';
    let title = 'CH' + (i + 1);
    if (flowBoardOk !== true) {
      kind = flowBoardOk === false ? 'fail' : 'off';
      title += flowBoardOk === false ? ': unknown (board offline)' : ': waiting';
    } else if (!s.enabled) {
      kind = 'off';
      title += ': disabled';
      offN += 1;
    } else if (s.ok) {
      kind = 'ok';
      title += ': connected';
      okN += 1;
    } else {
      kind = 'fail';
      title += ': no data (unplugged, mux, or I2C)';
      failN += 1;
    }
    titles.push(title);
    if (el) {
      el.className = dotClass(kind);
      el.title = title;
    }
  }
  const sensorText = document.getElementById('sensorLinkText');
  const sensorPill = document.getElementById('sensorLinkPill');
  if (sensorText) {
    const sensorsGood = flowBoardOk === true && failN === 0 && okN > 0;
    if (flowBoardOk !== true) sensorText.textContent = flowBoardOk === false ? 'Sensors ?' : 'Sensors …';
    else if (failN) sensorText.textContent = failN === 1 ? '1 sensor down' : (failN + ' sensors down');
    else if (okN) sensorText.textContent = okN + '/4 OK';
    else sensorText.textContent = 'Sensors off';
    sensorText.className = sensorsGood ? 'is-on' : 'is-off';
  }
  if (sensorPill) sensorPill.title = titles.join('\n');
}

function fmtChan(live, n, digits) {
  if (!live || n == null || !Number.isFinite(Number(n))) return '--';
  return Number(n).toFixed(digits);
}

function sensorStatusHtml(c) {
  if (!c.enabled) return '<span class="chan-status off">Off</span>';
  if (c.ok) return '<span class="chan-status ok">OK</span>';
  return '<span class="chan-status fail">No data</span>';
}

function renderChannelSummary(chans) {
  const rows = chans || [1, 2, 3, 4].map(i => ({
    idx: i,
    enabled: lastSensorStatus[i - 1].enabled,
    ok: false,
    k: null,
    qplus: null,
    qminus: null,
    pp: null,
    qratio: null,
    temp_mean10: null,
    temp_sd10: null,
    cvflow: null,
    temp_cv10: null
  }));
  setHTML(document.getElementById('chanTableHead'), '<th>Metric</th>' +
    rows.map(c => `<th><span class="ch-dot sw-ch${c.idx}"></span>CH${c.idx}</th>`).join(''));
  const metricRows = [
    { label: 'Sensor', get: c => sensorStatusHtml(c) },
    { label: 'Calib. k', get: c => (c.k != null && Number.isFinite(Number(c.k))) ? Number(c.k).toFixed(3) : '--' },
    { label: 'Q+ (mL/min)', get: c => fmtChan(c.enabled && c.ok, c.qplus, 1) },
    { label: 'Q- (mL/min)', get: c => fmtChan(c.enabled && c.ok, c.qminus, 1) },
    { label: 'P–P (mL/min)', get: c => fmtChan(c.enabled && c.ok, c.pp, 1) },
    { label: 'Q ratio', get: c => fmtChan(c.enabled && c.ok && c.qratio !== null, c.qratio, 2) },
    { label: 'T (°C)', get: c => (c.enabled && c.ok && Number.isFinite(c.temp_mean10) && Number.isFinite(c.temp_sd10))
      ? `${c.temp_mean10.toFixed(1)} ± ${c.temp_sd10.toFixed(2)}` : '--' },
    { label: 'CVsignal (%)', get: c => fmtChan(c.enabled && c.ok, c.cvflow, 1) },
    { label: 'CVtemp (%)', get: c => fmtChan(c.enabled && c.ok, c.temp_cv10, 2) },
  ];
  setHTML(document.getElementById('chanTableBody'), metricRows.map(row => `
      <tr><td class="metric-label">${row.label}</td>${rows.map(c => `<td>${row.get(c)}</td>`).join('')}</tr>
    `).join(''));

  const live = rows.filter(c => c.enabled && c.ok);
  const dash = '<div class="v">--</div>';
  const tile = (icon, valueHtml, label) => `
      <div class="metric-tile"><span class="tile-icon-wrap"><svg class="icon" aria-hidden="true"><use href="#${icon}"/></svg></span><div>${valueHtml}<div class="l">${label}</div></div></div>`;
  const stat = (arr, digits) => {
    const nums = arr.map(Number).filter(n => Number.isFinite(n));
    if (!nums.length) return dash;
    return `<div class="v">${mean(nums).toFixed(digits)} &plusmn; ${sd(nums).toFixed(digits)}</div>`;
  };
  setHTML(document.getElementById('keyMetrics'), [
    tile('i-arrow-up', stat(live.map(c => c.qplus), 1), 'mL/min &middot; Mean Q+'),
    tile('i-arrow-down', stat(live.map(c => c.qminus), 1), 'mL/min &middot; Mean Q&minus;'),
    tile('i-activity', stat(live.map(c => c.pp), 1), 'mL/min &middot; Mean P&ndash;P'),
    tile('i-thermo', stat(live.map(c => c.temp_mean10), 1), '&deg;C &middot; Mean Temperature'),
    tile('i-trend', stat(live.map(c => c.cvflow), 1), '% &middot; Mean CV<sub>signal</sub>'),
    tile('i-bars', stat(live.map(c => c.temp_cv10), 2), '% &middot; Mean CV<sub>temp</sub>'),
  ].join(''));
}

let pullActive = false;

async function pull() {
  // A new poll used to increment runPollGen immediately, so any reply slower
  // than the 1 s interval was thrown away and the Home tab never updated.
  if (pullActive) return;
  pullActive = true;
  const gen = runPollGen;
  const socketPromise = pullSocket(gen);
  try {
    const r = await fetch('/api', { cache: 'no-store' });
    if (gen !== runPollGen) return;
    if (!r.ok) throw new Error('flow board HTTP ' + r.status);
    const j = await r.json();
    if (gen !== runPollGen) return;
    flowBoardOk = true;
    const recording = j.run.recording;
    const csvReady = j.run.csv_ready;

    const chans = [];
    for (let i = 1; i <= 4; i++) {
      const s = j[`s${i}`] || {};
      const enabled = !!s.enabled;
      const hasOk = Object.prototype.hasOwnProperty.call(s, 'ok');
      const ok = enabled && (hasOk ? !!s.ok : true);
      lastSensorStatus[i - 1] = { enabled, ok };
      if (enabled && ok) addDataPoint(i - 1, s.flow_1s, s.temp_1s);
      HTDA.lastLiveSensors[i - 1] = {
        qplus: s.qplus,
        qminus: s.qminus,
        temp: s.temp_1s,
        temp_mean10: s.temp_mean10,
        ok,
        enabled
      };
      const pp = (Number(s.qplus) || 0) - (Number(s.qminus) || 0);
      const qratio = Math.abs(s.qminus) > 0.05 ? Math.abs(s.qplus) / Math.abs(s.qminus) : null;
      chans.push(Object.assign({ idx: i, pp, qratio, enabled, ok }, s));
      if (!document.getElementById('settingsModal').classList.contains('open')) {
        const kInput = document.getElementById('pK' + i);
        if (kInput && Number.isFinite(Number(s.k))) kInput.value = Number(s.k).toFixed(3);
      }
    }
    applyLinkPills();
    if (HTDA.currentTab === 'home') {
      drawMultiLinePlot('flowrate-plot', 'flow');
      drawMultiLinePlot('temperature-plot', 'temp');
    }
    renderChannelSummary(chans);

    const recMode = j.run.mode || null;
    setText('logStatusV', recording ? 'RECORDING' : 'IDLE');
    document.getElementById('logStatusV').className = 'v ' + (recording ? 'go' : 'gray');
    document.getElementById('recDot').classList.toggle('hidden', !recording);
    const modeEl = document.getElementById('logModeV');
    if (modeEl) {
      if (recording && recMode === 'manual') {
        modeEl.textContent = 'Independent';
        modeEl.className = 'v blue';
      } else if (recording && recMode === 'run') {
        modeEl.textContent = 'With pump run';
        modeEl.className = 'v go';
      } else {
        modeEl.textContent = '—';
        modeEl.className = 'v gray';
      }
    }
    setText('sampleIntervalV', (j.run.record_interval_s != null ? j.run.record_interval_s : '--') + (j.run.record_interval_s != null ? ' s' : ''));
    setText('fileNameV', j.run.file_name || '--');
    const sizeBytes = Number(j.run.csv_size_bytes) || 0;
    setText('fileSizeV', recording || j.run.csv_ready ? (sizeBytes / 1024).toFixed(1) + ' KB' : '--');
    setText('logElapsedV', fmtHMS(j.run.elapsed_s || 0));
    setText('nextSaveV', recording ? fmtHMS(j.run.seconds_to_next_record || 0) : '--');
    setText('elapsedTime', fmtHMS(j.run.elapsed_s || 0));

    const exportReady = csvReady || recording;
    ['btnExport', 'btnViewLogs'].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.style.opacity = exportReady ? '1' : '.4';
      el.style.pointerEvents = exportReady ? 'auto' : 'none';
    });
    const manualBtn = document.getElementById('btnViewManualLogs');
    if (manualBtn) {
      const manualReady = !!j.run.manual_csv_ready;
      manualBtn.style.opacity = manualReady ? '1' : '.4';
      manualBtn.style.pointerEvents = manualReady ? 'auto' : 'none';
      if (j.run.manual_file_name) {
        manualBtn.title = j.run.manual_file_name;
      }
    }
    updateRecordButtons(recording, recMode, lastPumpRunning);

    await pullPump(recording, j.run.elapsed_s, gen);
  } catch (e) {
    if (gen !== runPollGen) return;
    console.error('poll error', e);
    flowBoardOk = false;
    applyLinkPills();
    renderChannelSummary(null);
    setMeniscus('stopped');
  } finally {
    pullActive = false;
  }
  if (gen === runPollGen) await socketPromise;
}

// Live experiment-time estimate: after the first completed cycle, the mean time per cycle
// so far (elapsedS / currentCycle) is projected across the planned cycles, and keeps
// refining as more cycles complete. Before any cycle has completed, falls back to the
// Settings target. Once the pump stops progressing (finished or manually stopped), the
// estimate freezes instead of drifting upward from recording time that isn't more cycles.
let frozenEstS = null;
function estimateExperimentS(elapsedS, currentCycle, numCycles, runForever, fallbackMin, pumpRunning) {
  if (runForever) { frozenEstS = null; return null; }
  if (currentCycle === 0) { frozenEstS = null; return fallbackMin * 60; }
  if (pumpRunning) { frozenEstS = (elapsedS / currentCycle) * numCycles; return frozenEstS; }
  if (frozenEstS === null) frozenEstS = (elapsedS / currentCycle) * numCycles;
  return frozenEstS;
}

function setMeniscus(state) {
  const el = document.getElementById('runMeniscus');
  if (!el || el.dataset.state === state) return;
  el.dataset.state = state;
  el.setAttribute('aria-label', state === 'fault' ? 'Fault' : (state === 'running' ? 'Running' : 'Stopped'));
}

async function pullPump(recording, elapsedS, gen) {
  try {
    const p = await fetch('/api/pump', { cache: 'no-store' });
    if (gen !== runPollGen) return;
    const j = await p.json();
    if (gen !== runPollGen) return;
    const st = j.state;
    const pumpRunning = st !== 'IDLE';
    lastPumpRunning = pumpRunning;
    const overallRunning = recording || pumpRunning;

    const estS = estimateExperimentS(elapsedS, j.current_cycle, j.num_cycles, j.run_forever, expTargetMin, pumpRunning);
    const estLabel = estS === null ? '&#8734;' : fmtHMS(estS);
    document.getElementById('expTimeLabel').innerHTML = estLabel;
    document.getElementById('expTimeTileV').innerHTML = estLabel;

    document.getElementById('statusDot').className = 'dot' + (overallRunning ? ' running' : ' stopped');
    setText('statusText', overallRunning ? 'RUNNING' : 'STOPPED');
    document.getElementById('statusText').className = overallRunning ? 'is-on' : 'is-off';

    const statusEl = document.getElementById('pumpStatusV');
    if (st === 'IDLE')         { statusEl.textContent = 'Idle';       statusEl.className = 'v gray'; }
    else if (st === 'RUNNING') { statusEl.textContent = 'Running';    statusEl.className = 'v go'; }
    else                       { statusEl.textContent = 'Stopping…';  statusEl.className = 'v red'; }

    setText('pumpRpmV', Math.round(j.rpm));
    const liveRpm = (typeof j.motor_rpm_signed === 'number') ? j.motor_rpm_signed
      : (typeof j.velocity_steps_s === 'number' ? (j.velocity_steps_s / 10000) * 60 / 1600 : null);
    setText('pumpLiveRpmV', liveRpm == null ? '--' : liveRpm.toFixed(1));
    setText('topPosV', j.distance_mm.toFixed(0) + ' mm');
    const rxActive = (j.rx_active === true || j.rx_active === false) ? j.rx_active : j.tx_active;
    if (rxActive === true) setText('txHomeV', 'Active');
    else if (rxActive === false) setText('txHomeV', 'Inactive');
    else setText('txHomeV', '--');
    const txEl = document.getElementById('txHomeV');
    if (txEl) {
      txEl.className = rxActive === true ? 'v go' : (rxActive === false ? 'v red' : 'v gray');
    }
    if (typeof j.position_mm === 'number') setText('pumpPosV', j.position_mm.toFixed(2) + ' mm');
    else setText('pumpPosV', '--');
    setText('dirV', (j.direction && j.direction !== '-') ? (j.direction === 'UP' ? '▲ FAR' : '▼ RX') : '-');
    setText('fsV', j.fs > 0 ? j.fs.toFixed(1) + ' strokes/min' : '--');
    setText('dutyV', j.duty_pct > 0 ? j.duty_pct.toFixed(0) + ' %' : '--');
    setText('ncyclesV', j.current_cycle + (j.run_forever ? ' (∞)' : ' / ' + j.num_cycles));
    const summaryEl = document.getElementById('pumpSummaryLine');
    if (summaryEl) {
      const statusLabel = st === 'IDLE' ? 'Idle' : (st === 'RUNNING' ? 'Running' : 'Stopping');
      const posLabel = (typeof j.position_mm === 'number') ? (j.position_mm.toFixed(1) + ' mm') : '--';
      summaryEl.textContent = statusLabel + ' · ' + Math.round(j.rpm) + ' RPM · ' + posLabel;
    }
    updatePumpMonitor(j);
    updateTravelRuler(j);
    updateManualPumpUi(j);

    const faultEl = document.getElementById('pumpFaultV');
    const err = faultEl ? (j.last_error || '').trim() : '';
    if (faultEl) {
      if (err) {
        faultEl.textContent = err;
        faultEl.classList.remove('hidden');
      } else {
        faultEl.textContent = '';
        faultEl.classList.add('hidden');
      }
    }
    setMeniscus(err ? 'fault' : (overallRunning ? 'running' : 'stopped'));

    if (!document.getElementById('settingsModal').classList.contains('open')) {
      document.getElementById('pRpm').value = j.rpm;
      document.getElementById('pDist').value = j.distance_mm;
      document.getElementById('pDistVal').textContent = Math.round(j.distance_mm);
      if (j.sleep_bottom_s !== undefined) document.getElementById('pSleepBottom').value = j.sleep_bottom_s;
      if (j.sleep_top_s !== undefined)    document.getElementById('pSleepTop').value = j.sleep_top_s;
      if (j.cruise_only !== undefined) document.getElementById('pCruiseOnly').checked = !!j.cruise_only;
      applyCruiseOnlyFields();
      if (j.approach_rpm !== undefined) document.getElementById('pApproachRpm').value = j.approach_rpm;
      if (j.slow_zone_mm !== undefined) document.getElementById('pSlowZone').value = j.slow_zone_mm;
      if (j.startup_search_mm !== undefined) document.getElementById('pStartupSearch').value = j.startup_search_mm;
      if (j.home_overrun_mm !== undefined) document.getElementById('pHomeOverrun').value = j.home_overrun_mm;
      if (j.acceleration !== undefined) document.getElementById('pAccel').value = j.acceleration;
      if (j.deceleration !== undefined) document.getElementById('pDecel').value = j.deceleration;
      if (j.use_tic_ramps !== undefined) document.getElementById('pUseTicRamps').checked = !!j.use_tic_ramps;
      document.getElementById('pCycles').value = j.num_cycles;
      document.getElementById('pForever').checked = j.run_forever;
      syncPumpQuickControlsFromSettings();
    }
    if (j.start_at === 'bottom' || j.start_at === 'raised') startAt = j.start_at;
    applyLocButtons(pumpRunning);
    document.getElementById('pLockedNote').style.display = pumpRunning ? 'block' : 'none';
    ['pCycles', 'pForever'].forEach(id => { document.getElementById(id).disabled = pumpRunning; });
    const rampLocked = document.getElementById('pUseTicRamps').checked;
    ['pAccel', 'pDecel', 'pumpAccelQuick', 'pumpDecelQuick'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.disabled = rampLocked;
    });

    setRunButtons(overallRunning);

    // Pump illustration: animate the plunger while running, highlight the active-direction arrow
    const illust = document.getElementById('pumpIllust');
    illust.classList.toggle('running', pumpRunning);
    document.getElementById('arrowUp').setAttribute('fill', j.direction === 'UP' ? 'var(--accent)' : 'var(--line)');
    document.getElementById('arrowDown').setAttribute('fill', j.direction === 'DOWN' ? 'var(--blue)' : 'var(--line)');
    document.getElementById('pumpSeal').setAttribute('fill', pumpRunning ? 'var(--go)' : 'var(--muted)');

    maybePromptSpectroscopy(st);
    if (socketState.outlets && socketState.outlets.length) applySocketUi(socketState);
  } catch (e) {
    console.error('pump poll error', e);
    setMeniscus('stopped');
  }
}

setInterval(pull, pollInterval);
pull();

function readerValueClass(kind, text) {
  if (kind === 'link') {
    if (text === 'Connected') return 'v go';
    if (text === 'Not communicating') return 'v red';
    return 'v gray';
  }
  if (kind === 'reader') {
    if (text === 'Idle') return 'v go';
    if (text === 'Busy' || text === 'Reading') return 'v go';
    return 'v gray';
  }
  if (text === 'Open') return 'v blue';
  if (text === 'Closed') return 'v go';
  if (text === 'Moving') return 'v go';
  return 'v gray';
}

let readerCommandInflight = false;
let readerShownNm = '';

function formatAbsorbance(n) {
  if (!Number.isFinite(n)) return '';
  const abs = Math.abs(n);
  if (abs >= 100) return n.toFixed(1);
  if (abs >= 10) return n.toFixed(2);
  return n.toFixed(3);
}

function absorbanceShade(t) {
  const light = 96 - (t * 64);
  return {
    background: 'hsl(214, 78%, ' + light.toFixed(1) + '%)',
    color: light < 58 ? '#ffffff' : '#1a2744'
  };
}

function renderResultPlate(plate) {
  const grid = document.getElementById('readerResultGrid');
  const field = document.getElementById('readerResultWaveField');
  const select = document.getElementById('readerResultWave');
  const empty = document.getElementById('readerResultEmpty');
  if (!grid) return;
  if (!grid.dataset.built) {
    const rows = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
    let html = '<span class="well-corner"></span>';
    for (let col = 1; col <= 12; col++) html += '<span class="well-col">' + col + '</span>';
    rows.forEach(row => {
      html += '<span class="well-row">' + row + '</span>';
      for (let col = 1; col <= 12; col++) {
        html += '<span class="result-cell" data-well="' + row + col + '"></span>';
      }
    });
    grid.innerHTML = html;
    grid.dataset.built = '1';
  }
  const waves = plate && Array.isArray(plate.wavelengths) ? plate.wavelengths.map(String) : [];
  const values = plate && plate.values && typeof plate.values === 'object' ? plate.values : {};
  if (select) {
    const signature = waves.join(',');
    if (select.dataset.waves !== signature) {
      select.dataset.waves = signature;
      select.innerHTML = waves.map(nm => '<option value="' + nm + '">' + nm + ' nm</option>').join('');
      if (waves.indexOf(readerShownNm) < 0) readerShownNm = waves[0] || '';
      if (readerShownNm) select.value = readerShownNm;
    }
  }
  if (field) field.hidden = waves.length < 2;
  const nm = (select && select.value) || readerShownNm || waves[0] || '';
  readerShownNm = nm;
  const cells = values[nm] || {};
  const numbers = [];
  Object.keys(cells).forEach(well => {
    const n = Number(cells[well]);
    if (Number.isFinite(n)) numbers.push(n);
  });
  const lo = numbers.length ? Math.min.apply(null, numbers) : 0;
  const hi = numbers.length ? Math.max.apply(null, numbers) : 0;
  const flat = !numbers.length || hi === lo;
  grid.querySelectorAll('.result-cell').forEach(el => {
    const raw = cells[el.dataset.well];
    const n = Number(raw);
    el.textContent = '';
    el.style.background = '';
    el.style.color = '';
    el.removeAttribute('title');
    if (raw === undefined || raw === null || raw === '' || !Number.isFinite(n)) return;
    const shade = absorbanceShade(flat ? 0.45 : (n - lo) / (hi - lo));
    el.textContent = formatAbsorbance(n);
    el.style.background = shade.background;
    el.style.color = shade.color;
    el.title = el.dataset.well + '  ' + formatAbsorbance(n);
  });
  if (empty) empty.hidden = numbers.length > 0;
}

function applyPlateReader(j) {
  const link = j.link || 'Disconnected';
  const reader = j.reader || '—';
  const tray = j.tray || 'Unknown';
  const last = j.error || j.last_command || '—';
  const linkEl = document.getElementById('readerLinkV');
  const dot = document.getElementById('readerLinkDot');
  if (linkEl) {
    linkEl.className = readerValueClass('link', link);
    linkEl.textContent = '';
    if (dot) {
      dot.className = 'reader-dot' + (link === 'Connected' ? ' ok' : (link === 'Not communicating' ? ' bad' : ''));
      linkEl.appendChild(dot);
    }
    linkEl.appendChild(document.createTextNode(link));
  }
  const stateEl = document.getElementById('readerStateV');
  if (stateEl) {
    stateEl.textContent = reader;
    stateEl.className = readerValueClass('reader', reader);
  }
  const trayEl = document.getElementById('readerTrayV');
  if (trayEl) {
    trayEl.textContent = tray;
    trayEl.className = readerValueClass('tray', tray);
  }
  const lastEl = document.getElementById('readerLastV');
  if (lastEl) {
    lastEl.textContent = last;
    lastEl.className = j.error ? 'v red' : 'v gray';
  }
  const connectBtn = document.getElementById('btnReaderConnect');
  const disconnectBtn = document.getElementById('btnReaderDisconnect');
  const openBtn = document.getElementById('btnReaderOpen');
  const closeBtn = document.getElementById('btnReaderClose');
  const locked = readerCommandInflight;
  if (connectBtn) connectBtn.disabled = locked || !!j.connected || !!j.busy;
  if (disconnectBtn) disconnectBtn.disabled = locked || !j.connected;
  if (openBtn) openBtn.disabled = locked || !j.ready;
  if (closeBtn) closeBtn.disabled = locked || !j.ready;
  const startBtn = document.getElementById('btnReaderStart');
  const abortBtn = document.getElementById('btnReaderAbort');
  const csvLink = document.getElementById('btnReaderCsv');
  if (startBtn) startBtn.disabled = locked || !j.ready;
  if (abortBtn) abortBtn.disabled = locked || !j.reading;
  if (csvLink) {
    const ready = !!j.csv_ready && !!j.csv_name;
    csvLink.classList.toggle('is-disabled', !ready);
    csvLink.setAttribute('aria-disabled', ready ? 'false' : 'true');
    if (ready) csvLink.href = '/api/plate_reader/csv?name=' + encodeURIComponent(j.csv_name);
  }
  renderResultPlate(j.plate);
}

async function pullPlateReader() {
  try {
    const r = await fetch('/api/plate_reader', { cache: 'no-store' });
    if (!r.ok) return;
    applyPlateReader(await r.json());
  } catch (e) { /* leave the last snapshot on screen */ }
}

async function readerCommand(command, extra) {
  if (readerCommandInflight) return;
  readerCommandInflight = true;
  ['btnReaderConnect', 'btnReaderDisconnect', 'btnReaderOpen', 'btnReaderClose', 'btnReaderStart', 'btnReaderAbort'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = true;
  });
  let snapshot = null;
  try {
    const r = await fetch('/api/plate_reader/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ command: command }, extra || {}))
    });
    snapshot = await r.json();
  } catch (e) {
    const lastEl = document.getElementById('readerLastV');
    if (lastEl) {
      lastEl.textContent = 'Command failed';
      lastEl.className = 'v red';
    }
  } finally {
    readerCommandInflight = false;
    if (snapshot) applyPlateReader(snapshot);
    else pullPlateReader();
  }
}

setInterval(pullPlateReader, pollInterval);
pullPlateReader();

const READER_ROWS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
let readerWaves = [];
let readerWells = new Set();

function allReaderWells() {
  const wells = [];
  READER_ROWS.forEach(row => {
    for (let col = 1; col <= 12; col++) wells.push(row + col);
  });
  return wells;
}

function renderReaderWells() {
  document.querySelectorAll('#readerWellGrid .well-cell').forEach(btn => {
    const on = readerWells.has(btn.dataset.well);
    btn.classList.toggle('selected', on);
    btn.classList.toggle('anchor', readerPick.pending && btn.dataset.well === readerPick.anchor);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  const full = document.getElementById('readerFullPlate');
  if (full) full.checked = readerWells.size === 96;
  const hint = document.getElementById('readerWellHint');
  if (hint) {
    const block = readerBlockLabel();
    if (!block) hint.textContent = 'Drag across the plate, or click two opposite corners, to pick one rectangular block.';
    else if (readerPick.pending) hint.textContent = 'Corner ' + readerPick.anchor + ' set. Click the opposite corner, or drag, to finish the block.';
    else hint.textContent = 'Block ' + block + ' (' + readerWells.size + ' well' + (readerWells.size === 1 ? '' : 's') + '). The reader scans one rectangle at a time.';
  }
}

// Gen5 partial-plate reads take one rectangular block (first well to last well), so
// the picker only ever holds a rectangle: drag, or click two opposite corners.
const readerPick = { anchor: null, pending: false, dragging: false, moved: false, pointerId: null, downWell: null };

function readerWellPos(well) {
  return { row: READER_ROWS.indexOf(well[0]), col: parseInt(well.slice(1), 10) };
}

function readerRect(a, b) {
  const p = readerWellPos(a);
  const q = readerWellPos(b);
  const wells = new Set();
  for (let r = Math.min(p.row, q.row); r <= Math.max(p.row, q.row); r++) {
    for (let c = Math.min(p.col, q.col); c <= Math.max(p.col, q.col); c++) wells.add(READER_ROWS[r] + c);
  }
  return wells;
}

function readerBlockLabel() {
  if (!readerWells.size) return '';
  let r0 = 99, r1 = -1, c0 = 99, c1 = -1;
  readerWells.forEach(well => {
    const p = readerWellPos(well);
    r0 = Math.min(r0, p.row); r1 = Math.max(r1, p.row);
    c0 = Math.min(c0, p.col); c1 = Math.max(c1, p.col);
  });
  const first = READER_ROWS[r0] + c0;
  const last = READER_ROWS[r1] + c1;
  return first === last ? first : first + '–' + last;
}

function readerPressWell(well) {
  if (readerPick.pending && readerPick.anchor && well !== readerPick.anchor) {
    // Second corner of a two-click block.
    readerWells = readerRect(readerPick.anchor, well);
    readerPick.pending = false;
  } else {
    readerPick.anchor = well;
    readerPick.pending = true;
    readerWells = new Set([well]);
  }
  renderReaderWells();
}

function readerWellAtPoint(x, y) {
  const el = document.elementFromPoint(x, y);
  const cell = el && el.closest ? el.closest('#readerWellGrid .well-cell') : null;
  return cell ? cell.dataset.well : null;
}

function bindReaderWellPicker() {
  const grid = document.getElementById('readerWellGrid');
  if (!grid || grid.dataset.pickerBound) return;
  grid.dataset.pickerBound = '1';
  grid.addEventListener('pointerdown', (e) => {
    const cell = e.target.closest('.well-cell');
    if (!cell || e.button > 0) return;
    e.preventDefault();
    readerPick.dragging = true;
    readerPick.moved = false;
    readerPick.downWell = cell.dataset.well;
    readerPick.pointerId = e.pointerId;
    try { grid.setPointerCapture(e.pointerId); } catch (err) { /* older browsers */ }
  });
  grid.addEventListener('pointermove', (e) => {
    if (!readerPick.dragging || e.pointerId !== readerPick.pointerId) return;
    const well = readerWellAtPoint(e.clientX, e.clientY);
    if (!well) return;
    if (well !== readerPick.downWell) readerPick.moved = true;
    if (!readerPick.moved) return;
    // A drag always draws a fresh block from where it started.
    readerPick.anchor = readerPick.downWell;
    readerPick.pending = false;
    readerWells = readerRect(readerPick.downWell, well);
    renderReaderWells();
  });
  const endDrag = (e) => {
    if (!readerPick.dragging || e.pointerId !== readerPick.pointerId) return;
    readerPick.dragging = false;
    readerPick.pointerId = null;
    // A plain click sets the first corner, or finishes the block on the second.
    if (!readerPick.moved && e.type === 'pointerup') readerPressWell(readerPick.downWell);
    else renderReaderWells();
  };
  grid.addEventListener('pointerup', endDrag);
  grid.addEventListener('pointercancel', endDrag);
}

function renderWaveChips() {
  const box = document.getElementById('readerWaveChips');
  if (!box) return;
  box.innerHTML = readerWaves.map((nm, i) =>
    `<span class="wave-chip">${nm} nm<button type="button" data-wave-index="${i}" aria-label="Remove ${nm}">×</button></span>`
  ).join('');
}

function buildReaderGrid() {
  const grid = document.getElementById('readerWellGrid');
  if (!grid) return;
  let html = '<span class="well-corner"></span>';
  for (let col = 1; col <= 12; col++) html += `<span class="well-col">${col}</span>`;
  READER_ROWS.forEach(row => {
    html += `<span class="well-row">${row}</span>`;
    for (let col = 1; col <= 12; col++) {
      const well = row + col;
      html += `<button type="button" class="well-cell selected" data-well="${well}" aria-pressed="true" aria-label="${well}"></button>`;
    }
  });
  grid.innerHTML = html;
  readerWells = new Set(allReaderWells());
  readerPick.anchor = null;
  readerPick.pending = false;
  bindReaderWellPicker();
  renderReaderWells();
}

function addReaderWave() {
  const input = document.getElementById('readerWavelength');
  const n = parseInt(input && input.value, 10);
  if (!Number.isFinite(n) || n < 200 || n > 999) return;
  readerWaves.push(n);
  if (input) input.value = '';
  renderWaveChips();
}

buildReaderGrid();

function escAttr(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
}

function fallbackOutlets() {
  return [1, 2, 3, 4, 5].map(id => ({
    id, name: id === 5 ? 'USB' : ('Outlet ' + id), role: id === 5 ? 'usb' : 'spare', on: null
  }));
}

function applySocketUi(j) {
  const prevOutlets = socketState.outlets || [];
  const prevTimer = socketState.timer || { active: false, remaining_s: 0, outlet_ids: [], names: [] };
  socketState = {
    ok: !!j.ok,
    error: j.error || null,
    configured: j.configured !== false && j.error !== 'not configured',
    outlets: Array.isArray(j.outlets) ? j.outlets : prevOutlets,
    timer: (j.timer && typeof j.timer === 'object') ? j.timer : prevTimer
  };
  const hint = document.getElementById('socketHint');
  const list = document.getElementById('socketRows');
  if (!socketState.configured) {
    if (hint) {
      hint.classList.remove('warn');
      hint.textContent = 'Power control is not configured. See smart_socket/README.md.';
    }
  } else if (socketState.error) {
    if (hint) {
      hint.classList.add('warn');
      hint.textContent = socketState.error;
    }
  } else if (hint) {
    hint.classList.remove('warn');
    hint.textContent = lastPumpRunning
      ? 'Stop the pump before cutting the syringe-pump outlet.'
      : 'Set Heater and Syringe pump in the role menu to match what is plugged in.';
  }
  const outlets = socketState.outlets.length ? socketState.outlets : fallbackOutlets();
  if (list) {
    const existing = list.querySelectorAll('.outlet-row');
    if (existing.length !== outlets.length) {
      list.innerHTML = outlets.map(outletRowHtml).join('');
    } else {
      outlets.forEach((o, idx) => {
        const row = existing[idx];
        if (!row) return;
        row.dataset.outletId = String(o.id);
        const nameEl = row.querySelector('.outlet-name');
        const roleEl = row.querySelector('.outlet-role');
        if (nameEl && document.activeElement !== nameEl) {
          nameEl.value = o.name || '';
          nameEl.dataset.outletId = String(o.id);
        }
        if (roleEl && document.activeElement !== roleEl) {
          roleEl.value = o.role || (o.id === 5 ? 'usb' : 'spare');
          roleEl.dataset.outletId = String(o.id);
        }
        const pill = row.querySelector('.pill span:last-child');
        const dot = row.querySelector('.pill .dot');
        if (pill) pill.textContent = o.on === true ? 'On' : (o.on === false ? 'Off' : '--');
        if (dot) dot.className = 'dot' + (o.on === true ? '' : ' stopped');
        const onBtn = row.querySelector('.btn-outlet-on');
        const offBtn = row.querySelector('.btn-outlet-off');
        const pumpLock = lastPumpRunning && o.role === 'pump';
        if (onBtn) {
          onBtn.dataset.outletId = String(o.id);
          onBtn.disabled = !socketState.configured || o.on === true;
        }
        if (offBtn) {
          offBtn.dataset.outletId = String(o.id);
          offBtn.disabled = !socketState.configured || pumpLock || o.on === false;
        }
      });
    }
  }
  applyTopbarSwitches(outlets);
  syncTimerOutletChecks(outlets);
  applyTimerUi(socketState.timer);
}

function outletRowHtml(o) {
  const onText = o.on === true ? 'On' : (o.on === false ? 'Off' : '--');
  const pumpLock = lastPumpRunning && o.role === 'pump';
  const roleOpts = SOCKET_ROLES.map(r =>
    `<option value="${r.v}"${(o.role || '') === r.v ? ' selected' : ''}>${r.t}</option>`
  ).join('');
  return `<div class="outlet-row" data-outlet-id="${o.id}">
    <div class="outlet-head">
      <input class="outlet-name" type="text" maxlength="40" value="${escAttr(o.name || '')}" data-outlet-id="${o.id}" aria-label="Outlet ${o.id} name">
      <select class="outlet-role" data-outlet-id="${o.id}" aria-label="Outlet ${o.id} role">${roleOpts}</select>
    </div>
    <div class="outlet-actions">
      <div class="pill"><span class="dot${o.on === true ? '' : ' stopped'}"></span><span>${onText}</span></div>
      <button type="button" class="btn btn-start btn-outlet-on" data-outlet-id="${o.id}" ${!socketState.configured || o.on === true ? 'disabled' : ''}>On</button>
      <button type="button" class="btn btn-stop btn-outlet-off" data-outlet-id="${o.id}" ${!socketState.configured || pumpLock || o.on === false ? 'disabled' : ''}>Off</button>
    </div>
  </div>`;
}

function roleSwitchStatus(o, label) {
  if (!o) {
    return { kind: 'fail', title: 'Set ' + label + ' in Power (role menu)' };
  }
  if (!socketState.configured) {
    return { kind: 'warn', title: 'Power control is not configured' };
  }
  if (socketState.error && socketState.error !== 'not configured') {
    return { kind: 'fail', title: label + ': ' + socketState.error };
  }
  if (o.on === true) return { kind: 'ok', title: label + ' outlet is on' };
  if (o.on === false) return { kind: 'off', title: label + ' outlet is off' };
  return { kind: 'warn', title: label + ' state unknown' };
}

function applyTopbarSwitches(outlets) {
  const host = document.getElementById('topbarSwitches');
  if (!host) return;
  const roles = [
    { role: 'heater', label: 'Heater' },
    { role: 'pump', label: 'Pump' }
  ];
  setHTML(host, roles.map(r => {
    const o = (outlets || []).find(x => x.role === r.role);
    const status = roleSwitchStatus(o, r.label);
    if (!o) {
      return `<label class="role-switch role-switch-missing" title="${escAttr(status.title)}">
      <span>${r.label}</span>
      <span class="${dotClass(status.kind)}"></span>
      <button type="button" class="switch" disabled aria-label="${r.label} power"></button>
    </label>`;
    }
    const on = o.on === true;
    const pumpLock = lastPumpRunning && r.role === 'pump' && on;
    const locked = !socketState.configured || pumpLock;
    return `<label class="role-switch" title="${escAttr(status.title)}">
      <span>${r.label}</span>
      <span class="${dotClass(status.kind)}"></span>
      <button type="button" class="switch${on ? ' on' : ''}" data-outlet-id="${o.id}"
        aria-pressed="${on}" aria-label="${r.label} power"
        ${locked ? 'disabled' : ''}></button>
    </label>`;
  }).join(''));
}

function defaultTimerIds(outlets) {
  return outlets.filter(o => o.role === 'heater' || o.role === 'pump').map(o => Number(o.id));
}

function selectedTimerIds() {
  return [...document.querySelectorAll('.timer-outlet-cb:checked')].map(cb => Number(cb.value));
}

function syncSelectAllBox() {
  const all = document.getElementById('timerSelectAll');
  const cbs = [...document.querySelectorAll('.timer-outlet-cb')];
  if (!all || !cbs.length) return;
  const n = cbs.filter(cb => cb.checked).length;
  all.checked = n === cbs.length;
  all.indeterminate = n > 0 && n < cbs.length;
}

function setTimerChecks(ids) {
  const want = new Set((ids || []).map(Number));
  document.querySelectorAll('.timer-outlet-cb').forEach(cb => {
    cb.checked = want.has(Number(cb.value));
  });
  syncSelectAllBox();
}

function syncTimerOutletChecks(outlets) {
  const host = document.getElementById('timerOutletList');
  if (!host) return;
  const timer = socketState.timer || {};
  const idsKey = outlets.map(o => String(o.id)).join(',');
  const existing = host.querySelectorAll('.timer-outlet');
  if (existing.length !== outlets.length || host.dataset.ids !== idsKey) {
    const checkedIds = (timer.active && Array.isArray(timer.outlet_ids) && timer.outlet_ids.length)
      ? timer.outlet_ids.map(Number)
      : defaultTimerIds(outlets);
    const want = new Set(checkedIds);
    host.dataset.ids = idsKey;
    host.innerHTML = outlets.map(o => {
      const checked = want.has(Number(o.id)) ? ' checked' : '';
      return `<label class="timer-outlet">
        <input type="checkbox" class="timer-outlet-cb" value="${o.id}"${checked}>
        <span>${escAttr(o.name || ('Outlet ' + o.id))}</span>
      </label>`;
    }).join('');
    syncSelectAllBox();
    return;
  }
  existing.forEach((el, i) => {
    const o = outlets[i];
    if (!o) return;
    const span = el.querySelector('span');
    if (span) span.textContent = o.name || ('Outlet ' + o.id);
    const cb = el.querySelector('input');
    if (cb) cb.value = o.id;
  });
  if (timer.active && Array.isArray(timer.outlet_ids)) {
    setTimerChecks(timer.outlet_ids);
  }
}

function fmtRemainHMS(totalSeconds) {
  totalSeconds = Math.max(0, Math.floor(totalSeconds || 0));
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  const p = n => String(n).padStart(2, '0');
  return `${h}:${p(m)}:${p(s)}`;
}

function currentTimerRemain() {
  const timer = socketState.timer || {};
  if (!timer.active) return 0;
  const elapsed = (Date.now() - timerSyncedAt) / 1000;
  return Math.max(0, timerSyncedRemain - elapsed);
}

function paintTimerRemain() {
  const timer = socketState.timer || {};
  const remain = timer.active ? currentTimerRemain() : 0;
  const chip = document.getElementById('btnAutoOffChip');
  const remainEl = document.getElementById('autoOffRemain');
  const live = document.getElementById('timerLive');
  const cancelBtn = document.getElementById('btnCancelTimer');
  if (chip) chip.classList.toggle('hidden', !timer.active);
  if (remainEl) remainEl.textContent = fmtRemainHMS(remain);
  if (cancelBtn) cancelBtn.disabled = !timer.active;
  if (live) {
    if (!timer.active) {
      const result = timer.last_result;
      live.textContent = result && result.message ? result.message : 'Not armed.';
    } else {
      const names = (timer.names && timer.names.length)
        ? timer.names.join(', ')
        : 'selected outlets';
      live.textContent = `Cuts ${names} in ${fmtRemainHMS(remain)}.`;
    }
  }
}

function applyTimerUi(timer) {
  socketState.timer = timer && typeof timer === 'object'
    ? timer
    : { active: false, remaining_s: 0, outlet_ids: [], names: [] };
  const active = !!socketState.timer.active;
  if (active) {
    timerSyncedRemain = Number(socketState.timer.remaining_s || 0);
    timerSyncedAt = Date.now();
  } else {
    timerSyncedRemain = 0;
    timerSyncedAt = Date.now();
    if (lastTimerActive) setTimerChecks(defaultTimerIds(socketState.outlets.length ? socketState.outlets : fallbackOutlets()));
  }
  lastTimerActive = active;
  paintTimerRemain();
}

setInterval(paintTimerRemain, 250);

async function pullSocket(gen) {
  try {
    const r = await fetch('/socket/status', { cache: 'no-store' });
    const j = await r.json();
    if (gen != null && gen !== runPollGen) return;
    applySocketUi(j);
  } catch (e) {
    if (gen != null && gen !== runPollGen) return;
    applySocketUi({
      ok: false,
      error: 'unreachable',
      configured: socketState.configured,
      outlets: socketState.outlets,
      timer: socketState.timer
    });
  }
}

async function socketSet(id, on) {
  const outlets = socketState.outlets || [];
  const row = outlets.find(o => Number(o.id) === Number(id));
  const name = (row && row.name) ? row.name : ('outlet ' + id);
  if (!on) {
    if (lastPumpRunning && row && row.role === 'pump') {
      alert('Stop the pump before cutting the syringe-pump outlet.');
      return;
    }
    if (!confirm('This cuts power to "' + name + '".')) return;
  }
  try {
    const r = await fetch(on ? '/socket/on' : '/socket/off', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: Number(id) })
    });
    const j = await r.json();
    applySocketUi(j);
    if (!j.ok) alert(j.error || ('Could not turn ' + name + (on ? ' On.' : ' Off.')));
  } catch (e) {
    alert('Could not reach the dashboard to change power.');
  }
}

async function saveOutletLabel(id, name, role) {
  try {
    const r = await fetch('/socket/labels', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: Number(id), name, role })
    });
    const j = await r.json();
    applySocketUi(j);
  } catch (e) {}
}

function outletNamesForIds(ids) {
  const outlets = socketState.outlets.length ? socketState.outlets : fallbackOutlets();
  return ids.map(id => {
    const row = outlets.find(o => Number(o.id) === Number(id));
    return row && row.name ? row.name : ('Outlet ' + id);
  });
}

async function armAutoOff() {
  if (!socketState.configured) {
    alert('Power control is not configured.');
    return;
  }
  const hours = parseInt(document.getElementById('timerHours').value || '0', 10);
  const minutes = parseInt(document.getElementById('timerMinutes').value || '0', 10);
  if (!Number.isFinite(hours) || !Number.isFinite(minutes) || hours < 0 || minutes < 0) {
    alert('Hours and minutes must be numbers.');
    return;
  }
  const duration = hours * 3600 + minutes * 60;
  if (duration < 60 || duration > 72 * 3600) {
    alert('Duration must be between 1 minute and 72 hours.');
    return;
  }
  const ids = selectedTimerIds();
  if (!ids.length) {
    alert('Select at least one outlet.');
    return;
  }
  const names = outletNamesForIds(ids).join(', ');
  if (!confirm('This will cut ' + names + ' at the deadline even if a run is still going.')) return;
  try {
    const r = await fetch('/socket/timer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hours, minutes, outlet_ids: ids })
    });
    const j = await r.json();
    applySocketUi(j);
    if (!j.ok) alert(j.error || 'Could not arm auto-off.');
  } catch (e) {
    alert('Could not reach the dashboard to arm auto-off.');
  }
}

async function cancelAutoOff() {
  try {
    const r = await fetch('/socket/timer/cancel', { method: 'POST' });
    const j = await r.json();
    applySocketUi(j);
    if (!j.ok) alert(j.error || 'Could not cancel auto-off.');
  } catch (e) {
    alert('Could not reach the dashboard to cancel auto-off.');
  }
}

function outletLabelFromRow(el) {
  const row = el && el.closest ? el.closest('.outlet-row') : null;
  if (!row) return null;
  const nameEl = row.querySelector('.outlet-name');
  const roleEl = row.querySelector('.outlet-role');
  return {
    id: Number(row.dataset.outletId),
    name: nameEl ? nameEl.value : '',
    role: roleEl ? roleEl.value : 'spare'
  };
}

function collectRunSettings() {
  syncSettingsFromPumpQuick('pumpAccelQuick', 'pAccel');
  syncSettingsFromPumpQuick('pumpDecelQuick', 'pDecel');
  syncSettingsFromPumpQuick('pumpSlowZoneQuick', 'pSlowZone');
  return {
    settings: {
      rpm: document.getElementById('pRpm').value,
      distance_mm: document.getElementById('pDist').value,
      approach_rpm: document.getElementById('pApproachRpm').value,
      slow_zone_mm: document.getElementById('pSlowZone').value,
      startup_search_mm: document.getElementById('pStartupSearch').value,
      home_overrun_mm: document.getElementById('pHomeOverrun').value,
      acceleration: document.getElementById('pAccel').value,
      deceleration: document.getElementById('pDecel').value,
      use_tic_ramps: document.getElementById('pUseTicRamps').checked ? '1' : '0',
      cruise_only: document.getElementById('pCruiseOnly').checked ? '1' : '0',
      sleep_bottom_s: document.getElementById('pSleepBottom').value,
      sleep_top_s: document.getElementById('pSleepTop').value,
      num_cycles: document.getElementById('pCycles').value,
      run_forever: document.getElementById('pForever').checked ? '1' : '0',
      start_at: startAt
    },
    calibration: {
      k1: document.getElementById('pK1').value,
      k2: document.getElementById('pK2').value,
      k3: document.getElementById('pK3').value,
      k4: document.getElementById('pK4').value
    }
  };
}

async function pushSettings() {
  const response = await fetch('/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(collectRunSettings()),
    cache: 'no-store'
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.ok === false) {
    throw new Error(result.error || ('Settings request returned HTTP ' + response.status));
  }
}

document.getElementById('pDist').addEventListener('input', (e) => {
  document.getElementById('pDistVal').textContent = e.target.value;
  travelRuler.cursorMm = Number(e.target.value);
  drawTravelRuler();
});

document.getElementById('pUseTicRamps').addEventListener('change', (e) => {
  const locked = !!e.target.checked;
  ['pAccel', 'pDecel', 'pumpAccelQuick', 'pumpDecelQuick'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = locked;
  });
});

function applyCruiseOnlyFields() {
  const cruiseOnly = document.getElementById('pCruiseOnly').checked;
  ['pApproachRpm', 'pSlowZone', 'pumpSlowZoneQuick'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = cruiseOnly;
  });
}
document.getElementById('pCruiseOnly').addEventListener('change', applyCruiseOnlyFields);
applyCruiseOnlyFields();

// ── V6 pump monitor / travel ruler / manual commands ─────────
const PUMP_SERIES_MAX = 240;
const pumpSeries = { t0: null, disp: [], rpm: [] };
const travelRuler = { cursorMm: 37, liveMm: null, maxMm: 48, dragging: false };
let pumpJogActive = false;

function syncPumpQuickControlsFromSettings() {
  const map = [
    ['pAccel', 'pumpAccelQuick'],
    ['pDecel', 'pumpDecelQuick'],
    ['pSlowZone', 'pumpSlowZoneQuick'],
  ];
  map.forEach(([src, dst]) => {
    const a = document.getElementById(src);
    const b = document.getElementById(dst);
    if (a && b && document.activeElement !== b) b.value = a.value;
  });
  const dist = document.getElementById('pDist');
  if (dist) travelRuler.cursorMm = Number(dist.value) || travelRuler.cursorMm;
}

function syncSettingsFromPumpQuick(srcId, dstId) {
  const src = document.getElementById(srcId);
  const dst = document.getElementById(dstId);
  if (src && dst) dst.value = src.value;
}

['pumpAccelQuick', 'pumpDecelQuick', 'pumpSlowZoneQuick'].forEach(id => {
  const el = document.getElementById(id);
  if (!el) return;
  el.addEventListener('change', () => {
    if (id === 'pumpAccelQuick') syncSettingsFromPumpQuick(id, 'pAccel');
    if (id === 'pumpDecelQuick') syncSettingsFromPumpQuick(id, 'pDecel');
    if (id === 'pumpSlowZoneQuick') syncSettingsFromPumpQuick(id, 'pSlowZone');
    pushSettings().catch(err => console.error('pump quick settings', err));
  });
});

function updatePumpMonitor(j) {
  const now = performance.now() / 1000;
  if (pumpSeries.t0 == null) pumpSeries.t0 = now;
  const t = now - pumpSeries.t0;
  const pos = (typeof j.position_mm === 'number') ? j.position_mm : null;
  const rpm = (typeof j.motor_rpm_signed === 'number') ? j.motor_rpm_signed
    : (typeof j.velocity_steps_s === 'number' ? (j.velocity_steps_s / 10000) * 60 / 1600 : null);
  if (pos != null) {
    pumpSeries.disp.push({ t, v: pos });
    if (pumpSeries.disp.length > PUMP_SERIES_MAX) pumpSeries.disp.shift();
  }
  if (rpm != null) {
    pumpSeries.rpm.push({ t, v: rpm });
    if (pumpSeries.rpm.length > PUMP_SERIES_MAX) pumpSeries.rpm.shift();
  }
  drawPumpSeries('pump-disp-plot', pumpSeries.disp, '#1d4ed8');
  drawPumpSeries('pump-rpm-plot', pumpSeries.rpm, '#15803d');
}

function drawPumpSeries(canvasId, series, color) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const { ctx, w, h } = setupCanvasHiDPI(canvas);
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--panel').trim() || '#111';
  ctx.fillRect(0, 0, w, h);
  if (!series.length) {
    ctx.fillStyle = '#888';
    ctx.font = '12px sans-serif';
    ctx.fillText('Waiting for motion…', 12, h / 2);
    return;
  }
  const padL = 36, padR = 8, padT = 8, padB = 18;
  const tMin = series[0].t;
  const tMax = Math.max(series[series.length - 1].t, tMin + 1);
  let vMin = Math.min(...series.map(p => p.v));
  let vMax = Math.max(...series.map(p => p.v));
  if (vMin === vMax) { vMin -= 1; vMax += 1; }
  const xOf = t => padL + ((t - tMin) / (tMax - tMin)) * (w - padL - padR);
  const yOf = v => padT + (1 - (v - vMin) / (vMax - vMin)) * (h - padT - padB);
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  series.forEach((p, i) => {
    const x = xOf(p.t), y = yOf(p.v);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = '#888';
  ctx.font = '10px sans-serif';
  ctx.fillText(vMax.toFixed(1), 4, padT + 8);
  ctx.fillText(vMin.toFixed(1), 4, h - padB);
}

function drawTravelRuler() {
  const canvas = document.getElementById('travelRuler');
  if (!canvas) return;
  const { ctx, w, h } = setupCanvasHiDPI(canvas);
  ctx.clearRect(0, 0, w, h);
  const pad = 16;
  const y = h * 0.55;
  ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--line').trim() || '#444';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(pad, y);
  ctx.lineTo(w - pad, y);
  ctx.stroke();
  const maxMm = travelRuler.maxMm || 48;
  for (let mm = 0; mm <= maxMm; mm += 5) {
    const x = pad + (mm / maxMm) * (w - 2 * pad);
    ctx.beginPath();
    ctx.moveTo(x, y - (mm % 10 === 0 ? 8 : 4));
    ctx.lineTo(x, y + (mm % 10 === 0 ? 8 : 4));
    ctx.stroke();
  }
  const cursorX = pad + (Math.max(0, Math.min(maxMm, travelRuler.cursorMm)) / maxMm) * (w - 2 * pad);
  ctx.fillStyle = '#c8960a';
  ctx.beginPath();
  ctx.moveTo(cursorX, y - 14);
  ctx.lineTo(cursorX - 6, y - 2);
  ctx.lineTo(cursorX + 6, y - 2);
  ctx.closePath();
  ctx.fill();
  if (travelRuler.liveMm != null) {
    const liveX = pad + (Math.max(0, Math.min(maxMm, travelRuler.liveMm)) / maxMm) * (w - 2 * pad);
    ctx.fillStyle = '#1d4ed8';
    ctx.beginPath();
    ctx.arc(liveX, y, 5, 0, Math.PI * 2);
    ctx.fill();
  }
  const label = document.getElementById('travelRulerLabel');
  if (label) label.textContent = Math.round(travelRuler.cursorMm) + ' mm';
}

function travelMmFromEvent(ev) {
  const canvas = document.getElementById('travelRuler');
  const rect = canvas.getBoundingClientRect();
  const pad = 16;
  const x = ev.clientX - rect.left;
  const frac = Math.max(0, Math.min(1, (x - pad) / Math.max(1, rect.width - 2 * pad)));
  return frac * (travelRuler.maxMm || 48);
}

function updateTravelRuler(j) {
  if (typeof j.distance_mm === 'number' && !travelRuler.dragging && !pumpJogActive) {
    travelRuler.cursorMm = j.distance_mm;
  }
  if (typeof j.position_mm === 'number') travelRuler.liveMm = j.position_mm;
  travelRuler.maxMm = 48;
  drawTravelRuler();
}

function updateManualPumpUi(j) {
  const manual = j.manual || {};
  const busy = String(manual.status || '').toLowerCase() === 'running';
  const note = document.getElementById('pumpManualNote');
  if (note) {
    if (manual.error) note.textContent = manual.error;
    else if (manual.message) note.textContent = manual.message;
    else if (busy) note.textContent = 'Manual ' + (manual.action || 'command') + ' running…';
    else note.textContent = 'Manual check / home / jog use the USB worker while the experiment is Idle.';
  }
  pumpJogActive = busy && String(manual.action || '').toLowerCase() === 'jog';
  const jogStop = document.getElementById('pumpJogStopBtn');
  if (jogStop) jogStop.disabled = !pumpJogActive;
  const idle = String(j.state || '').toUpperCase() === 'IDLE';
  ['pumpCheckBtn', 'pumpHomeBtn', 'pumpJogBtn'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.disabled = (!idle && !pumpJogActive) || (busy && !pumpJogActive);
  });
}

async function postPumpCommand(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
    cache: 'no-store'
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.ok === false) {
    throw new Error(result.error || ('HTTP ' + response.status));
  }
  return result;
}

(function wireTravelRuler() {
  const canvas = document.getElementById('travelRuler');
  if (!canvas) return;
  const onMove = (ev) => {
    if (!travelRuler.dragging) return;
    travelRuler.cursorMm = travelMmFromEvent(ev);
    drawTravelRuler();
    if (pumpJogActive) {
      postPumpCommand('/api/pump/jog', { target_mm: travelRuler.cursorMm }).catch(() => {});
    }
  };
  const onUp = async () => {
    if (!travelRuler.dragging) return;
    travelRuler.dragging = false;
    const dist = document.getElementById('pDist');
    const val = document.getElementById('pDistVal');
    if (dist) dist.value = String(Math.round(travelRuler.cursorMm));
    if (val) val.textContent = String(Math.round(travelRuler.cursorMm));
    if (pumpJogActive) {
      try { await postPumpCommand('/api/pump/jog', { target_mm: travelRuler.cursorMm }); }
      catch (e) { console.error(e); }
    } else {
      try { await pushSettings(); } catch (e) { console.error(e); }
    }
  };
  canvas.addEventListener('pointerdown', (ev) => {
    travelRuler.dragging = true;
    canvas.setPointerCapture(ev.pointerId);
    travelRuler.cursorMm = travelMmFromEvent(ev);
    drawTravelRuler();
  });
  canvas.addEventListener('pointermove', onMove);
  canvas.addEventListener('pointerup', onUp);
  canvas.addEventListener('pointercancel', onUp);
  drawTravelRuler();
})();

document.getElementById('pumpCheckBtn')?.addEventListener('click', async () => {
  try { await postPumpCommand('/api/pump/check', {}); }
  catch (e) { alert(e.message || e); }
});
document.getElementById('pumpHomeBtn')?.addEventListener('click', async () => {
  try {
    await pushSettings();
    await postPumpCommand('/api/pump/home', {});
  } catch (e) { alert(e.message || e); }
});
document.getElementById('pumpJogBtn')?.addEventListener('click', async () => {
  try {
    await pushSettings();
    await postPumpCommand('/api/pump/jog', { target_mm: travelRuler.cursorMm });
  } catch (e) { alert(e.message || e); }
});
document.getElementById('pumpJogStopBtn')?.addEventListener('click', async () => {
  try { await postPumpCommand('/api/pump/jog/stop', {}); }
  catch (e) { alert(e.message || e); }
});
syncPumpQuickControlsFromSettings();

function updateRecordButtons(recording, mode, pumpRunning) {
  const startBtn = document.getElementById('btnRecordStart');
  const stopBtn = document.getElementById('btnRecordStop');
  if (!startBtn || !stopBtn) return;
  const independent = recording && mode === 'manual';
  const runCoupled = recording && mode === 'run';
  startBtn.disabled = !!recording || !!pumpRunning || runCommandBusy;
  stopBtn.disabled = !independent || runCommandBusy;
  startBtn.title = pumpRunning
    ? 'Stop the pump run before starting independent recording'
    : (recording ? 'Already recording' : 'Record flow without starting the pump');
  stopBtn.title = independent
    ? 'Finalize independent CSV for download'
    : (runCoupled ? 'Use Stop on the pump run to end this recording' : 'No independent recording in progress');
}

let recordCommandBusy = false;
async function startIndependentRecord() {
  if (recordCommandBusy || runCommandBusy) return;
  recordCommandBusy = true;
  try {
    const response = await fetch('/api/record/start', { method: 'POST', cache: 'no-store' });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok === false) {
      throw new Error(result.error || ('Record start returned HTTP ' + response.status));
    }
  } catch (e) {
    alert('Could not start flow recording: ' + (e.message || e));
  } finally {
    recordCommandBusy = false;
    await pullAfterCommand();
  }
}

async function stopIndependentRecord() {
  if (recordCommandBusy || runCommandBusy) return;
  recordCommandBusy = true;
  try {
    const response = await fetch('/api/record/stop', { method: 'POST', cache: 'no-store' });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok === false) {
      throw new Error(result.error || ('Record stop returned HTTP ' + response.status));
    }
  } catch (e) {
    alert('Could not stop flow recording: ' + (e.message || e));
  } finally {
    recordCommandBusy = false;
    await pullAfterCommand();
  }
}

document.getElementById('btnRecordStart')?.addEventListener('click', startIndependentRecord);
document.getElementById('btnRecordStop')?.addEventListener('click', stopIndependentRecord);

document.getElementById('pumpPanelDetails')?.addEventListener('toggle', () => {
  window.dispatchEvent(new Event('resize'));
});

async function startAll() {
  if (runCommandBusy) return;
  runCommandBusy = true;
  runPollGen += 1;
  try {
    setRunButtons(true);
    const response = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(collectRunSettings()),
      cache: 'no-store'
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok === false) {
      throw new Error(result.error || ('Run request returned HTTP ' + response.status));
    }
    if (result.manual_csv_archived) {
      const name = result.manual_csv_archived.file_name || 'independent CSV';
      console.info('[ui] archived independent flow CSV before pump run:', name);
    }
  } catch (e) {
    alert('Could not start the run: ' + (e.message || 'dashboard request failed'));
  }
  finally {
    runCommandBusy = false;
    await pullAfterCommand();
  }
}
async function stopAll() {
  if (runCommandBusy) return;
  runCommandBusy = true;
  runPollGen += 1;
  setRunButtons(true);
  try {
    const response = await fetch('/api/stop', { method: 'POST' });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok === false) {
      throw new Error(result.error || ('Stop request returned HTTP ' + response.status));
    }
  } catch (e) {
    alert('Could not confirm pump stop: ' + (e.message || 'dashboard request failed'));
  }
  finally {
    runCommandBusy = false;
    await pullAfterCommand();
  }
}

async function pullAfterCommand() {
  const started = Date.now();
  while (pullActive && Date.now() - started < 8000) {
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  await pull();
}

let idlePromptArmed = false;
function maybePromptSpectroscopy(st) {
  if (st === 'RUNNING' || st === 'STOPPING') {
    idlePromptArmed = true;
    return;
  }
  if (st !== 'IDLE' || !idlePromptArmed) return;
  idlePromptArmed = false;
  const spectro = document.getElementById('spectroModal');
  const processM = document.getElementById('processPromptModal');
  if (!spectro || spectro.classList.contains('open')) return;
  if (processM && processM.classList.contains('open')) return;
  spectro.classList.add('open');
}

function closeLockedModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove('open');
}

// Settings modal — bound via delegation on document so it's immune to any
// binding-order issue, plus click-outside and Escape to close.
const modal = document.getElementById('settingsModal');
const powerModal = document.getElementById('powerModal');
function openSettings() { modal.classList.add('open'); }
function closeSettings() { modal.classList.remove('open'); }
function openPower() { if (powerModal) powerModal.classList.add('open'); }
function closePower() { if (powerModal) powerModal.classList.remove('open'); }

document.addEventListener('click', async (e) => {
  const startHit = e.target.closest('#btnStartAll');
  if (startHit) {
    if (startHit.disabled || startHit.classList.contains('hidden')) return;
    startAll();
    return;
  }
  const stopHit = e.target.closest('#btnStopAll');
  if (stopHit) {
    if (stopHit.disabled || stopHit.classList.contains('hidden')) return;
    stopAll();
    return;
  }
  if (e.target.closest('.btn-outlet-on')) {
    socketSet(e.target.closest('.btn-outlet-on').dataset.outletId, true);
    return;
  }
  if (e.target.closest('.btn-outlet-off')) {
    socketSet(e.target.closest('.btn-outlet-off').dataset.outletId, false);
    return;
  }
  const missingRole = e.target.closest('.role-switch-missing');
  if (missingRole) {
    openPower();
    return;
  }
  const roleSwitch = e.target.closest('.topbar-switches .switch');
  if (roleSwitch) {
    if (roleSwitch.disabled || !roleSwitch.dataset.outletId) return;
    const on = roleSwitch.classList.contains('on');
    socketSet(roleSwitch.dataset.outletId, !on);
    return;
  }
  if (e.target.closest('#btnPower') || e.target.closest('#btnAutoOffChip')) { openPower(); return; }
  if (e.target.closest('#btnClosePower')) { closePower(); return; }
  if (e.target.closest('#btnArmTimer')) { armAutoOff(); return; }
  if (e.target.closest('#btnCancelTimer')) { cancelAutoOff(); return; }
  if (e.target.closest('#btnSettings')) { openSettings(); return; }
  if (e.target.closest('#btnCloseSettings')) { closeSettings(); return; }
  if (e.target.closest('#btnSaveSettings')) {
    expTargetMin = parseInt(document.getElementById('pExpTarget').value || '60', 10);
    localStorage.setItem('expTargetMin', String(expTargetMin));
    try {
      await pushSettings();
      closeSettings();
    } catch (error) {
      alert('Could not save shared settings: ' + (error.message || 'dashboard request failed'));
    }
    return;
  }
  if (e.target.closest('#btnSpectroNo')) { closeLockedModal('spectroModal'); return; }
  if (e.target.closest('#btnSpectroYes')) {
    closeLockedModal('spectroModal');
    const processM = document.getElementById('processPromptModal');
    if (processM) processM.classList.add('open');
    return;
  }
  if (e.target.closest('#btnProcessNo')) { closeLockedModal('processPromptModal'); return; }
  if (e.target.closest('#btnProcessYes')) {
    closeLockedModal('processPromptModal');
    HTDA.switchTab('process');
    if (typeof HTDA.loadLastRunQc === 'function') HTDA.loadLastRunQc();
    return;
  }
  if (e.target.closest('.tab-btn')) {
    const tab = e.target.closest('.tab-btn').dataset.tab;
    if (tab) HTDA.switchTab(tab);
    return;
  }
  if (e.target.closest('#btnReaderConnect')) { readerCommand('connect'); return; }
  if (e.target.closest('#btnReaderDisconnect')) { readerCommand('disconnect'); return; }
  if (e.target.closest('#btnReaderOpen')) { readerCommand('carrier_out'); return; }
  if (e.target.closest('#btnReaderClose')) { readerCommand('carrier_in'); return; }
  if (e.target.closest('#btnReaderStart')) {
    readerCommand('start_read', { wavelengths: readerWaves.slice(), wells: Array.from(readerWells) });
    return;
  }
  if (e.target.closest('#btnReaderAbort')) { readerCommand('abort_read'); return; }
  if (e.target.closest('#btnReaderAddWave')) { addReaderWave(); return; }
  const waveRemove = e.target.closest('[data-wave-index]');
  if (waveRemove && waveRemove.closest('#readerWaveChips')) {
    readerWaves.splice(parseInt(waveRemove.dataset.waveIndex, 10), 1);
    renderWaveChips();
    return;
  }
  const wellBtn = e.target.closest('#readerWellGrid .well-cell');
  if (wellBtn) {
    // Mouse/touch picks are handled on pointerdown; this is keyboard (Enter/Space).
    if (e.detail === 0) readerPressWell(wellBtn.dataset.well);
    return;
  }
  if (e.target === modal) { closeSettings(); return; }
  if (powerModal && e.target === powerModal) { closePower(); }
});
document.addEventListener('change', (e) => {
  if (e.target && e.target.id === 'readerResultWave') {
    readerShownNm = e.target.value;
    pullPlateReader();
    return;
  }
  if (e.target && e.target.id === 'readerFullPlate') {
    readerWells = e.target.checked ? new Set(allReaderWells()) : new Set();
    readerPick.anchor = null;
    readerPick.pending = false;
    renderReaderWells();
    return;
  }
  if (e.target && e.target.id === 'timerSelectAll') {
    const on = !!e.target.checked;
    document.querySelectorAll('.timer-outlet-cb').forEach(cb => { cb.checked = on; });
    e.target.indeterminate = false;
    return;
  }
  if (e.target && e.target.classList && e.target.classList.contains('timer-outlet-cb')) {
    syncSelectAllBox();
    return;
  }
  if (!e.target.closest || !e.target.closest('.outlet-role')) return;
  const info = outletLabelFromRow(e.target);
  if (info) saveOutletLabel(info.id, info.name, info.role);
});
document.addEventListener('focusout', (e) => {
  if (!e.target.classList || !e.target.classList.contains('outlet-name')) return;
  const info = outletLabelFromRow(e.target);
  if (info) saveOutletLabel(info.id, info.name, info.role);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target && e.target.id === 'readerWavelength') {
    e.preventDefault();
    addReaderWave();
    return;
  }
  if (e.key === 'Enter' && e.target.classList && e.target.classList.contains('outlet-name')) {
    e.preventDefault();
    e.target.blur();
    return;
  }
  if (e.key === 'Escape' && modal.classList.contains('open')) closeSettings();
  if (e.key === 'Escape' && powerModal && powerModal.classList.contains('open')) closePower();
});
document.getElementById('pExpTarget').value = expTargetMin;

function handleUploadSubmit() {
  setTimeout(() => { closeSettings(); }, 800);
}

function syncBackdrop() {
  const backdrop = document.getElementById('fx-backdrop');
  if (backdrop) backdrop.remove();
}

function syncFxChrome() {
  const fx = window.HTDA_FX;
  if (!fx) return;
  const toggle = document.getElementById('objectModeToggle');
  const wrap = document.querySelector('.object-mode-switch');
  if (toggle) toggle.checked = fx.fx === 'high';
  if (wrap) wrap.dataset.active = fx.fx;
  const seg = document.getElementById('themeSeg');
  if (seg) {
    seg.querySelectorAll('button').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.theme === fx.themePref);
    });
  }
  syncBackdrop();
  readChannelColors();
  document.querySelectorAll('canvas').forEach(canvas => {
    canvas._stamp = '';
    canvas._hoverX = null;
  });
  placeTabIndicator();
  redrawVisiblePlots(true);
}

function wirePlotPointer(canvasId, dataType) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  canvas.addEventListener('mousemove', (event) => {
    if (fxLow()) return;
    const rect = canvas.getBoundingClientRect();
    canvas._hoverX = event.clientX - rect.left;
    canvas._stamp = '';
    drawMultiLinePlot(canvasId, dataType);
  });
  canvas.addEventListener('mouseleave', () => {
    if (canvas._hoverX == null) return;
    canvas._hoverX = null;
    canvas._stamp = '';
    drawMultiLinePlot(canvasId, dataType, true);
  });
}

function ensureUIMode() {
  let stored = null;
  try { stored = localStorage.getItem('htda.fx'); } catch (e) {}
  if (stored === 'high' || stored === 'low') return;
  const overlay = document.createElement('div');
  overlay.className = 'mode-modal-overlay';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-labelledby', 'modeDialogTitle');
  overlay.innerHTML =
    '<div class="mode-dialog">' +
      '<h2 id="modeDialogTitle">Choose a display mode</h2>' +
      '<p>This choice stays on this browser. Both modes use the same flat console.</p>' +
      '<div class="mode-dialog-options">' +
        '<button type="button" class="mode-option-btn recommended" data-fx="low">' +
          '<span class="mode-option-badge">Recommended</span>Low Object' +
          '<span class="mode-option-sub">Skips motion. Use this on a Raspberry Pi.</span>' +
        '</button>' +
        '<button type="button" class="mode-option-btn" data-fx="high">High Object' +
          '<span class="mode-option-sub">Same console, with the running indicator breathing.</span>' +
        '</button>' +
      '</div>' +
    '</div>';
  document.body.appendChild(overlay);
  document.body.style.overflow = 'hidden';
  function blockEscape(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
  }
  document.addEventListener('keydown', blockEscape, true);
  overlay.addEventListener('click', (event) => {
    const button = event.target.closest('[data-fx]');
    if (!button) {
      event.stopPropagation();
      return;
    }
    document.removeEventListener('keydown', blockEscape, true);
    document.body.style.overflow = '';
    overlay.remove();
    window.HTDA_FX.setFx(button.getAttribute('data-fx'));
  });
}

const objectModeToggle = document.getElementById('objectModeToggle');
if (objectModeToggle) {
  objectModeToggle.addEventListener('change', () => {
    window.HTDA_FX.setFx(objectModeToggle.checked ? 'high' : 'low');
  });
}
const themeSeg = document.getElementById('themeSeg');
if (themeSeg) {
  themeSeg.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-theme]');
    if (!button) return;
    window.HTDA_FX.setTheme(button.dataset.theme);
  });
}
try {
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if (window.HTDA_FX && window.HTDA_FX.themePref === 'auto') window.HTDA_FX.setTheme('auto');
  });
} catch (e) {}
window.addEventListener('htda:fxchange', syncFxChrome);
wirePlotPointer('flowrate-plot', 'flow');
wirePlotPointer('temperature-plot', 'temp');
syncFxChrome();
ensureUIMode();
requestAnimationFrame(placeTabIndicator);

/* Demo Tab & Remote Join Setup */
const DEMO_GUIDES = {
  ios: {
    title: 'iPhone & iPad Quick Guide',
    icon: 'i-phone',
    storeUrl: 'https://apps.apple.com/app/tailscale/id1470499037',
    storeLabel: 'App Store Page',
    steps: [
      '<strong>Install Tailscale:</strong> Open the App Store on your iPhone or iPad, search for <em>Tailscale</em>, and install it.',
      '<strong>Sign In:</strong> Open Tailscale, tap <em>Sign in</em>, and log in with your email or the lab account. When iOS asks <em>&ldquo;Tailscale Would Like to Add VPN Configurations&rdquo;</em>, tap <strong>Allow</strong> and enter your iPhone passcode or Face ID.',
      '<strong>Turn It ON:</strong> Flip the switch at the top to <strong>Active (Connected)</strong>. A green light will appear.',
      '<strong>Open the Dashboard:</strong> Open Safari and go to <code class="demo-inline-url">http://<span class="host-token">lab-pc:8765</span></code> (or tap <em>Copy Link</em> above).',
      '<strong>Save to Home Screen:</strong> In Safari, tap the <strong>Share</strong> button (box with upward arrow) &rarr; scroll down and tap <strong>Add to Home Screen</strong> &rarr; tap <strong>Add</strong>. Now you can launch the dashboard anytime with a single tap, just like a native app!'
    ]
  },
  android: {
    title: 'Android Phone & Tablet Quick Guide',
    icon: 'i-android',
    storeUrl: 'https://play.google.com/store/apps/details?id=com.tailscale.ipn',
    storeLabel: 'Google Play Page',
    steps: [
      '<strong>Install Tailscale:</strong> Open Google Play Store on your phone/tablet, search for <em>Tailscale</em>, and tap <strong>Install</strong>.',
      '<strong>Sign In:</strong> Open Tailscale and log in with your email or lab credentials. When prompted with <em>&ldquo;Connection request: Tailscale wants to set up a VPN connection&rdquo;</em>, tap <strong>OK</strong>.',
      '<strong>Turn It ON:</strong> Flip the toggle switch to <strong>Connected</strong> (a small key icon appears in your status bar).',
      '<strong>Open the Dashboard:</strong> Open Chrome and enter <code class="demo-inline-url">http://<span class="host-token">lab-pc:8765</span></code>.',
      '<strong>Add to Home Screen:</strong> In Chrome, tap the three dots menu (⋮) in the top-right corner &rarr; tap <strong>Add to Home screen</strong> (or <em>Install app</em>) &rarr; tap <strong>Add</strong>.'
    ]
  },
  mac: {
    title: 'Mac Laptop / Desktop Quick Guide',
    icon: 'i-laptop',
    storeUrl: 'https://tailscale.com/download/mac',
    storeLabel: 'Mac Download Page',
    steps: [
      '<strong>Install Tailscale:</strong> Download Tailscale from the Mac App Store or <a href="https://tailscale.com/download/mac" target="_blank" rel="noopener">tailscale.com/download/mac</a> and install it.',
      '<strong>Log In:</strong> Click the Tailscale icon in the top Mac menu bar (near the Wi-Fi icon and clock) and click <strong>Log in...</strong>. Sign in in your browser.',
      '<strong>Confirm Connected:</strong> Ensure the menu bar icon shows Tailscale is active (Connected).',
      '<strong>Open Dashboard:</strong> In Safari or Chrome, navigate to <code class="demo-inline-url">http://<span class="host-token">lab-pc:8765</span></code>.',
      '<strong>Bookmark:</strong> Press <kbd>Cmd</kbd> + <kbd>D</kbd> to bookmark the page for instant access.'
    ]
  },
  windows: {
    title: 'Windows Laptop / PC Quick Guide',
    icon: 'i-monitor',
    storeUrl: 'https://tailscale.com/download/windows',
    storeLabel: 'Windows Installer',
    steps: [
      '<strong>Install Tailscale:</strong> Download the Windows installer from <a href="https://tailscale.com/download/windows" target="_blank" rel="noopener">tailscale.com/download/windows</a> and run the setup.',
      '<strong>Log In:</strong> Find the Tailscale icon in the bottom-right Windows taskbar system tray (near the clock), click it, and select <strong>Log in...</strong>.',
      '<strong>Confirm Connected:</strong> Once authenticated, the icon will stay lit indicating an active secure connection.',
      '<strong>Open Dashboard:</strong> In Microsoft Edge or Chrome, visit <code class="demo-inline-url">http://<span class="host-token">lab-pc:8765</span></code>.',
      '<strong>Bookmark:</strong> Press <kbd>Ctrl</kbd> + <kbd>D</kbd> to save it to your bookmarks bar.'
    ]
  }
};

let demoCurrentDevice = 'ios';
let demoDetectedHost = 'lab-pc:8765';

HTDA.setDemoDevice = function(deviceKey) {
  demoCurrentDevice = deviceKey;
  const seg = document.getElementById('demoDeviceSeg');
  if (seg) {
    seg.querySelectorAll('button[data-demo-device]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.demoDevice === deviceKey);
    });
  }
  const guide = DEMO_GUIDES[deviceKey] || DEMO_GUIDES.ios;
  const container = document.getElementById('demoDeviceContent');
  if (!container) return;
  const hostInput = document.getElementById('demoHostInput');
  const rawHost = hostInput && typeof hostInput.value === 'string' ? hostInput.value : demoDetectedHost;
  const hostVal = (rawHost || 'lab-pc:8765').trim();
  let cleanHost = hostVal.replace(/^https?:\/\//i, '').replace(/\/+$/, '');
  if (!cleanHost.includes(':')) cleanHost += ':8765';
  const stepsHtml = guide.steps.map(s => `<li>${s.replace(/<span class="host-token">[^<]*<\/span>/g, `<span class="host-token">${cleanHost}</span>`)}</li>`).join('');
  const iconRef = guide.icon || 'i-phone';
  container.innerHTML = `
    <div class="demo-platform-guide">
      <div class="guide-header">
        <h4><span class="title-ico"><svg class="icon" aria-hidden="true"><use href="#${iconRef}"/></svg></span>&nbsp;${guide.title}</h4>
        <a href="${guide.storeUrl}" target="_blank" rel="noopener" class="btn btn-export guide-store-link">
          <svg class="icon" aria-hidden="true"><use href="#i-external"/></svg>&nbsp;${guide.storeLabel}
        </a>
      </div>
      <ol class="guide-steps">${stepsHtml}</ol>
    </div>
  `;
};

HTDA.updateDemoAddressDisplay = function() {
  const input = document.getElementById('demoHostInput');
  const chip = document.getElementById('demoChipDisplay');
  const testBtn = document.getElementById('btnTestDemoLink');
  if (!input) return;
  const rawVal = typeof input.value === 'string' ? input.value : demoDetectedHost;
  let raw = (rawVal || 'lab-pc:8765').trim();
  if (raw.startsWith('http://')) raw = raw.slice(7);
  else if (raw.startsWith('https://')) raw = raw.slice(8);
  raw = raw.replace(/\/+$/, '');
  if (!raw) raw = 'lab-pc:8765';
  else if (!raw.includes(':') && !raw.includes('/')) raw += ':8765';
  const fullUrl = 'http://' + raw;
  if (chip) chip.textContent = fullUrl;
  if (testBtn) testBtn.href = fullUrl;
  document.querySelectorAll('.host-token').forEach(el => {
    el.textContent = raw;
  });
};

HTDA.initDemoTab = function() {
  const input = document.getElementById('demoHostInput');
  const copyBtn = document.getElementById('btnCopyDemoLink');
  const copyText = document.getElementById('demoCopyBtnText');
  const detectDot = document.getElementById('demoDetectDot');
  const detectText = document.getElementById('demoDetectText');

  const curHostname = window.location.hostname || '';
  const curPort = window.location.port || '8765';

  if (curHostname === 'localhost' || curHostname === '127.0.0.1' || !curHostname) {
    if (detectDot) { detectDot.className = 'dot stopped'; }
    if (detectText) detectText.textContent = 'You are currently viewing directly on the Lab PC.';
  } else if (curHostname.startsWith('100.') || curHostname.endsWith('.ts.net')) {
    if (detectDot) { detectDot.className = 'dot running'; }
    if (detectText) detectText.textContent = `Connected! You are accessing this dashboard over Tailscale (${curHostname}).`;
    demoDetectedHost = `${curHostname}:${curPort}`;
    if (input) input.value = demoDetectedHost;
  } else {
    if (detectDot) { detectDot.className = 'dot running'; }
    if (detectText) detectText.textContent = `Connected via local network (${curHostname}).`;
    demoDetectedHost = `${curHostname}:${curPort}`;
    if (input) input.value = demoDetectedHost;
  }

  fetch('/api/network_info')
    .then(r => r.ok ? r.json() : null)
    .then(info => {
      if (!info) return;
      if (curHostname === 'localhost' || curHostname === '127.0.0.1' || !curHostname) {
        const bestHost = info.tailscale_ip || info.short_hostname || 'lab-pc';
        demoDetectedHost = `${bestHost}:${info.port || 8765}`;
        if (input) input.value = demoDetectedHost;
        if (info.tailscale_ip && detectText) {
          detectText.innerHTML = `Viewing on Lab PC. Detected Tailscale IP: <strong>${info.tailscale_ip}</strong> (Direct: <code>http://${info.tailscale_ip}:${info.port}</code>)`;
        }
      }
      HTDA.updateDemoAddressDisplay();
      HTDA.setDemoDevice(demoCurrentDevice);
    })
    .catch(() => {});

  if (input) {
    input.addEventListener('input', () => {
      HTDA.updateDemoAddressDisplay();
    });
  }

  if (copyBtn) {
    copyBtn.addEventListener('click', async () => {
      let raw = (input ? input.value : demoDetectedHost).trim();
      if (!raw.startsWith('http://') && !raw.startsWith('https://')) raw = 'http://' + raw;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(raw);
        } else {
          const ta = document.createElement('textarea');
          ta.value = raw;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          document.body.removeChild(ta);
        }
        copyBtn.classList.add('copied');
        if (copyText) copyText.textContent = 'Link Copied!';
        setTimeout(() => {
          copyBtn.classList.remove('copied');
          if (copyText) copyText.textContent = 'Copy Link';
        }, 2200);
      } catch (err) {
        if (copyText) copyText.textContent = 'Failed to copy';
        setTimeout(() => { if (copyText) copyText.textContent = 'Copy Link'; }, 2000);
      }
    });
  }

  const deviceSeg = document.getElementById('demoDeviceSeg');
  if (deviceSeg) {
    deviceSeg.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-demo-device]');
      if (!btn) return;
      HTDA.setDemoDevice(btn.dataset.demoDevice);
    });
  }

  HTDA.updateDemoAddressDisplay();
  HTDA.setDemoDevice(demoCurrentDevice);
};

HTDA.refreshDemoTab = function() {
  HTDA.updateDemoAddressDisplay();
  HTDA.setDemoDevice(demoCurrentDevice);
};

HTDA.initDemoTab();

pull();
