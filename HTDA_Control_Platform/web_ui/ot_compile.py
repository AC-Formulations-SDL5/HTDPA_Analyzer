"""Compile a planned HTDA sampling run into one OT-2 protocol file.

The generated file inlines custom labware. The robot does not need this package.
Constants at the top of the output match ot_planner.py so a lab edit is obvious.

Lid motion follows the MEF-PEG pattern: plate and lid-holder wells are marked as a
tip rack so the right P1000 can grip/release in place. The lid only travels between
the microplate (default slot 3) and the lid holder (slot 6)—no pseudo tip rack.
Sample liquid uses those same well coordinates with no labware attached, because
the robot rejects aspirate and dispense on a tip rack.
"""

from __future__ import annotations

import json
from pathlib import Path
from textwrap import indent

from ot_planner import (
    CHANNEL_SOURCES,
    CHANNELS,
    COLS_PER_PLATE,
    MEDIA_WELLS,
    PLATE_ROWS,
    REUSE_TIPS_AFTER,
    PlanError,
    plan_run,
)

UI_DIR = Path(__file__).resolve().parent
ROOT = UI_DIR.parent
LABWARE_DIR = ROOT / "LabWare"

LOAD_APPARATUS = "htda_new_resin_block_2x3"
LOAD_MEDIA = "calab_8_tuberack_20000ul"
LOAD_PLATE = "greiner_96_wellplate_382ul"

# Lid grip uses the plate/holder geometry itself (isTiprack clone), not a slot-11 rack.
LID_CENTER_WELL = "D6"
LID_XY_OFFSET = (0.0, 0.0)
LID_GRIP_MM = 8.8
LID_TIP_LENGTH_MM = 30
LID_TRAVEL_MM = 55
LID_PICKUP_LIFT_SPEED_MM_S = 20

ASPIRATE_FLOW_UL_S = 50
DISPENSE_FLOW_UL_S = 50
SAMPLE_ASPIRATE_CLEARANCE_MM = 2
SAMPLE_DISPENSE_CLEARANCE_MM = 5
MEDIA_CLEARANCE_MM = 3

TEST_PROTOCOLS = {
    "tip": {
        "label": "Pick up / return tip",
        "preparation": "Fresh tip at A1 on the first tip rack; left p300 empty. No liquid required.",
        "body": 'p300.pick_up_tip(tiprack_1["A1"])\nprotocol.pause("Inspect tip seating, then Resume to return the tip.")\np300.return_tip()',
    },
    "lid": {
        "label": "Remove / replace lid",
        "preparation": "Lid on first collection plate (slot 3); empty holder in slot 6; right p1000 empty.",
        "body": 'remove_lid_from_wellplate(0)\nprotocol.pause("Inspect parked lid, then Resume to replace it.")\nplace_lid_on_wellplate(0)',
    },
    "resin": {
        "label": "Resin block wells",
        "preparation": "Resin blocks in slots 4 and 1; fresh tip at A1 on the first tip rack; left p300 empty. No liquid required.",
        "body": (
            'p300.pick_up_tip(tiprack_1["A1"])\n'
            'for channel_index, (slot_name, well_name) in enumerate(CHANNEL_SOURCES):\n'
            '    source = apparatus_by_slot[slot_name][well_name]\n'
            '    p300.move_to(source.top())\n'
            '    protocol.pause("Channel " + str(channel_index + 1) + " (slot " + slot_name + " " + well_name + "): tip centered above well? Resume if yes.")\n'
            '    p300.move_to(source.bottom(z=2))\n'
            '    protocol.pause("Channel " + str(channel_index + 1) + " bottom clearance looks safe? Resume if yes.")\n'
            '    p300.move_to(source.top())\n'
            'protocol.pause("Inspect tip after resin-block check, then Resume to return it.")\n'
            'p300.return_tip()'
        ),
    },
    "sample": {
        "label": "Sample & dispense",
        "preparation": "Water in slot 4 A1; empty uncovered plate A1 on first plate; fresh tip at A1 on the first tip rack; left p300 empty.",
        "body": 'take_sample(0, channels=1)\nprotocol.pause("Inspect water in plate A1 and returned tip, then Resume to finish.")',
    },
    "media": {
        "label": "Media refill",
        "preparation": "Water in media vial A1 (channel 1) in slot 7; space in slot 4 A1; fresh tip at A1 on the first tip rack; left p300 empty. Full runs use vials A1–B2 for channels 1–6.",
        "body": 'replace_media(channels=1)\nprotocol.pause("Inspect water in slot 4 A1 and returned tip, then Resume to finish.")',
    },
    "cycle": {
        "label": "Single-cycle test",
        "preparation": "Water in slot 4 A1 and media vial A1 (channel 1) in slot 7; fresh tips A1 and B1 on the first tip rack; empty plate with lid in slot 3; empty holder in slot 6; both mounts empty.",
        "body": (
            'remove_lid_from_wellplate(0)\n'
            'protocol.pause("Inspect parked lid, then Resume to sample channel 1.")\n'
            'take_sample(0, channels=1)\n'
            'place_lid_on_wellplate(0)\n'
            'protocol.pause("Inspect replaced lid, then Resume to refill channel 1.")\n'
            'replace_media(channels=1)'
        ),
    },
}


def test_catalog():
    return [{"id": key, "label": value["label"], "preparation": value["preparation"]}
            for key, value in TEST_PROTOCOLS.items()]


def compile_test_protocol(test_id, volume_ul=100):
    if not isinstance(test_id, str) or test_id not in TEST_PROTOCOLS:
        raise PlanError(["Unknown calibration test"])
    if isinstance(volume_ul, bool) or not isinstance(volume_ul, (int, float)) or not 30 <= volume_ul <= 300:
        raise PlanError(["Test volume must be between 30 and 300 uL"])
    test = TEST_PROTOCOLS[test_id]
    text = compile_protocol({
        "n_samples": 1,
        "sample_ul": volume_ul,
        "media_ul": volume_ul,
        "plate_slots": ["3"],
        "tiprack_slots": ["2"],
    })
    body = (
        'protocol.pause(' + repr("Confirm the full HTDA deck and test preparation before Resume. " + test["preparation"]) + ')\n'
        + test["body"] + '\nprotocol.comment("Calibration test complete; inspect results before accepting calibration.")\nreturn\n'
    )
    prefix, separator, unused = text.partition('    # --- HTDA sampling schedule ---')
    if not separator:
        raise PlanError(["Calibration test execution point is missing"])
    return prefix.replace('"HTDA release sampling"', repr("HTDA test: " + test["label"])) + indent(body, "    ")


def _labware_literal(load_name, *, optional=False):
    path = LABWARE_DIR / (load_name + ".json")
    if not path.is_file():
        if optional:
            return None
        raise PlanError(["Missing labware file " + path.name])
    data = json.loads(path.read_text())
    return json.dumps(data, separators=(",", ":"))


def compile_protocol(run):
    """Return a self-contained protocol.py string for the OT-2."""
    plan = plan_run(run)
    if not plan["ok"]:
        raise PlanError(plan["errors"] or ["This run cannot be compiled"])
    filled = plan["run"]
    plate_slots = list(filled["plate_slots"])
    replacements = {
        "__N_SAMPLES__": str(filled["n_samples"]),
        "__EQUILIBRATION_MIN__": repr(filled["equilibration_min"]),
        "__INTERVAL_MIN__": repr(filled["interval_min"]),
        "__SAMPLE_UL__": repr(filled["sample_ul"]),
        "__MEDIA_UL__": repr(filled["media_ul"]),
        "__REUSE_TIPS__": "True" if filled["reuse_tips"] else "False",
        "__TIPRACK_SLOTS__": repr(list(filled["tiprack_slots"])),
        "__PLATE_SLOTS__": repr(plate_slots),
        "__CHANNELS__": str(CHANNELS),
        "__CHANNEL_SOURCES__": repr(list(CHANNEL_SOURCES)),
        "__MEDIA_WELLS__": repr(list(MEDIA_WELLS)),
        "__PLATE_ROWS__": repr(list(PLATE_ROWS)),
        "__REUSE_TIPS_AFTER__": str(REUSE_TIPS_AFTER),
        "__TIP_MAP__": repr(json.dumps(plan["tip_map"])),
        "__STEP_LABELS__": repr(json.dumps({step["id"]: step["label"] for step in plan["timeline"]}, ensure_ascii=False)),
        "__COLS_PER_PLATE__": str(COLS_PER_PLATE),
        "__APPARATUS_DEF__": repr(_labware_literal(LOAD_APPARATUS)),
        "__MEDIA_DEF__": repr(_labware_literal(LOAD_MEDIA)),
        "__PLATE_DEF__": repr(_labware_literal(LOAD_PLATE, optional=True)),
        "__LID_CENTER_WELL__": repr(LID_CENTER_WELL),
        "__LID_XY__": repr(LID_XY_OFFSET),
        "__LID_GRIP__": repr(LID_GRIP_MM),
        "__LID_TIP_LENGTH__": repr(LID_TIP_LENGTH_MM),
        "__LID_TRAVEL__": repr(LID_TRAVEL_MM),
        "__LID_LIFT_SPEED__": repr(LID_PICKUP_LIFT_SPEED_MM_S),
        "__ASPIRATE_FLOW__": repr(ASPIRATE_FLOW_UL_S),
        "__DISPENSE_FLOW__": repr(DISPENSE_FLOW_UL_S),
        "__SAMPLE_ASPIRATE__": repr(SAMPLE_ASPIRATE_CLEARANCE_MM),
        "__SAMPLE_DISPENSE__": repr(SAMPLE_DISPENSE_CLEARANCE_MM),
        "__MEDIA_CLEARANCE__": repr(MEDIA_CLEARANCE_MM),
    }
    text = _PROTOCOL
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


def compile_setup_protocol(run=None):
    """No-liquid deck protocol so the robot can analyze the planned layout."""
    plan = plan_run(run if run is not None else {})
    if not plan["ok"]:
        raise PlanError(plan["errors"] or ["This deck cannot be confirmed"])
    filled = plan["run"]
    replacements = {
        "__TIPRACK_SLOTS__": repr(list(filled["tiprack_slots"])),
        "__PLATE_SLOTS__": repr(list(filled["plate_slots"])),
        "__APPARATUS_DEF__": repr(_labware_literal(LOAD_APPARATUS)),
        "__MEDIA_DEF__": repr(_labware_literal(LOAD_MEDIA)),
        "__PLATE_DEF__": repr(_labware_literal(LOAD_PLATE, optional=True)),
        "__LID_TIP_LENGTH__": repr(LID_TIP_LENGTH_MM),
    }
    text = _SETUP
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


_PROTOCOL = r'''from opentrons import protocol_api, types
import json

metadata = {
    "protocolName": "HTDA release sampling",
    "author": "HTDA",
    "description": "Compiled HTDA sampling schedule with dual resin blocks and lid handling.",
    "apiLevel": "2.18",
}

# --- Run parameters (edit here if you must change a compiled file) ---
N_SAMPLES = __N_SAMPLES__
EQUILIBRATION_MIN = __EQUILIBRATION_MIN__
INTERVAL_MIN = __INTERVAL_MIN__
SAMPLE_UL = __SAMPLE_UL__
MEDIA_UL = __MEDIA_UL__
CHANNELS = __CHANNELS__
COLS_PER_PLATE = __COLS_PER_PLATE__
REUSE_TIPS = __REUSE_TIPS__
REUSE_TIPS_AFTER = __REUSE_TIPS_AFTER__
TIPRACK_SLOTS = __TIPRACK_SLOTS__
PLATE_SLOTS = __PLATE_SLOTS__
CHANNEL_SOURCES = __CHANNEL_SOURCES__
MEDIA_WELLS = __MEDIA_WELLS__
PLATE_ROWS = __PLATE_ROWS__
# Progress comments, written by the dashboard planner. The dashboard matches these
# to its timeline, so edit the labels in ot_planner.py, not here.
STEP_LABELS = json.loads(__STEP_LABELS__)
# Exact [slot, well] for every P300 tip, planned by the dashboard (ot_planner.tip_map).
# media[channel] is reused every refill; sample[time_point][channel] is one tip each.
# Explicit locations are required: return_tip() does not make a tip available to
# automatic tip tracking again.
TIP_MAP = json.loads(__TIP_MAP__)

SLOT_APPARATUS_BACK = "4"
SLOT_APPARATUS_FRONT = "1"
SLOT_LID_HOLDER = "6"
SLOT_MEDIA = "7"

PIPETTE_NAME = "p300_single"
PIPETTE_MOUNT = "left"
LID_PIPETTE_NAME = "p1000_single"
LID_PIPETTE_MOUNT = "right"
TIPRACK_LOADNAME = "opentrons_96_tiprack_300ul"
PLATE_LOADNAME = "greiner_96_wellplate_382ul"

LID_CENTER_WELL = __LID_CENTER_WELL__
LID_XY_OFFSET = __LID_XY__
LID_GRIP_MM = __LID_GRIP__
LID_TIP_LENGTH_MM = __LID_TIP_LENGTH__
LID_TRAVEL_MM = __LID_TRAVEL__
LID_PICKUP_LIFT_SPEED_MM_S = __LID_LIFT_SPEED__

ASPIRATE_FLOW_UL_S = __ASPIRATE_FLOW__
DISPENSE_FLOW_UL_S = __DISPENSE_FLOW__
SAMPLE_ASPIRATE_CLEARANCE_MM = __SAMPLE_ASPIRATE__
SAMPLE_DISPENSE_CLEARANCE_MM = __SAMPLE_DISPENSE__
MEDIA_CLEARANCE_MM = __MEDIA_CLEARANCE__

APPARATUS_DEF = json.loads(__APPARATUS_DEF__)
MEDIA_DEF = json.loads(__MEDIA_DEF__)
PLATE_DEF_JSON = __PLATE_DEF__
PLATE_DEF = json.loads(PLATE_DEF_JSON) if PLATE_DEF_JSON else None
# Same Greiner drawing, marked as a tip rack so the right pipette can grip/release the lid
# at the plate (slot 3) and holder (slot 6) — no pseudo tip rack in slot 11.
LID_DEF = json.loads(json.dumps(PLATE_DEF)) if PLATE_DEF else None
if LID_DEF is not None:
    LID_DEF["parameters"]["isTiprack"] = True
    LID_DEF["parameters"]["tipLength"] = LID_TIP_LENGTH_MM


def _fmt_min(value):
    if float(value) == int(value):
        return str(int(value))
    return str(value)


def _fmt_vol(value):
    if float(value) == int(value):
        return str(int(value))
    return str(value)


def run(protocol: protocol_api.ProtocolContext):
    apparatus_back = protocol.load_labware_from_definition(APPARATUS_DEF, SLOT_APPARATUS_BACK)
    apparatus_front = protocol.load_labware_from_definition(APPARATUS_DEF, SLOT_APPARATUS_FRONT)
    apparatus_by_slot = {
        SLOT_APPARATUS_BACK: apparatus_back,
        SLOT_APPARATUS_FRONT: apparatus_front,
    }
    tip_racks = [
        protocol.load_labware(TIPRACK_LOADNAME, slot)
        for slot in TIPRACK_SLOTS
    ]
    tiprack_1 = tip_racks[0]

    plates = []
    for slot in PLATE_SLOTS:
        if LID_DEF:
            plates.append(protocol.load_labware_from_definition(LID_DEF, slot))
        elif PLATE_DEF:
            plates.append(protocol.load_labware_from_definition(PLATE_DEF, slot))
        else:
            plates.append(protocol.load_labware(PLATE_LOADNAME, slot))
    if LID_DEF:
        lid_holder = protocol.load_labware_from_definition(LID_DEF, SLOT_LID_HOLDER)
    elif PLATE_DEF:
        lid_holder = protocol.load_labware_from_definition(PLATE_DEF, SLOT_LID_HOLDER)
    else:
        lid_holder = protocol.load_labware(PLATE_LOADNAME, SLOT_LID_HOLDER)
    media = protocol.load_labware_from_definition(MEDIA_DEF, SLOT_MEDIA)

    p300 = protocol.load_instrument(PIPETTE_NAME, PIPETTE_MOUNT, tip_racks=tip_racks)
    tip_rack_by_slot = dict(zip(TIPRACK_SLOTS, tip_racks))

    def tip_at(slot_and_well):
        slot, well = slot_and_well
        return tip_rack_by_slot[slot][well]

    lid_tool = protocol.load_instrument(LID_PIPETTE_NAME, LID_PIPETTE_MOUNT)
    p300.flow_rate.aspirate = ASPIRATE_FLOW_UL_S
    p300.flow_rate.dispense = DISPENSE_FLOW_UL_S

    def lid_location(well, z_height, xy_offset=LID_XY_OFFSET):
        return well.top(z=z_height).move(types.Point(x=xy_offset[0], y=xy_offset[1], z=0))

    def take_lid(well, xy_offset=LID_XY_OFFSET):
        lid_tool.move_to(lid_location(well, LID_TRAVEL_MM, xy_offset))
        lid_tool.move_to(lid_location(well, 0, xy_offset), force_direct=True)
        lid_tool.move_to(lid_location(well, -LID_GRIP_MM, xy_offset), force_direct=True)
        lid_tool.move_to(lid_location(well, 0, xy_offset), force_direct=True, speed=LID_PICKUP_LIFT_SPEED_MM_S)
        lid_tool.pick_up_tip(lid_location(well, 0, xy_offset))
        lid_tool.move_to(lid_location(well, LID_TRAVEL_MM, xy_offset), force_direct=True, speed=LID_PICKUP_LIFT_SPEED_MM_S)

    def carry_lid(dest_well, dest_xy=LID_XY_OFFSET):
        lid_tool.move_to(lid_location(dest_well, LID_TRAVEL_MM, dest_xy), force_direct=True)

    def leave_lid(well, xy_offset=LID_XY_OFFSET):
        lid_tool.move_to(lid_location(well, 0, xy_offset), force_direct=True)
        lid_tool.move_to(lid_location(well, -LID_GRIP_MM, xy_offset), force_direct=True)
        lid_tool.drop_tip(
            lid_location(well, -LID_GRIP_MM + lid_tool.return_height * LID_TIP_LENGTH_MM, xy_offset),
            home_after=False,
        )
        lid_tool.move_to(lid_location(well, LID_TRAVEL_MM, xy_offset), force_direct=True)

    def active_plate(plate_index):
        return plates[plate_index]

    def remove_lid_from_wellplate(plate_index):
        plate = active_plate(plate_index)
        plate_center = plate[LID_CENTER_WELL]
        holder_well = lid_holder[LID_CENTER_WELL]
        take_lid(plate_center, LID_XY_OFFSET)
        carry_lid(holder_well, LID_XY_OFFSET)
        leave_lid(holder_well, LID_XY_OFFSET)

    def place_lid_on_wellplate(plate_index):
        plate = active_plate(plate_index)
        plate_center = plate[LID_CENTER_WELL]
        holder_well = lid_holder[LID_CENTER_WELL]
        take_lid(holder_well, LID_XY_OFFSET)
        carry_lid(plate_center, LID_XY_OFFSET)
        leave_lid(plate_center, LID_XY_OFFSET)

    def plate_liquid_location(well, z_from_bottom):
        # The collection plate is a tip rack so the lid can be gripped in place.
        # Aspirate and dispense reject that labware, so target the well point only.
        return types.Location(well.bottom(z=z_from_bottom).point, None)

    def take_sample(time_point, channels=CHANNELS):
        p300.well_bottom_clearance.dispense = SAMPLE_DISPENSE_CLEARANCE_MM
        p300.well_bottom_clearance.aspirate = SAMPLE_ASPIRATE_CLEARANCE_MM
        plate_index = time_point // COLS_PER_PLATE
        column = (time_point % COLS_PER_PLATE) + 1
        plate = active_plate(plate_index)
        for n in range(channels):
            slot_name, well_name = CHANNEL_SOURCES[n]
            dest = plate[PLATE_ROWS[n] + str(column)]
            p300.pick_up_tip(tip_at(TIP_MAP["sample"][time_point][n]))
            p300.aspirate(SAMPLE_UL, apparatus_by_slot[slot_name][well_name])
            p300.dispense(SAMPLE_UL, plate_liquid_location(dest, SAMPLE_DISPENSE_CLEARANCE_MM))
            p300.blow_out(types.Location(dest.top().point, None))
            p300.return_tip()

    def replace_media(channels=CHANNELS):
        p300.well_bottom_clearance.dispense = MEDIA_CLEARANCE_MM
        p300.well_bottom_clearance.aspirate = MEDIA_CLEARANCE_MM
        for n in range(channels):
            slot_name, well_name = CHANNEL_SOURCES[n]
            media_well = MEDIA_WELLS[n]
            p300.pick_up_tip(tip_at(TIP_MAP["media"][n]))
            p300.transfer(
                MEDIA_UL,
                media[media_well],
                apparatus_by_slot[slot_name][well_name],
                blow_out=True,
                blowout_location="destination well",
                new_tip="never",
            )
            p300.return_tip()

    # --- HTDA sampling schedule ---
    protocol.comment(STEP_LABELS["load"])
    protocol.comment(STEP_LABELS["eq"])
    protocol.delay(minutes=EQUILIBRATION_MIN)

    for time_point in range(N_SAMPLES):
        n = time_point + 1
        plate_index = time_point // COLS_PER_PLATE
        if REUSE_TIPS and time_point == REUSE_TIPS_AFTER:
            protocol.comment(STEP_LABELS["tip-reset"])
        protocol.comment(STEP_LABELS["time-" + str(n)])
        protocol.comment(STEP_LABELS["lid-off-" + str(n)])
        remove_lid_from_wellplate(plate_index)
        protocol.comment(STEP_LABELS["sample-" + str(n)])
        take_sample(time_point)
        protocol.comment(STEP_LABELS["lid-on-" + str(n)])
        place_lid_on_wellplate(plate_index)
        protocol.comment(STEP_LABELS["media-" + str(n)])
        replace_media()
        if n < N_SAMPLES:
            protocol.comment(STEP_LABELS["wait-" + str(n)])
            protocol.delay(minutes=INTERVAL_MIN)

    protocol.comment(STEP_LABELS["done"])
'''


_SETUP = r'''from opentrons import protocol_api
import json

metadata = {
    "protocolName": "HTDA deck setup",
    "author": "HTDA",
    "description": "Load the planned deck so the robot can accept the layout. No liquid handling.",
    "apiLevel": "2.18",
}

SLOT_APPARATUS_BACK = "4"
SLOT_APPARATUS_FRONT = "1"
SLOT_LID_HOLDER = "6"
SLOT_MEDIA = "7"
TIPRACK_SLOTS = __TIPRACK_SLOTS__
PLATE_SLOTS = __PLATE_SLOTS__

PIPETTE_NAME = "p300_single"
PIPETTE_MOUNT = "left"
LID_PIPETTE_NAME = "p1000_single"
LID_PIPETTE_MOUNT = "right"
TIPRACK_LOADNAME = "opentrons_96_tiprack_300ul"
PLATE_LOADNAME = "greiner_96_wellplate_382ul"
LID_TIP_LENGTH_MM = __LID_TIP_LENGTH__

APPARATUS_DEF = json.loads(__APPARATUS_DEF__)
MEDIA_DEF = json.loads(__MEDIA_DEF__)
PLATE_DEF_JSON = __PLATE_DEF__
PLATE_DEF = json.loads(PLATE_DEF_JSON) if PLATE_DEF_JSON else None
LID_DEF = json.loads(json.dumps(PLATE_DEF)) if PLATE_DEF else None
if LID_DEF is not None:
    LID_DEF["parameters"]["isTiprack"] = True
    LID_DEF["parameters"]["tipLength"] = LID_TIP_LENGTH_MM


def run(protocol: protocol_api.ProtocolContext):
    protocol.load_labware_from_definition(APPARATUS_DEF, SLOT_APPARATUS_BACK)
    protocol.load_labware_from_definition(APPARATUS_DEF, SLOT_APPARATUS_FRONT)
    tip_racks = [
        protocol.load_labware(TIPRACK_LOADNAME, slot)
        for slot in TIPRACK_SLOTS
    ]
    for slot in PLATE_SLOTS:
        if LID_DEF:
            protocol.load_labware_from_definition(LID_DEF, slot)
        elif PLATE_DEF:
            protocol.load_labware_from_definition(PLATE_DEF, slot)
        else:
            protocol.load_labware(PLATE_LOADNAME, slot)
    if LID_DEF:
        protocol.load_labware_from_definition(LID_DEF, SLOT_LID_HOLDER)
    elif PLATE_DEF:
        protocol.load_labware_from_definition(PLATE_DEF, SLOT_LID_HOLDER)
    else:
        protocol.load_labware(PLATE_LOADNAME, SLOT_LID_HOLDER)
    protocol.load_labware_from_definition(MEDIA_DEF, SLOT_MEDIA)
    pipette = protocol.load_instrument(PIPETTE_NAME, PIPETTE_MOUNT, tip_racks=tip_racks)
    protocol.load_instrument(LID_PIPETTE_NAME, LID_PIPETTE_MOUNT)
    pipette.pick_up_tip()
    pipette.drop_tip()
'''


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Regenerate the standalone HTDA calibration test bank")
    parser.add_argument("--write-test-bank", action="store_true", required=True)
    parser.parse_args()
    directory = ROOT / "OT_Protocls" / "calibration"
    directory.mkdir(parents=True, exist_ok=True)
    for entry in test_catalog():
        destination = directory / ("test_" + entry["id"] + ".py")
        destination.write_text(compile_test_protocol(entry["id"]))
        print(destination.relative_to(ROOT))
