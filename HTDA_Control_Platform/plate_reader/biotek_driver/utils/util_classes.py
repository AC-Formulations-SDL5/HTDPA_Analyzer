from enum import Enum, IntFlag
from typing import List
from dataclasses import dataclass

class PlateTypeSelectionFlag(IntFlag):
    """
    Enumeration for selecting plate types in GetPlateTypeNames method.
    
    Flags can be combined using the bitwise OR operator.
    """
    ePlateTypeSelectionFavorite = 1          # Returned plate types are favorite plates
    ePlateTypeSelectionTypeDefault = 2       # Default Plate Types are included
    ePlateTypeSelectionTypeCustom = 4        # Custom Plate Types are included
    ePlateTypeSelectionHasLid = 8             # Returned plate types have a lid defined

    # Combined Flags
    ePlateTypeSelectionTypeDefaultOrCustom = ePlateTypeSelectionTypeDefault | ePlateTypeSelectionTypeCustom  # 6 All plate types are included

class ReaderControlCommand(Enum):
    eReaderCommand_ShowControlPanel = 0           # Opens the reader control property sheet with all pages supported by the reader.
    eReaderCommand_ControlInformation = 1         # Opens the reader control property sheet with the "Information" page.
    eReaderCommand_ControlDoor = 2                 # Opens the reader control property sheet with the "Door/Carrier" page.
    eReaderCommand_ControlShake = 4                # Opens the reader control property sheet with the "Shake" page.
    eReaderCommand_ControlDispenser = 8            # Opens the reader control property sheet with the "Prime" and "Dispense" pages.
    eReaderCommand_ControlIncubator = 16           # Opens the reader control property sheet with the "Pre-heating" page.
    eReaderCommand_ControlLamp = 32                # Opens the reader control property sheet with the "Lamp Control" page.
    eReaderCommand_ControlPrime = 64               # Opens the reader control property sheet with the "Prime" page.
    eReaderCommand_ControlGasCharge = 128          # Opens the reader control property sheet with the "Gas Charge" page.
    eReaderCommand_DoorIn = 512                    # Moves the carrier in. May prompt for plate type if required.
    eReaderCommand_DoorOut = 1024                  # Moves the carrier out.
    eReaderCommand_CleanObjective = 2048           # Opens the reader control property sheet with the "Clean Objective" page.

class ReaderCharacteristicsID(Enum):
    eAbsorbanceReadSupported = 0
    eAbsorbanceWavelengthMin = 1
    eAbsorbanceWavelengthMax = 2
    eAbsorbanceReadModeCount = 3
    eAbsorbanceReadModeName = 4
    eTemperatureControlOption = 5
    eTemperatureMin = 6
    eTemperatureMax = 7
    eTemperatureGradientMax = 8
    eShakeSupported = 9
    eSerialNumber = 10
    eInstrumentName = 11
    eFilterFluorescenceSupported = 12
    eMonoFluorescenceSupported = 13
    eReaderArchitectureLevel = 14


class TemperatureStatus(Enum):
    """
    Enumeration representing the status of the temperature value returned by GetCurrentTemperature.
    """
    eTemperatureNotSupported = -3               # The reader does not support incubation
    eTemperatureInValid = -2                     # The reader could not determine the current temperature (out of range or incubator malfunction)
    eTemperatureNotInitialized = -1              # Temperature was not measured yet
    eTemperatureDirectFromReader = 1             # Temperature value resulted from a direct query
    eTemperatureObtainedWithReaderData = 2        # Temperature value was captured during the read

@dataclass
class MonoCalTestResults:
    """
    Represents the results of a mono calibration test.
    
    Attributes:
        peak_wavelengths (List[float]): Calculated peak wavelengths.
        errors (List[float]): Differences between expected and calculated peak wavelengths.
    """
    peak_wavelengths: List[float]
    errors: List[float]

@dataclass
class CurrentTemperature:
    """
    Represents the current temperature and its status from the reader.
    
    Attributes:
        temperature_value (int): The integer value of the current temperature.
        temperature_status (TemperatureStatus): The status of the temperature value.
    """
    temperature_value: int
    temperature_status: TemperatureStatus


@dataclass
class CurrentTemperatureFP:
    """
    Represents the current temperature (floating point) and its status from the reader.
    
    Attributes:
        temperature_value (float): The floating point value of the current temperature.
        temperature_status (TemperatureStatus): The status of the temperature value.
    """
    temperature_value: float
    temperature_status: 'TemperatureStatus'


@dataclass
class TemperatureSetPoint:
    """
    Represents the temperature setpoint and gradient from the reader.
    
    Attributes:
        setpoint (int): The reader’s current temperature setpoint.
        gradient (int): The reader’s current temperature gradient.
    """
    setpoint: int
    gradient: int

@dataclass
class SystemTestResult:
    """
    Represents the result of a system test.
    
    Attributes:
        success (bool): Indicates whether the system test was successful.
        details (str): Detailed information about the system test results.
    """
    success: bool
    details: str

class Gen5PlateType(Enum):
    """
    Enumeration for Gen5 Plate Types.
    """
    ePlateTypeStandard = 0        # Standard Plate
    ePlateTypeCalibration = 1     # Calibration Plate

class Gen5CalculationStatus(Enum):
    """
    Enumeration for Gen5 Calculation Statuses.
    
    Attributes:
        eCalculationStatusUnknown (int): The data reduction status is unknown. Only occurs with plates that are not in memory.
        eCalculationNotStarted (int): The data reduction process has not been started. Occurs with plates that have not been read.
        eCalculationRunning (int): The data reduction process has been started but some results may not be available.
        eCalculationPaused (int): The data reduction process was aborted by the user or by Gen5 due to an error.
        eCalculationCompleted (int): Data reduction is completed. All results are available.
    """
    eCalculationStatusUnknown = 48
    eCalculationNotStarted = 49
    eCalculationRunning = 50
    eCalculationPaused = 51
    eCalculationCompleted = 52

class ProtocolDefinitionType:
    """
    Enumerations for the 'enumProtocolDefinitionType'
    used by NewExperimentEx.

    Adjust these values if they differ in your COM interface.
    """
    ProtocolFile = 0
    ProtocolMetadata = 1