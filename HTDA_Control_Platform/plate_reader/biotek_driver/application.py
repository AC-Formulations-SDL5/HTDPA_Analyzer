from .utils.constants import E_READER_STATUS_CODES, TEMPERATURE_STATUS_DESCRIPTIONS, TEMP_ERROR_MESSAGES
import pythoncom
from typing import Any, Optional, List
from .experiment import Experiment
from .ole_handler import OLEHandler
from .utils.util_classes import (
    PlateTypeSelectionFlag, ReaderControlCommand, ReaderCharacteristicsID,
    TemperatureStatus, MonoCalTestResults, CurrentTemperature,
    CurrentTemperatureFP, TemperatureSetPoint, SystemTestResult, ProtocolDefinitionType
)
from .monitors.mono_cal_monitor import MonoCalTestMonitor
from .monitors.system_test_monitor import SystemTestMonitor
from .utils.logger import logger  # Import the configured logger
from win32com.client import VARIANT



class Application(OLEHandler):
    """
    Represents the top-level Gen5 Application COM interface and includes all
    COM-invoking methods related to Biotek device operations.
    """
    def __init__(self, clsid):
        try:
            pythoncom.CoInitialize()
            com_object = pythoncom.new(clsid)
            super().__init__(com_object)
            logger.info("Application COM object initialized successfully.")
        except pythoncom.com_error as e:
            logger.exception(f"COM Error initializing Application with CLSID {clsid}: {e}")
            raise RuntimeError(f"COM Error: {e}") from e
        except Exception as ex:
            logger.exception(f"Unexpected error initializing Application with CLSID {clsid}: {ex}")
            raise RuntimeError(f"Unexpected error initializing Application: {ex}") from ex

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def gen5_version(self) -> str:
        # Tested
        """
        Retrieve the Gen5 version (numeric) as a formatted string.

        :return: The Gen5 version as "Version x.xx" or "Unknown" on error.
        """
        try:
            version = self._invoke_property_get(0x2, result_wanted=True)
            version_str = f"Version {version:.2f}"
            logger.info(f"Gen5 Version retrieved: {version_str}")
            return version_str
        except RuntimeError as e:
            logger.error(f"Error retrieving Gen5 version: {e}")
            return "Unknown"

    @property
    def gen5_build_number(self) -> int:
        # Tested
        """
        Type: long
        Access: Read Only
        Description: The Gen5 build number.

        Example: 15
        """
        try:
            build_number = self._invoke_property_get('Gen5BuildNumber', result_wanted=True)
            logger.info(f"Gen5 Build Number retrieved: {build_number}")
            return build_number
        except RuntimeError as e:
            logger.error(f"Error retrieving Gen5 build number: {e}")
            return -1

    @property
    def gen5_version_string(self) -> str:
        # Tested
        """
        Type: string
        Access: Read Only
        Description: The full Gen5 version string (e.g., "Version 1.03.15")

        Example: "Version 1.03.15"
        """
        try:
            version_str = self._invoke_property_get('Gen5VersionString', result_wanted=True)
            logger.info(f"Gen5 Version String retrieved: {version_str}")
            return version_str
        except RuntimeError as e:
            logger.error(f"Error retrieving Gen5 version string: {e}")
            return "Unknown"

    @property
    def gen5_app_path(self) -> str:
        # Tested
        """
        2.1.1.4 Gen5AppPath
        Type: string
        Access: Read Only
        Description: The path and file name of the Gen5 executable that is currently running.

        :return: A string containing the Gen5 executable path, e.g., "C:\\Program Files\\Agilent\\Gen5\\Gen5.exe"
                 Returns an empty string if the property cannot be retrieved.
        """
        try:
            app_path = self._invoke_property_get('Gen5AppPath', result_wanted=True)
            if app_path:
                logger.info(f"Gen5AppPath retrieved: {app_path}")
                return str(app_path)
            else:
                logger.warning("Gen5AppPath property returned no value.")
                return ""
        except RuntimeError as e:
            logger.error(f"Error retrieving Gen5AppPath property: {e}")
            return ""

    @property
    def database_file_storage(self) -> bool:
        # Tested
        """
        Type: boolean
        Access: Read Only
        Description:
            Indicates which storage mode Gen5 is configured to use:
                True  => Gen5 Database
                False => Windows File System
        """
        try:
            storage_mode = self._invoke_property_get('DatabaseFileStorage', result_wanted=True)
            logger.info(f"DatabaseFileStorage retrieved: {storage_mode}")
            return bool(storage_mode)
        except RuntimeError as e:
            logger.error(f"Error retrieving DatabaseFileStorage: {e}")
            return False

    @property
    def data_export_enabled(self) -> bool:
        # Tested
        """
        2.1.1.6 DataExportEnabled
        Type:  boolean
        Access: Read/Write
        Description:
            Used to enable/disable the ability to obtain raw data as it is made available
            by the reader. If not collecting raw data, keep this False to avoid unnecessary
            memory allocations.
        """
        try:
            export_val = self._invoke_property_get('DataExportEnabled', result_wanted=True)
            logger.info(f"DataExportEnabled retrieved: {export_val}")
            return bool(export_val)
        except RuntimeError as e:
            logger.error(f"Error reading DataExportEnabled: {e}")
            # default to False on error
            return False

    @data_export_enabled.setter
    def data_export_enabled(self, enabled: bool):
        # Tested
        """Sets whether to enable or disable data export."""
        try:
            self._invoke_property_put('DataExportEnabled', enabled)
            status = "enabled" if enabled else "disabled"
            logger.info(f"DataExportEnabled has been {status}.")
        except RuntimeError as e:
            logger.error(f"Error writing DataExportEnabled: {e}")
            raise

    @property
    def create_temp_file_if_unsaved_experiment(self) -> bool:
        # Tested
        """
        2.1.1.7 CreateTempFileIfUnsavedExperiment
        Type: boolean
        Access: Read/Write
        Description: Used to enable/disable the automatic creation of a temporary file when an experiment is closed in a modified state.
                     By default, this property is false.
                     true – enable the creation of temporary files,
                     false – disable the creation of temporary files.

        :return: True if automatic creation of temporary files is enabled, False otherwise.
        """
        try:
            value = self._invoke_property_get('CreateTempFileIfUnsavedExperiment', result_wanted=True)
            logger.info(f"CreateTempFileIfUnsavedExperiment retrieved: {value}")
            return bool(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving CreateTempFileIfUnsavedExperiment property: {e}")
            return False  # Default to False or choose an appropriate sentinel

    @create_temp_file_if_unsaved_experiment.setter
    def create_temp_file_if_unsaved_experiment(self, enable: bool) -> None:
        # Tested
        """
        Sets the CreateTempFileIfUnsavedExperiment property to enable or disable
        the automatic creation of a temporary file when an experiment is closed
        in a modified state.

        :param enable: True to enable, False to disable.
        """
        try:
            self._invoke_property_put('CreateTempFileIfUnsavedExperiment', enable)
            status = "enabled" if enable else "disabled"
            logger.info(f"CreateTempFileIfUnsavedExperiment has been {status}.")
        except RuntimeError as e:
            logger.error(f"Error setting CreateTempFileIfUnsavedExperiment property: {e}")
            raise

    # --------------------------------------------------------------------------
    # Methods 
    # --------------------------------------------------------------------------

    def configure_reader(
        self,
        communication: str,
        reader_type: int,
        com_port: int,
        baud_rate: int,
        reader_serial: int
    ):  
        # Tested
        """Top-level dispatcher to configure the reader based on communication type."""
        if communication == "serial":
            self.configure_serial_reader(reader_type, com_port, baud_rate)
        elif communication == "usb":
            self.configure_usb_reader(reader_type, reader_serial)
        else:
            logger.error("Invalid communication type. Use 'serial' or 'usb'.")
            raise ValueError("Invalid communication type. Use 'serial' or 'usb'.")

    def configure_serial_reader(self, reader_type: int, com_port: int, baud_rate: int) -> None:
        # Tested
        """Configure the device for serial communication."""
        try:
            self._invoke_method(
                'ConfigureSerialReader',
                reader_type,
                com_port,
                baud_rate,
                result_wanted=True
            )
            logger.info(f"Serial reader configured: Reader Type={reader_type}, COM Port={com_port}, Baud Rate={baud_rate}.")
        except RuntimeError as e:
            logger.error(f"Error configuring serial reader: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error configuring serial reader: {ex}")
            raise

    def configure_usb_reader(self, reader_type: int, reader_serial: int) -> None:
        # Tested
        """Configure the device for USB communication."""
        try:
            self._invoke_method(
                'ConfigureUSBReader',
                reader_type,
                reader_serial,
                result_wanted=True
            )
            logger.info(f"USB reader configured: Reader Type={reader_type}, Reader Serial={reader_serial}.")
        except RuntimeError as e:
            logger.error(f"Error configuring USB reader: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error configuring USB reader: {ex}")
            raise

    def test_reader_communication(self) -> int:
        # Tested
        """Test if the reader is communicating properly."""
        try:
            response_code = self._invoke_method('TestReaderCommunication', result_wanted=True)
            logger.info(f"Reader communication test returned code: {response_code}")
            return response_code
        except RuntimeError as e:
            logger.error(f"Error testing reader communication: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error testing reader communication: {ex}")
            raise

    def get_reader_status(self) -> int:
        # Tested
        """
        Get the current reader status.

        :return:
           0 = OK,
          -1 = Busy,
          -2 = Not Communicating,
          -3 = Not Configured
        """
        try:
            status = self._invoke_method('GetReaderStatus', result_wanted=True)
            logger.info(f"Reader Status retrieved: {status}")
            return status
        except RuntimeError as e:
            logger.error(f"Error retrieving reader status: {e}")
            return -1  # Use an appropriate sentinel value
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving reader status: {ex}")
            return -1

    def is_reader_ready(self) -> bool:
        # Tested
        """Check if the reader is ready before executing commands."""
        try:
            status_code = self.get_reader_status()
            if status_code == 0:
                logger.info("Reader is ready.")
                return True
            else:
                status_message = E_READER_STATUS_CODES.get(
                    status_code, f"Unknown status code: {status_code}"
                )
                logger.warning(f"Reader is not ready: {status_message}")
                return False
        except Exception as e:
            logger.error(f"Error checking if reader is ready: {e}")
            return False

    def new_experiment(self, protocol_path: str) -> Optional[Experiment]:
        # Tested
        """
        Create a new experiment using a given protocol file.

        :param protocol_path: Full path to the protocol file.
        :return: An `Experiment` instance or None if creation fails.
        """
        if not protocol_path or not isinstance(protocol_path, str):
            logger.error("Protocol path must be a non-empty string.")
            raise ValueError("Protocol path must be a non-empty string.")

        try:
            experiment_reference = self._invoke_method(
                'NewExperiment', protocol_path, result_wanted=True
            )
            if experiment_reference:
                logger.info(f"New experiment created using protocol: {protocol_path}")
                return Experiment(experiment_reference)
            else:
                logger.warning(f"Failed to create a new experiment. Check the protocol path: {protocol_path}")
                return None
        except RuntimeError as e:
            logger.error(f"Error creating new experiment: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error creating new experiment: {ex}")
            return None

    def new_experiment_ex(self, definition_type: int, definition_str: str) -> Optional[Experiment]:
        # Tested
        """
        2.1.2.10 NewExperimentEx
        Experiment NewExperimentEx(enum enumProtocolDefinitionType, string strProtocolDefinition)

        - enumProtocolDefinitionType:
            0 => ProtocolFile
            1 => ProtocolMetadata
        - strProtocolDefinition:
            If definition_type is ProtocolFile => The protocol file path
            If definition_type is ProtocolMetadata => The BTIProtocol XML string

        Returns: An `Experiment` instance (same as NewExperiment).
        Raises RuntimeError when Gen5 rejects the protocol.
        """
        if not definition_str or not isinstance(definition_str, str):
            logger.error("Protocol definition must be a non-empty string.")
            raise ValueError("Protocol definition must be a non-empty string.")

        try:
            experiment_reference = self._invoke_method(
                'NewExperimentEx',
                definition_type,
                definition_str,
                result_wanted=True
            )
        except RuntimeError as e:
            logger.error(f"Error creating new experiment via NewExperimentEx: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error creating new experiment via NewExperimentEx: {ex}")
            raise RuntimeError(f"Gen5 could not create the protocol: {ex}") from ex
        if not experiment_reference:
            logger.warning("Failed to create a new experiment using NewExperimentEx. Check your inputs.")
            raise RuntimeError("Gen5 could not create the protocol.")
        description = "file" if definition_type == ProtocolDefinitionType.ProtocolFile else "metadata"
        logger.info(f"New experiment created using protocol {description}.")
        return Experiment(experiment_reference)

    def carrier_out(self) -> None:
        # Tested
        """Move the carrier out only if the reader is ready."""
        try:
            if self.is_reader_ready():
                self._invoke_method('CarrierOut')
                logger.info("Carrier moved out successfully.")
            else:
                logger.warning("Carrier out operation aborted: Reader is not ready.")
        except RuntimeError as e:
            logger.error(f"Error moving carrier out: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error moving carrier out: {ex}")
            raise

    def carrier_in(self) -> None:
        # Tested
        """Move the carrier in only if the reader is ready."""
        try:
            if self.is_reader_ready():
                self._invoke_method('CarrierIn')
                logger.info("Carrier moved in successfully.")
            else:
                logger.warning("Carrier in operation aborted: Reader is not ready.")
        except RuntimeError as e:
            logger.error(f"Error moving carrier in: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error moving carrier in: {ex}")
            raise

    def carrier_in_ex(self, plate_type_name: str, lid_on_plate: bool) -> None:
        # Tested
        """
        2.1.2.15 CarrierInEx
        Informs the reader of the dimensions of the specified plate type prior to drawing it into the carrier.

        Condition:
            - The reader must be configured and attached.
            - Do not call CarrierInEx while a read is in progress.

        :param plate_type_name: The name of the plate type that is on the carrier, if any.
                                An empty string indicates that no plate is on the carrier.
        :param lid_on_plate: Indicates whether or not the plate has a lid.
                            This parameter is only relevant if a non-empty PlateTypeName string is provided.
        :raises ValueError: If plate_type_name is not a string or if lid_on_plate is not a boolean.
        :raises RuntimeError: If the COM call fails or if the plate type is not recognized.
        """
        if not isinstance(plate_type_name, str):
            logger.error("plate_type_name must be a string.")
            raise ValueError("plate_type_name must be a string.")
        if not isinstance(lid_on_plate, bool):
            logger.error("lid_on_plate must be a boolean.")
            raise ValueError("lid_on_plate must be a boolean.")

        try:
            self._invoke_method('CarrierInEx', plate_type_name, lid_on_plate)
            logger.info(f"CarrierInEx called with PlateTypeName='{plate_type_name}' and LidOnPlate={lid_on_plate}.")
        except RuntimeError as e:
            logger.error(f"Error calling CarrierInEx with PlateTypeName='{plate_type_name}' and LidOnPlate={lid_on_plate}: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error calling CarrierInEx: {ex}")
            raise

    def get_last_reader_error(self) -> int:
        # Tested
        """
        2.1.2.8 GetLastReaderError
        long GetLastReaderError()

        Retrieves the reader's current error code. 
        An exception error code of -601 indicates an instrument error. 
        Calling this method after such an error gives the reader's actual error code.

        Do not call GetLastReaderError while a read is in progress.
        If displaying the code, show it in hexadecimal to match the instrument manual.
        """
        try:
            error_code = self._invoke_method('GetLastReaderError', result_wanted=True)
            logger.info(f"Last Reader Error Code retrieved: {error_code}")
            return error_code
        except RuntimeError as e:
            logger.error(f"Error retrieving last reader error code: {e}")
            return 0  # or any sentinel value
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving last reader error code: {ex}")
            return 0  # or any sentinel value

    def get_reader_characteristics(
        self,
        characteristics_id: ReaderCharacteristicsID,
        characteristics_index: Optional[int] = 0
    ) -> Any:
        # Tested
        """
        Retrieves information on the characteristics of the connected reader.

        :param characteristics_id: The enumeration value of the reader characteristic to retrieve.
        :param characteristics_index: The index of the ID of the reader characteristic to retrieve, if applicable.
                                    Defaults to 0. Use None or omit if not applicable.
        :return: The value of the requested reader characteristic.
                Returns None if the characteristic is not supported or an error occurs.
        :raises ValueError: If an invalid characteristics_id is provided.
        :raises RuntimeError: If the COM call fails.

        Example: biotek.app.get_reader_characteristics(ReaderCharacteristicsID.eTemperatureMin)
        """
        if not isinstance(characteristics_id, ReaderCharacteristicsID):
            logger.error("characteristics_id must be an instance of ReaderCharacteristicsID Enum.")
            raise ValueError("characteristics_id must be an instance of ReaderCharacteristicsID Enum.")

        # Determine if characteristics_index is needed
        if characteristics_id in {
            ReaderCharacteristicsID.eAbsorbanceReadSupported,
            ReaderCharacteristicsID.eAbsorbanceWavelengthMin,
            ReaderCharacteristicsID.eAbsorbanceWavelengthMax,
            ReaderCharacteristicsID.eAbsorbanceReadModeCount,
            ReaderCharacteristicsID.eTemperatureControlOption,
            ReaderCharacteristicsID.eTemperatureMin,
            ReaderCharacteristicsID.eTemperatureMax,
            ReaderCharacteristicsID.eTemperatureGradientMax,
            ReaderCharacteristicsID.eShakeSupported,
            ReaderCharacteristicsID.eFilterFluorescenceSupported,
            ReaderCharacteristicsID.eMonoFluorescenceSupported,
            ReaderCharacteristicsID.eReaderArchitectureLevel,
            ReaderCharacteristicsID.eSerialNumber,
            ReaderCharacteristicsID.eInstrumentName
        }:
            # These characteristics do not require an index
            characteristics_index = 0
        elif characteristics_id == ReaderCharacteristicsID.eAbsorbanceReadModeName:
            # This characteristic requires a valid index starting from 1
            if characteristics_index is None or characteristics_index < 1:
                logger.error("characteristics_index must be a positive integer for the selected characteristics_id.")
                raise ValueError("characteristics_index must be a positive integer for the selected characteristics_id.")

        try:
            # Convert parameters to COM-compatible types
            reader_characteristic_id = VARIANT(pythoncom.VT_I4, characteristics_id.value)
            reader_characteristic_index = VARIANT(pythoncom.VT_I4, characteristics_index)

            # Create a BYREF VARIANT for storing the result
            value = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method
            self._invoke_method(
                'GetReaderCharacteristics',
                reader_characteristic_id,
                reader_characteristic_index,
                value,  # Pass as a BYREF VARIANT
                result_wanted=False
            )

            # Extract and return the retrieved characteristic value
            characteristic_value = value.value
            logger.info(f"Reader characteristic '{characteristics_id.name}' retrieved: {characteristic_value}")
            return characteristic_value

        except RuntimeError as e:
            logger.error(f"Error retrieving reader characteristic '{characteristics_id.name}': {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving reader characteristic '{characteristics_id.name}': {ex}")
            return None

    def open_experiment(self, experiment_path_name: str) -> Optional[Experiment]:
        """
        2.1.2.11 OpenExperiment
        Opens an existing experiment.

        :param experiment_path_name: The path to the experiment to open.
                                    If Gen5 is using database storage, the path must be a database path.
                                    If Gen5 is using the Windows file system, the path must be a standard Windows file path.
        :return: An Experiment object if successful, None otherwise.
        """
        if not isinstance(experiment_path_name, str) or not experiment_path_name.strip():
            logger.error("experiment_path_name must be a non-empty string.")
            raise ValueError("experiment_path_name must be a non-empty string.")

        try:
            experiment_ref = self._invoke_method('OpenExperiment', experiment_path_name, result_wanted=True)
            if experiment_ref:
                logger.info(f"Experiment '{experiment_path_name}' opened successfully.")
                return Experiment(experiment_ref)
            else:
                logger.warning(f"Failed to open experiment '{experiment_path_name}'.")
                return None
        except RuntimeError as e:
            logger.error(f"Error opening experiment '{experiment_path_name}': {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error opening experiment '{experiment_path_name}': {ex}")
            return None

    def run_reader_control_command(self, command: ReaderControlCommand) -> None:
        """
        2.1.2.17 RunReaderControlCommand
        Performs a task with the configured reader based on the specified command.

        Conditions:
            - The reader must be configured and attached.
            - Do not call RunReaderControlCommand while a read is in progress.

        :param command: The reader control command to execute. Must be an instance of ReaderControlCommand Enum.
        :raises ValueError: If command is not an instance of ReaderControlCommand Enum.
        :raises RuntimeError: If the COM call fails or if the reader does not support the specified command.
        """
        if not isinstance(command, ReaderControlCommand):
            logger.error("command must be an instance of ReaderControlCommand Enum.")
            raise ValueError("command must be an instance of ReaderControlCommand Enum.")

        try:
            self._invoke_method('RunReaderControlCommand', command.value)
            logger.info(f"RunReaderControlCommand executed with command '{command.name}' (Value: {command.value}).")
        except RuntimeError as e:
            logger.error(f"Error executing RunReaderControlCommand with command '{command.name}' (Value: {command.value}): {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error executing RunReaderControlCommand with command '{command.name}': {ex}")
            raise

    def start_mono_cal_test(self, data_file_path_name: str) -> Optional[MonoCalTestMonitor]:
        """
        2.1.2.22 StartMonoCalTest
        Starts a mono calibration test using the specified data file containing test input parameters.
        Returns a MonoCalTestMonitor object to monitor the test's progress and completion.

        Conditions:
            - A reader must be properly configured and attached.

        :param data_file_path_name: The pathname of the data file containing the mono calibration test input parameters.
        :return: A MonoCalTestMonitor object if the test starts successfully, None otherwise.
        :raises ValueError: If data_file_path_name is not a valid non-empty string.
        :raises FileNotFoundError: If the specified data file does not exist.
        :raises RuntimeError: If the COM call fails or if the reader does not support starting a mono calibration test.
        """
        import os

        if not isinstance(data_file_path_name, str) or not data_file_path_name.strip():
            logger.error("data_file_path_name must be a non-empty string.")
            raise ValueError("data_file_path_name must be a non-empty string.")

        if not os.path.isfile(data_file_path_name):
            logger.error(f"The specified data file does not exist: {data_file_path_name}")
            raise FileNotFoundError(f"The specified data file does not exist: {data_file_path_name}")

        try:
            mono_cal_test_monitor_ref = self._invoke_method('StartMonoCalTest', data_file_path_name, result_wanted=True)
            if mono_cal_test_monitor_ref:
                logger.info(f"Mono calibration test started successfully with data file '{data_file_path_name}'.")
                return MonoCalTestMonitor(mono_cal_test_monitor_ref)
            else:
                logger.warning(f"Failed to start mono calibration test with data file '{data_file_path_name}'.")
                return None
        except RuntimeError as e:
            logger.error(f"Error starting mono calibration test with data file '{data_file_path_name}': {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error starting mono calibration test with data file '{data_file_path_name}': {ex}")
            return None

    def get_mono_cal_test_results(self) -> Optional[MonoCalTestResults]:
        # TYPES MISMATCH
        """
        2.1.2.23 GetMonoCalTestResults
        Retrieves the results of a successfully run mono calibration test.

        :return: A MonoCalTestResults object containing peak wavelengths and errors if successful, None otherwise.
        :raises RuntimeError: If the COM call fails or if the reader does not have results available.
        """
        # try:
        #     peak_wavelengths_variant = VARIANT(
        #         pythoncom.VT_BYREF | pythoncom.VT_ARRAY | pythoncom.VT_VARIANT,
        #         [0.0] * 10  # Pre-allocated dummy values
        #     )
        #     errors_variant = VARIANT(
        #         pythoncom.VT_BYREF | pythoncom.VT_ARRAY | pythoncom.VT_VARIANT,
        #         [0.0] * 10
        #     )

        #     # Invoke the COM method
        #     return_code = self._invoke_method(
        #         'GetMonoCalTestResults',
        #         peak_wavelengths_variant,
        #         errors_variant,
        #         result_wanted=True
        #     )

        #     # Validate return code (assuming 1 = success)
        #     if return_code == 1:
        #         # Extract lists from VARIANT SAFEARRAYs
        #         peak_wavelengths = list(peak_wavelengths_variant.value) if peak_wavelengths_variant.value else []
        #         errors = list(errors_variant.value) if errors_variant.value else []

        #         logger.info(f"Mono calibration test results retrieved successfully: {peak_wavelengths}, {errors}")

        #         return MonoCalTestResults(peak_wavelengths=peak_wavelengths, errors=errors)
        #     else:
        #         logger.error(f"GetMonoCalTestResults failed with error code {return_code}.")
        #         raise RuntimeError(f"GetMonoCalTestResults failed with error code {return_code}.")

        # except pythoncom.com_error as e:
        #     logger.error(f"COM error retrieving mono calibration test results: {e}")
        #     return None
        # except Exception as e:
        #     logger.exception(f"Unexpected error retrieving mono calibration test results: {e}")
        #     return None

        pass

    def edit_plate_types(self) -> None:
        """
        2.1.2.25 EditPlateTypes
        Displays the dialog allowing the user to manage plate types.

        Conditions:
            - The reader must be properly configured and attached.
            - The application window must be set as the client window using SetClientWindow to ensure proper dialog placement.

        :raises RuntimeError: If the COM call fails or if the reader does not support editing plate types.
        """
        try:
            self._invoke_method('EditPlateTypes')
            logger.info("EditPlateTypes dialog displayed successfully.")
        except RuntimeError as e:
            logger.error(f"Error displaying EditPlateTypes dialog: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error displaying EditPlateTypes dialog: {ex}")
            raise

    def get_plate_type_names(self, selection_flag: PlateTypeSelectionFlag) -> Optional[List[str]]:
        # Tested
        """
        2.1.2.26 GetPlateTypeNames
        Retrieves the list of plate type names supported by Gen5 based on the specified selection flags.

        Parameters:
            selection_flag (PlateTypeSelectionFlag): The flags defining the types of plates to consider.
                                                    Flags can be combined using the bitwise OR operator.

        Returns:
            List[str]: A list of plate type names if successful.
            None: If the retrieval fails due to COM errors or unsupported flags.

        Raises:
            ValueError: If an invalid selection_flag is provided.
            RuntimeError: If the COM call fails or if the reader does not support the specified selection flags.

        Example:
            plate_names = biotek.app.get_plate_type_names(PlateTypeSelectionFlag.ePlateTypeSelectionTypeDefault)
            print(plate_names)
        """

        if not isinstance(selection_flag, PlateTypeSelectionFlag):
            logger.error("selection_flag must be an instance of PlateTypeSelectionFlag Enum.")
            raise ValueError("selection_flag must be an instance of PlateTypeSelectionFlag Enum.")

        try:
            # Initialize a BYREF VARIANT to store the output SAFEARRAY (list of BSTRs)
            pvNames = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)  

            # Call the COM method
            self._invoke_method(
                'GetPlateTypeNames',
                VARIANT(pythoncom.VT_I4, selection_flag.value),  # Pass selection_flag as a VT_I4 integer
                pvNames,  # Pass the BYREF VARIANT to hold the results
                result_wanted=True
            )

            # Extract the list of plate type names from the returned VARIANT
            if pvNames.value:
                plate_type_names = list(pvNames.value)
            else:
                plate_type_names = []  # Handle empty case

            logger.info(f"Plate type names retrieved successfully: {plate_type_names}")
            return plate_type_names

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving plate type names: {e}")
            return None
        except Exception as e:
            logger.exception(f"Unexpected error retrieving plate type names: {e}")
            return None

    def get_current_temperature(self) -> Optional[CurrentTemperature]:
        # Tested
        """
        2.1.2.28 GetCurrentTemperature
        Retrieves the value and the status of the current temperature of the configured reader.
        The temperature is returned as an integer value.

        Conditions:
            - A reader must be configured before using this method.
            - The reader must be of type Synergy2 (Reader Type 10) or higher.
            - The reader must not be busy (e.g., a read is in progress).

        :return: A CurrentTemperature object containing the temperature value and its status if successful, None otherwise.
        :raises RuntimeError: If the COM call fails or if the reader does not support temperature retrieval.
        """
        try:
            # Initialize BYREF VARIANTs for output parameters
            pvTemperatureValue = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  # Expected integer or float
            pnTemperatureStatus = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  # Expected integer (enum)

            # Log method invocation
            logger.debug("Invoking GetCurrentTemperature... expecting temperature value and status.")

            # Call the COM method
            self._invoke_method(
                'GetCurrentTemperature',
                pvTemperatureValue,
                pnTemperatureStatus,
                result_wanted=False  # Values are modified in-place
            )

            # Extract values from the VARIANTs
            temperature_value = pvTemperatureValue.value
            temperature_status_code = pnTemperatureStatus.value

            # Ensure proper data types for extracted values
            if not isinstance(temperature_value, (int, float)):
                logger.warning(f"Unexpected type for temperature_value: {type(temperature_value)}. Defaulting to 0.0")
                temperature_value = 0.0

            if not isinstance(temperature_status_code, int):
                logger.warning(f"Unexpected type for temperature_status_code: {type(temperature_status_code)}. Defaulting to -2 (Invalid)")
                temperature_status_code = -2

            # Get the status description from the mapping
            temperature_status_desc = TEMPERATURE_STATUS_DESCRIPTIONS.get(
                temperature_status_code, "Unknown Temperature Status"
            )

            # Log retrieved values
            logger.info(f"Current Temperature: {temperature_value}°C, Status: {temperature_status_desc}")

            return CurrentTemperature(
                temperature_value=float(temperature_value),
                temperature_status=temperature_status_desc
            )

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving current temperature: {e}")
            return None

        except Exception as e:
            logger.exception(f"Unexpected error retrieving current temperature: {e}")
            return None

    def get_current_temperature_fp(self) -> Optional[CurrentTemperatureFP]:
        # Tested
        """
        2.1.2.29 GetCurrentTemperatureFP
        Retrieves the value and the status of the current temperature of the configured reader.
        The temperature is returned as a floating point value.

        Conditions:
            - A reader must be configured before using this method.
            - The reader must be of type Synergy2 (Reader Type 10) or higher.
            - The reader must not be busy (e.g., a read is in progress).

        :return: A CurrentTemperatureFP object containing the temperature value and its status if successful, None otherwise.
        :raises RuntimeError: If the COM call fails or if the reader does not support temperature retrieval.
        """
        try:
            # Initialize BYREF VARIANTs for output parameters
            pvTemperatureValue = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  # Expected integer or float
            pnTemperatureStatus = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  # Expected integer (enum)

            # Log method invocation
            logger.debug("Invoking GetCurrentTemperatureFP... expecting floating-point temperature value and status.")

            # Call the COM method
            self._invoke_method(
                'GetCurrentTemperatureFP',
                pvTemperatureValue,
                pnTemperatureStatus,
                result_wanted=False  # Values are modified in-place
            )

            # Extract values from the VARIANTs
            temperature_value = pvTemperatureValue.value
            temperature_status_code = pnTemperatureStatus.value

            # Ensure proper data types for extracted values
            if not isinstance(temperature_value, (int, float)):
                logger.warning(f"Unexpected type for temperature_value: {type(temperature_value)}. Defaulting to 0.0")
                temperature_value = 0.0

            if not isinstance(temperature_status_code, int):
                logger.warning(f"Unexpected type for temperature_status_code: {type(temperature_status_code)}. Defaulting to -2 (Invalid)")
                temperature_status_code = -2

            # Get the status description from the mapping
            temperature_status_desc = TEMPERATURE_STATUS_DESCRIPTIONS.get(
                temperature_status_code, "Unknown Temperature Status"
            )

            # Log retrieved values
            logger.info(f"Current Floating-Point Temperature: {temperature_value}°C, Status: {temperature_status_desc}")

            return CurrentTemperatureFP(
                temperature_value=float(temperature_value),
                temperature_status=temperature_status_desc
            )

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving floating-point temperature: {e}")
            return None

        except Exception as e:
            logger.exception(f"Unexpected error retrieving floating-point temperature: {e}")
            return None



    def set_temperature_set_point(self, incubator_state: bool, temperature_set_point: int, gradient: int) -> None:
        """
        2.1.2.30 SetTemperatureSetPoint
        Configures the incubation settings of the configured reader by setting the temperature setpoint and the temperature gradient.

        Conditions:
            - A reader must be configured before using this method.
            - The reader must be of type Synergy2 (Reader Type 10) or higher.
            - The reader must not be busy (e.g., a read is in progress).

        Parameters:
            incubator_state (bool): 
                - True: Incubator is turned ON.
                - False: Incubator is turned OFF.
            temperature_set_point (int): 
                - The value of the temperature setpoint.
                - Ignored when the incubator is turned OFF.
                - Must be within the supported range as per the reader's specifications.
            gradient (int): 
                - The value of the temperature gradient between the bottom and the top of the plate.
                - Pass 0 for no gradient.
                - Ignored when the incubator is turned OFF.
                - Must be within the supported range as per the reader's specifications.

        Raises:
            RuntimeError: If the method execution fails due to any of the following reasons:
                - No reader is configured (-2145).
                - The reader is not connected (-523).
                - The reader is busy (e.g., a read is in progress) (-2019).
                - The reader does not have an incubator (-624).
                - The temperature/gradient value is outside of the supported range (-623).
                - The reader does not support a temperature gradient (-5).
        """
        try:
            # Call the COM method 'SetTemperatureSetPoint' with the provided parameters
            self._invoke_method('SetTemperatureSetPoint', incubator_state, temperature_set_point, gradient)
            state_str = "ON" if incubator_state else "OFF"
            logger.info(f"Incubator has been turned {state_str} with setpoint {temperature_set_point}°C and gradient {gradient}°C.")
        except RuntimeError as e:
            # Extract the error code from the exception message if possible
            error_message = str(e)
            error_code = None
            try:
                # Attempt to extract error code assuming the format includes it
                error_code = int(error_message.split("error code")[1].strip().strip('.'))
            except (IndexError, ValueError):
                pass  # Unable to extract error code

            # Map known error codes to specific messages
            if error_code == -2145:
                detailed_message = "No reader is configured."
            elif error_code == -523:
                detailed_message = "The reader is not connected."
            elif error_code == -2019:
                detailed_message = "The reader is busy (e.g., a read is in progress)."
            elif error_code == -624:
                detailed_message = "The reader does not have an incubator."
            elif error_code == -623:
                detailed_message = "The temperature or gradient value is outside of the supported range."
            elif error_code == -5:
                detailed_message = "The reader does not support a temperature gradient."
            else:
                detailed_message = error_message  # Use the original message if unknown

            logger.error(f"SetTemperatureSetPoint failed: {detailed_message} (Error Code: {error_code})")
            raise RuntimeError(f"SetTemperatureSetPoint failed: {detailed_message} (Error Code: {error_code})") from e

    def get_temperature_set_point(self) -> Optional[TemperatureSetPoint]:
        # Tested
        """
        2.1.2.31 GetTemperatureSetPoint
        Retrieves the reader’s current temperature setpoint and temperature gradient.

        Conditions:
            - A reader must be configured before using this method.
            - The reader must be of type Synergy2 (Reader Type 10) or higher.
            - The reader must not be busy (e.g., a read is in progress).

        :return: A TemperatureSetPoint object containing the current setpoint and gradient if successful, None otherwise.
        :raises RuntimeError: If the COM call fails due to any of the following reasons:
            - No reader is configured (-2145).
            - The reader is not connected (-523).
            - The reader is busy (e.g., a read is in progress) (-2019).
            - The reader does not have an incubator (-624).
            - The temperature/gradient value is outside of the supported range (-623).
            - The reader does not support a temperature gradient (-5).
        """
        try:
            # Initialize BYREF VARIANTs for output parameters
            # Ensure correct type: Using VT_R8 for floating point values (if required), else VT_I2 for integers
            pvSetpoint = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  
            pvGradient = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, 0)  

            # Log method invocation
            logger.debug("Invoking GetTemperatureSetPoint... expecting setpoint and gradient.")

            # Call the COM method
            self._invoke_method(
                'GetTemperatureSetPoint',
                pvSetpoint,
                pvGradient,
                result_wanted=False  # Values are modified in-place
            )

            # Extract values from the VARIANTs
            setpoint = pvSetpoint.value
            gradient = pvGradient.value

            # Ensure proper types for output
            if isinstance(setpoint, float) or isinstance(setpoint, int):
                setpoint = float(setpoint)
            else:
                logger.warning(f"Unexpected type for setpoint: {type(setpoint)}. Defaulting to 0.0")
                setpoint = 0.0

            if isinstance(gradient, float) or isinstance(gradient, int):
                gradient = float(gradient)
            else:
                logger.warning(f"Unexpected type for gradient: {type(gradient)}. Defaulting to 0.0")
                gradient = 0.0

            # Log success
            logger.info(f"Temperature Setpoint: {setpoint}°C, Gradient: {gradient}°C")

            return TemperatureSetPoint(
                setpoint=setpoint,
                gradient=gradient
            )

        except pythoncom.com_error as e:
            # Extract HRESULT error code
            hr = e.hresult
            error_code = hr & 0xFFFF  # Extracting meaningful lower 16 bits

            # Lookup error description
            detailed_message = TEMP_ERROR_MESSAGES.get(error_code, f"Unknown COM error occurred: {e}")

            logger.error(f"Gen5 COM error: {detailed_message} (Error Code: {error_code})")
            raise RuntimeError(f"Gen5 COM error: {detailed_message} (Error Code: {error_code})") from e

        except Exception as e:
            logger.exception(f"Unexpected error retrieving temperature setpoint: {e}")
            return None
            

    def start_system_test(self, force_new_test: bool = False) -> Optional[SystemTestMonitor]:
        """
        2.1.2.32 StartSystemTest
        Initiates a system test on the configured reader.
        
        This method returns immediately after initiating the test and provides a 
        SystemTestMonitor object to monitor the test's progress and retrieve results.
        
        Conditions:
            - A reader must be properly configured and attached.
            - The reader must be of type Synergy2 (Reader Type 10) or higher.

        Parameters:
            force_new_test (bool):
                - True: Any pending system test on the reader will be ignored and a new system test will be started.
                - False: If the reader has a pending system test, that system test will be obtained instead of starting a new one.

        Returns:
            SystemTestMonitor: An object to monitor and retrieve the system test results if the test was initiated successfully.
            None: If the test could not be initiated due to errors.

        Raises:
            RuntimeError: If the COM call fails or if the reader does not support system tests.
        """
        try:
            # Call the COM method 'StartSystemTest' with the provided parameter
            system_test_monitor_com = self._invoke_method('StartSystemTest', force_new_test, result_wanted=True)
            
            if system_test_monitor_com is not None:
                logger.info("System test initiated successfully.")
                return SystemTestMonitor(system_test_monitor_com)
            else:
                logger.warning("StartSystemTest returned no SystemTestMonitor object.")
                return None
        except RuntimeError as e:
            logger.error(f"Error initiating system test: {e}")
            raise RuntimeError(f"Failed to start system test: {e}") from e
        except pythoncom.com_error as e:
            logger.error(f"COM error initiating system test: {e}")
            raise RuntimeError(f"COM error initiating system test: {e}") from e
        except Exception as e:
            logger.exception(f"Unexpected error initiating system test: {e}")
            raise RuntimeError(f"Unexpected error initiating system test: {e}") from e
