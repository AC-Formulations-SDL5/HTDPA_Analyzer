"""
Calibrate the new 2-column x 3-row dissolution resin blocks (slots 1 and 4).

HOW TO USE (no coding required)
-------------------------------
1. Place one new resin block in deck slot 1.
2. Place the second new resin block in deck slot 4.
3. Place a 300 uL tip rack in deck slot 2.
4. Make sure the left pipette is a P300 single-channel and is empty (no tip on).
5. Open the Opentrons App, upload this file, and start the run.
6. Follow the on-screen Pause messages.
   - Look at the tip relative to the well.
   - If it looks centered and at a safe height, press Resume.
   - If it is off, Stop the run and adjust labware offsets in the App
     (Labware Position Check), then run this file again.

Well map for each block (looking from the front of the robot):

        Column 1    Column 2
  Back    A1          A2
  Mid     B1          B2
  Front   C1          C2

Spacing used in this file:
  - Columns (left-right): 28 mm between well centers
  - Rows (front-back):    30 mm between well centers
  - The 6 wells are centered in a standard OT-2 slot footprint
"""

from opentrons import protocol_api, types


metadata = {
    "protocolName": "Calibrate new resin blocks (slots 1 and 4)",
    "author": "HTDA",
    "description": (
        "Slow visual check of the new 2x3 resin dissolution blocks "
        "in slots 1 and 4. Pause after each well so you can confirm tip position."
    ),
    "apiLevel": "2.18",
}


# --- Deck / pipette (change only if your setup differs) ---
SLOT_BLOCK_1 = "1"
SLOT_BLOCK_4 = "4"
SLOT_TIPRACK = "2"
PIPETTE_NAME = "p300_single"
PIPETTE_MOUNT = "left"
TIPRACK_LOADNAME = "opentrons_96_tiprack_300ul"

# Move slowly so it is easy to watch and stop if needed
MOVE_RATE = 0.25

# Measured block height and well depth, including the supports under the block.
# Wells open on the top face, so the well floor is 61.6 - 20.8 = 40.8 mm
# above the deck.
WELL_DIAMETER_MM = 22.0
WELL_DEPTH_MM = 20.8
WELL_VOLUME_UL = 12
WELL_BOTTOM_Z_MM = 40.8
BLOCK_HEIGHT_MM = 61.6

# Footprint of a standard OT-2 slot (matches older apparatus files in this repo)
X_DIM = 128.0
Y_DIM = 85.0

# Measured center-to-center spacing on the new resin block
COL_SPACING_MM = 28.0
ROW_SPACING_MM = 30.0


def _build_resin_block_definition():
    """Build the custom labware definition for one 2x3 centered resin block."""
    # Center the 2x3 grid in the middle of the block.
    center_x = X_DIM / 2.0
    center_y = Y_DIM / 2.0

    # Column centers: left, right
    xs = [
        center_x - (COL_SPACING_MM / 2.0),
        center_x + (COL_SPACING_MM / 2.0),
    ]
    # Row centers: A = back (highest Y), B = middle, C = front (lowest Y)
    ys = {
        "A": center_y + ROW_SPACING_MM,
        "B": center_y,
        "C": center_y - ROW_SPACING_MM,
    }

    wells = {}
    for col_idx, x in enumerate(xs, start=1):
        for row_letter, y in ys.items():
            wells[row_letter + str(col_idx)] = {
                "depth": WELL_DEPTH_MM,
                "totalLiquidVolume": WELL_VOLUME_UL,
                "shape": "circular",
                "diameter": WELL_DIAMETER_MM,
                "x": x,
                "y": y,
                "z": WELL_BOTTOM_Z_MM,
            }

    well_names = ["A1", "B1", "C1", "A2", "B2", "C2"]
    return {
        "ordering": [["A1", "B1", "C1"], ["A2", "B2", "C2"]],
        "brand": {"brand": "HTDA", "brandId": ["new_resin_block_2x3"]},
        "metadata": {
            "displayName": "HTDA new resin block 2x3",
            "displayCategory": "wellPlate",
            "displayVolumeUnits": "µL",
            "tags": [],
        },
        "dimensions": {
            "xDimension": X_DIM,
            "yDimension": Y_DIM,
            "zDimension": BLOCK_HEIGHT_MM,
        },
        "wells": wells,
        "groups": [
            {
                "metadata": {"wellBottomShape": "u"},
                "wells": well_names,
            }
        ],
        "parameters": {
            "format": "irregular",
            "quirks": [],
            "isTiprack": False,
            "isMagneticModuleCompatible": False,
            "loadName": "htda_new_resin_block_2x3",
        },
        "namespace": "custom_beta",
        "version": 1,
        "schemaVersion": 2,
        "cornerOffsetFromSlot": {"x": 0, "y": 0, "z": 0},
    }


RESIN_BLOCK_DEF = _build_resin_block_definition()

# Visit wells back-to-front, left column then right column
WELL_ORDER = ["A1", "B1", "C1", "A2", "B2", "C2"]


def run(protocol: protocol_api.ProtocolContext):
    tiprack = protocol.load_labware(TIPRACK_LOADNAME, SLOT_TIPRACK)
    block_slot_1 = protocol.load_labware_from_definition(
        RESIN_BLOCK_DEF, SLOT_BLOCK_1, "Resin block slot 1"
    )
    block_slot_4 = protocol.load_labware_from_definition(
        RESIN_BLOCK_DEF, SLOT_BLOCK_4, "Resin block slot 4"
    )
    pipette = protocol.load_instrument(
        PIPETTE_NAME, PIPETTE_MOUNT, tip_racks=[tiprack]
    )

    def set_speeds(rate):
        # API 2.14+ removed ProtocolContext.max_speeds; use pipette default_speed.
        # 400 mm/s matches the usual OT-2 XY default used by older calibration scripts.
        pipette.default_speed = 400 * rate

    def check_well(block, slot_label, well_name):
        """Move above a well, pause for a visual check, then check the bottom once."""
        well = block[well_name]
        set_speeds(MOVE_RATE)

        pipette.move_to(well.top())
        protocol.pause(
            "Slot "
            + slot_label
            + ", well "
            + well_name
            + ": Is the tip centered above the well? "
            "If YES, press Resume. If NO, press Stop and fix offsets in the App."
        )

        # Quick edge check helps catch left/right and front/back errors
        edges = [
            (well._from_center_cartesian(x=-1, y=0, z=1), "left edge"),
            (well._from_center_cartesian(x=1, y=0, z=1), "right edge"),
            (well._from_center_cartesian(x=0, y=-1, z=1), "front edge"),
            (well._from_center_cartesian(x=0, y=1, z=1), "back edge"),
        ]
        for edge_point, edge_name in edges:
            set_speeds(MOVE_RATE)
            pipette.move_to(types.Location(point=edge_point, labware=None))
            protocol.pause(
                "Slot "
                + slot_label
                + ", well "
                + well_name
                + " "
                + edge_name
                + ": Does the tip sit near that rim? "
                "If YES, press Resume. If NO, press Stop and fix offsets."
            )

        set_speeds(MOVE_RATE)
        pipette.move_to(well.bottom())
        protocol.pause(
            "Slot "
            + slot_label
            + ", well "
            + well_name
            + " BOTTOM: Is the tip just above the well floor (not crashing)? "
            "If YES, press Resume. If NO, press Stop and fix Z / well depth."
        )
        pipette.move_to(well.top())

    def calibrate_block(block, slot_label):
        protocol.pause(
            "Ready to check the resin block in SLOT "
            + slot_label
            + ". Confirm the block is seated flat, then press Resume."
        )
        for well_name in WELL_ORDER:
            check_well(block, slot_label, well_name)
        protocol.pause(
            "Finished all 6 wells on SLOT "
            + slot_label
            + ". Press Resume to continue."
        )

    # --- Start ---
    protocol.pause(
        "SETUP CHECK before moving:\n"
        "1) Resin block in slot 1\n"
        "2) Resin block in slot 4\n"
        "3) 300 uL tip rack in slot 2 with a tip in A1\n"
        "4) Left P300 is empty\n"
        "5) Stay beside the robot and keep the physical Stop accessible\n"
        "Press Resume when ready."
    )

    set_speeds(MOVE_RATE)
    pipette.pick_up_tip(tiprack["A1"])
    protocol.pause(
        "Tip picked up. Confirm it is seated firmly, then press Resume."
    )

    calibrate_block(block_slot_1, SLOT_BLOCK_1)
    calibrate_block(block_slot_4, SLOT_BLOCK_4)

    set_speeds(1.0)
    pipette.return_tip()
    protocol.comment(
        "Resin block calibration check finished for slots 1 and 4. "
        "If every pause looked good, save / accept the labware offsets in the "
        "Opentrons App before using these blocks in an experiment."
    )
    protocol.pause(
        "ALL DONE. Tip has been returned. "
        "Record whether slots 1 and 4 both looked correct, then press Resume."
    )
