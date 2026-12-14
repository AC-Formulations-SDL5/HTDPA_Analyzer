(function () {
  const OT_ROWS = [
    ['10', '11', ''],
    ['7', '8', '9'],
    ['4', '5', '6'],
    ['1', '2', '3']
  ];
  const POLL_OPEN_MS = 1000;
  const POLL_HIDDEN_MS = 3000;
  const PLAN_DEBOUNCE_MS = 200;
  const DEFAULT_PLATE_SLOTS = ['3'];
  const DEFAULT_TIPRACK_SLOTS = ['2'];
  const DEFAULT_FIXED_SLOTS = new Set(['1', '4', '6', '7']);
  const DEFAULT_PLATE_CANDIDATES = new Set(['3', '5', '8', '9', '10', '11']);
  const DEFAULT_TIPRACK_CANDIDATES = new Set(['2', '5', '8', '9', '10', '11']);

  const $ = (id) => document.getElementById(id);

  function fixedSlots() {
    const fromPlan = plan && Array.isArray(plan.fixed_slots) ? plan.fixed_slots : null;
    return fromPlan ? new Set(fromPlan.map(String)) : DEFAULT_FIXED_SLOTS;
  }

  function plateCandidates() {
    const fromPlan = plan && Array.isArray(plan.plate_candidate_slots) ? plan.plate_candidate_slots : null;
    return fromPlan ? new Set(fromPlan.map(String)) : DEFAULT_PLATE_CANDIDATES;
  }

  function tiprackCandidates() {
    const fromPlan = plan && Array.isArray(plan.tiprack_candidate_slots) ? plan.tiprack_candidate_slots : null;
    return fromPlan ? new Set(fromPlan.map(String)) : DEFAULT_TIPRACK_CANDIDATES;
  }

  let robot = {
    connected: false,
    reachable: false,
    labware_calibrated: false,
    setup_confirmed: false,
    can_play: false,
    last_command: '—'
  };
  let plan = null;
  let live = { active: false };
  let fieldsSeeded = false;
  let inflight = false;
  let planToken = 0;
  let planTimer = null;
  let pollTimer = null;
  let hostDirty = false;
  let sendFit = false;
  let tests = [];
  let commandError = '';
  let plateSlots = DEFAULT_PLATE_SLOTS.slice();
  let tiprackSlots = DEFAULT_TIPRACK_SLOTS.slice();
  let dragKind = null;

  function currentRun() {
    const payload = {
      equilibration_min: numVal('otEquilibration', 5),
      interval_min: numVal('otInterval', 12),
      n_samples: numVal('otNSamples', 12),
      sample_ul: numVal('otSampleUl', 250),
      media_ul: numVal('otMediaUl', 250),
      reuse_tips: !!( $('otReuseTips') && $('otReuseTips').checked ),
      plate_slots: plateSlots.slice(),
      tiprack_slots: tiprackSlots.slice()
    };
    const fitRaw = ($('otFitHours') && $('otFitHours').value) || '';
    if (sendFit && fitRaw !== '') payload.fit_hours = parseFloat(fitRaw);
    return payload;
  }

  function numVal(id, fallback) {
    const raw = parseFloat(($(id) && $(id).value) || '');
    return Number.isFinite(raw) ? raw : fallback;
  }

  function fmtMin(value) {
    if (value == null || !Number.isFinite(Number(value))) return '—';
    const n = Number(value);
    const hours = Math.floor(n / 60);
    const minutes = n - hours * 60;
    if (hours <= 0) return minutes.toFixed(minutes % 1 ? 1 : 0) + ' min';
    const minPart = minutes.toFixed(minutes % 1 ? 1 : 0);
    return hours + ' h ' + minPart + ' min';
  }

  function applyTopbar(body) {
    const connected = !!body.connected;
    const reachable = connected && body.reachable !== false;
    const liveState = body.live || {};
    const phase = String(liveState.status || '').toLowerCase();
    const dot = $('otLinkDot');
    const text = $('otLinkText');
    if (dot) {
      dot.classList.toggle('stopped', !(connected && reachable));
    }
    if (text) text.className = (connected && reachable) ? 'is-on' : 'is-off';
    if (text) {
      if (!connected) {
        text.textContent = 'OT Disconnected';
      } else if (!reachable) {
        text.textContent = 'OT Unreachable';
      } else if (liveState.active) {
        const phases = {
          uploading: 'OT Uploading',
          analyzing: 'OT Analysing',
          paused: 'OT Paused',
          finishing: 'OT Finishing',
          'stop-requested': 'OT Stopping'
        };
        text.textContent = liveState.error ? 'OT Status Delayed' : (phases[phase] || 'OT Running');
      } else {
        text.textContent = 'OT Connected';
      }
      const pill = text.parentElement;
      if (pill) {
        if (!connected) {
          pill.title = 'Opentrons OT-2: Disconnected';
        } else if (!reachable) {
          pill.title = 'Opentrons OT-2: Unreachable (' + (body.error || 'Connection timed out') + ')';
        } else if (liveState.active) {
          if (liveState.error) {
            pill.title = 'Run status refresh failed. Last reported phase: ' + (phases[phase] || 'OT Running') + '.';
          } else {
            pill.title = 'Robot run is ' + (phase || 'active') + '.';
          }
        } else {
          pill.title = 'Opentrons OT-2: Connected and idle';
        }
      }
    }
  }

  function paintRobot(body) {
    robot = body;
    applyTopbar(body);
    const connected = !!body.connected;
    const reachable = connected && body.reachable !== false;
    const liveState = body.live || {};
    const liveActive = !!liveState.active;
    const link = $('otRobotLinkV');
    const dot = $('otRobotLinkDot');
    const labelEl = $('otRobotLinkLabel');
    const label = body.link || (connected ? (reachable ? 'Connected' : 'Unreachable') : 'Disconnected');
    if (link) link.className = 'v ' + (reachable ? 'go' : 'red');
    if (dot) dot.className = 'reader-dot' + (reachable ? ' ok' : '');
    if (labelEl) labelEl.textContent = label;
    const last = $('otLastV');
    if (last) {
      last.textContent = commandError || body.error || body.last_command || '—';
      last.className = 'v ' + (commandError || body.error ? 'red' : 'gray');
    }
    const currentHost = (($('otHost') && $('otHost').value) || '').trim();
    const hostMatches = currentHost === (body.host || '').trim();
    const canEditHost = !inflight && (!connected || !reachable || !liveActive);
    if ($('otHost')) $('otHost').disabled = !canEditHost;
    if (!hostDirty && $('otHost') && body.host != null) {
      $('otHost').value = body.host || '';
    }
    const hostVal = (($('otHost') && $('otHost').value) || '').trim();
    const hasHost = hostVal.length > 0;
    if ($('btnOtConnect')) {
      // Soft reconnect always allowed when host is set (clears local run claim).
      $('btnOtConnect').disabled = inflight || !hasHost || (connected && reachable && hostMatches && !hostDirty);
    }
    if ($('btnOtDisconnect')) {
      // Soft disconnect releases the dashboard claim even while a run is active.
      $('btnOtDisconnect').disabled = inflight || !connected;
    }
    if ($('otCalibrated') && document.activeElement !== $('otCalibrated')) {
      $('otCalibrated').checked = !!body.labware_calibrated;
    }
  }

  function syncSlotsFromPlan(nextPlan) {
    if (!nextPlan || !nextPlan.run) return;
    if (Array.isArray(nextPlan.run.plate_slots)) {
      const next = nextPlan.run.plate_slots.map(String);
      if (JSON.stringify(next) !== JSON.stringify(plateSlots)) plateSlots = next;
    }
    if (Array.isArray(nextPlan.run.tiprack_slots)) {
      const nextTips = nextPlan.run.tiprack_slots.map(String);
      if (JSON.stringify(nextTips) !== JSON.stringify(tiprackSlots)) tiprackSlots = nextTips;
    }
  }

  function paintPlan(nextPlan, fromFit) {
    plan = nextPlan;
    if (!plan) return;
    if (plan.ok && plan.run) {
      syncSlotsFromPlan(plan);
      const run = plan.run;
      if (!fieldsSeeded) {
        if ($('otEquilibration')) $('otEquilibration').value = run.equilibration_min;
        if ($('otInterval')) $('otInterval').value = run.interval_min;
        if ($('otNSamples')) $('otNSamples').value = run.n_samples;
        if ($('otSampleUl')) $('otSampleUl').value = run.sample_ul;
        if ($('otMediaUl')) $('otMediaUl').value = run.media_ul;
        if ($('otReuseTips')) $('otReuseTips').checked = !!run.reuse_tips;
        fieldsSeeded = true;
      } else if (fromFit && $('otNSamples') && document.activeElement !== $('otNSamples')) {
        $('otNSamples').value = run.n_samples;
      }
    } else if (plan.run) {
      syncSlotsFromPlan(plan);
    }
    const delay = $('otDelayV');
    const wall = $('otWallV');
    const wells = $('otWellsV');
    const tips = $('otTipsV');
    const plates = $('otPlatesV');
    const capacity = $('otCapacityV');
    if (delay) delay.textContent = plan.ok ? fmtMin(plan.delay_min) : '—';
    if (wall) wall.textContent = plan.ok ? fmtMin(plan.wall_clock_min) : '—';
    if (wells) {
      wells.textContent = plan.ok
        ? (plan.well_count + ' (' + plan.n_samples + ' × 6)')
        : '—';
    }
    if (tips) {
      const count = Number(plan.tip_count) || 0;
      tips.textContent = count > 0 ? (count + ' (6 media + ' + (count - 6) + ' sample)') : '—';
    }
    const racksEl = $('otTipRacksV');
    if (racksEl) {
      const needed = plan.tip_racks_required != null ? Number(plan.tip_racks_required) : 0;
      const placedRacks = tiprackSlots.length;
      if (needed > 0) {
        racksEl.textContent = needed + ' needed / ' + placedRacks + ' placed';
        racksEl.className = 'v ' + (placedRacks >= needed ? 'go' : 'red');
      } else {
        racksEl.textContent = '—';
        racksEl.className = 'v';
      }
    }
    const required = plan.plates_required != null ? plan.plates_required : 0;
    const placed = plan.plates_placed != null ? plan.plates_placed : plateSlots.length;
    const tipRequired = plan.tip_racks_required != null ? plan.tip_racks_required : 1;
    const tipPlaced = plan.tip_racks_placed != null ? plan.tip_racks_placed : tiprackSlots.length;
    const maxSamples = plan.max_samples != null ? plan.max_samples : placed * 12;
    if (plates) plates.textContent = required + ' needed / ' + placed + ' placed';
    if (capacity) capacity.textContent = maxSamples ? (maxSamples + ' samples') : '—';
    if ($('otNSamples') && maxSamples > 0) $('otNSamples').max = String(maxSamples);
    const need = $('otPlateNeed');
    if (need) {
      const parts = [];
      if (placed < required) {
        parts.push('Need ' + required + ' microplate(s); ' + placed + ' placed');
      } else if (required > 0) {
        parts.push(required + ' microplate(s) placed (capacity ' + maxSamples + ' samples)');
      }
      if (tipPlaced < tipRequired) {
        parts.push('need ' + tipRequired + ' tip rack(s); ' + tipPlaced + ' placed');
      } else if (tipRequired > 0) {
        parts.push(tipPlaced + ' tip rack(s) placed');
      }
      need.textContent = parts.length ? (parts.join('; ') + '.') : 'Place plates and tip racks to match the schedule.';
    }
    const hint = $('otPlanHint');
    if (hint) {
      if (plan.ok) {
        const notes = (plan.notes || []).join(' ');
        hint.textContent = notes || 'Six channels fill rows A–F; media vials A1–B2 refill channels 1–6.';
      } else {
        hint.textContent = 'Fix the schedule, plate, and tip-rack layout before confirming the deck.';
      }
    }
    const errBox = $('otPlanErrors');
    if (errBox) {
      const errors = plan.ok ? [] : (plan.errors || []);
      errBox.hidden = errors.length === 0;
      errBox.innerHTML = errors.map((err) => '<li>' + escapeHtml(err) + '</li>').join('');
    }
    paintDeck(plan);
    paintTimeline(plan, live);
  }

  function occupiedSlots(nextPlan) {
    const bySlot = {};
    ((nextPlan && nextPlan.deck) || []).forEach((item) => {
      bySlot[String(item.slot)] = item;
    });
    // Keep local placements visible even while the plan is invalid
    plateSlots.forEach((slot, index) => {
      if (!bySlot[slot] || bySlot[slot].role !== 'plate') {
        bySlot[slot] = {
          slot: slot,
          label: plateSlots.length > 1 ? ('Plate ' + (index + 1)) : 'Plate',
          load_name: 'greiner_96_wellplate_382ul',
          role: 'plate',
          extra: false
        };
      }
    });
    tiprackSlots.forEach((slot, index) => {
      if (!bySlot[slot] || bySlot[slot].role !== 'tiprack') {
        bySlot[slot] = {
          slot: slot,
          label: tiprackSlots.length > 1 ? ('Tips ' + (index + 1)) : 'Tips',
          load_name: 'opentrons_96_tiprack_300ul',
          role: 'tiprack',
          extra: false
        };
      }
    });
    return bySlot;
  }

  function slotOpenFor(kind, slot, bySlot) {
    slot = String(slot);
    if (fixedSlots().has(slot)) return false;
    if (kind === 'plate') {
      if (!plateCandidates().has(slot)) return false;
      if (tiprackSlots.indexOf(slot) >= 0) return false;
      if (plateSlots.indexOf(slot) >= 0) return false;
      if (bySlot[slot] && bySlot[slot].role !== 'plate') return false;
      return true;
    }
    if (kind === 'tiprack') {
      if (!tiprackCandidates().has(slot)) return false;
      if (plateSlots.indexOf(slot) >= 0) return false;
      if (tiprackSlots.indexOf(slot) >= 0) return false;
      if (bySlot[slot] && bySlot[slot].role !== 'tiprack') return false;
      return true;
    }
    return false;
  }

  function paintDeck(nextPlan) {
    const deckEl = $('otDeck');
    if (!deckEl) return;
    const bySlot = occupiedSlots(nextPlan);
    let html = '';
    OT_ROWS.forEach((row) => {
      row.forEach((slot) => {
        if (!slot) {
          html += '<div class="ot-slot blank"></div>';
          return;
        }
        const item = bySlot[slot];
        const isPlate = !!(item && item.role === 'plate');
        const isTiprack = !!(item && item.role === 'tiprack');
        const openPlate = slotOpenFor('plate', slot, bySlot);
        const openTip = slotOpenFor('tiprack', slot, bySlot);
        const open = openPlate || openTip;
        let klass = '';
        if (item) klass = item.extra ? ' extra' : ' needed';
        if (open) klass += ' open';
        let label = '';
        if (item) label = escapeHtml(item.label);
        else if (openPlate && openTip) label = 'Drop here';
        else if (openPlate) label = 'Drop plate';
        else if (openTip) label = 'Drop tips';
        let remove = '';
        if (isPlate) {
          remove = '<button type="button" class="ot-slot-remove" data-ot-remove-plate="' + slot + '" title="Remove microplate" aria-label="Remove microplate from slot ' + slot + '">×</button>';
        } else if (isTiprack) {
          remove = '<button type="button" class="ot-slot-remove" data-ot-remove-tiprack="' + slot + '" title="Remove tip rack" aria-label="Remove tip rack from slot ' + slot + '">×</button>';
        }
        const dropKinds = [];
        if (openPlate) dropKinds.push('plate');
        if (openTip) dropKinds.push('tiprack');
        html += '<div class="ot-slot' + klass + '" data-ot-slot="' + slot + '"' +
          (dropKinds.length ? ' data-ot-drop="' + dropKinds.join(' ') + '"' : '') + '>' +
          remove +
          '<span class="ot-slot-num">' + slot + '</span>' +
          '<span class="ot-slot-label">' + label + '</span></div>';
      });
    });
    deckEl.innerHTML = html;
    const list = $('otLoadList');
    if (list) {
      const items = Object.keys(bySlot).sort((a, b) => Number(a) - Number(b)).map((slot) => bySlot[slot]);
      list.innerHTML = items.map((item) => (
        '<li class="' + (item.extra ? 'extra' : '') + '">Slot ' + escapeHtml(item.slot) + ' — ' + escapeHtml(item.label) + (item.extra ? ' (extra)' : '') + '</li>'
      )).join('');
    }
    const hint = $('otDeckHint');
    if (hint && nextPlan) {
      const required = nextPlan.plates_required || 0;
      const placed = plateSlots.length;
      const tipRequired = nextPlan.tip_racks_required || 1;
      const tipPlaced = tiprackSlots.length;
      if (placed < required) {
        hint.textContent = 'Add ' + (required - placed) + ' more microplate(s). Drag from the chip above onto a dashed open slot.';
      } else if (tipPlaced < tipRequired) {
        hint.textContent = 'Add ' + (tipRequired - tipPlaced) + ' more tip rack(s). Drag from the tip-rack chip onto a dashed open slot.';
      } else if (nextPlan.ok) {
        hint.textContent = 'Confirm this layout after the robot is connected. Changing plates or tip racks clears confirmation.';
      } else {
        hint.textContent = 'Drag a microplate or tip rack onto an open slot. Fixed labware cannot be moved. Remove with ×.';
      }
    }
  }

  function addPlateSlot(slot) {
    // Deck edits during Confirm/Play would be overwritten by that command's reply.
    if (inflight || (live && live.active)) return;
    slot = String(slot);
    if (!slotOpenFor('plate', slot, occupiedSlots(plan))) return;
    plateSlots.push(slot);
    schedulePlan();
  }

  function removePlateSlot(slot) {
    // Deck edits during Confirm/Play would be overwritten by that command's reply.
    if (inflight || (live && live.active)) return;
    slot = String(slot);
    const next = plateSlots.filter((item) => item !== slot);
    if (next.length === plateSlots.length) return;
    plateSlots = next;
    schedulePlan();
  }

  function addTiprackSlot(slot) {
    // Deck edits during Confirm/Play would be overwritten by that command's reply.
    if (inflight || (live && live.active)) return;
    slot = String(slot);
    if (!slotOpenFor('tiprack', slot, occupiedSlots(plan))) return;
    tiprackSlots.push(slot);
    schedulePlan();
  }

  function removeTiprackSlot(slot) {
    // Deck edits during Confirm/Play would be overwritten by that command's reply.
    if (inflight || (live && live.active)) return;
    slot = String(slot);
    const next = tiprackSlots.filter((item) => item !== slot);
    if (next.length === tiprackSlots.length) return;
    tiprackSlots = next;
    schedulePlan();
  }

  function paintTimeline(nextPlan, liveState) {
    const list = $('otTimeline');
    if (!list) return;
    const steps = (liveState && liveState.active) ? (liveState.procedure || []) : ((nextPlan && nextPlan.timeline) || []);
    const index = (liveState && liveState.active) ? (liveState.procedure_index || 0) : -1;
    if (!steps.length) {
      list.innerHTML = '<li>' + escapeHtml((liveState && liveState.active) ?
        ((liveState.status || 'Starting') + ': ' + (liveState.step_comment || 'Waiting for the robot')) :
        'Plan a schedule to see the sampling timeline.') + '</li>';
      return;
    }
    list.innerHTML = steps.map((step, i) => (
      '<li class="' + (i === index ? 'active' : '') + '">' + escapeHtml(step.label || '') + '</li>'
    )).join('');
    // Scroll only inside the timeline list. scrollIntoView() would also scroll the
    // window on every poll and pin the page to the Run card during a live run.
    const active = list.querySelector('.active');
    if (active && list.clientHeight > 0) {
      const box = list.getBoundingClientRect();
      const item = active.getBoundingClientRect();
      if (item.top < box.top) list.scrollTop -= box.top - item.top;
      else if (item.bottom > box.bottom) list.scrollTop += item.bottom - box.bottom;
    }
  }

  function paintButtons() {
    const connected = !!robot.connected;
    const confirmed = !!robot.setup_confirmed;
    const reachable = connected && robot.reachable !== false;
    const liveState = live || {};
    const status = liveState.status || '';
    const running = !!liveState.active && (status === 'running' || status === 'finishing' || status === 'stop-requested');
    const paused = status === 'paused';
    const launching = !!liveState.active && (status === 'uploading' || status === 'analyzing');
    const active = !!liveState.active;
    document.querySelectorAll('[data-ot-test]').forEach((button) => {
      button.disabled = inflight || !connected || !reachable || active;
    });
    if ($('otTestVolume')) $('otTestVolume').disabled = inflight || active;
    if ($('otCalibrated')) $('otCalibrated').disabled = inflight || (reachable && active);
    if ($('btnOtDisconnect')) $('btnOtDisconnect').disabled = inflight || !connected;
    if ($('otPlateChip')) $('otPlateChip').disabled = inflight || active;
    if ($('otTipChip')) $('otTipChip').disabled = inflight || active;
    if ($('btnOtConfirmSetup')) {
      $('btnOtConfirmSetup').disabled = inflight || active || !connected || !reachable || !plan || !plan.ok;
    }
    const setup = $('otSetupStatus');
    if (setup) {
      if (confirmed) setup.textContent = 'Setup confirmed for this deck.';
      else if (!connected) setup.textContent = 'Connect to the robot, then confirm this layout.';
      else if (!reachable) setup.textContent = 'Robot is unreachable. Reconnect before confirming layout.';
      else if (plan && plan.ok) setup.textContent = 'Confirm this layout with the robot.';
      else setup.textContent = 'Fix the schedule, plate, and tip-rack layout before confirming the deck.';
    }
    if ($('btnOtPlay')) $('btnOtPlay').disabled = inflight || !robot.can_play || !reachable;
    const playHint = $('otPlayHint');
    if (playHint) playHint.textContent = playBlocker(connected, reachable, confirmed, active);
    if ($('btnOtPause')) $('btnOtPause').disabled = inflight || !running || !reachable;
    if ($('btnOtResume')) $('btnOtResume').disabled = inflight || !paused || !reachable;
    if ($('btnOtStop')) $('btnOtStop').disabled = inflight || !(running || paused || launching);
  }

  // First thing still stopping Play, in the order the operator has to fix them.
  function playBlocker(connected, reachable, confirmed, active) {
    if (active) return 'A robot run is in progress.';
    if (!connected) return 'Play is locked: connect to the robot.';
    if (!reachable) return 'Play is locked: the robot is unreachable.';
    const needed = plan && plan.tip_racks_required != null ? Number(plan.tip_racks_required) : 0;
    if (needed > tiprackSlots.length) {
      const missing = needed - tiprackSlots.length;
      return 'Play is locked: this run needs ' + needed + ' tip rack' + (needed === 1 ? '' : 's') +
        '. Place ' + missing + ' more on the deck, then confirm setup.';
    }
    if (!plan || !plan.ok) return 'Play is locked: fix the schedule and deck errors above.';
    if (!robot.labware_calibrated) return 'Play is locked: turn on Calibrated after accepting labware offsets.';
    if (!confirmed) return 'Play is locked: confirm setup for this deck (' + needed + ' tip rack' + (needed === 1 ? '' : 's') + ').';
    return 'Ready. Start circulation on Home first, then press Play.';
  }

  function applySnapshot(body) {
    if (!body) return;
    live = body.live || { active: false };
    paintRobot(body);
    paintTests(body.tests);
    if (live.test_id && !commandError && $('otTestStatus')) {
      const test = tests.find((item) => item.id === live.test_id);
      $('otTestStatus').textContent = (test ? test.label : 'Test') + ': ' + (live.status || 'Starting') +
        (live.error ? '. ' + live.error : (live.step_comment ? '. ' + live.step_comment : ''));
      $('otTestStatus').classList.toggle('ot-test-error', !!live.error || live.status === 'failed');
    }
    if (body.plan) paintPlan(body.plan);
    else paintButtons();
    paintTimeline(plan, live);
    paintButtons();
  }

  function testVolume() {
    const field = $('otTestVolume');
    return field ? Number(field.value) : 100;
  }

  function updateDownloads() {
    document.querySelectorAll('[data-ot-download]').forEach((link) => {
      link.href = '/api/otentrons/tests/protocol?test_id=' + encodeURIComponent(link.dataset.otDownload) +
        '&volume_ul=' + encodeURIComponent(testVolume());
    });
  }

  function paintTests(catalog) {
    const list = $('otTestList');
    if (!list || !Array.isArray(catalog)) return;
    if (JSON.stringify(tests) === JSON.stringify(catalog)) return;
    tests = catalog;
    list.innerHTML = tests.map((test) => '<div class="ot-test-row">' +
      '<button type="button" class="btn btn-export" data-ot-test="' + escapeHtml(test.id) + '" disabled>' + escapeHtml(test.label) + '</button>' +
      '<p>' + escapeHtml(test.preparation) + '</p>' +
      '<a class="ot-test-download" data-ot-download="' + escapeHtml(test.id) + '" download title="Download ' + escapeHtml(test.label) + ' protocol">Download</a></div>').join('');
    updateDownloads();
  }

  async function launchTest(testId) {
    const test = tests.find((item) => item.id === testId);
    if (!test || inflight || live.active || !robot.connected || !robot.reachable) return;
    if ($('otTestVolume') && !$('otTestVolume').reportValidity()) return;
    const volume = testVolume();
    const message = test.label + '\n\nFull test deck: resin blocks 1 and 4, tip rack 2, plate 3, lid holder 6, reservoir 7, lid attachment rack 11. Left p300; right p1000. Clear unused slots, including any extra tip rack in slot 5.\n\n' +
      test.preparation + '\n\nWater transfer: ' + volume + ' uL (liquid tests only).\n\nStay at the robot. Resume inspection pauses from the Run panel. Stop is not an emergency stop. After any interruption, check lid, attachment, tips, and liquid positions before restarting.\n\nLaunch this test?';
    if (!window.confirm(message)) return;
    const status = $('otTestStatus');
    status.textContent = 'Uploading ' + test.label + '...';
    status.classList.remove('ot-test-error');
    const result = await postOt('/api/otentrons/tests/run', {
      test_id: testId, volume_ul: volume, setup_acknowledged: true
    });
    if (commandError || !result) {
      status.textContent = commandError || 'Test launch failed.';
      status.classList.add('ot-test-error');
    }
  }

  let pulling = null;

  function pullOtentrons() {
    // One status request at a time: each one health-checks the robot (up to 2 s),
    // so an unguarded 1 s interval stacks requests and starves other browser fetches.
    if (pulling) return pulling;
    pulling = (async () => {
      try {
        const response = await fetch('/api/otentrons', { cache: 'no-store' });
        if (!response.ok) return;
        applySnapshot(await response.json());
      } catch (e) { /* keep last snapshot */ }
    })().finally(() => { pulling = null; });
    return pulling;
  }

  async function postOt(path, payload) {
    if (inflight) return null;
    inflight = true;
    commandError = '';
    paintButtons();
    if ($('btnOtConnect')) $('btnOtConnect').disabled = true;
    if ($('btnOtDisconnect')) $('btnOtDisconnect').disabled = true;
    let body = null;
    try {
      const response = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload || {})
      });
      body = await response.json();
      if (body && body.ok === false && body.errors) paintPlan(body);
      else if (body && body.connected !== undefined) applySnapshot(body);
      if (!response.ok && body && body.error) {
        commandError = body.error;
        const last = $('otLastV');
        if (last) {
          last.textContent = body.error;
          last.className = 'v red';
        }
      }
    } catch (e) {
      commandError = 'Command failed. Check robot state before retrying.';
      const last = $('otLastV');
      if (last) {
          last.textContent = commandError;
        last.className = 'v red';
      }
    } finally {
      inflight = false;
      await pullOtentrons();
    }
    return body;
  }

  async function refreshPlan() {
    const token = ++planToken;
    try {
      const response = await fetch('/api/otentrons/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentRun())
      });
      const body = await response.json();
      if (token !== planToken) return;
      const usedFit = sendFit;
      sendFit = false;
      paintPlan(body, usedFit);
      robot.setup_confirmed = !!body.setup_confirmed;
      paintButtons();
    } catch (e) { /* keep last plan */ }
  }

  function schedulePlan() {
    clearTimeout(planTimer);
    planTimer = setTimeout(refreshPlan, PLAN_DEBOUNCE_MS);
  }

  function schedulePoll() {
    if (pollTimer) clearInterval(pollTimer);
    const ms = (window.HTDA && HTDA.currentTab === 'otentrons') ? POLL_OPEN_MS : POLL_HIDDEN_MS;
    pollTimer = setInterval(pullOtentrons, ms);
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function dropTargetFor(kind, el) {
    const slot = el && el.closest ? el.closest('[data-ot-drop]') : null;
    if (!slot) return null;
    const kinds = String(slot.getAttribute('data-ot-drop') || '').split(/\s+/).filter(Boolean);
    return kinds.indexOf(kind) >= 0 ? slot : null;
  }

  function onClick(e) {
    const removePlate = e.target.closest('[data-ot-remove-plate]');
    if (removePlate) {
      e.preventDefault();
      removePlateSlot(removePlate.dataset.otRemovePlate);
      return;
    }
    const removeTip = e.target.closest('[data-ot-remove-tiprack]');
    if (removeTip) {
      e.preventDefault();
      removeTiprackSlot(removeTip.dataset.otRemoveTiprack);
      return;
    }
    const testButton = e.target.closest('[data-ot-test]');
    if (testButton && !testButton.disabled) {
      launchTest(testButton.dataset.otTest);
      return;
    }
    if (e.target.closest('#btnOtConnect')) {
      hostDirty = false;
      postOt('/api/otentrons/connect', { robot_host: ($('otHost') && $('otHost').value) || '' });
      return;
    }
    if (e.target.closest('#btnOtDisconnect')) {
      postOt('/api/otentrons/disconnect', {});
      return;
    }
    if (e.target.closest('#btnOtConfirmSetup')) {
      postOt('/api/otentrons/setup', currentRun());
      return;
    }
    if (e.target.closest('#btnOtPlay')) {
      postOt('/api/otentrons/play', currentRun());
      return;
    }
    if (e.target.closest('#btnOtPause')) {
      postOt('/api/otentrons/pause', {});
      return;
    }
    if (e.target.closest('#btnOtResume')) {
      postOt('/api/otentrons/resume', {});
      return;
    }
    if (e.target.closest('#btnOtStop')) {
      postOt('/api/otentrons/stop', {});
    }
  }

  function onDragStart(e) {
    const plateChip = e.target.closest('#otPlateChip');
    const tipChip = e.target.closest('#otTipChip');
    if (!plateChip && !tipChip) return;
    dragKind = tipChip ? 'tiprack' : 'plate';
    if (e.dataTransfer) {
      e.dataTransfer.setData('text/plain', dragKind);
      e.dataTransfer.effectAllowed = 'copy';
    }
  }

  function onDragEnd() {
    dragKind = null;
    document.querySelectorAll('.ot-slot.drop-target').forEach((el) => el.classList.remove('drop-target'));
  }

  function onDragOver(e) {
    if (!dragKind) return;
    const slot = dropTargetFor(dragKind, e.target);
    if (!slot) return;
    e.preventDefault();
    slot.classList.add('drop-target');
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
  }

  function onDragLeave(e) {
    const slot = e.target.closest('[data-ot-drop]');
    if (slot) slot.classList.remove('drop-target');
  }

  function onDrop(e) {
    if (!dragKind) return;
    const slot = dropTargetFor(dragKind, e.target);
    if (!slot) return;
    e.preventDefault();
    slot.classList.remove('drop-target');
    if (dragKind === 'tiprack') addTiprackSlot(slot.dataset.otSlot);
    else addPlateSlot(slot.dataset.otSlot);
    dragKind = null;
  }

  document.addEventListener('click', onClick);
  document.addEventListener('dragstart', onDragStart);
  document.addEventListener('dragend', onDragEnd);
  document.addEventListener('dragover', onDragOver);
  document.addEventListener('dragleave', onDragLeave);
  document.addEventListener('drop', onDrop);
  if ($('otTestVolume')) $('otTestVolume').addEventListener('input', updateDownloads);

  ['otEquilibration', 'otInterval', 'otNSamples', 'otSampleUl', 'otMediaUl'].forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener('input', schedulePlan);
    el.addEventListener('change', schedulePlan);
  });
  if ($('otFitHours')) {
    const onFit = () => { sendFit = true; schedulePlan(); };
    $('otFitHours').addEventListener('input', onFit);
    $('otFitHours').addEventListener('change', onFit);
  }
  if ($('otReuseTips')) $('otReuseTips').addEventListener('change', schedulePlan);
  if ($('otHost')) {
    const onHostInput = () => {
      hostDirty = true;
      const val = (($('otHost') && $('otHost').value) || '').trim();
      const hasHost = val.length > 0;
      const hostMatches = val === (robot.host || '').trim();
      const reachable = !!robot.connected && robot.reachable !== false;
      if ($('btnOtConnect')) {
        $('btnOtConnect').disabled = inflight || !hasHost || (robot.connected && reachable && hostMatches);
      }
    };
    $('otHost').addEventListener('input', onHostInput);
    $('otHost').addEventListener('change', onHostInput);
  }
  if ($('otCalibrated')) {
    $('otCalibrated').addEventListener('change', () => {
      postOt('/api/otentrons/settings', { labware_calibrated: $('otCalibrated').checked });
    });
  }

  const originalSwitch = window.HTDA && HTDA.switchTab;
  if (typeof originalSwitch === 'function') {
    HTDA.switchTab = function (name) {
      originalSwitch(name);
      schedulePoll();
    };
  }

  paintDeck({
    deck: [],
    plates_required: 1,
    plates_placed: plateSlots.length,
    tip_racks_required: 1,
    tip_racks_placed: tiprackSlots.length
  });
  schedulePoll();
  pullOtentrons().then(refreshPlan);
})();
