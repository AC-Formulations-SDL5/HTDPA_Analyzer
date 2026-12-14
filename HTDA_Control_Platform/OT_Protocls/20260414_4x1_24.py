from opentrons import protocol_api

# metadata
metadata = {
    "author": "Mahdi Rastegar - Modified for Release Experiment",
    "apiLevel": "2.8"
}

# Protocol for Release Experiment
# 1- manually loadings at lower row at HTDA block
# 2- OT wait 5 minutes before starting from the moment we loaded sample manually
# 3- OT will take sample from upper row and transfer to Microplate 250 ul
# 4- OT replace media with 250 ul from reservoir to upper row
# 5- OT will repeat step 3 and 4 for 24 times with 12 minutes interval (using rows A-D for first 12, E-H for next 12)

# protocol run function
def run(protocol: protocol_api.ProtocolContext):
    
    # labware
    release_experiment_1 = protocol.load_labware("sdl5_4_channel_apparatus_12ul", location="4")
    
    tiprack_1 = protocol.load_labware("opentrons_96_tiprack_300ul", location="2")
    # tiprack_2 = protocol.load_labware("opentrons_96_tiprack_300ul", location="5")

    
    release_sample = protocol.load_labware("greiner_96_wellplate_382ul", location="3")
    release_media = protocol.load_labware("calab_8_tuberack_20000ul", location="7")

    # pipettes
    p300 = protocol.load_instrument("p300_single", mount="left", tip_racks=[tiprack_1])
    # p300 = protocol.load_instrument("p300_single", mount="left", tip_racks=[tiprack_1, tiprack_2])

    # experiment setup
    sample_volume = 250  # volume to transfer from upper row to microplate
    media_volume = 250   # volume to replace in upper row from reservoir
    p300.flow_rate.aspirate = 50
    p300.flow_rate.dispense = 50

    def take_sample_from_upper_row(sample_volume, time_point):
        """Take sample from upper row (row A) and transfer to microplate"""
        p300.well_bottom_clearance.dispense = 5
        p300.well_bottom_clearance.aspirate = 2
        
        # Each apparatus cell goes to its corresponding wellplate rows, different columns for each time point
        # Time points 0-11: use rows A,B,C,D; Time points 12-23: use rows E,F,G,H
        if time_point < 12:
            microplate_rows = ['A', 'B', 'C', 'D']
            column_number = time_point + 1  # Columns 1-12 for first set
        else:
            microplate_rows = ['E', 'F', 'G', 'H']
            column_number = (time_point - 12) + 1  # Columns 1-12 for second set
        
        for n in range(4):  # 4 wells A1-A4 from apparatus
            p300.pick_up_tip()
            from_well = 'A' + str(n+1)  # Upper row wells A1, A2, A3, A4 from apparatus
            target_row = microplate_rows[n]  # A1→A, A2→B, A3→C, A4→D
            to_well = target_row + str(column_number)  # A1-A12,B1-B12,C1-C12,D1-D12, then E1-E12,F1-F12,G1-G12,H1-H12
            p300.transfer(
                sample_volume,
                release_experiment_1[from_well],
                release_sample[to_well],
                blow_out=True,
                blowout_location='destination well',
                new_tip='never'
            )
            p300.return_tip()

    def replace_media_in_upper_row(media_volume):
        """Replace media with 250 ul from reservoir to upper row"""
        p300.well_bottom_clearance.dispense = 3
        p300.well_bottom_clearance.aspirate = 3
        
        for n in range(4):  # 4 wells A1-A4
            p300.pick_up_tip()
            from_well = 'A' + str(n+1)  # Reservoir wells A1, A2, A3, A4
            to_well = 'A' + str(n+1)    # Upper row wells A1, A2, A3, A4
            p300.transfer(
                media_volume,
                release_media[from_well],
                release_experiment_1[to_well],
                blow_out=True,
                blowout_location='destination well',
                new_tip='never'
            )
            p300.return_tip()

    # Run the protocol
    protocol.comment("Step 1: Manual loading completed at lower row of HTDA block")
    protocol.comment("Step 2: Waiting 5 minutes before starting automated protocol")
    
    # Wait 5 minutes for manual loading
    protocol.delay(minutes=5)
    
    # Repeat sampling and media replacement 24 times with 12-minute intervals
    for time_point in range(24):
        # Reset tip racks after 12 time points to reuse tips for the next 12 time points
        #--------------------------------------#
        if time_point == 12:
            p300.reset_tipracks()
            protocol.comment("Tip rack reset: reusing tiprack in location 2 for time points 13-24")
        #--------------------------------------#
        protocol.comment(f"Starting time point {time_point + 1} of 24")
        
        # Step 3: Take sample from upper row and transfer to microplate
        protocol.comment(f"Step 3: Taking {sample_volume} µL sample from upper row to microplate")
        take_sample_from_upper_row(sample_volume, time_point)
        
        # Step 4: Replace media with 250 µL from reservoir to upper row
        protocol.comment(f"Step 4: Replacing with {media_volume} µL fresh media from reservoir")
        replace_media_in_upper_row(media_volume)
        
        # Wait 12 minutes before next cycle (except after the last cycle)
        if time_point < 23:  # Don't wait after the 24th and final time point
            protocol.comment("Waiting 12 minutes before next sampling time point")
            protocol.delay(minutes=12)
    
    protocol.comment("Release experiment protocol completed!")
