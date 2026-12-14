"""Plan an HTDA sampling run for the OT-2.

Two 2x3 resin blocks (slots 1 and 4). Samples come from the six left-column
wells, back-to-front on slot 4 then slot 1. Each Greiner plate stores one
time-point column in rows A-F (G/H unused). Additional plates are placed by the
operator on free deck slots; capacity is 12 time points per plate.
"""

import math

CHANNELS = 6
COLS_PER_PLATE = 12
PIPETTE_MIN_UL = 30.0
PIPETTE_MAX_UL = 300.0
TIPS_PER_RACK = 96
REUSE_TIPS_AFTER = 12
CYCLE_WORK_MIN = 2.5

DEFAULT_EQUILIBRATION_MIN = 5.0
DEFAULT_INTERVAL_MIN = 12.0
DEFAULT_N_SAMPLES = 12
DEFAULT_SAMPLE_UL = 250.0
DEFAULT_MEDIA_UL = 250.0
DEFAULT_REUSE_TIPS = True
DEFAULT_PLATE_SLOTS = ["3"]
DEFAULT_TIPRACK_SLOTS = ["2"]

SLOT_APPARATUS_BACK = "4"
SLOT_APPARATUS_FRONT = "1"
SLOT_LID_HOLDER = "6"
SLOT_MEDIA = "7"

# Slots that never accept operator-placed plates or tip racks
FIXED_SLOTS = {
    SLOT_APPARATUS_FRONT,
    SLOT_APPARATUS_BACK,
    SLOT_LID_HOLDER,
    SLOT_MEDIA,
}

# Candidate slots for operator-placed collection plates
PLATE_CANDIDATE_SLOTS = ("3", "5", "8", "9", "10", "11")
# Candidate slots for operator-placed 300 uL tip racks (may overlap plate candidates)
TIPRACK_CANDIDATE_SLOTS = ("2", "5", "8", "9", "10", "11")
MAX_TIPRACKS = 4

LOAD_APPARATUS = "htda_new_resin_block_2x3"
LOAD_TIPRACK = "opentrons_96_tiprack_300ul"
LOAD_PLATE = "greiner_96_wellplate_382ul"
LOAD_MEDIA = "calab_8_tuberack_20000ul"

PLATE_ROWS = ("A", "B", "C", "D", "E", "F")

# Channel order: top (slot 4 back) -> bottom (slot 1 front), left column only
CHANNEL_SOURCES = (
    (SLOT_APPARATUS_BACK, "A1"),
    (SLOT_APPARATUS_BACK, "B1"),
    (SLOT_APPARATUS_BACK, "C1"),
    (SLOT_APPARATUS_FRONT, "A1"),
    (SLOT_APPARATUS_FRONT, "B1"),
    (SLOT_APPARATUS_FRONT, "C1"),
)

APPARATUS_WELLS = tuple(well for _slot, well in CHANNEL_SOURCES)
# Six media vials on the CALAB rack in slot 7: channel 1→A1 … channel 6→B2
MEDIA_WELLS = ("A1", "A2", "A3", "A4", "B1", "B2")
CHANNEL_MEDIA = tuple(
    {"channel": index + 1, "well": well}
    for index, well in enumerate(MEDIA_WELLS)
)

TIP_RACK_WELLS = tuple(row + str(col) for col in range(1, 13) for row in "ABCDEFGH")  # A1, B1 … H12


def tips_required(n_samples, reuse_tips):
    """Tips the run picks up: six dedicated media tips plus one sample tip per channel per point.

    Media tip n only ever touches media vial n and resin-block channel n, so it is
    returned and reused every cycle. With reuse on, time point k + 12 reuses the
    sample tips of time point k (same channel).
    """
    if n_samples < 1:
        return 0
    sample_points = min(n_samples, REUSE_TIPS_AFTER) if reuse_tips else n_samples
    return CHANNELS + CHANNELS * sample_points


def tip_racks_for(n_samples, reuse_tips):
    tips = tips_required(n_samples, reuse_tips)
    return max(1, int(math.ceil(float(tips) / float(TIPS_PER_RACK))))


def tip_map(n_samples, reuse_tips, tiprack_slots):
    """Exact tip for every pick-up, as (slot, well). The protocol uses these verbatim.

    Tips are numbered across the placed racks in Opentrons order (A1, B1 … H12, then
    the next rack). Tips 0–5 are the media tips; sample tips follow.
    """
    slots = [str(slot) for slot in tiprack_slots]

    def tip(index):
        return [slots[index // TIPS_PER_RACK], TIP_RACK_WELLS[index % TIPS_PER_RACK]]

    media = [tip(channel) for channel in range(CHANNELS)]
    sample = []
    for point in range(n_samples):
        block = point % REUSE_TIPS_AFTER if reuse_tips else point
        sample.append([tip(CHANNELS + block * CHANNELS + channel) for channel in range(CHANNELS)])
    return {"media": media, "sample": sample}


class PlanError(ValueError):
    """Raised when a run cannot be compiled."""

    def __init__(self, errors):
        self.errors = list(errors) if not isinstance(errors, str) else [errors]
        super().__init__("; ".join(self.errors))


def _base_deck(plate_slots=None, tiprack_slots=None, tip_racks_required=1):
    """Fixed labware plus operator-placed plates and tip racks."""
    plate_slots = list(plate_slots or [])
    tiprack_slots = list(tiprack_slots or [])
    deck = [
        _deck_item(SLOT_APPARATUS_BACK, "Resin block (back)", LOAD_APPARATUS, role="apparatus"),
        _deck_item(SLOT_APPARATUS_FRONT, "Resin block (front)", LOAD_APPARATUS, role="apparatus"),
        _deck_item(SLOT_LID_HOLDER, "Lid holder", LOAD_PLATE, role="lid_holder"),
        _deck_item(
            SLOT_MEDIA,
            "Media (A1–B2)",
            LOAD_MEDIA,
            role="media",
        ),
    ]
    for index, slot in enumerate(plate_slots):
        label = "Plate " + str(index + 1) if len(plate_slots) > 1 else "Plate"
        deck.append(_deck_item(slot, label, LOAD_PLATE, role="plate"))
    for index, slot in enumerate(tiprack_slots):
        label = "Tips " + str(index + 1) if len(tiprack_slots) > 1 else "Tips"
        extra = index >= max(1, int(tip_racks_required or 1))
        deck.append(_deck_item(slot, label, LOAD_TIPRACK, extra=extra, role="tiprack"))
    deck.sort(key=lambda item: int(item["slot"]))
    return deck


def _fail(errors, warnings=None, run=None, plates_required=0, tip_racks_required=1, tip_count=0):
    run = run or {}
    plate_slots = list(run.get("plate_slots") or [])
    tiprack_slots = list(run.get("tiprack_slots") or [])
    return {
        "ok": False,
        "errors": list(errors),
        "warnings": warnings or [],
        "run": run,
        "n_samples": int(run.get("n_samples") or 0),
        "equilibration_min": float(run.get("equilibration_min") or 0.0),
        "interval_min": float(run.get("interval_min") or 0.0),
        "sample_ul": float(run.get("sample_ul") or 0.0),
        "media_ul": float(run.get("media_ul") or 0.0),
        "reuse_tips": bool(run.get("reuse_tips", True)),
        "plate_slots": plate_slots,
        "tiprack_slots": tiprack_slots,
        "plates_required": int(plates_required or 0),
        "plates_placed": len(plate_slots),
        "tip_racks_required": int(tip_racks_required or 0),
        "tip_racks_placed": len(tiprack_slots),
        "max_samples": len(plate_slots) * COLS_PER_PLATE,
        "delay_min": 0.0,
        "wall_clock_min": 0.0,
        "well_count": 0,
        "tip_count": int(tip_count or 0),
        "tip_racks": len(tiprack_slots),
        "needs_extra_tiprack": int(tip_racks_required or 0) > 1,
        "plate_map": [],
        "deck": _base_deck(plate_slots, tiprack_slots, tip_racks_required),
        "notes": [],
        "timeline": [],
        "deck_key": "",
        "channel_sources": [
            {"channel": i + 1, "slot": slot, "well": well}
            for i, (slot, well) in enumerate(CHANNEL_SOURCES)
        ],
        "media_sources": [dict(item) for item in CHANNEL_MEDIA],
        "fixed_slots": sorted(FIXED_SLOTS, key=int),
        "plate_candidate_slots": list(PLATE_CANDIDATE_SLOTS),
        "tiprack_candidate_slots": list(TIPRACK_CANDIDATE_SLOTS),
    }

def _number(value, default, label, errors):
    if value is None or value == "":
        return float(default)
    try:
        number = float(value)
    except (TypeError, ValueError):
        errors.append(label + " must be a number")
        return float(default)
    return number


def samples_for_length(length_min, equilibration_min, interval_min, max_samples):
    """How many samples fit in a wall-clock length using interval delays."""
    if interval_min <= 0:
        return 1
    remaining = float(length_min) - float(equilibration_min)
    if remaining <= 0:
        return 1
    n = int(remaining // interval_min) + 1
    if n < 1:
        return 1
    if max_samples is not None and n > max_samples:
        return max(1, int(max_samples))
    return n


def plates_required_for(n_samples):
    if n_samples < 1:
        return 0
    return int(math.ceil(float(n_samples) / float(COLS_PER_PLATE)))


def plate_location_for_index(index, plate_slots):
    """0-based sample index -> plate slot, rows, and 1-based column."""
    plate_index = index // COLS_PER_PLATE
    column = (index % COLS_PER_PLATE) + 1
    slot = str(plate_slots[plate_index])
    return slot, PLATE_ROWS, column


def _normalize_placeable_slots(raw_slots, defaults, candidates, label, errors):
    if raw_slots is None or raw_slots == "":
        slots = list(defaults)
    elif isinstance(raw_slots, str):
        slots = [part.strip() for part in raw_slots.split(",") if part.strip()]
    elif isinstance(raw_slots, (list, tuple)):
        slots = [str(item).strip() for item in raw_slots if str(item).strip()]
    else:
        errors.append(label + " slots must be a list of deck slots")
        return list(defaults)

    cleaned = []
    seen = set()
    for slot in slots:
        if not slot.isdigit() or int(slot) < 1 or int(slot) > 11:
            errors.append(label + " slot " + slot + " is not a valid OT-2 deck slot")
            continue
        if slot in FIXED_SLOTS:
            errors.append("Slot " + slot + " is reserved and cannot hold a " + label.lower())
            continue
        if slot not in candidates:
            errors.append("Slot " + slot + " is not available for a " + label.lower())
            continue
        if slot in seen:
            errors.append(label + " slot " + slot + " is listed more than once")
            continue
        seen.add(slot)
        cleaned.append(slot)
    return cleaned


def _normalize_plate_slots(raw_slots, errors):
    return _normalize_placeable_slots(
        raw_slots, DEFAULT_PLATE_SLOTS, PLATE_CANDIDATE_SLOTS, "Plate", errors
    )


def _normalize_tiprack_slots(raw_slots, errors):
    return _normalize_placeable_slots(
        raw_slots, DEFAULT_TIPRACK_SLOTS, TIPRACK_CANDIDATE_SLOTS, "Tip rack", errors
    )

def _deck_item(slot, label, load_name, extra=False, role=None):
    item = {
        "slot": str(slot),
        "label": label,
        "load_name": load_name,
        "required": True,
        "extra": bool(extra),
    }
    if role:
        item["role"] = role
    return item


def _volume_ok(volume, label, errors):
    if volume <= 0:
        errors.append(label + " must be positive")
        return False
    if volume < PIPETTE_MIN_UL:
        errors.append(label + " is below the P300 minimum of " + str(int(PIPETTE_MIN_UL)) + " uL")
        return False
    if volume > PIPETTE_MAX_UL:
        errors.append(label + " is above the P300 maximum of " + str(int(PIPETTE_MAX_UL)) + " uL")
        return False
    return True


def normalize_run(run):
    """Fill defaults. Does not validate."""
    raw = run if isinstance(run, dict) else {}
    reuse = raw.get("reuse_tips")
    if reuse is None:
        reuse_tips = DEFAULT_REUSE_TIPS
    else:
        reuse_tips = bool(reuse)
    plate_slots = raw.get("plate_slots", DEFAULT_PLATE_SLOTS)
    if isinstance(plate_slots, tuple):
        plate_slots = list(plate_slots)
    tiprack_slots = raw.get("tiprack_slots", DEFAULT_TIPRACK_SLOTS)
    if isinstance(tiprack_slots, tuple):
        tiprack_slots = list(tiprack_slots)
    return {
        "equilibration_min": raw.get("equilibration_min", DEFAULT_EQUILIBRATION_MIN),
        "interval_min": raw.get("interval_min", DEFAULT_INTERVAL_MIN),
        "n_samples": raw.get("n_samples", DEFAULT_N_SAMPLES),
        "sample_ul": raw.get("sample_ul", DEFAULT_SAMPLE_UL),
        "media_ul": raw.get("media_ul", DEFAULT_MEDIA_UL),
        "reuse_tips": reuse_tips,
        "fit_hours": raw.get("fit_hours"),
        "plate_slots": plate_slots,
        "tiprack_slots": tiprack_slots,
    }


def plan_run(run):
    """Turn schedule fields into a deck, plate map, and timeline."""
    errors = []
    warnings = []
    if run is not None and not isinstance(run, dict):
        return _fail(["Run must be an object"])

    raw = normalize_run(run)
    plate_slots = _normalize_plate_slots(raw.get("plate_slots"), errors)
    tiprack_slots = _normalize_tiprack_slots(raw.get("tiprack_slots"), errors)
    equilibration = _number(raw["equilibration_min"], DEFAULT_EQUILIBRATION_MIN, "Equilibration", errors)
    interval = _number(raw["interval_min"], DEFAULT_INTERVAL_MIN, "Interval", errors)
    sample_ul = _number(raw["sample_ul"], DEFAULT_SAMPLE_UL, "Sample volume", errors)
    media_ul = _number(raw["media_ul"], DEFAULT_MEDIA_UL, "Media volume", errors)
    reuse_tips = bool(raw["reuse_tips"])

    max_samples = len(plate_slots) * COLS_PER_PLATE
    n_samples = raw["n_samples"]
    fit_hours = raw.get("fit_hours")
    if fit_hours not in (None, ""):
        hours = _number(fit_hours, 0, "Fit-to length", errors)
        if hours > 0 and interval > 0 and not errors:
            cap = max_samples if max_samples > 0 else COLS_PER_PLATE
            n_samples = samples_for_length(hours * 60.0, equilibration, interval, cap)

    n_value = _number(n_samples, DEFAULT_N_SAMPLES, "Number of samples", errors)
    n_samples = int(n_value) if n_value == int(n_value) else int(n_value)
    if n_value != n_samples:
        errors.append("Number of samples must be a whole number")

    plates_required = plates_required_for(n_samples) if n_samples >= 1 else 0
    filled = {
        "equilibration_min": equilibration,
        "interval_min": interval,
        "n_samples": n_samples,
        "sample_ul": sample_ul,
        "media_ul": media_ul,
        "reuse_tips": reuse_tips,
        "plate_slots": list(plate_slots),
        "tiprack_slots": list(tiprack_slots),
    }

    if equilibration < 0:
        errors.append("Equilibration cannot be negative")
    if interval <= 0:
        errors.append("Sample interval must be greater than 0")
    if n_samples < 1:
        errors.append("Number of samples must be at least 1")
    if not plate_slots:
        errors.append(
            "Place at least one collection plate on the deck "
            "(drag a microplate onto an open slot)."
        )
    elif max_samples > 0 and n_samples > max_samples:
        errors.append(
            "Number of samples ("
            + str(n_samples)
            + ") needs "
            + str(plates_required)
            + " plate(s); only "
            + str(len(plate_slots))
            + " placed (capacity "
            + str(max_samples)
            + "). Add another microplate or lower the sample count."
        )
    _volume_ok(sample_ul, "Sample volume", errors)

    tip_count = tips_required(n_samples, reuse_tips) if isinstance(n_samples, int) else 0
    tip_racks_required = tip_racks_for(n_samples, reuse_tips) if isinstance(n_samples, int) else 1

    overlap = sorted(set(plate_slots) & set(tiprack_slots), key=int)
    for slot in overlap:
        errors.append("Slot " + slot + " cannot hold both a microplate and a tip rack")

    if not tiprack_slots:
        errors.append(
            "Place at least one tip rack on the deck "
            "(drag a tip rack onto an open slot)."
        )
    elif len(tiprack_slots) < tip_racks_required:
        errors.append(
            "This run needs "
            + str(tip_racks_required)
            + " tip rack(s); only "
            + str(len(tiprack_slots))
            + " placed. Drag another tip rack onto an open slot."
        )
    elif len(tiprack_slots) > MAX_TIPRACKS:
        errors.append("At most " + str(MAX_TIPRACKS) + " tip racks can be placed")
    if tip_racks_required > MAX_TIPRACKS:
        errors.append(
            "This run needs "
            + str(tip_racks_required)
            + " tip racks but the deck holds at most "
            + str(MAX_TIPRACKS)
            + ". Enable tip reuse or lower the sample count."
        )

    _volume_ok(media_ul, "Media volume", errors)
    if errors:
        return _fail(
            errors,
            warnings,
            filled,
            plates_required=plates_required,
            tip_racks_required=tip_racks_required,
            tip_count=tip_count,
        )

    tip_racks = len(tiprack_slots)
    if tip_count > tip_racks * TIPS_PER_RACK:
        errors.append(
            "This run needs "
            + str(tip_count)
            + " tips; "
            + str(tip_racks)
            + " rack(s) only provide "
            + str(tip_racks * TIPS_PER_RACK)
            + ". Add another tip rack or enable tip reuse."
        )
        return _fail(
            errors,
            warnings,
            filled,
            plates_required=plates_required,
            tip_racks_required=tip_racks_required,
            tip_count=tip_count,
        )

    plate_map = []
    for index in range(n_samples):
        slot, rows, column = plate_location_for_index(index, plate_slots)
        wells = [rows[channel] + str(column) for channel in range(CHANNELS)]
        plate_map.append({
            "n": index + 1,
            "plate_slot": slot,
            "plate_index": index // COLS_PER_PLATE,
            "column": column,
            "rows": list(rows),
            "wells": wells,
            "apparatus_wells": list(APPARATUS_WELLS),
            "media_wells": list(MEDIA_WELLS),
            "channel_sources": [
                {"channel": i + 1, "slot": src_slot, "well": src_well}
                for i, (src_slot, src_well) in enumerate(CHANNEL_SOURCES)
            ],
            "media_sources": [dict(item) for item in CHANNEL_MEDIA],
        })

    deck = _base_deck(plate_slots, tiprack_slots, tip_racks_required)

    notes = []
    notes.append(
        "Samples use left wells A1/B1/C1 on resin blocks in slots "
        + SLOT_APPARATUS_BACK
        + " then "
        + SLOT_APPARATUS_FRONT
        + " (channels 1-6 -> plate rows A-F)."
    )
    notes.append(
        "Media refill uses six vials in slot "
        + SLOT_MEDIA
        + ": "
        + ", ".join(
            "ch" + str(item["channel"]) + "→" + item["well"] for item in CHANNEL_MEDIA
        )
        + "."
    )
    notes.append(
        "This run needs "
        + str(plates_required)
        + " microplate(s); "
        + str(len(plate_slots))
        + " placed (capacity "
        + str(max_samples)
        + " samples)."
    )
    notes.append(
        "This run needs "
        + str(tip_racks_required)
        + " tip rack(s); "
        + str(len(tiprack_slots))
        + " placed in slot(s) "
        + ", ".join(tiprack_slots)
        + "."
    )
    if len(plate_slots) > 1:
        notes.append(
            "Time points 1-"
            + str(min(n_samples, COLS_PER_PLATE))
            + " use slot "
            + plate_slots[0]
            + "; later points continue on the next placed plate(s)."
        )
    notes.append(
        "Tips: 6 media tips (one per channel, reused every refill) + "
        + str(tip_count - CHANNELS)
        + " sample tips = "
        + str(tip_count)
        + "."
    )
    if n_samples > REUSE_TIPS_AFTER and reuse_tips:
        notes.append(
            "From time point "
            + str(REUSE_TIPS_AFTER + 1)
            + ", each channel reuses its sample tip from "
            + str(REUSE_TIPS_AFTER)
            + " time points earlier."
        )
    if tip_racks_required > 1:
        warnings.append(
            "Load "
            + str(tip_racks_required)
            + " tip rack(s); tip reuse is off or the tip count exceeds one rack."
        )

    delay_min = equilibration + max(0, n_samples - 1) * interval
    wall_clock_min = delay_min + n_samples * CYCLE_WORK_MIN
    timeline = _build_timeline(filled, plate_map)
    deck_key = "|".join(item["slot"] + ":" + item["load_name"] for item in deck)

    return {
        "ok": True,
        "errors": [],
        "warnings": warnings,
        "run": filled,
        "n_samples": n_samples,
        "equilibration_min": equilibration,
        "interval_min": interval,
        "sample_ul": sample_ul,
        "media_ul": media_ul,
        "reuse_tips": reuse_tips,
        "plate_slots": list(plate_slots),
        "tiprack_slots": list(tiprack_slots),
        "plates_required": plates_required,
        "plates_placed": len(plate_slots),
        "tip_racks_required": tip_racks_required,
        "tip_racks_placed": len(tiprack_slots),
        "max_samples": max_samples,
        "delay_min": round(delay_min, 2),
        "wall_clock_min": round(wall_clock_min, 2),
        "well_count": n_samples * CHANNELS,
        "tip_count": tip_count,
        "tip_racks": tip_racks,
        "tip_map": tip_map(n_samples, reuse_tips, tiprack_slots),
        "needs_extra_tiprack": tip_racks_required > 1,
        "plate_map": plate_map,
        "deck": deck,
        "notes": notes,
        "timeline": timeline,
        "deck_key": deck_key,
        "channel_sources": [
            {"channel": i + 1, "slot": slot, "well": well}
            for i, (slot, well) in enumerate(CHANNEL_SOURCES)
        ],
        "media_sources": [dict(item) for item in CHANNEL_MEDIA],
        "fixed_slots": sorted(FIXED_SLOTS, key=int),
        "plate_candidate_slots": list(PLATE_CANDIDATE_SLOTS),
        "tiprack_candidate_slots": list(TIPRACK_CANDIDATE_SLOTS),
    }

def _build_timeline(run, plate_map):
    """Ordered run steps. ot_compile emits each label verbatim as protocol.comment().

    The dashboard tracks live progress by matching those comments, so a label must
    only ever be written here (the compiled protocol reads them from STEP_LABELS).
    """
    n_samples = run["n_samples"]
    equilibration = run["equilibration_min"]
    interval = run["interval_min"]
    sample_ul = run["sample_ul"]
    media_ul = run["media_ul"]
    steps = [
        {
            "id": "load",
            "kind": "note",
            "label": "Manual loading completed on right column of resin blocks",
        },
        {
            "id": "eq",
            "kind": "wait",
            "label": "Waiting " + _fmt_min(equilibration) + " min before first sample",
        },
    ]
    for point in plate_map:
        n = point["n"]
        rows = "".join(point["rows"])
        if run.get("reuse_tips") and n == REUSE_TIPS_AFTER + 1:
            steps.append({
                "id": "tip-reset",
                "kind": "note",
                "label": (
                    "Reusing sample tips: time point "
                    + str(n)
                    + " onward reuses each channel's tips from time point 1"
                ),
            })
        steps.append({
            "id": "time-" + str(n),
            "kind": "time",
            "label": "Time point " + str(n) + " of " + str(n_samples),
        })
        steps.append({
            "id": "lid-off-" + str(n),
            "kind": "remove_lid",
            "label": "Removing lid from wellplate in slot " + str(point["plate_slot"]),
        })
        steps.append({
            "id": "sample-" + str(n),
            "kind": "sample",
            "label": (
                "Collecting "
                + _fmt_vol(sample_ul)
                + " uL sample to slot "
                + str(point["plate_slot"])
                + " column "
                + str(point["column"])
                + " rows "
                + rows
            ),
        })
        steps.append({
            "id": "lid-on-" + str(n),
            "kind": "place_lid",
            "label": "Placing lid on wellplate in slot " + str(point["plate_slot"]),
        })
        steps.append({
            "id": "media-" + str(n),
            "kind": "media",
            "label": (
                "Replacing "
                + _fmt_vol(media_ul)
                + " uL media from vials A1–B2 (channels 1–6)"
            ),
        })
        if n < n_samples:
            steps.append({
                "id": "wait-" + str(n),
                "kind": "wait",
                "label": "Waiting " + _fmt_min(interval) + " min before time point " + str(n + 1),
            })
    steps.append({
        "id": "done",
        "kind": "done",
        "label": "Release experiment protocol completed",
    })
    return steps


def _fmt_min(value):
    if float(value) == int(value):
        return str(int(value))
    return str(value)


def _fmt_vol(value):
    if float(value) == int(value):
        return str(int(value))
    return str(value)
