from opentrons import protocol_api, types
import json

metadata = {
    "protocolName": 'HTDA test: Resin block wells',
    "author": "HTDA",
    "description": "Compiled HTDA sampling schedule with dual resin blocks and lid handling.",
    "apiLevel": "2.18",
}

# --- Run parameters (edit here if you must change a compiled file) ---
N_SAMPLES = 1
EQUILIBRATION_MIN = 5.0
INTERVAL_MIN = 12.0
SAMPLE_UL = 100.0
MEDIA_UL = 100.0
CHANNELS = 6
COLS_PER_PLATE = 12
REUSE_TIPS = True
REUSE_TIPS_AFTER = 12
TIPRACK_SLOTS = ['2']
PLATE_SLOTS = ['3']
CHANNEL_SOURCES = [('4', 'A1'), ('4', 'B1'), ('4', 'C1'), ('1', 'A1'), ('1', 'B1'), ('1', 'C1')]
MEDIA_WELLS = ['A1', 'A2', 'A3', 'A4', 'B1', 'B2']
PLATE_ROWS = ['A', 'B', 'C', 'D', 'E', 'F']
# Progress comments, written by the dashboard planner. The dashboard matches these
# to its timeline, so edit the labels in ot_planner.py, not here.
STEP_LABELS = json.loads('{"load": "Manual loading completed on right column of resin blocks", "eq": "Waiting 5 min before first sample", "time-1": "Time point 1 of 1", "lid-off-1": "Removing lid from wellplate in slot 3", "sample-1": "Collecting 100 uL sample to slot 3 column 1 rows ABCDEF", "lid-on-1": "Placing lid on wellplate in slot 3", "media-1": "Replacing 100 uL media from vials A1–B2 (channels 1–6)", "done": "Release experiment protocol completed"}')
# Exact [slot, well] for every P300 tip, planned by the dashboard (ot_planner.tip_map).
# media[channel] is reused every refill; sample[time_point][channel] is one tip each.
# Explicit locations are required: return_tip() does not make a tip available to
# automatic tip tracking again.
TIP_MAP = json.loads('{"media": [["2", "A1"], ["2", "B1"], ["2", "C1"], ["2", "D1"], ["2", "E1"], ["2", "F1"]], "sample": [[["2", "G1"], ["2", "H1"], ["2", "A2"], ["2", "B2"], ["2", "C2"], ["2", "D2"]]]}')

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

LID_CENTER_WELL = 'D6'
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

APPARATUS_DEF = json.loads('{"ordering":[["A1","B1","C1"],["A2","B2","C2"]],"brand":{"brand":"HTDA","brandId":["new_resin_block_2x3"]},"metadata":{"displayName":"HTDA new resin block 2x3","displayCategory":"wellPlate","displayVolumeUnits":"\\u00b5L","tags":[]},"dimensions":{"xDimension":128.0,"yDimension":85.0,"zDimension":61.6},"wells":{"A1":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":50.0,"y":72.5,"z":40.8},"B1":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":50.0,"y":42.5,"z":40.8},"C1":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":50.0,"y":12.5,"z":40.8},"A2":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":78.0,"y":72.5,"z":40.8},"B2":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":78.0,"y":42.5,"z":40.8},"C2":{"depth":20.8,"totalLiquidVolume":12,"shape":"circular","diameter":22.0,"x":78.0,"y":12.5,"z":40.8}},"groups":[{"metadata":{"wellBottomShape":"u"},"wells":["A1","B1","C1","A2","B2","C2"]}],"parameters":{"format":"irregular","quirks":[],"isTiprack":false,"isMagneticModuleCompatible":false,"loadName":"htda_new_resin_block_2x3"},"namespace":"custom_beta","version":1,"schemaVersion":2,"cornerOffsetFromSlot":{"x":0,"y":0,"z":0}}')
MEDIA_DEF = json.loads('{"ordering":[["A1","B1"],["A2","B2"],["A3","B3"],["A4","B4"]],"brand":{"brand":"CALAB","brandId":[]},"metadata":{"displayName":"CALAB 8 Tube Rack with Generic 20 mL","displayCategory":"tubeRack","displayVolumeUnits":"\\u00b5L","tags":[]},"dimensions":{"xDimension":127.76,"yDimension":85.47,"zDimension":60.75},"wells":{"A1":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":16.5,"y":68.97,"z":5.2},"B1":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":16.5,"y":37.97,"z":5.2},"A2":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":47.5,"y":68.97,"z":5.2},"B2":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":47.5,"y":37.97,"z":5.2},"A3":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":78.5,"y":68.97,"z":5.2},"B3":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":78.5,"y":37.97,"z":5.2},"A4":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":109.5,"y":68.97,"z":5.2},"B4":{"depth":55.55,"totalLiquidVolume":20000,"shape":"circular","diameter":27.15,"x":109.5,"y":37.97,"z":5.2}},"groups":[{"brand":{"brand":"Generic","brandId":[]},"metadata":{"wellBottomShape":"flat","displayCategory":"tubeRack"},"wells":["A1","B1","A2","B2","A3","B3","A4","B4"]}],"parameters":{"format":"irregular","quirks":[],"isTiprack":false,"isMagneticModuleCompatible":false,"loadName":"calab_8_tuberack_20000ul"},"namespace":"custom_beta","version":1,"schemaVersion":2,"cornerOffsetFromSlot":{"x":0,"y":0,"z":0}}')
PLATE_DEF_JSON = '{"ordering":[["A1","B1","C1","D1","E1","F1","G1","H1"],["A2","B2","C2","D2","E2","F2","G2","H2"],["A3","B3","C3","D3","E3","F3","G3","H3"],["A4","B4","C4","D4","E4","F4","G4","H4"],["A5","B5","C5","D5","E5","F5","G5","H5"],["A6","B6","C6","D6","E6","F6","G6","H6"],["A7","B7","C7","D7","E7","F7","G7","H7"],["A8","B8","C8","D8","E8","F8","G8","H8"],["A9","B9","C9","D9","E9","F9","G9","H9"],["A10","B10","C10","D10","E10","F10","G10","H10"],["A11","B11","C11","D11","E11","F11","G11","H11"],["A12","B12","C12","D12","E12","F12","G12","H12"]],"brand":{"brand":"greiner","brandId":["655101","655161","655191"]},"metadata":{"displayName":"Greiner 96 Well Plate 382 \\u00b5L","displayCategory":"wellPlate","displayVolumeUnits":"\\u00b5L","tags":[]},"dimensions":{"yDimension":85.48,"zDimension":14.6,"xDimension":127.76},"wells":{"A1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H1":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":14.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H2":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":23.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H3":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":32.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H4":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":41.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H5":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":50.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H6":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":59.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H7":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":68.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H8":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":77.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H9":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":86.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H10":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":95.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H11":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":104.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"},"A12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":74.24,"geometryDefinitionId":"conicalWell"},"B12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":65.24,"geometryDefinitionId":"conicalWell"},"C12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":56.24,"geometryDefinitionId":"conicalWell"},"D12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":47.24,"geometryDefinitionId":"conicalWell"},"E12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":38.24,"geometryDefinitionId":"conicalWell"},"F12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":29.24,"geometryDefinitionId":"conicalWell"},"G12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":20.24,"geometryDefinitionId":"conicalWell"},"H12":{"shape":"circular","diameter":6.96,"depth":10.9,"totalLiquidVolume":382,"x":113.38,"z":3.7,"y":11.24,"geometryDefinitionId":"conicalWell"}},"groups":[{"wells":["A1","B1","C1","D1","E1","F1","G1","H1","A2","B2","C2","D2","E2","F2","G2","H2","A3","B3","C3","D3","E3","F3","G3","H3","A4","B4","C4","D4","E4","F4","G4","H4","A5","B5","C5","D5","E5","F5","G5","H5","A6","B6","C6","D6","E6","F6","G6","H6","A7","B7","C7","D7","E7","F7","G7","H7","A8","B8","C8","D8","E8","F8","G8","H8","A9","B9","C9","D9","E9","F9","G9","H9","A10","B10","C10","D10","E10","F10","G10","H10","A11","B11","C11","D11","E11","F11","G11","H11","A12","B12","C12","D12","E12","F12","G12","H12"],"metadata":{"wellBottomShape":"flat"}}],"parameters":{"format":"96Standard","quirks":[],"isTiprack":false,"loadName":"greiner_96_wellplate_382ul","isMagneticModuleCompatible":false},"namespace":"opentrons","version":1,"schemaVersion":2,"cornerOffsetFromSlot":{"x":0,"y":0,"z":0},"stackingOffsetWithLabware":{},"stackingOffsetWithModule":{},"allowedRoles":[],"gripperOffsets":{},"innerLabwareGeometry":{"conicalWell":{"sections":[{"shape":"conical","topDiameter":6.96,"bottomDiameter":6.96,"topHeight":10.9,"bottomHeight":8.62},{"shape":"conical","bottomDiameter":7.64,"topDiameter":7.64,"topHeight":8.62,"bottomHeight":7.02},{"shape":"conical","bottomDiameter":6.44,"topDiameter":6.44,"topHeight":7.02,"bottomHeight":5.4},{"shape":"conical","bottomDiameter":6.68,"topDiameter":6.68,"topHeight":5.4,"bottomHeight":3.9},{"shape":"conical","bottomDiameter":6.8,"topDiameter":6.8,"topHeight":3.9,"bottomHeight":2.45},{"shape":"conical","bottomDiameter":7.22,"topDiameter":7.22,"topHeight":2.45,"bottomHeight":0}]}}}'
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

    protocol.pause('Confirm the full HTDA deck and test preparation before Resume. Resin blocks in slots 4 and 1; fresh tip at A1 on the first tip rack; left p300 empty. No liquid required.')
    p300.pick_up_tip(tiprack_1["A1"])
    for channel_index, (slot_name, well_name) in enumerate(CHANNEL_SOURCES):
        source = apparatus_by_slot[slot_name][well_name]
        p300.move_to(source.top())
        protocol.pause("Channel " + str(channel_index + 1) + " (slot " + slot_name + " " + well_name + "): tip centered above well? Resume if yes.")
        p300.move_to(source.bottom(z=2))
        protocol.pause("Channel " + str(channel_index + 1) + " bottom clearance looks safe? Resume if yes.")
        p300.move_to(source.top())
    protocol.pause("Inspect tip after resin-block check, then Resume to return it.")
    p300.return_tip()
    protocol.comment("Calibration test complete; inspect results before accepting calibration.")
    return
