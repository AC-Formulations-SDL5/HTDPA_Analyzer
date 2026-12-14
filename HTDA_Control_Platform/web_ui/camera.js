(function () {
  window.HTDA = window.HTDA || {};
  const POLL_MS = 5000;
  const QUALITIES = ['low', 'medium', 'high'];
  const LOCAL_HOLD_MS = 2000;
  const APPLY_HOLD_MS = 400;
  const ERROR_HOLD_MS = 2000;
  const PI_UPDATE_MSG = 'Update stream.py on the Pi, then restart htda-cam. Live view still works.';
  const $ = (id) => document.getElementById(id);

  let live = false;
  let heldOff = false;
  let quality = 'low';
  let sharedRevision = -1;
  let sharedInstance = '';
  let sharedRunning = false;
  let sharedIntentKnown = false;
  let activeFeed = 'A';
  let liveTimer = null;
  let qualityRestartTimer = null;
  let pollTimer = null;
  let pollAbort = null;
  let lastLocalChange = 0;
  let applyingRemote = false;
  let busy = false;
  let qualityBusy = false;
  let queued = null;

  function storeGet(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function storeSet(key, value) {
    try { localStorage.setItem(key, value); } catch (e) {}
  }

  function feed(which) {
    return $(which === 'B' ? 'cameraImgB' : 'cameraImgA');
  }

  function streamUrl() {
    return '/camera?q=' + encodeURIComponent(quality) + '&t=' + Date.now();
  }

  function applyQuality(next) {
    const q = QUALITIES.indexOf(next) >= 0 ? next : 'low';
    if (q === quality) return;
    quality = q;
    document.querySelectorAll('#cameraQualitySeg [data-cam-quality]').forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-cam-quality') === q);
    });
    if (live && sharedRunning) {
      qualityBusy = true;
      setModalBusy(true);
      showOverlay('Applying quality…', true);
      stopStream('Applying shared quality…');
      qualityRestartTimer = setTimeout(function () {
        qualityRestartTimer = null;
        if (sharedRunning && !document.hidden && !heldOff && HTDA.currentTab === 'camera' && !live) {
          startStream();
        }
      }, 350);
    }
  }

  function applyIntent(intent) {
    if (!intent || typeof intent !== 'object') return;
    const instance = String(intent.instance || '');
    if (instance && instance !== sharedInstance) {
      sharedInstance = instance;
      sharedRevision = -1;
      heldOff = false;
    }
    const revision = Number(intent.revision);
    if (!Number.isFinite(revision) || revision < sharedRevision) return;
    const isNewRevision = !sharedIntentKnown || revision > sharedRevision;
    const wasRunning = sharedRunning;
    sharedRevision = revision;
    sharedIntentKnown = true;
    sharedRunning = !!intent.running;
    applyQuality(intent.quality);
    if (!sharedRunning) {
      if (qualityRestartTimer) {
        clearTimeout(qualityRestartTimer);
        qualityRestartTimer = null;
      }
      heldOff = true;
      if (live) stopStream('Livestream stopped on all devices.');
    } else {
      if (isNewRevision && !wasRunning) heldOff = false;
      if (HTDA.currentTab === 'camera' && !document.hidden && !heldOff && !live && !qualityRestartTimer) startStream();
    }
    const show = $('btnCameraShow');
    const stop = $('btnCameraStop');
    if (show) show.disabled = live;
    if (stop) stop.disabled = !sharedRunning && !live;
  }

  async function sendSessionCommand(action, nextQuality) {
    const payload = { action };
    if (nextQuality) payload.quality = nextQuality;
    try {
      const response = await fetch('/camera/session', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        cache: 'no-store',
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok || body.ok === false) {
        throw new Error(body.error || ('HTTP ' + response.status));
      }
      applyIntent(body.intent);
    } catch (e) {
      setHint('Could not update shared livestream: ' + (e.message || 'dashboard unreachable'));
    }
  }

  function setViewLabel(text, cls) {
    const el = $('cameraViewV');
    if (!el) return;
    el.textContent = text;
    el.className = cls || 'v gray';
  }

  function setSharedLabel(running, viewers) {
    const el = $('cameraSharedV');
    if (!el) return;
    const n = Number(viewers) || 0;
    if (running || n > 0) {
      el.textContent = n === 1 ? 'Live · 1 viewing' : 'Live · ' + n + ' viewing';
      el.className = 'v go';
      return;
    }
    el.textContent = 'Idle';
    el.className = 'v gray';
  }

  function setLink(ok, error) {
    const wrap = $('cameraLinkV');
    const label = $('cameraLinkLabel');
    const dot = $('cameraLinkDot');
    const text = ok ? 'Reachable' : (error || 'Not reachable');
    if (label) label.textContent = text;
    if (wrap) wrap.className = ok ? 'v go' : 'v red';
    if (dot) {
      dot.className = 'reader-dot' + (ok ? ' ok' : ' bad');
    }
  }

  function setHint(text) {
    const hint = $('cameraHint');
    if (hint && text) hint.textContent = text;
  }

  function abortFeed(img) {
    if (!img) return;
    img.onload = null;
    img.onerror = null;
    img.removeAttribute('src');
    try { img.src = ''; } catch (e) {}
    img.hidden = true;
  }

  function showOverlay(text, spinning) {
    const ov = $('cameraBusy');
    const msg = $('cameraBusyText');
    const spin = $('cameraBusySpin');
    if (msg) msg.textContent = text || 'Applying…';
    if (spin) spin.hidden = spinning === false;
    if (ov) ov.hidden = false;
  }

  function hideOverlay() {
    const ov = $('cameraBusy');
    if (ov) ov.hidden = true;
  }

  function setModalBusy(on) {
    const modal = $('cameraSettingsModal');
    if (modal) modal.classList.toggle('cam-busy', !!on);
  }

  function showBusy(text) {
    setModalBusy(true);
    if (live) {
      showOverlay(text, true);
      return;
    }
    hideOverlay();
    setSettingsHint(text + ' Applies on next Show if the camera is idle.');
  }

  function clearBusyChrome() {
    if (busy || qualityBusy) return;
    hideOverlay();
    setModalBusy(false);
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function markLive() {
    if (liveTimer) {
      clearTimeout(liveTimer);
      liveTimer = null;
    }
    live = true;
    setViewLabel('Live', 'v go');
    qualityBusy = false;
    clearBusyChrome();
  }

  function stopStream(message) {
    if (liveTimer) {
      clearTimeout(liveTimer);
      liveTimer = null;
    }
    qualityBusy = false;
    if (!busy) {
      hideOverlay();
      setModalBusy(false);
    }
    abortFeed(feed('A'));
    abortFeed(feed('B'));
    const ph = $('cameraPlaceholder');
    const show = $('btnCameraShow');
    const stop = $('btnCameraStop');
    if (ph) {
      ph.hidden = false;
      ph.textContent = message || 'Not streaming';
    }
    if (show) show.disabled = false;
    if (stop) stop.disabled = !sharedRunning;
    live = false;
    setViewLabel('Stopped', 'v gray');
  }

  function startStream() {
    heldOff = false;
    const incomingWhich = live ? (activeFeed === 'A' ? 'B' : 'A') : activeFeed;
    const incoming = feed(incomingWhich);
    const otherWhich = incomingWhich === 'A' ? 'B' : 'A';
    const other = feed(otherWhich);
    const ph = $('cameraPlaceholder');
    const show = $('btnCameraShow');
    const stop = $('btnCameraStop');
    if (!incoming) return;
    if (ph) ph.hidden = true;
    if (other) abortFeed(other);
    incoming.hidden = false;
    incoming.onload = function () {
      activeFeed = incomingWhich;
      if (show) show.disabled = true;
      if (stop) stop.disabled = false;
      markLive();
    };
    incoming.onerror = function () {
      abortFeed(incoming);
      stopStream('Could not reach the camera. Plug the Pi into this PC, or stop a live view on another browser.');
    };
    incoming.src = streamUrl();
    live = true;
    if (show) show.disabled = true;
    if (stop) stop.disabled = false;
    setViewLabel('Starting…', 'v gray');
    if (liveTimer) clearTimeout(liveTimer);
    liveTimer = setTimeout(function () {
      liveTimer = null;
      if (!incoming.hidden && incoming.getAttribute('src')) {
        activeFeed = incomingWhich;
        markLive();
      }
    }, 1500);
  }

  function setSeg(selector, attr, value) {
    document.querySelectorAll(selector).forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute(attr) === String(value));
    });
  }

  function flickerFromValues(values) {
    if (!values || Number(values.AeFlickerMode) === 0) return 'off';
    const period = Number(values.AeFlickerPeriod);
    return period >= 18000 ? '50' : '60';
  }

  function applyValuesToForm(values) {
    if (!values || typeof values !== 'object') return;
    applyingRemote = true;
    const ev = $('camEv');
    const bright = $('camBright');
    const contrast = $('camContrast');
    const sat = $('camSat');
    const sharp = $('camSharp');
    if (ev && values.ExposureValue != null) ev.value = String(values.ExposureValue);
    if (bright && values.Brightness != null) bright.value = String(values.Brightness);
    if (contrast && values.Contrast != null) contrast.value = String(values.Contrast);
    if (sat && values.Saturation != null) sat.value = String(values.Saturation);
    if (sharp && values.Sharpness != null) sharp.value = String(values.Sharpness);
    updateSliderLabels();
    if (values.AfMode != null) setSeg('#cameraAfSeg [data-cam-af]', 'data-cam-af', Number(values.AfMode) === 2 ? 2 : 0);
    if (values.AwbMode != null) setSeg('#cameraAwbSeg [data-cam-awb]', 'data-cam-awb', values.AwbMode);
    setSeg('#cameraFlickerSeg [data-cam-flicker]', 'data-cam-flicker', flickerFromValues(values));
    applyingRemote = false;
  }

  function updateSliderLabels() {
    const map = [
      ['camEv', 'camEvVal', (v) => Number(v).toFixed(1)],
      ['camBright', 'camBrightVal', (v) => Number(v).toFixed(2)],
      ['camContrast', 'camContrastVal', (v) => Number(v).toFixed(2)],
      ['camSat', 'camSatVal', (v) => Number(v).toFixed(2)],
      ['camSharp', 'camSharpVal', (v) => Number(v).toFixed(2)],
    ];
    map.forEach(([inputId, labelId, fmt]) => {
      const input = $(inputId);
      const label = $(labelId);
      if (input && label) label.textContent = fmt(input.value);
    });
  }

  function setSettingsHint(text) {
    const hint = $('cameraSettingsHint');
    if (hint && text) hint.textContent = text;
  }

  async function runJob(job) {
    busy = true;
    showBusy(job.label);
    lastLocalChange = Date.now();
    try {
      const r = await fetch(job.url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: job.body,
        cache: 'no-store',
      });
      const body = await r.json().catch(() => ({}));
      if (r.status === 404) {
        setSettingsHint(PI_UPDATE_MSG);
        if (live) {
          showOverlay(PI_UPDATE_MSG, false);
          await sleep(ERROR_HOLD_MS);
        }
        return;
      }
      if (!r.ok || body.ok === false) {
        const err = body.error || 'Could not apply camera setting.';
        setSettingsHint(err);
        if (live) {
          showOverlay(err, false);
          await sleep(ERROR_HOLD_MS);
        }
        return;
      }
      if (body.values) applyValuesToForm(body.values);
      setSettingsHint(live ? 'Setting applied.' : 'Saved. Applies on next Show.');
      if (live && job.settle !== false) await sleep(APPLY_HOLD_MS);
    } catch (e) {
      const err = 'Could not reach the camera.';
      setSettingsHint(err);
      if (live) {
        showOverlay(err, false);
        await sleep(ERROR_HOLD_MS);
      }
    } finally {
      busy = false;
      if (queued) {
        const next = queued;
        queued = null;
        await runJob(next);
        return;
      }
      clearBusyChrome();
    }
  }

  function enqueueJob(job) {
    if (busy) {
      queued = job;
      return;
    }
    runJob(job);
  }

  function enqueueControls(payload, label) {
    enqueueJob({
      url: '/camera/controls',
      body: JSON.stringify(payload),
      label: label || 'Applying…',
      settle: true,
    });
  }

  function openCamSettings() {
    const modal = $('cameraSettingsModal');
    if (modal) modal.classList.add('open');
  }

  function closeCamSettings() {
    const modal = $('cameraSettingsModal');
    if (modal) modal.classList.remove('open');
  }

  async function pullStatus() {
    if (HTDA.currentTab !== 'camera') return;
    if (pollAbort) pollAbort.abort();
    pollAbort = new AbortController();
    try {
      const r = await fetch('/camera/status', { signal: pollAbort.signal, cache: 'no-store' });
      const body = await r.json();
      applyIntent(body.intent);
      setLink(!!body.ok, body.error);
      setSharedLabel(!!body.running, body.viewers);
      if (body.values && Date.now() - lastLocalChange > LOCAL_HOLD_MS) {
        applyValuesToForm(body.values);
      }
    } catch (e) {
      if (e && e.name === 'AbortError') return;
      setLink(false, 'Not reachable');
      setSharedLabel(false, 0);
    }
  }

  function schedulePoll() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (HTDA.currentTab !== 'camera') {
      if (pollAbort) pollAbort.abort();
      return;
    }
    pullStatus();
    pollTimer = setInterval(pullStatus, POLL_MS);
  }

  HTDA.stopLivestream = function () {
    if (live) stopStream();
  };

  const showBtn = $('btnCameraShow');
  const stopBtn = $('btnCameraStop');
  if (showBtn) showBtn.addEventListener('click', function () {
    heldOff = false;
    sendSessionCommand('show');
    if (HTDA.currentTab === 'camera' && !document.hidden && !live) {
      startStream();
    }
  });
  if (stopBtn) stopBtn.addEventListener('click', function () {
    heldOff = true;
    sendSessionCommand('stop');
    stopStream('Livestream stopped on all devices.');
  });

  document.querySelectorAll('#cameraQualitySeg [data-cam-quality]').forEach((btn) => {
    btn.addEventListener('click', function () {
      sendSessionCommand('quality', btn.getAttribute('data-cam-quality'));
    });
  });

  const settingsBtn = $('btnCameraSettings');
  if (settingsBtn) settingsBtn.addEventListener('click', openCamSettings);
  const closeBtn = $('btnCloseCameraSettings');
  if (closeBtn) closeBtn.addEventListener('click', closeCamSettings);
  const settingsModal = $('cameraSettingsModal');
  if (settingsModal) {
    settingsModal.addEventListener('click', function (e) {
      if (e.target === settingsModal) closeCamSettings();
    });
  }
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    const modal = $('cameraSettingsModal');
    if (modal && modal.classList.contains('open')) {
      e.stopPropagation();
      closeCamSettings();
    }
  }, true);

  document.querySelectorAll('#cameraAfSeg [data-cam-af]').forEach((btn) => {
    btn.addEventListener('click', function () {
      if (applyingRemote) return;
      const mode = Number(btn.getAttribute('data-cam-af'));
      setSeg('#cameraAfSeg [data-cam-af]', 'data-cam-af', mode);
      enqueueControls({ AfMode: mode }, 'Applying focus…');
    });
  });
  document.querySelectorAll('#cameraAwbSeg [data-cam-awb]').forEach((btn) => {
    btn.addEventListener('click', function () {
      if (applyingRemote) return;
      const mode = Number(btn.getAttribute('data-cam-awb'));
      setSeg('#cameraAwbSeg [data-cam-awb]', 'data-cam-awb', mode);
      enqueueControls({ AwbEnable: true, AwbMode: mode }, 'Applying white balance…');
    });
  });
  document.querySelectorAll('#cameraFlickerSeg [data-cam-flicker]').forEach((btn) => {
    btn.addEventListener('click', function () {
      if (applyingRemote) return;
      const which = btn.getAttribute('data-cam-flicker');
      setSeg('#cameraFlickerSeg [data-cam-flicker]', 'data-cam-flicker', which);
      if (which === 'off') {
        enqueueControls({ AeFlickerMode: 0 }, 'Applying flicker…');
        return;
      }
      enqueueControls({
        AeFlickerMode: 1,
        AeFlickerPeriod: which === '50' ? 20000 : 16666,
      }, 'Applying flicker…');
    });
  });

  const sliderBindings = [
    ['camEv', 'ExposureValue'],
    ['camBright', 'Brightness'],
    ['camContrast', 'Contrast'],
    ['camSat', 'Saturation'],
    ['camSharp', 'Sharpness'],
  ];
  sliderBindings.forEach(([id, key]) => {
    const el = $(id);
    if (!el) return;
    function commitSlider() {
      if (applyingRemote) return;
      const value = Number(el.value);
      if (el.dataset.camSent === String(value)) return;
      el.dataset.camSent = String(value);
      const payload = {};
      payload[key] = value;
      enqueueControls(payload, 'Applying…');
    }
    el.addEventListener('input', function () {
      updateSliderLabels();
    });
    el.addEventListener('change', commitSlider);
    el.addEventListener('pointerup', commitSlider);
  });

  const refocusBtn = $('btnCameraRefocus');
  if (refocusBtn) {
    refocusBtn.addEventListener('click', function () {
      if (applyingRemote) return;
      setSeg('#cameraAfSeg [data-cam-af]', 'data-cam-af', 0);
      enqueueJob({
        url: '/camera/refocus',
        body: '{}',
        label: 'Refocusing…',
        settle: false,
      });
    });
  }

  window.addEventListener('pagehide', function () { stopStream(); });
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      stopStream();
      return;
    }
    if (HTDA.currentTab === 'camera') {
      heldOff = false;
      pullStatus();
    }
  });

  const originalSwitch = window.HTDA && HTDA.switchTab;
  if (typeof originalSwitch === 'function') {
    HTDA.switchTab = function (name) {
      originalSwitch(name);
      storeSet('htda.tab', name);
      schedulePoll();
    };
  }

  document.querySelectorAll('#cameraQualitySeg [data-cam-quality]').forEach((btn) => {
    btn.classList.toggle('active', btn.getAttribute('data-cam-quality') === quality);
  });
  updateSliderLabels();
  stopStream();
  const savedTab = storeGet('htda.tab');
  if (savedTab && savedTab !== HTDA.currentTab && typeof HTDA.switchTab === 'function') {
    HTDA.switchTab(savedTab);
  } else if (HTDA.currentTab === 'camera') {
    schedulePoll();
  }
})();
