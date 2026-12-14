from opentrons import protocol_api

# metadata
metadata = {
    "author": "Mahdi Rastegar - Modified for Release Experiment",
    "apiLevel": "2.8"
}

# Protocol for Release Experiment - 2 Apparatus (Way 1 & Way 2)
# 1- Manually load samples at lower row of HTDA block for both apparatus
# 2- OT waits 5 minutes before starting (time for manual loading to settle)
# 3- OT takes 250 µL sample from upper row of apparatus → transfers to microplate
# 4- OT replaces 250 µL fresh media from reservoir → upper row of apparatus
# 5- Steps 3 & 4 are done for Way 1 first, then immediately for Way 2, before moving to next time point
# 6- Repeated 24 times with 12-minute intervals (rows A-D for time points 1-12, rows E-H for 13-24)
# Tip usage: 16 tips/time point (4 sample + 4 media per way × 2 ways)
#            12 time points × 16 tips = 192 tips → exactly fills one full tiprack (96 tips × 2 racks)
#            Tip racks are reset at time point 13 to reuse both racks for the second half

# protocol run function
def run(protocol: protocol_api.ProtocolContext):

    # --- Labware ---
    # Way 1: SDL5 apparatus (standard orientation) placed at slot 4
    release_experiment_1 = protocol.load_labware("sdl5_4_channel_apparatus_12ul", location="4")
    # Way 2: SDL5 apparatus (90° rotated orientation) placed at slot 1
    release_experiment_2 = protocol.load_labware("sdl5_4_channel_apparatus_12ul_90degree", location="1")

    # Tip rack for Way 1 (slots A1–H12, used for time points 1-12 then reset for 13-24)
    tiprack_1 = protocol.load_labware("opentrons_96_tiprack_300ul", location="5")
    # Tip rack for Way 2 (slots A1–H12, used for time points 1-12 then reset for 13-24)
    tiprack_2 = protocol.load_labware("opentrons_96_tiprack_300ul", location="2")

    # Collection microplate for Way 1 samples (96-well, Greiner 382 µL)
    release_sample_1 = protocol.load_labware("greiner_96_wellplate_382ul", location="6")
    # Collection microplate for Way 2 samples (96-well, Greiner 382 µL)
    release_sample_2 = protocol.load_labware("greiner_96_wellplate_382ul", location="3")

    # Shared media reservoir (8-tube rack, 20 mL per tube) — same source for both ways
    release_media = protocol.load_labware("calab_8_tuberack_20000ul", location="7")

    # --- Pipette ---
    # P300 single-channel on left mount; both tipracks registered so OT auto-advances through them
    p300 = protocol.load_instrument("p300_single", mount="left", tip_racks=[tiprack_1, tiprack_2])

    # --- Experiment parameters ---
    sample_volume = 250  # µL to aspirate from apparatus upper row and dispense into microplate
    media_volume = 250   # µL to aspirate from reservoir and dispense back into apparatus upper row
    p300.flow_rate.aspirate = 50  # slow aspirate (µL/s) to avoid disturbing the sample layer
    p300.flow_rate.dispense = 50  # slow dispense (µL/s) to avoid splashing into the well

    # --- Helper function: collect sample from apparatus upper row → microplate ---
    # apparatus   : labware object (release_experiment_1 or release_experiment_2)
    # sample_plate: labware object (release_sample_1 or release_sample_2)
    # tiprack     : labware object (tiprack_1 for Way 1, tiprack_2 for Way 2)
    # sample_volume: µL to transfer
    # time_point  : 0-indexed counter (0–23); controls which column and row set to use
    def take_sample_from_upper_row(apparatus, sample_plate, tiprack, sample_volume, time_point):
        p300.well_bottom_clearance.dispense = 5  # mm above well bottom when dispensing (avoids tip submersion)
        p300.well_bottom_clearance.aspirate = 2  # mm above well bottom when aspirating (close to liquid surface)

        # Determine target row group and column on the microplate:
        #   Time points  0-11 → rows A,B,C,D | columns 1-12
        #   Time points 12-23 → rows E,F,G,H | columns 1-12 (second half of 96-well plate)
        if time_point < 12:
            microplate_rows = ['A', 'B', 'C', 'D']      # first 4 rows for the first 12 time points
            column_number = time_point + 1               # column 1 at time point 0, column 12 at time point 11
        else:
            microplate_rows = ['E', 'F', 'G', 'H']      # next 4 rows for time points 12-23
            column_number = (time_point - 12) + 1        # column 1 again at time point 12, column 12 at time point 23

        # Tip column to use: columns 1-12 for time points 0-11, then 1-12 again after rack reset at time point 12
        tip_column = (time_point % 12) + 1               # e.g. time_point 0 → col 1, time_point 11 → col 12, time_point 12 → col 1
        tip_rows = ['A', 'B', 'C', 'D']                  # rows A-D of the tip column used for sample collection

        # Loop over the 4 channels of the apparatus (wells A1–A4 in the upper row)
        for n in range(4):
            tip_well = tip_rows[n] + str(tip_column)     # e.g. 'A1','B1','C1','D1' for time_point 0
            p300.pick_up_tip(tiprack[tip_well])          # pick up from the designated tiprack at the exact well position
            from_well = 'A' + str(n+1)                  # source: apparatus upper-row well (A1, A2, A3, A4)
            target_row = microplate_rows[n]              # destination row: A1→row A, A2→row B, A3→row C, A4→row D (or E-H)
            to_well = target_row + str(column_number)    # final destination well, e.g. "A3" for time point 2, channel 1
            p300.transfer(
                sample_volume,                           # transfer exactly 250 µL
                apparatus[from_well],                    # aspirate from apparatus upper-row well
                sample_plate[to_well],                   # dispense into corresponding microplate well
                blow_out=True,                           # blow out residual volume after dispensing
                blowout_location='destination well',     # blow out inside the destination well (not into waste)
                new_tip='never'                          # tip already picked up above; do not auto-change
            )
            p300.return_tip()                            # return used tip to its original position for potential reuse at reset

    # --- Helper function: refill apparatus upper row from media reservoir ---
    # apparatus   : labware object (release_experiment_1 or release_experiment_2)
    # tiprack     : labware object (tiprack_1 for Way 1, tiprack_2 for Way 2)
    # media_volume: µL to transfer
    # time_point  : 0-indexed counter (0–23); used to compute which tip column to use
    def replace_media_in_upper_row(apparatus, tiprack, media_volume, time_point):
        p300.well_bottom_clearance.dispense = 3  # mm above well bottom when dispensing media
        p300.well_bottom_clearance.aspirate = 3  # mm above well bottom when aspirating from reservoir tube

        # Same tip column as sample collection for this time point (rows E-H = lower half of column)
        tip_column = (time_point % 12) + 1               # e.g. time_point 0 → col 1, time_point 11 → col 12, time_point 12 → col 1
        tip_rows = ['E', 'F', 'G', 'H']                  # rows E-H of the tip column used for media replacement

        # Loop over the 4 channels — one media tube per channel (A1–A4 in the reservoir)
        for n in range(4):
            tip_well = tip_rows[n] + str(tip_column)     # e.g. 'E1','F1','G1','H1' for time_point 0
            p300.pick_up_tip(tiprack[tip_well])          # pick up from the designated tiprack at the exact well position
            from_well = 'A' + str(n+1)                  # source: reservoir tube (A1, A2, A3, A4)
            to_well = 'A' + str(n+1)                    # destination: same-numbered upper-row well in apparatus
            p300.transfer(
                media_volume,                            # transfer exactly 250 µL fresh media
                release_media[from_well],                # aspirate from shared media reservoir
                apparatus[to_well],                      # dispense into apparatus upper-row well
                blow_out=True,                           # blow out residual to ensure full volume delivered
                blowout_location='destination well',     # blow out inside the apparatus well
                new_tip='never'                          # tip already picked up above; do not auto-change
            )
            p300.return_tip()                            # return tip to rack

    # =========================================================================
    # Main protocol execution
    # =========================================================================
    protocol.comment("Step 1: Manual loading completed at lower row of HTDA block (both apparatus)")
    protocol.comment("Step 2: Waiting 5 minutes before starting automated protocol")

    protocol.delay(minutes=5)  # 5 min pause to allow manual sample loading to settle before automation begins

    # 24-cycle loop: one cycle = sample collection + media replacement for Way 1, then Way 2
    for time_point in range(24):  # time_point is 0-indexed: 0 = first sample, 23 = last sample

        # --- Tip rack reset at the midpoint ---
        # Each time point uses 16 tips (4 sample + 4 media) × 2 ways = 16 tips
        # 12 time points × 16 tips = 192 tips = exactly 2 full tip racks (96 × 2)
        # At time point 12, both racks are empty → reset so returned tips can be reused
        #--------------------------------------#
        if time_point == 12:
            p300.reset_tipracks()  # mark all tip positions as available again in both racks
            protocol.comment("Tip rack reset: reusing both tipracks (locations 5 and 2) for time points 13-24")
        #--------------------------------------#

        protocol.comment(f"Starting time point {time_point + 1} of 24")

        # --- Way 1: apparatus slot 4, tiprack_1 slot 5, sample plate slot 6 ---
        # Uses rows A-D of tiprack_1 column for sample, rows E-H of same column for media
        protocol.comment(f"Way 1 - Collecting {sample_volume} µL sample (tiprack_1 col {(time_point % 12) + 1}, rows A-D)")
        take_sample_from_upper_row(release_experiment_1, release_sample_1, tiprack_1, sample_volume, time_point)

        protocol.comment(f"Way 1 - Replacing {media_volume} µL fresh media (tiprack_1 col {(time_point % 12) + 1}, rows E-H)")
        replace_media_in_upper_row(release_experiment_1, tiprack_1, media_volume, time_point)

        # --- Way 2: apparatus slot 1, tiprack_2 slot 2, sample plate slot 3 ---
        # Uses rows A-D of tiprack_2 column for sample, rows E-H of same column for media
        protocol.comment(f"Way 2 - Collecting {sample_volume} µL sample (tiprack_2 col {(time_point % 12) + 1}, rows A-D)")
        take_sample_from_upper_row(release_experiment_2, release_sample_2, tiprack_2, sample_volume, time_point)

        protocol.comment(f"Way 2 - Replacing {media_volume} µL fresh media (tiprack_2 col {(time_point % 12) + 1}, rows E-H)")
        replace_media_in_upper_row(release_experiment_2, tiprack_2, media_volume, time_point)

        # Wait 12.5 minutes between time points; skip delay after the final (24th) time point
        if time_point < 23:
            protocol.comment(f"Time point {time_point + 1} complete. Waiting 12.5 minutes before time point {time_point + 2}.")
            protocol.delay(minutes=12.5)  # 12.5-minute interval between consecutive sampling cycles

    protocol.comment("Release experiment protocol completed! All 24 time points collected for both Way 1 and Way 2.")
