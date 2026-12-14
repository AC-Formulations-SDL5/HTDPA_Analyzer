# Default baud rate for serial communication
DEFAULT_BAUD_RATE = 38400

# Mapping of reader names to their corresponding numerical values
READER_NAME_TO_TYPE = {
    "ELx800": 2,
    "ELx808": 3,
    "Synergy HT": 6,
    "FLx800": 7,
    "Powerwave": 8,
    "Synergy2": 10,
    "PowerwaveXS 2": 11,
    "Synergy Mx": 13,
    "Epoch": 14,
    "Synergy H4": 15,
    "Synergy H1": 16,
    "Eon": 17,
    "Synergy Neo": 18,
    "Cytation3": 19,
    "Synergy HTX": 20,
    "Cytation5": 21,
    "Epoch 2": 22,
    "Synergy Neo2": 23,
    "Lionheart FX": 24,
    "800TS": 25,
    "Cytation1": 26,
    "Synergy LX": 27,
    "Lionheart FX": 28,
    "Cytation7": 29,
    "LogPhase600": 30,
    "Cytation C10": 31,
}

E_READER_STATUS_CODES = {
    0: "eReaderStatus_OK (The reader is ready and has no current error status)",
    -1: "eReaderStatus_Busy (The reader is busy)",
    -2: "eReaderStatus_NotCommunicating (The reader is not communicating)",
    -3: "eReaderStatus_NotConfigured (No reader has been configured)",
}


# Define a mapping from status codes to descriptions
READ_STATUS_DESCRIPTIONS = {
    0: "Not Started",
    1: "In Progress",
    2: "Aborted",
    3: "Paused",
    4: "Error",
    5: "Completed"
}

TEMPERATURE_STATUS_DESCRIPTIONS = {
    -3: "Temperature Not Supported",
    -2: "Temperature Invalid",
    -1: "Temperature Not Initialized",
     1: "Temperature Retrieved Directly from Reader",
     2: "Temperature Obtained with Reader Data"
}

TEMP_ERROR_MESSAGES = {
    -2145: "No reader is configured.",
    -523: "The reader is not connected.",
    -2019: "The reader is busy (e.g., a read is in progress).",
    -624: "The reader does not have an incubator.",
    -623: "The temperature or gradient value is outside of the supported range.",
    -5: "The reader does not support a temperature gradient.",
}

