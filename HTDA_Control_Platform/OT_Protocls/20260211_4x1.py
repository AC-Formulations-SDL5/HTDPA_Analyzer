from opentrons import protocol_api

# metadata
metadata = {
    "author": "Zeqing Bao",
    "apiLevel": "2.8"
}

# protocol run function
def run(protocol: protocol_api.ProtocolContext):
    
    # input up to 12 timepoints in HOURS
    # start this protocol when the first sampling happens
    #time_points = [0.25, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 6]
    # time_points = [0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55]
    time_points = [0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11]


    # labware
    release_experiment_1 = protocol.load_labware("sdl_8_wellplate_8000ul", location="4")
#    release_experiment_1 = protocol.load_labware("calab_8_tuberack_20000ul", location="4")
#    release_experiment_2 = protocol.load_labware("sdl5_8_well_dissolution_plate_v14", location="4")

    tiprack_1 = protocol.load_labware("opentrons_96_tiprack_300ul", location="2")
    tiprack_2 = protocol.load_labware("opentrons_96_tiprack_300ul", location="5")

    # release_sample = protocol.load_labware("cellstart_96_wellplate_300ul", location="3")
    release_sample = protocol.load_labware("greiner_96_wellplate_382ul", location="3")
    release_media = protocol.load_labware("calab_8_tuberack_20000ul", location="7")


    # pipettes
    p300 = protocol.load_instrument("p300_single", mount="left", tip_racks=[tiprack_1, tiprack_2])

    # experiment setup
    downtime = 0  # in HOURS
    release_sample_volume = 250
    sample_loading_volume = 250
    p300.flow_rate.aspirate = 50
    p300.flow_rate.dispense = 50


    def dissolution(release_sample_volume, well_plate_col):

        p300.well_bottom_clearance.dispense = 5
        p300.well_bottom_clearance.aspirate = 2


        rows_1 = ['A', 'B', 'C', 'D']
        rows_2 = ['E', 'F', 'G', 'H']

        rows = [rows_1, rows_2]
#        release_experiments = [release_experiment_1, release_experiment_2]
        release_experiments = [release_experiment_1]

        for i in range(len(release_experiments)):
            release_experiment = release_experiments[i]
            row = rows[i]

            for n in range(len(rows_1)):
                p300.pick_up_tip()
                from_well = 'B' + str(n+1)  # Adjust for 1-based indexing in well names
                to_well = row[n] + str(well_plate_col)
                p300.transfer(
                    release_sample_volume,
                    release_experiment[from_well],
                    release_sample[to_well],
                    blow_out=True,
                    blowout_location='destination well',
                    new_tip='never'
                )
                p300.drop_tip()



    def fill_up(type):
        p300.well_bottom_clearance.dispense = 3
        p300.well_bottom_clearance.aspirate = 3

        if type == 'sample_filling':
            row = 'A'
            fill_vol = sample_loading_volume
        if type == 'media_filling':
            row = 'B'
            fill_vol = release_sample_volume
#        for release_experiment in [release_experiment_1, release_experiment_2]:
        for release_experiment in [release_experiment_1]:

            for n in range(4):
                p300.pick_up_tip()
                from_well = row + str(n+1)  # Adjust for 1-based indexing in well names
                to_well = row + str(n+1)  # Adjust for 1-based indexing in well names
                p300.transfer(
                    fill_vol,
                    release_media[from_well],
                    release_experiment[to_well],
                    blow_out=True,
                    blowout_location='destination well',
                    new_tip='never'
                )
                p300.drop_tip()



    # Run the protocol
    fill_up('media_filling')
    for n in range(len(time_points)):

        time_point = time_points[n]
        if n == 0:
            # Handle subsequent time points with delays
            time_interval = time_points[n] - 0
            protocol.delay(minutes = time_interval * 60)
            dissolution(release_sample_volume, n+1)  # Adjusted for 1-based column indexing
        else:
            # Handle subsequent time points with delays
            time_interval = time_points[n] - time_points[n-1] - downtime
            protocol.delay(minutes = time_interval * 60)
            dissolution(release_sample_volume, n+1)  # Adjusted for 1-based column indexing
        fill_up('sample_filling')
