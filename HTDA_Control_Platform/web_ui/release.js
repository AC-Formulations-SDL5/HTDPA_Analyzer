/**
 * Release-testing (Process Data) + experiment History.
 *
 * v4 pipeline: reconstruct the well as if read at collection
 * (root-time decay on raw OD), then subtract the t=0 blank (no decay
 * applied to the blank), then origin-anchored WATER slope.
 * Runtime blank is a separate apparatus blank -- do not subtract 0.038 again.
 */
const SAMPLE_VOLUME_ML = 0.25;
const DONOR_DOSE_UG = 250;
const STANDARD_CURVE_SLOPE = 0.126964935;
const DECAY_K = 0.005144208;
const LAST_SAMPLE_N = 24;
const PHASE_OFFSET_MIN = [0.0, 0.5, 1.0, 1.5];

let relPoints = [];
let lastRunQc = null;
let historyItems = [];
let selectedHistoryId = null;

function relReadSetup() {
  const blanks = [1, 2, 3, 4].map(i => {
    const v = parseFloat(document.getElementById('relBlank' + i).value);
    return Number.isFinite(v) ? v : 0;
  });
  const volumes = [1, 2, 3, 4].map(i => {
    const v = parseFloat(document.getElementById('relVol' + i).value);
    return Number.isFinite(v) ? v : 0;
  });
  const intervalRaw = parseFloat(document.getElementById('relInterval').value);
  const interval = Number.isFinite(intervalRaw) && intervalRaw > 0 ? intervalRaw : 17;
  return { blanks, volumes, interval };
}

const PLATE_ROW = {
  A: { channel: 1, nBase: 1 },
  B: { channel: 2, nBase: 1 },
  C: { channel: 3, nBase: 1 },
  D: { channel: 4, nBase: 1 },
  E: { channel: 1, nBase: 13 },
  F: { channel: 2, nBase: 13 },
  G: { channel: 3, nBase: 13 },
  H: { channel: 4, nBase: 13 }
};

function relSplitPlateLine(line) {
  if (line.indexOf('\t') >= 0) return line.split('\t').map(s => s.trim());
  if (line.indexOf(',') >= 0) return line.split(',').map(s => s.trim());
  return line.trim().split(/\s+/);
}

function relIsHeaderRow(cells) {
  const nums = cells.filter(c => c !== '');
  if (!nums.length) return false;
  if (/^[A-Ha-h]$/.test(nums[0])) return false;
  return nums.every(c => /^\d+(\.0+)?$/.test(c));
}

/**
 * Parse a pasted 96-well plate (rows A-H, columns 1-12).
 * A-D = CH1-4 at n=1-12; E-H = CH1-4 at n=13-24. Empty cells skipped.
 */
function relParsePlate(text) {
  const lines = String(text || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n')
    .map(l => l.trimEnd())
    .filter(l => l.trim() !== '');
  const out = [];
  const errors = [];
  if (!lines.length) return { points: out, errors: ['Nothing to parse'] };

  let colNumbers = null;
  let start = 0;
  const firstCells = relSplitPlateLine(lines[0]);
  if (relIsHeaderRow(firstCells)) {
    const nums = firstCells.filter(c => c !== '').map(c => parseInt(c, 10));
    colNumbers = nums;
    start = 1;
  }

  for (let li = start; li < lines.length; li++) {
    const cells = relSplitPlateLine(lines[li]);
    if (!cells.length) continue;
    let letter = cells[0].toUpperCase();
    let vals = cells.slice(1);
    if (!/^[A-H]$/.test(letter)) {
      const m = cells[0].match(/^([A-Ha-h])$/);
      if (!m) {
        errors.push('Skipped line (expected row A-H): ' + lines[li].slice(0, 40));
        continue;
      }
      letter = m[1].toUpperCase();
    }
    const meta = PLATE_ROW[letter];
    if (!meta) continue;
    if (vals.length > 12) vals = vals.slice(0, 12);
    for (let i = 0; i < vals.length && i < 12; i++) {
      const raw = vals[i];
      if (raw === '' || raw == null) continue;
      const od = parseFloat(String(raw).replace(',', '.'));
      if (!Number.isFinite(od)) continue;
      const col = (colNumbers && colNumbers[i] != null) ? colNumbers[i] : (i + 1);
      const n = meta.nBase - 1 + col;
      out.push({ channel: meta.channel, n, od, well: letter + col });
    }
  }
  return { points: out, errors };
}

function relImportPlate() {
  const status = document.getElementById('relPlateStatus') || document.getElementById('relSaveStatus');
  const ta = document.getElementById('relPlatePaste');
  const parsed = relParsePlate(ta ? ta.value : '');
  if (!parsed.points.length) {
    if (status) status.textContent = parsed.errors[0] || 'No OD values found in paste.';
    return;
  }
  const setup = relReadSetup();
  if (setup.volumes.some(v => !(v > 0))) {
    if (status) status.textContent = 'Enter a receptor volume > 0 for each channel first.';
    return;
  }
  relPoints = [];
  parsed.points
    .slice()
    .sort((a, b) => a.n - b.n || a.channel - b.channel)
    .forEach(item => {
      const live = (window.HTDA && HTDA.lastLiveSensors && HTDA.lastLiveSensors[item.channel - 1]) || null;
      relPoints.push(relComputePoint(setup, item.channel, item.n, item.od, live));
    });
  relRecomputeAll();
  relRefreshUi();
  const byCh = [1, 2, 3, 4].map(ch => parsed.points.filter(p => p.channel === ch).length);
  let msg = 'Loaded ' + parsed.points.length + ' wells (CH1-4: ' + byCh.join('/') + ')';
  if (parsed.errors.length) msg += '. ' + parsed.errors.length + ' line(s) skipped.';
  if (status) status.textContent = msg;
}

function relNextIndex(channel) {
  const idxs = relPoints.filter(p => p.channel === channel).map(p => p.sample_index);
  return idxs.length ? Math.max.apply(null, idxs) + 1 : 1;
}

function relSyncOdIndexField() {
  const ch = parseInt(document.getElementById('relOdChannel').value, 10);
  document.getElementById('relOdIndex').value = relNextIndex(ch);
}

function relTRead(interval) {
  return LAST_SAMPLE_N * interval + PHASE_OFFSET_MIN[3];
}

function relRound3(x) {
  return Math.round(x * 1000) / 1000;
}

function relUpdateTReadDisplay() {
  const el = document.getElementById('relTRead');
  if (!el) return;
  const setup = relReadSetup();
  el.textContent = relTRead(setup.interval).toFixed(1);
}

function relComputePoint(setup, channel, sampleIndex, odRaw, live) {
  const cIdx = channel - 1;
  const t_min = sampleIndex * setup.interval + PHASE_OFFSET_MIN[cIdx];
  const t_read = relTRead(setup.interval);
  const elapsed_min = Math.max(0, t_read - t_min);
  const factor = 1 - DECAY_K * Math.sqrt(elapsed_min);
  const od_decay = (elapsed_min === 0 || !(factor > 0)) ? odRaw : odRaw / factor;
  const od_blank = od_decay - (setup.blanks[cIdx] || 0);
  const od_corrected = relRound3(od_blank);
  const concentration = od_corrected / STANDARD_CURVE_SLOPE;
  const prev = relPoints
    .filter(p => p.channel === channel && p.sample_index < sampleIndex)
    .sort((a, b) => a.sample_index - b.sample_index);
  const sumPrev = prev.reduce((s, p) => s + p.concentration_ug_ml, 0);
  const V = setup.volumes[cIdx] || 0;
  const cumulative = (V * concentration) + (SAMPLE_VOLUME_ML * sumPrev);
  const pct = DONOR_DOSE_UG !== 0 ? (cumulative / DONOR_DOSE_UG) * 100 : 0;
  return {
    channel,
    sample_index: sampleIndex,
    t_min,
    t_read_min: t_read,
    elapsed_min,
    od_raw: odRaw,
    od_blank,
    od_decay,
    od_corrected,
    concentration_ug_ml: concentration,
    cumulative_mass_ug: cumulative,
    pct_release: pct,
    flow_q_plus: live && live.qplus != null ? live.qplus : null,
    flow_q_minus: live && live.qminus != null ? live.qminus : null,
    temperature_c: live && live.temp != null ? live.temp : null
  };
}

function relRecomputeAll() {
  const setup = relReadSetup();
  const incoming = relPoints.slice().sort((a, b) => a.channel - b.channel || a.sample_index - b.sample_index);
  relPoints = [];
  incoming.forEach(p => {
    const live = {
      qplus: p.flow_q_plus,
      qminus: p.flow_q_minus,
      temp: p.temperature_c
    };
    relPoints.push(relComputePoint(setup, p.channel, p.sample_index, p.od_raw, live));
  });
}

function relStatsFromVals(vals) {
  if (!vals.length) return { mean: null, sd: null, cv: null };
  const m = mean(vals);
  if (vals.length < 2) return { mean: m, sd: null, cv: null };
  const s = sd(vals);
  const cv = m !== 0 ? (s / m) * 100 : null;
  return { mean: m, sd: s, cv };
}

function relStatsAtIndex(n) {
  return relStatsFromVals(relPoints.filter(p => p.sample_index === n).map(p => p.pct_release));
}

function relFmt(v, d) {
  return (v == null || !Number.isFinite(v)) ? '--' : v.toFixed(d);
}

function relRenderQc() {
  const box = document.getElementById('runQcBox');
  if (!box) return;
  if (!lastRunQc) {
    box.textContent = 'Last-run QC: not loaded';
    return;
  }
  if (!lastRunQc.ok) {
    box.textContent = 'Last-run QC unavailable: ' + (lastRunQc.error || 'unknown');
    return;
  }
  const lines = (lastRunQc.channels || []).map(c => {
    return 'CH' + c.idx +
      '  Q+ ' + relFmt(c.q_plus, 2) +
      '  Q- ' + relFmt(c.q_minus, 2) +
      ' mL/min   T ' + relFmt(c.temp_mean_c, 2) + ' C';
  });
  box.textContent = 'Last-run QC from recorded CSV (' + lastRunQc.n_rows + ' rows)\n' + lines.join('\n');
}

function relRenderTable() {
  const head = document.getElementById('relTableHead');
  const body = document.getElementById('relTableBody');
  if (!head || !body) return;
  const headHtml = '<tr><th>n</th><th>t CH1</th>' +
    CH_LABELS.map((lab, i) => '<th><span class="ch-dot sw-ch' + (i + 1) + '"></span>' + lab + ' %</th>').join('') +
    '<th>Mean %</th><th>SD %</th><th>CV %</th></tr>';
  const ns = Array.from(new Set(relPoints.map(p => p.sample_index))).sort((a, b) => a - b);
  const bodyHtml = ns.map(n => {
    const t0 = relPoints.find(p => p.sample_index === n && p.channel === 1);
    const cells = [1, 2, 3, 4].map(ch => {
      const p = relPoints.find(x => x.sample_index === n && x.channel === ch);
      return '<td>' + (p ? p.pct_release.toFixed(2) : '--') + '</td>';
    }).join('');
    const st = relStatsAtIndex(n);
    return '<tr><td>' + n + '</td><td>' + (t0 ? t0.t_min.toFixed(1) : '--') + '</td>' + cells +
      '<td>' + relFmt(st.mean, 2) + '</td><td>' + relFmt(st.sd, 2) + '</td><td>' + relFmt(st.cv, 1) + '</td></tr>';
  }).join('');
  if (typeof setHTML === 'function') {
    setHTML(head, headHtml);
    setHTML(body, bodyHtml);
  } else {
    head.innerHTML = headHtml;
    body.innerHTML = bodyHtml;
  }
}

function relCanvasVisible(canvas) {
  if (!canvas || document.hidden) return false;
  const panel = canvas.closest('.page-panel');
  if (panel && panel.classList.contains('hidden')) return false;
  const details = canvas.closest('details');
  if (details && !details.open) return false;
  return true;
}

function relSeriesStamp(seriesList) {
  let count = 0;
  let sum = 0;
  (seriesList || []).forEach(series => {
    (series.points || []).forEach(point => {
      count += 1;
      sum += Number(point.y) || 0;
    });
  });
  return count + ':' + sum.toFixed(3);
}

function relDecimate(points, plotWidth) {
  if (typeof fxLow !== 'function' || !fxLow() || points.length <= plotWidth * 2) return points;
  const stride = Math.ceil(points.length / (plotWidth * 2));
  return points.filter((_, index) => index % stride === 0 || index === points.length - 1);
}

function relDrawSeries(canvasId, seriesList, xTitle, yTitle, cvBars, force) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || typeof setupCanvasHiDPI !== 'function' || !relCanvasVisible(canvas)) return;
  const { ctx, w, h } = setupCanvasHiDPI(canvas);
  const low = typeof fxLow === 'function' && fxLow();
  const stamp = [
    w, h, low ? 'L' : 'H',
    relSeriesStamp(seriesList),
    (cvBars || []).map(b => b.cv).join(',')
  ].join('|');
  if (!force && canvas._stamp === stamp) return;
  canvas._stamp = stamp;
  ctx.clearRect(0, 0, w, h);
  const padL = 48, padR = 40, padT = 8, padB = 32;
  const plotWidth = w - padL - padR;
  const plotHeight = h - padT - padB;
  if (plotWidth <= 10 || plotHeight <= 10) return;

  let xs = [], ys = [];
  seriesList.forEach(s => {
    s.points.forEach(p => { xs.push(p.x); ys.push(p.y); });
  });
  const cvVals = (cvBars || []).map(b => b.cv).filter(v => v != null && Number.isFinite(v));
  if (!xs.length && !cvVals.length) return;
  const minX = xs.length ? Math.min.apply(null, xs) : 0;
  const maxX = xs.length ? Math.max.apply(null, xs) : 1;
  const minY = xs.length ? Math.min(0, Math.min.apply(null, ys)) : 0;
  const maxY = xs.length ? Math.max.apply(null, ys) : 1;
  const xRange = (maxX - minX) || 1;
  const yRange = (maxY - minY) || 1;
  const maxCv = cvVals.length ? Math.max(5, Math.max.apply(null, cvVals) * 1.15) : 20;
  const theme = plotTheme();
  const labelFont = '10px ' + theme.font;

  ctx.strokeStyle = theme.axis;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, padT);
  ctx.lineTo(padL, h - padB);
  ctx.lineTo(w - padR, h - padB);
  ctx.lineTo(w - padR, padT);
  ctx.stroke();

  ctx.strokeStyle = theme.grid;
  ctx.lineWidth = 0.5;
  for (let i = 1; i <= 4; i++) {
    const y = padT + (i * plotHeight / 5);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
  }

  ctx.fillStyle = theme.label;
  ctx.font = labelFont;
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const val = maxY - (yRange * i / 4);
    const y = padT + (i * plotHeight / 4);
    ctx.fillText(val.toFixed(1), padL - 6, y + 3);
  }
  ctx.textAlign = 'left';
  ctx.fillStyle = 'rgb(140,128,115)';
  for (let i = 0; i <= 4; i++) {
    const val = maxCv - (maxCv * i / 4);
    const y = padT + (i * plotHeight / 4);
    ctx.fillText(val.toFixed(0), w - padR + 6, y + 3);
  }
  ctx.save();
  ctx.translate(12, padT + plotHeight / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.textAlign = 'center';
  ctx.fillStyle = theme.title;
  ctx.fillText(yTitle, 0, 0);
  ctx.restore();
  ctx.save();
  ctx.translate(w - 8, padT + plotHeight / 2);
  ctx.rotate(Math.PI / 2);
  ctx.textAlign = 'center';
  ctx.fillStyle = 'rgb(140,128,115)';
  ctx.fillText('CV (%)', 0, 0);
  ctx.restore();

  ctx.textAlign = 'center';
  ctx.fillStyle = theme.label;
  ctx.font = labelFont;
  for (let i = 0; i <= 4; i++) {
    const xv = minX + xRange * i / 4;
    const x = padL + (i / 4) * plotWidth;
    ctx.fillText(xv.toFixed(0), x, h - padB + 13);
  }
  ctx.fillStyle = theme.title;
  ctx.fillText(xTitle, padL + plotWidth / 2, h - 4);

  function xOf(px) { return padL + ((px - minX) / xRange) * plotWidth; }
  function yPct(py) { return h - padB - ((py - minY) / yRange) * plotHeight; }
  function yCv(cv) { return h - padB - (cv / maxCv) * plotHeight; }

  const nBars = (cvBars || []).length;
  if (nBars) {
    const span = plotWidth / Math.max(nBars * 1.6, 4);
    const barW = Math.max(6, Math.min(18, span));
    cvBars.forEach(b => {
      if (b.cv == null || !Number.isFinite(b.cv)) return;
      const x = xOf(b.x);
      const y0 = h - padB;
      const y1 = yCv(b.cv);
      ctx.fillStyle = 'rgba(140, 128, 115, 0.28)';
      ctx.fillRect(x - barW / 2, y1, barW, y0 - y1);
    });
  }

  seriesList.forEach(s => {
    if (s.points.length < 1) return;
    const pts = relDecimate(s.points, plotWidth);
    const low = typeof fxLow === 'function' && fxLow();
    ctx.strokeStyle = s.color;
    ctx.lineWidth = low ? Math.min(s.width || 2, 1.75) : (s.width || 2);
    ctx.lineJoin = 'round';
    if (s.dash) ctx.setLineDash(s.dash); else ctx.setLineDash([]);
    if (!low && !s.dash && pts.length > 1 && typeof cachedPlotGradient === 'function') {
      ctx.globalAlpha = 0.12;
      ctx.fillStyle = cachedPlotGradient(canvas, ctx, s.color, padT, h - padB);
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = xOf(p.x);
        const y = yPct(p.y);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.lineTo(xOf(pts[pts.length - 1].x), h - padB);
      ctx.lineTo(xOf(pts[0].x), h - padB);
      ctx.closePath();
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.shadowColor = s.color;
      ctx.shadowBlur = 8;
    }
    ctx.beginPath();
    pts.forEach((p, i) => {
      const x = xOf(p.x);
      const y = yPct(p.y);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.shadowBlur = 0;
    ctx.setLineDash([]);
  });
}

const CALIB_DECAY_COLORS = [
  '#c45c26', '#c48a26', '#7a9b2e', '#2e8f6a',
  '#2e7a9b', '#3d5cad', '#6b4ca0', '#a03d7a', '#c45c26'
];

function relDrawXyPlot(canvasId, seriesList, xTitle, yTitle, force) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || typeof setupCanvasHiDPI !== 'function' || !relCanvasVisible(canvas)) return;
  const { ctx, w, h } = setupCanvasHiDPI(canvas);
  const low = typeof fxLow === 'function' && fxLow();
  const stamp = [w, h, low ? 'L' : 'H', relSeriesStamp(seriesList)].join('|');
  if (!force && canvas._stamp === stamp) return;
  canvas._stamp = stamp;
  ctx.clearRect(0, 0, w, h);
  const padL = 44, padR = 10, padT = 10, padB = 32;
  const plotWidth = w - padL - padR;
  const plotHeight = h - padT - padB;
  if (plotWidth <= 10 || plotHeight <= 10) return;

  let xs = [], ys = [];
  seriesList.forEach(s => {
    (s.points || []).forEach(p => { xs.push(p.x); ys.push(p.y); });
  });
  if (!xs.length) return;
  const minX = 0;
  const maxX = Math.max.apply(null, xs);
  const minY = 0;
  const maxY = Math.max.apply(null, ys) * 1.08;
  const xRange = maxX - minX || 1;
  const yRange = maxY - minY || 1;
  const theme = typeof plotTheme === 'function' ? plotTheme() : { axis: '#888', grid: '#ddd', label: '#666', title: '#777', font: 'sans-serif' };
  const labelFont = '10px ' + (theme.font || 'sans-serif');

  ctx.strokeStyle = theme.axis;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, padT);
  ctx.lineTo(padL, h - padB);
  ctx.lineTo(w - padR, h - padB);
  ctx.stroke();

  ctx.strokeStyle = theme.grid;
  ctx.lineWidth = 0.5;
  for (let i = 1; i <= 4; i++) {
    const y = padT + (i * plotHeight / 5);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
  }

  ctx.fillStyle = theme.label;
  ctx.font = labelFont;
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const val = maxY - (yRange * i / 4);
    const y = padT + (i * plotHeight / 4);
    ctx.fillText(val.toFixed(2), padL - 4, y + 3);
  }
  ctx.textAlign = 'center';
  for (let i = 0; i <= 4; i++) {
    const xv = minX + xRange * i / 4;
    const x = padL + (i / 4) * plotWidth;
    ctx.fillText(xv.toFixed(0), x, h - padB + 13);
  }
  ctx.fillStyle = theme.title;
  ctx.fillText(xTitle, padL + plotWidth / 2, h - 4);
  ctx.save();
  ctx.translate(11, padT + plotHeight / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.fillText(yTitle, 0, 0);
  ctx.restore();

  function xOf(px) { return padL + ((px - minX) / xRange) * plotWidth; }
  function yOf(py) { return h - padB - ((py - minY) / yRange) * plotHeight; }

  seriesList.forEach(s => {
    const pts = s.points || [];
    if (s.line && pts.length > 1) {
      const linePts = relDecimate(pts, plotWidth);
      const low = typeof fxLow === 'function' && fxLow();
      ctx.strokeStyle = s.color;
      ctx.lineWidth = low ? Math.min(s.width || 1.5, 1.75) : (s.width || 1.5);
      ctx.setLineDash(s.dash || []);
      if (!low && !(s.dash && s.dash.length)) {
        ctx.shadowColor = s.color;
        ctx.shadowBlur = 8;
      }
      ctx.beginPath();
      linePts.forEach((p, i) => {
        const x = xOf(p.x), y = yOf(p.y);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.setLineDash([]);
    }
    if (s.markers) {
      ctx.fillStyle = s.color;
      pts.forEach(p => {
        ctx.beginPath();
        ctx.arc(xOf(p.x), yOf(p.y), s.markerR || 2.4, 0, Math.PI * 2);
        ctx.fill();
      });
    }
  });
}

function relDrawCalibrationPlots(force) {
  const data = typeof CALIBRATION_DATA !== 'undefined' ? CALIBRATION_DATA : null;
  if (!data) return;

  const stdPoints = [];
  data.standards.forEach(row => {
    row.od.forEach(od => stdPoints.push({ x: row.conc, y: od }));
  });
  const xMax = 20;
  const fitLine = [
    { x: 0, y: 0 },
    { x: xMax, y: data.slope * xMax }
  ];
  relDrawXyPlot('calib-std-plot', [
    { color: 'rgb(200, 90, 40)', points: stdPoints, markers: true, markerR: 2.6 },
    { color: 'rgb(35, 32, 28)', points: fitLine, line: true, width: 1.6 }
  ], 'C (µg/mL)', 'OD (AU)', force);

  const k = data.decayK;
  const times = data.timesMin;
  const decaySeries = [];
  data.decay.forEach((row, i) => {
    const color = CALIB_DECAY_COLORS[i % CALIB_DECAY_COLORS.length];
    const measured = times.map((t, j) => ({ x: t, y: row.a[j] }));
    const a0 = row.a[0];
    const model = times.map(t => ({ x: t, y: a0 * (1 - k * Math.sqrt(t)) }));
    decaySeries.push({ color: color, points: measured, markers: true, markerR: 2.1 });
    decaySeries.push({ color: color, points: model, line: true, width: 1.2, dash: [4, 3] });
  });
  relDrawXyPlot('calib-decay-plot', decaySeries, 'Time on plate (min)', 'OD (AU)', force);
}

function relSeriesFromPoints(points) {
  const series = [0, 1, 2, 3].map(i => ({
    color: CH_COLORS[i],
    width: 2,
    points: points.filter(p => p.channel === i + 1)
      .sort((a, b) => a.t_min - b.t_min)
      .map(p => ({ x: p.t_min, y: p.pct_release }))
  }));
  const ns = Array.from(new Set(points.map(p => p.sample_index))).sort((a, b) => a - b);
  const avg = [];
  const cvBars = [];
  ns.forEach(n => {
    const subset = points.filter(p => p.sample_index === n);
    if (!subset.length) return;
    const vals = subset.map(p => p.pct_release);
    const tMean = mean(subset.map(p => p.t_min));
    const st = relStatsFromVals(vals);
    avg.push({ x: tMean, y: mean(vals) });
    if (st.cv != null && Number.isFinite(st.cv)) cvBars.push({ x: tMean, cv: st.cv });
  });
  series.push({ color: 'rgb(35,32,28)', width: 2, dash: [5, 4], points: avg });
  return { series, cvBars };
}

function relDrawReleasePlot(force) {
  const packed = relSeriesFromPoints(relPoints);
  relDrawSeries('release-plot', packed.series, 'Time (min)', '% release', packed.cvBars, force);
  relDrawCalibrationPlots(force);
}

function relRefreshUi() {
  relUpdateTReadDisplay();
  relRenderQc();
  relRenderTable();
  relDrawReleasePlot();
  relSyncOdIndexField();
}

function relAddOd() {
  const setup = relReadSetup();
  if (setup.volumes.some(v => !(v > 0))) {
    const st = document.getElementById('relSaveStatus');
    if (st) st.textContent = 'Enter a receptor volume > 0 for each channel.';
    return;
  }
  const channel = parseInt(document.getElementById('relOdChannel').value, 10);
  const sampleIndex = parseInt(document.getElementById('relOdIndex').value, 10);
  const odRaw = parseFloat(document.getElementById('relOdValue').value);
  if (!Number.isFinite(odRaw)) {
    const st = document.getElementById('relSaveStatus');
    if (st) st.textContent = 'Enter an OD value.';
    return;
  }
  const live = (window.HTDA && HTDA.lastLiveSensors && HTDA.lastLiveSensors[channel - 1]) || null;
  const point = relComputePoint(setup, channel, sampleIndex, odRaw, live);
  relPoints = relPoints.filter(p => !(p.channel === channel && p.sample_index === sampleIndex));
  relPoints.push(point);
  relRecomputeAll();
  document.getElementById('relOdValue').value = '';
  relRefreshUi();
}

function relDownloadCsv() {
  const header = [
    'channel', 'sample_index', 't_min', 'elapsed_min', 'od_raw', 'od_blank',
    'od_decay', 'od_corrected', 'concentration_ug_ml', 'cumulative_mass_ug',
    'pct_release', 'flow_q_plus', 'flow_q_minus', 'temperature_c'
  ];
  const rows = relPoints.slice().sort((a, b) => a.sample_index - b.sample_index || a.channel - b.channel)
    .map(p => header.map(k => (p[k] == null ? '' : p[k])).join(','));
  const blob = new Blob([header.join(',') + '\n' + rows.join('\n')], { type: 'text/csv' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'htda_release.csv';
  a.click();
  URL.revokeObjectURL(a.href);
}

async function relSaveExperiment() {
  const status = document.getElementById('relSaveStatus');
  const setup = relReadSetup();
  if (!relPoints.length) {
    if (status) status.textContent = 'Add at least one OD reading first.';
    return;
  }
  const ns = Array.from(new Set(relPoints.map(p => p.sample_index)));
  const stats = ns.map(n => Object.assign({ sample_index: n }, relStatsAtIndex(n)));
  const payload = {
    name: (document.getElementById('relExpName').value || '').trim(),
    setup,
    constants: {
      SAMPLE_VOLUME_ML,
      DONOR_DOSE_UG,
      STANDARD_CURVE_SLOPE,
      DECAY_K,
      PHASE_OFFSET_MIN,
      t_read_min: relTRead(setup.interval),
      blank_model: 'decay reconstruct, then t0 blank'
    },
    points: relPoints,
    stats,
    run_qc: lastRunQc,
    created_at: Date.now()
  };
  try {
    const r = await fetch('/api/experiments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const j = await r.json();
    if (status) status.textContent = j.ok ? ('Saved ' + j.id) : ('Save failed: ' + (j.error || r.status));
    if (j.ok) relLoadHistory();
  } catch (e) {
    if (status) status.textContent = 'Save failed: ' + e;
  }
}

function relQcHtml(qc) {
  if (!qc || !qc.ok || !qc.channels) return 'QC: unavailable';
  return qc.channels.map(c =>
    'CH' + c.idx + '  Q+ ' + relFmt(c.q_plus, 2) + ' / Q- ' + relFmt(c.q_minus, 2) +
    ' mL/min  T ' + relFmt(c.temp_mean_c, 2) + ' C'
  ).join('\n');
}

function relRenderHistoryList() {
  const list = document.getElementById('historyList');
  if (!list) return;
  if (!historyItems.length) {
    list.innerHTML = '<p class="sidebar-hint">No saved experiments yet.</p>';
    return;
  }
  list.innerHTML = historyItems.map(e => {
    const d = new Date(e.created_at);
    const label = (e.name ? e.name + ' -- ' : '') + d.toLocaleString();
    const active = e.id === selectedHistoryId ? ' active' : '';
    return '<button type="button" class="history-item' + active + '" data-id="' + e.id + '">' +
      '<div class="hist-date">' + label + '</div></button>';
  }).join('');
}

function relSelectedExperiment() {
  return historyItems.find(e => e.id === selectedHistoryId) || null;
}

function relDrawHistoryPlot(force) {
  const exp = relSelectedExperiment();
  const packed = exp && exp.points ? relSeriesFromPoints(exp.points) : { series: [], cvBars: [] };
  relDrawSeries('history-plot', packed.series, 'Time (min)', '% release', packed.cvBars, force);
}

function relShowHistoryDetail() {
  const meta = document.getElementById('historyDetailMeta');
  const del = document.getElementById('btnHistDelete');
  const exp = relSelectedExperiment();
  if (!exp) {
    if (meta) meta.textContent = 'Select an experiment';
    if (del) del.style.display = 'none';
    relDrawHistoryPlot();
    return;
  }
  if (del) del.style.display = 'block';
  const d = new Date(exp.created_at);
  if (meta) meta.textContent = ((exp.name ? exp.name + '\n' : '') + d.toLocaleString() + '\n' + relQcHtml(exp.run_qc));
  relDrawHistoryPlot();
}

async function relLoadHistory() {
  try {
    const r = await fetch('/api/experiments', { cache: 'no-store' });
    const j = await r.json();
    historyItems = Array.isArray(j) ? j : [];
  } catch (e) {
    historyItems = [];
  }
  relRenderHistoryList();
  relShowHistoryDetail();
}

async function relDeleteSelected() {
  if (!selectedHistoryId) return;
  if (!confirm('Delete this saved experiment?')) return;
  try {
    await fetch('/api/experiments/' + encodeURIComponent(selectedHistoryId), { method: 'DELETE' });
  } catch (e) {}
  selectedHistoryId = null;
  await relLoadHistory();
}

HTDA.drawReleasePlot = relDrawReleasePlot;
HTDA.drawHistoryPlot = relDrawHistoryPlot;
HTDA.refreshHistory = relLoadHistory;
HTDA.loadLastRunQc = async function() {
  const box = document.getElementById('runQcBox');
  if (box) box.textContent = 'Loading last-run QC from recorded CSV...';
  try {
    const r = await fetch('/api/last_run_qc', { cache: 'no-store' });
    lastRunQc = await r.json();
  } catch (e) {
    lastRunQc = { ok: false, error: String(e), channels: [] };
  }
  relRenderQc();
};

function relBuildLegends() {
  const html = CH_LABELS.map((lab, i) =>
    '<span><span class="sw" style="background:' + CH_COLORS[i] + '"></span>' + lab + '</span>'
  ).join('') +
    '<span><span class="sw" style="background:#232018"></span>Mean</span>' +
    '<span><span class="sw" style="background:rgba(140,128,115,0.55)"></span>CV %</span>';
  const a = document.getElementById('rel-legend');
  const b = document.getElementById('hist-legend');
  if (a) a.innerHTML = html;
  if (b) b.innerHTML = html;
}

document.getElementById('btnAddOd') && document.getElementById('btnAddOd').addEventListener('click', relAddOd);
document.getElementById('btnParsePlate') && document.getElementById('btnParsePlate').addEventListener('click', relImportPlate);
document.getElementById('relPlatePaste') && document.getElementById('relPlatePaste').addEventListener('paste', () => {
  setTimeout(relImportPlate, 0);
});
document.getElementById('btnRelCsv') && document.getElementById('btnRelCsv').addEventListener('click', relDownloadCsv);
document.getElementById('btnRelSave') && document.getElementById('btnRelSave').addEventListener('click', relSaveExperiment);
document.getElementById('relOdChannel') && document.getElementById('relOdChannel').addEventListener('change', relSyncOdIndexField);
['relBlank1','relBlank2','relBlank3','relBlank4','relVol1','relVol2','relVol3','relVol4','relInterval'].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener('change', () => { relRecomputeAll(); relRefreshUi(); });
});
document.getElementById('historyList') && document.getElementById('historyList').addEventListener('click', (e) => {
  const item = e.target.closest('.history-item');
  if (!item) return;
  selectedHistoryId = item.dataset.id;
  relRenderHistoryList();
  relShowHistoryDetail();
});
document.getElementById('btnHistDelete') && document.getElementById('btnHistDelete').addEventListener('click', relDeleteSelected);

relBuildLegends();
relRefreshUi();
document.querySelectorAll('details.calib-details').forEach(details => {
  details.addEventListener('toggle', () => {
    if (!details.open) return;
    details.querySelectorAll('canvas').forEach(canvas => { canvas._cssW = 0; canvas._stamp = ''; });
    requestAnimationFrame(() => relDrawCalibrationPlots(true));
  });
});
