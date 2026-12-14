from opentrons import protocol_api, types

# metadata
metadata = {
    "author": "Mahdi Rastegar - Single Apparatus Revision",
    "apiLevel": "2.8"
}

# Protocol for Release Experiment - 1 Apparatus
# 1- Manually load samples at lower row of HTDA block
# 2- OT waits 5 minutes before starting (time for manual loading to settle)
# 3- OT removes lid from active microplate and parks it on lid holder
# 4- OT takes 250 uL sample from upper row of apparatus -> transfers to microplate
# 5- OT places lid back on microplate (to seal collected sample)
# 6- OT replaces 250 uL fresh media from reservoir -> upper row of apparatus (using 4 fixed reusable tips)
# 7- Repeated 24 times with 12.5-minute intervals
#    - Time points 1-12 -> plate at slot 6 using tiprack at slot 5
#    - Time points 13-24 -> plate at slot 3 using tiprack at slot 2


# def custom pick up(handler, instr, well plate, well num, offsets):
#     # Go to location
#     handler.move(instr, well_plate, well_num, "TOP", offsets, (0.5, -0.5, 8))
#     time.sleep(0.5)

#     # Go to desired depth
#     handler.move(instr, well plate, well num, "TOP", (offsets[0], offsets[1], offsets[2] - 8.8), (0,
#     # Go back after going to depth and picking up tip
#     #for calibration
#     # ac_wait()
#     handler.move(instr, well plate, well_num, "TOP", offsets, (0, 0, 0))
#     time.sleep(0.5)
#     # Lie and pick up a ghost tip
#     # handler.pick_up_tip(instr, None, None)

# def basf1(handler, wells):
#     custom pick_up (handler, "RIGHT", 7, "D6", 32)  # Pick up lid from D6 of tiprack in slot 7
#     handler.pick_up_tip("RIGHT", 5, "E7")           # Invisible tip rack
#     handler.drop_tip("RIGHT", 4, "D6")              # Place on lid holder or other well plate

def run(protocol: protocol_api.ProtocolContext):
    # --- Labware ---
    # Single SDL5 apparatus (standard orientation) at slot 1
    release_experiment = protocol.load_labware("sdl5_4_channel_apparatus_12ul", location="1")

    # Keep both tipracks in original positions
    tiprack_1 = protocol.load_labware("opentrons_96_tiprack_300ul", location="5")
    tiprack_2 = protocol.load_labware("opentrons_96_tiprack_300ul", location="2")

    # Keep both collection plates in original positions
    release_sample_1 = protocol.load_labware("greiner_96_wellplate_382ul", location="6")
    release_sample_2 = protocol.load_labware("greiner_96_wellplate_382ul", location="3")

    # Shared media reservoir
    release_media = protocol.load_labware("calab_8_tuberack_20000ul", location="7")

    # Lids in original positions
    lid_1 = protocol.load_labware("opentrons_96_tiprack_300ul", location="8")
    lid_2 = protocol.load_labware("opentrons_96_tiprack_300ul", location="9")

    # --- Pipette ---
    # Left pipette: all liquid handling (sample collection + media replacement).
    p300 = protocol.load_instrument("p300_single", mount="left", tip_racks=[tiprack_1, tiprack_2])
    # Right pipette: mechanical lid handling via pick_up_tip/drop_tip at calibrated points.
    lid_tool = protocol.load_instrument("p300_single", mount="right")

    # --- Parameters ---
    sample_volume = 250
    media_volume = 250
    # Lid holder and plate are treated like a 96-well grid; D6 + XY offset hits physical lid center.
    lid_center_well = "D6"
    lid_center_xy_offset = (0.5, -0.5)
    p300.flow_rate.aspirate = 50
    p300.flow_rate.dispense = 50

    def take_sample_from_upper_row(apparatus, sample_plate, sample_tiprack, sample_cycle_idx):
        # Sample aspiration/dispense heights tuned for the apparatus + destination plate.
        p300.well_bottom_clearance.dispense = 5
        p300.well_bottom_clearance.aspirate = 2

        # Each half (12 time points) maps to rows A-D, columns 1-12 on the active plate.
        microplate_rows = ["A", "B", "C", "D"]
        column_number = sample_cycle_idx + 1
        tip_rows = ["A", "B", "C", "D"]

        for n in range(4):
            # For each channel position, map apparatus A1-A4 -> active plate row/column.
            tip_well = tip_rows[n] + str(column_number)
            from_well = "A" + str(n + 1)
            to_well = microplate_rows[n] + str(column_number)

            p300.pick_up_tip(sample_tiprack[tip_well])
            p300.transfer(
                sample_volume,
                apparatus[from_well],
                sample_plate[to_well],
                blow_out=True,
                blowout_location="destination well",
                new_tip="never",
            )
            p300.return_tip()

    def lid_top_with_xy_offset(target_well, z_height, xy_offset):
        # Build a centered lid contact location from nominal well top + calibrated XY shift.
        return target_well.top(z=z_height).move(types.Point(x=xy_offset[0], y=xy_offset[1], z=0))

    def custom_lid_approach(instr, target_well, z_offset=0, approach_z=8, lid_depth=8.8, xy_offset=(0.5, -0.5)):
        # Mimics the old custom sequence: approach above lid, descend to grip depth, retract.
        instr.move_to(lid_top_with_xy_offset(target_well, z_offset + approach_z, xy_offset))
        protocol.delay(seconds=0.5)
        instr.move_to(lid_top_with_xy_offset(target_well, z_offset - lid_depth, xy_offset))
        protocol.delay(seconds=0.5)
        instr.move_to(lid_top_with_xy_offset(target_well, z_offset, xy_offset))
        protocol.delay(seconds=0.5)

    def remove_lid_from_microplate(sample_plate, lid_holder, lid_position="D6"):
        plate_center = sample_plate[lid_center_well]
        holder_well = lid_holder[lid_position]

        # Pick lid from plate center using right-mount tool, then park it on holder.
        custom_lid_approach(lid_tool, plate_center, z_offset=0, xy_offset=lid_center_xy_offset)
        lid_tool.pick_up_tip(lid_top_with_xy_offset(plate_center, 0, lid_center_xy_offset))
        lid_tool.move_to(lid_top_with_xy_offset(holder_well, 10, lid_center_xy_offset))
        custom_lid_approach(lid_tool, holder_well, z_offset=0, xy_offset=lid_center_xy_offset)
        lid_tool.drop_tip(lid_top_with_xy_offset(holder_well, 0, lid_center_xy_offset))

    def place_lid_on_microplate(sample_plate, lid_holder, lid_position="D6"):
        plate_center = sample_plate[lid_center_well]
        holder_well = lid_holder[lid_position]

        # Pick lid from holder and place it back at plate center.
        custom_lid_approach(lid_tool, holder_well, z_offset=0, xy_offset=lid_center_xy_offset)
        lid_tool.pick_up_tip(lid_top_with_xy_offset(holder_well, 0, lid_center_xy_offset))
        lid_tool.move_to(lid_top_with_xy_offset(plate_center, 10, lid_center_xy_offset))
        custom_lid_approach(lid_tool, plate_center, z_offset=0, xy_offset=lid_center_xy_offset)
        lid_tool.drop_tip(lid_top_with_xy_offset(plate_center, 0, lid_center_xy_offset))

    def replace_media_in_upper_row(apparatus, media_tiprack):
        # Media refill uses reusable tips and slightly deeper dispense to ensure delivery.
        p300.well_bottom_clearance.dispense = 3
        p300.well_bottom_clearance.aspirate = 3

        # Fixed reusable media tips: E1-E4 of the selected media tiprack.
        for n in range(4):
            media_tip = "E" + str(n + 1)
            from_well = "A" + str(n + 1)
            to_well = "A" + str(n + 1)

            p300.pick_up_tip(media_tiprack[media_tip])
            p300.transfer(
                media_volume,
                release_media[from_well],
                apparatus[to_well],
                blow_out=True,
                blowout_location="destination well",
                new_tip="never",
            )
            p300.return_tip()

    # =========================================================================
    # Main protocol execution
    # =========================================================================
    protocol.comment("Step 1: Manual loading completed at lower row of HTDA block")
    protocol.comment("Step 2: Waiting 5 minutes before starting automated protocol")
    protocol.delay(minutes=5)

    for time_point in range(24):
        # First 12 time points use plate/tiprack set 1. Last 12 use set 2.
        if time_point < 12:
            active_plate = release_sample_1
            active_tiprack = tiprack_1
            active_lid = lid_1
            cycle_idx = time_point
            active_set_name = "Set 1 (plate slot 6, tiprack slot 5)"
        else:
            active_plate = release_sample_2
            active_tiprack = tiprack_2
            active_lid = lid_2
            cycle_idx = time_point - 12
            active_set_name = "Set 2 (plate slot 3, tiprack slot 2)"

        # Each loop performs: lid off -> sample transfer -> lid on -> media replacement.
        protocol.comment(f"Starting time point {time_point + 1} of 24 using {active_set_name}")

        protocol.comment("Removing lid from active microplate")
        remove_lid_from_microplate(active_plate, active_lid, lid_position=lid_center_well)

        protocol.comment(
            f"Collecting {sample_volume} uL sample (column {cycle_idx + 1}, rows A-D of active tiprack)"
        )
        take_sample_from_upper_row(
            release_experiment,
            active_plate,
            active_tiprack,
            cycle_idx,
        )

        protocol.comment("Placing lid on active microplate")
        place_lid_on_microplate(active_plate, active_lid, lid_position=lid_center_well)

        protocol.comment(
            f"Replacing {media_volume} uL fresh media using fixed tips E1-E4 of active tiprack"
        )
        replace_media_in_upper_row(release_experiment, active_tiprack)

        if time_point < 23:
            protocol.comment(
                f"Time point {time_point + 1} complete. Waiting 12.5 minutes before time point {time_point + 2}."
            )
            protocol.delay(minutes=12.5)

    protocol.comment("Release experiment protocol completed! All 24 time points collected.")
