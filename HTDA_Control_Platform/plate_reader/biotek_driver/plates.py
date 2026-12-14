from .ole_handler import OLEHandler
from .monitors.plate_read_monitor import PlateReadMonitor
from .utils.errors import PlatePropertyError
from .utils.util_classes import Gen5PlateType
from .utils.constants import READ_STATUS_DESCRIPTIONS
import pythoncom
from win32com.client import VARIANT
from typing import Optional, List, Tuple
from biotek_driver.utils.logger import logger

class Plate(OLEHandler):
    """
    Wraps a single Plate object from the Gen5 COM interface.
    """

    def __init__(self, plate_com_object):
        # Pass the COM object up to OLEHandler.
        super().__init__(plate_com_object)

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def name(self) -> str:
        # Tested
        """
        2.4.1.3 Name
        Type: string
        Access: Read Only
        Description:
            The plate’s name as assigned by Gen5. The Plate name
            will be in the format "Plate #", where # is the original
            index of the plate. # may not be the current plate index
            if a smaller-index plate was deleted.
        """
        try:
            # In Gen5 COM, the property is typically named "Name".
            plate_name = self._invoke_property_get("Name", result_wanted=True)
            logger.info(f"Plate name: {plate_name}")
            return str(plate_name) if plate_name is not None else "Unknown"
        except RuntimeError as e:
            logger.error(f"Error retrieving plate name: {e}")
            return "Unknown"
        
    @property
    def id(self) -> str:
        # Tested
        """
        2.4.1.1 ID
        Retrieves the plate’s ID.
        Access: Read Only
        Returns:
            str: The plate ID.
        """
        try:
            plate_id = self._invoke_property_get("ID", result_wanted=True)
            logger.info(f"Plate ID retrieved: {plate_id}")
            return str(plate_id) if plate_id is not None else ""
        except RuntimeError as e:
            logger.error(f"Error retrieving plate ID: {e}")
            return ""

    @id.setter
    def id(self, value: str) -> None:
        # Tested
        """
        Sets the plate's ID.
        
        :param value: The new ID to assign to the plate.
        """
        if not isinstance(value, str):
            raise ValueError("ID must be a string.")
        try:
            self._invoke_property_put("ID", value)
            logger.info(f"Plate ID set to: {value}")
        except RuntimeError as e:
            logger.error(f"Error setting plate ID: {e}")
            raise RuntimeError(f"Failed to set Plate ID: {e}") from e

    @property
    def barcode(self) -> str:
        # Tested
        """
        2.4.1.2 Barcode
        Type: string
        Access: Read/Write
        Description:
            The plate’s barcode.
        """
        try:
            barcode = self._invoke_property_get("Barcode", result_wanted=True)
            logger.info(f"Plate Barcode (Before): {barcode}")
            return str(barcode) if barcode is not None else ""
        except RuntimeError as e:
            logger.error(f"Error retrieving plate barcode: {e}")
            return ""

    @barcode.setter
    def barcode(self, value: str) -> None:
        """
        Sets the plate's barcode.
        
        :param value: The new barcode to assign to the plate.
        """
        if not isinstance(value, str):
            raise ValueError("Barcode must be a string.")
        try:
            self._invoke_property_put("Barcode", value)
            logger.info(f"Plate Barcode set to: {value}")
        except RuntimeError as e:
            logger.error(f"Error setting plate barcode: {e}")
            raise RuntimeError(f"Failed to set Plate Barcode: {e}") from e
    
    @property
    def read_status(self) -> int:
        # Tested
        """
        2.4.1.4 ReadStatus
        Type: Gen5ReadStatus (int)
        Access: Read Only
        Description:
          The current status of the plate. One of:
            0 => eReadNotStarted ("Not Started")
            1 => eReadInProgress ("In Progress")
            2 => eReadAborted    ("Aborted")
            3 => eReadPaused     ("Paused")
            4 => eReadError      ("Error")
            5 => eReadCompleted  ("Completed")

        Returns:
          An integer status code (0-5).

        Example usage:
          status_code = plate.read_status
          print("Status:", GEN5_READ_STATUS_STR.get(status_code, "Unknown"))
        """

        try:
            status_code = self._invoke_property_get("ReadStatus", result_wanted=True)
            status_description = READ_STATUS_DESCRIPTIONS.get(status_code, f"Unknown ({status_code})")
            logger.info(f"Plate Read Status retrieved: {status_description} (Code: {status_code})")
            return int(status_code)
        except RuntimeError as e:
            logger.error(f"Error retrieving plate read status: {e}")
            # Return -1 or any sentinel value to indicate an error
            return -1
        
    @property
    def plate_type(self) -> Gen5PlateType:
        # Tested
        """
        2.4.1.4 PlateType
        Type: Gen5PlateType
        Access: Read Only
        Description:
            The plate type, one of the following values:
            Gen5PlateType enumeration
            ePlateTypeStandard (0) - Standard Plate
            ePlateTypeCalibration (1) - Calibration Plate
        """
        try:
            plate_type_val = self._invoke_property_get("PlateType", result_wanted=True)
            logger.info(f"Plate Type (Numeric): {plate_type_val}")
            return Gen5PlateType(plate_type_val)
        except ValueError as ve:
            logger.error(f"Invalid PlateType value: {plate_type_val}")
            raise PlatePropertyError(f"Invalid PlateType value: {plate_type_val}") from ve
        except RuntimeError as e:
            logger.error(f"Error retrieving PlateType: {e}")
            raise PlatePropertyError(f"Failed to retrieve PlateType: {e}") from e
        
    @property
    def discontinuous_kinetic(self) -> bool:
        # Tested
        """
        2.4.1.6 DiscontinuousKinetic
        Type: boolean
        Access: Read Only
        Description:
            Indicates that the protocol for this plate is configured to
            read the plate as a discontinuous kinetic read.
        """
        try:
            discontinuous = self._invoke_property_get("DiscontinuousKinetic", result_wanted=True)
            logger.info(f"DiscontinuousKinetic: {discontinuous}")
            return bool(discontinuous) if discontinuous is not None else False
        except RuntimeError as e:
            logger.error(f"Error retrieving DiscontinuousKinetic: {e}")
            raise PlatePropertyError(f"Failed to retrieve DiscontinuousKinetic: {e}") from e
        
    @property
    def dis_kin_interval(self) -> int:
        # Tested
        """
        2.4.1.7 DisKinInterval
        Type: long
        Access: Read Only
        Description:
            Estimated kinetic interval in minutes for the 
            discontinuous kinetic read as entered by the user.
            This value is only applicable when DiscontinuousKinetic is true.
            The value is 0 when DiscontinuousKinetic is false.
        """
        try:
            dis_kin_interval_val = self._invoke_property_get("DisKinInterval", result_wanted=True)
            logger.info(f"DisKinInterval: {dis_kin_interval_val}")
            return int(dis_kin_interval_val) if dis_kin_interval_val is not None else 0
        except RuntimeError as e:
            logger.error(f"Error retrieving DisKinInterval: {e}")
            raise PlatePropertyError(f"Failed to retrieve DisKinInterval: {e}") from e
        except (TypeError, ValueError) as ve:
            logger.error(f"Invalid DisKinInterval value: {dis_kin_interval_val}")
            raise PlatePropertyError(f"Invalid DisKinInterval value: {dis_kin_interval_val}") from ve

    @property
    def dis_kin_runtime(self) -> int:
        # Tested
        """
        2.4.1.8 DisKinRuntime
        Type: long
        Access: Read Only
        Description:
            Estimated total kinetic runtime in minutes for the 
            discontinuous kinetic read as entered by the user.
            This value is only applicable when DiscontinuousKinetic is true.
            The value is 0 when DiscontinuousKinetic is false.
        """
        try:
            dis_kin_runtime_val = self._invoke_property_get("DisKinRuntime", result_wanted=True)
            logger.info(f"DisKinRuntime: {dis_kin_runtime_val}")
            return int(dis_kin_runtime_val) if dis_kin_runtime_val is not None else 0
        except RuntimeError as e:
            logger.error(f"Error retrieving DisKinRuntime: {e}")
            raise PlatePropertyError(f"Failed to retrieve DisKinRuntime: {e}") from e
        except (TypeError, ValueError) as ve:
            logger.error(f"Invalid DisKinRuntime value: {dis_kin_runtime_val}")
            raise PlatePropertyError(f"Invalid DisKinRuntime value: {dis_kin_runtime_val}") from ve

    
    # --------------------------------------------------------------------------
    # Methods 
    # --------------------------------------------------------------------------
        
    def start_read(self) -> PlateReadMonitor:
        # Tested
        """
        2.4.2.1 StartRead
        PlateReadMonitor StartRead()

        Starts a read using the currently configured (and attached) reader
        with the read steps defined in the current protocol. This method returns
        immediately and provides a PlateReadMonitor object which can be
        queried to determine when the read completes.

        Conditions:
          - A reader must be properly configured and attached.
          - Read steps must be defined in the protocol and compatible with
            the configured reader.
          - Also used to continue a discontinuous kinetic read.

        Return Values:
          - PlateReadMonitor if successful;
          - None (or an exception) if unsuccessful.

        Note:
          A valid PlateReadMonitor does not guarantee the read will succeed,
          only that it started successfully.
        """
        try:
            monitor_com_object = self._invoke_method("StartRead", result_wanted=True)
            if monitor_com_object is None:
                logger.info("StartRead returned None (failed to start read).")
                return None
            return PlateReadMonitor(monitor_com_object)
        except RuntimeError as e:
            logger.error(f"Error starting read: {e}")
            return None
        
    def start_simulated_read(self) -> PlateReadMonitor:
        """
        2.4.2.3 StartSimulatedRead
        PlateReadMonitor StartSimulatedRead()

        Starts a simulated read simulating the read steps defined in the
        current protocol. This method returns immediately, returning a
        PlateReadMonitor object which can be queried to determine when
        the read completes.

        Conditions:
          - A reader must be properly configured (but not necessarily attached).
          - Read steps must be defined in the protocol and must be compatible
            with the configured reader.
          - The configured reader must support simulation.
        Return Value:
          - PlateReadMonitor if successful
          - None (or an exception) if unsuccessful
        Note:
          A valid PlateReadMonitor does not guarantee the read will succeed,
          only that it started successfully.
        """
        try:
            monitor_com_object = self._invoke_method("StartSimulatedRead", result_wanted=True)
            if monitor_com_object is None:
                logger.info("StartSimulatedRead returned None (failed to start simulated read).")
                return None
            return PlateReadMonitor(monitor_com_object)
        except RuntimeError as e:
            logger.error(f"Error starting simulated read: {e}")
            return None
        
    def start_read_ex(self, rotate_180_deg: bool) -> Optional[PlateReadMonitor]:
        """
        2.4.2.2 StartReadEx
        Initiates a plate read with an optional 180-degree rotation.

        This method is also used for continuing a discontinuous kinetic read.
        
        Conditions:
            - A reader must be properly configured before calling this method.
            - Use `ValidateProcedure` before calling `StartReadEx` to avoid execution rejection.
            - Re-reading a plate currently being processed may cause a delay before the read starts.

        Parameters:
            - rotate_180_deg (bool): 
                - False: Normal read position.
                - True: Rotate 180 degrees (flips A1/H12 locations on the carrier).

        Returns:
            - PlateReadMonitor: Object to monitor the read process.
            - None: If the read cannot start.

        Raises:
            - ValueError: If rotate_180_deg is not a boolean.
            - RuntimeError: If the reader is not ready or if an error occurs.
        """

        if not isinstance(rotate_180_deg, bool):
            logger.error("rotate_180_deg must be a boolean.")
            raise ValueError("rotate_180_deg must be a boolean.")

        try:
            # Invoke COM Method
            read_monitor_ref = self._invoke_method("StartReadEx", rotate_180_deg, result_wanted=True)

            if read_monitor_ref is not None:
                logger.info(f"StartReadEx initiated successfully (Rotate 180°: {rotate_180_deg}).")
                return PlateReadMonitor(read_monitor_ref)
            else:
                logger.warning(f"StartReadEx failed to start. Rotate 180°: {rotate_180_deg}.")
                return None

        except RuntimeError as e:
            logger.error(f"Error executing StartReadEx (Rotate 180°: {rotate_180_deg}): {e}")
            raise RuntimeError(f"StartReadEx failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in StartReadEx: {e}")
            raise RuntimeError(f"COM error executing StartReadEx: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in StartReadEx: {ex}")
            raise RuntimeError(f"Unexpected error executing StartReadEx: {ex}") from ex
        
    def start_read_from_file(self, file_path: str, list_separator: str) -> Optional[PlateReadMonitor]:
        """
        2.4.2.4 StartReadFromFile
        Starts a read using an external file as the data source.

        This method returns before the read completes. It provides a `PlateReadMonitor` 
        object that can be used to check when the read process finishes.

        Conditions:
            - A reader must be properly configured (but not necessarily attached).
            - The protocol must define read steps that are compatible with the configured reader.
            - The input file must exist and be in a compatible format.

        Parameters:
            - file_path (str): Path to the file containing the data to be read.
            - list_separator (str): The separator used in the import file (must be a single character).

        Returns:
            - PlateReadMonitor: Object to monitor the read process if successful.
            - None: If the read process cannot be started.

        Raises:
            - ValueError: If `file_path` is invalid or `list_separator` is not a single character.
            - FileNotFoundError: If the specified file does not exist.
            - RuntimeError: If the reader is not configured correctly or another execution error occurs.
        """

        import os

        # Validate file path
        if not isinstance(file_path, str) or not file_path.strip():
            logger.error("file_path must be a non-empty string.")
            raise ValueError("file_path must be a non-empty string.")

        if not os.path.isfile(file_path):
            logger.error(f"File not found: {file_path}")
            raise FileNotFoundError(f"File not found: {file_path}")

        # Validate list separator
        if not isinstance(list_separator, str) or len(list_separator) != 1:
            logger.error("list_separator must be a single character.")
            raise ValueError("list_separator must be a single character.")

        try:
            # Invoke the COM method
            read_monitor_ref = self._invoke_method(
                "StartReadFromFile",
                file_path,
                list_separator,
                result_wanted=True
            )

            if read_monitor_ref is not None:
                logger.info(f"StartReadFromFile initiated successfully with file '{file_path}' and separator '{list_separator}'.")
                return PlateReadMonitor(read_monitor_ref)
            else:
                logger.warning(f"StartReadFromFile failed to start with file '{file_path}'.")
                return None

        except RuntimeError as e:
            logger.error(f"Error executing StartReadFromFile with file '{file_path}': {e}")
            raise RuntimeError(f"StartReadFromFile failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in StartReadFromFile: {e}")
            raise RuntimeError(f"COM error executing StartReadFromFile: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in StartReadFromFile: {ex}")
            raise RuntimeError(f"Unexpected error executing StartReadFromFile: {ex}") from ex

    def resume_read(self) -> Optional[PlateReadMonitor]:
        """
        2.4.2.5 ResumeRead
        Resumes a paused plate read.

        If a protocol contains a Stop/Resume step, this method resumes the 
        read using the currently configured reader and defined read steps. 
        The method returns immediately, providing a `PlateReadMonitor` 
        object to track the read progress.

        Conditions:
            - A reader must be properly configured and attached.
            - The protocol must contain a Stop/Resume step.
            - The defined read steps must be compatible with the configured reader.
            - The plate’s current status must be "Paused".

        Returns:
            - PlateReadMonitor: Object to monitor the resumed read process.
            - None: If the read process cannot be resumed.

        Raises:
            - RuntimeError: If the reader is not configured, the plate is not paused, 
            or any execution error occurs.
        """
        try:
            # Invoke the COM method
            read_monitor_ref = self._invoke_method(
                "ResumeRead",
                result_wanted=True
            )

            if read_monitor_ref is not None:
                logger.info("ResumeRead initiated successfully.")
                return PlateReadMonitor(read_monitor_ref)
            else:
                logger.warning("ResumeRead failed to start. Ensure the plate status is 'Paused'.")
                return None

        except RuntimeError as e:
            logger.error(f"Error executing ResumeRead: {e}")
            raise RuntimeError(f"ResumeRead failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in ResumeRead: {e}")
            raise RuntimeError(f"COM error executing ResumeRead: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in ResumeRead: {ex}")
            raise RuntimeError(f"Unexpected error executing ResumeRead: {ex}") from ex
    
    def resume_read_ex(self, rotate_180_deg: bool) -> Optional[PlateReadMonitor]:
        """
        2.4.2.6 ResumeReadEx
        Resumes a paused plate read with an optional 180-degree rotation.

        This method behaves like `ResumeRead` but allows flipping the plate 
        (A1 ↔ H12 positions) before resuming. The method returns immediately,
        providing a `PlateReadMonitor` object to track the read progress.

        Conditions:
            - A reader must be properly configured and attached.
            - The protocol must contain a Stop/Resume step.
            - The read steps must be compatible with the configured reader.
            - The plate’s current status must be "Paused".
            - The rotation must be validated using `ValidateProcedure` before calling.

        Parameters:
            rotate_180_deg (bool):
                - False: Resumes in the normal orientation.
                - True: Rotates the plate 180° before resuming.

        Returns:
            - PlateReadMonitor: Object to monitor the resumed read process.
            - None: If the read process cannot be resumed.

        Raises:
            - RuntimeError: If the reader is not configured, the plate is not paused, 
            or the procedure cannot be executed with 180-degree rotation.
        """
        if not isinstance(rotate_180_deg, bool):
            raise ValueError("rotate_180_deg must be a boolean value.")

        try:
            # Invoke the COM method with the rotation parameter
            read_monitor_ref = self._invoke_method(
                "ResumeReadEx",
                rotate_180_deg,
                result_wanted=True
            )

            if read_monitor_ref is not None:
                rotation_msg = "with 180-degree rotation" if rotate_180_deg else "in normal orientation"
                logger.info(f"ResumeReadEx initiated successfully {rotation_msg}.")
                return PlateReadMonitor(read_monitor_ref)
            else:
                logger.warning(f"ResumeReadEx failed. Ensure the plate status is 'Paused' and rotation is valid.")
                return None

        except RuntimeError as e:
            logger.error(f"Error executing ResumeReadEx: {e}")
            raise RuntimeError(f"ResumeReadEx failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in ResumeReadEx: {e}")
            raise RuntimeError(f"COM error executing ResumeReadEx: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in ResumeReadEx: {ex}")
            raise RuntimeError(f"Unexpected error executing ResumeReadEx: {ex}") from ex
        
    def resume_simulated_read(self) -> Optional[PlateReadMonitor]:
        """
        2.4.2.7 ResumeSimulatedRead
        Resumes a paused simulated plate read.

        This method resumes a read that was paused during a simulation, using
        the current reader configuration and read steps from the protocol.
        It returns immediately, providing a `PlateReadMonitor` object to track
        the read progress.

        Conditions:
            - A reader must be properly configured but **not necessarily attached**.
            - The protocol must contain a Stop/Resume step.
            - The read steps must be compatible with the configured reader.
            - The plate’s current status must be "Paused".
            - The configured reader must support **simulation mode**.

        Returns:
            - PlateReadMonitor: Object to monitor the resumed read process.
            - None: If the read process cannot be resumed.

        Raises:
            - RuntimeError: If the reader is not configured, the plate is not paused,
            or the procedure cannot be executed in simulation mode.
        """
        try:
            # Invoke the COM method with no parameters
            read_monitor_ref = self._invoke_method(
                "ResumeSimulatedRead",
                result_wanted=True
            )

            if read_monitor_ref is not None:
                logger.info("ResumeSimulatedRead initiated successfully in simulation mode.")
                return PlateReadMonitor(read_monitor_ref)
            else:
                logger.warning("ResumeSimulatedRead failed. Ensure the plate status is 'Paused' and simulation is enabled.")
                return None

        except RuntimeError as e:
            logger.error(f"Error executing ResumeSimulatedRead: {e}")
            raise RuntimeError(f"ResumeSimulatedRead failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in ResumeSimulatedRead: {e}")
            raise RuntimeError(f"COM error executing ResumeSimulatedRead: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in ResumeSimulatedRead: {ex}")
            raise RuntimeError(f"Unexpected error executing ResumeSimulatedRead: {ex}") from ex
        
    def abort_read(self) -> None:
        """
        2.4.2.8 AbortRead
        Immediately sends an abort command to terminate the current read.

        This method **requests** the read to stop, but the termination **may not be immediate**.
        It is necessary to check the `PlateReadMonitor.read_in_progress` property to determine
        when the read has been fully aborted.

        Conditions:
            - A plate read must be currently **in progress**.
            - The reader must be properly **configured and attached**.
        
        Effects:
            - If the command succeeds, the read will eventually stop.
            - The `ReadInProgress` property of `PlateReadMonitor` must be checked
            to confirm when the read has **fully stopped**.

        Raises:
            - RuntimeError: If the COM call fails or if no read is currently running.

        Example:
            biotek.app.abort_read()
        """
        try:
            # Invoke the COM method with no parameters
            self._invoke_method("AbortRead")
            logger.info("AbortRead command sent successfully. Check ReadInProgress status for confirmation.")

        except RuntimeError as e:
            logger.error(f"Error executing AbortRead: {e}")
            raise RuntimeError(f"AbortRead failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in AbortRead: {e}")
            raise RuntimeError(f"COM error executing AbortRead: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in AbortRead: {ex}")
            raise RuntimeError(f"Unexpected error executing AbortRead: {ex}") from ex

    def get_procedure(self) -> str:
        # Tested
        """
        2.4.2.9 GetProcedure
        string GetProcedure()

        Provides high-level information about the procedure of the plate,
        returning a BTIProcedure XML string (see Gen5 docs, Appendix A).

        Notes:
         - The XML structure is similar to the Gen5 procedure dialog but
           does not include all low-level details.
         - No panel index is required because all protocols in a panel
           use the same procedure.
         - This is limited to readers with type >= Synergy2 (Reader Type 10).
         - The client is responsible for interpreting/parsing the XML.
        """
        try:
            procedure_xml = self._invoke_method("GetProcedure", result_wanted=True)
            if procedure_xml is None:
                logger.info("GetProcedure returned None (failed to retrieve procedure).")
                return ""
            return str(procedure_xml)
        except RuntimeError as e:
            logger.error(f"Error retrieving plate procedure: {e}")
            return ""
            
    def validate_procedure(self, rotate_180: bool) -> Tuple[int, Optional[str]]:
        # Tested
        """
        2.4.2.10 ValidateProcedure
        Validates whether the current procedure can run on the configured reader.

        This method checks if the procedure is valid given the reader's configuration.
        If the procedure is **not valid**, it returns a **detailed rejection cause**.

        Conditions:
            - A reader must be properly **configured**.
            - The reader must be **Synergy2 (Type 10) or higher**.
            - If the procedure is **not valid**, an explanation string is provided.

        Parameters:
            rotate_180 (bool): 
                - False → Normal plate read position
                - True  → Flip A1/H12 locations on the carrier

        Returns:
            Tuple[int, Optional[str]]:
                - `BTI_OK (1)`: If the procedure is valid.
                - `<Error Code>`: If the procedure is **not valid**.
                - `rejection_cause`: A string with the reason for rejection (localized message).

        Raises:
            - RuntimeError: If the COM call fails.
            - ValueError: If invalid parameters are provided.

        Example:
            status, reason = biotek.app.validate_procedure(False)
            if status == 1:
                print("Procedure is valid.")
            else:
                print(f"Procedure rejected: {reason}")
        """
        if not isinstance(rotate_180, bool):
            logger.error("rotate_180 must be a boolean.")
            raise ValueError("rotate_180 must be a boolean.")

        try:
            # Initialize BYREF VARIANT for rejection reason
            rejection_cause = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")

            # Call the COM method
            status_code = self._invoke_method(
                "ValidateProcedure",
                rotate_180,
                rejection_cause,  # Output parameter for rejection cause
                result_wanted=True
            )

            # Extract rejection reason
            rejection_message = str(rejection_cause.value) if rejection_cause.value else None

            if status_code == 1:  # BTI_OK
                logger.info("ValidateProcedure: Procedure is valid.")
            else:
                logger.warning(f"ValidateProcedure failed: {rejection_message} (Error Code: {status_code})")

            return status_code, rejection_message

        except RuntimeError as e:
            logger.error(f"Error executing ValidateProcedure: {e}")
            raise RuntimeError(f"ValidateProcedure failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error in ValidateProcedure: {e}")
            raise RuntimeError(f"COM error executing ValidateProcedure: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in ValidateProcedure: {ex}")
            raise RuntimeError(f"Unexpected error executing ValidateProcedure: {ex}") from ex
        
    def set_procedure(self, procedure_xml: str) -> None:
        # Tested
        """
        2.4.2.11 SetProcedure
        void SetProcedure(string ProcedureXML)

        Configures the procedure used by the plate using a BTIProcedure XML format.

        Parameters:
          procedure_xml: The procedure definition in BTIProcedure XML (Appendix A).

        Notes:
          - Only limited procedure metadata is supported:
              * End-Point / Kinetic Absorbance read steps
              * Kinetic step (no append to kinetic data, no discontinuous kinetics)
              * Temperature step
              * Shake step
          - Using unsupported tokens from BTIProcedure XML will cause an error.
          - This method is limited to readers >= Synergy2 (Reader Type 10).
        """
        try:
            self._invoke_method("SetProcedure", procedure_xml)
            logger.info("Plate procedure set successfully.")
        except RuntimeError as e:
            logger.error(f"Error setting plate procedure: {e}")
    
    def power_export(self, export_file_path: str = "") -> None:
        """
        2.4.2.12 PowerExport
        Exports the current plate to an Excel® file using the template defined in the protocol.

        Conditions:
            - The **Power Export Template** must be defined in the protocol.
            - The **plate must NOT be actively read** at the time of export.
            - If `export_file_path` is **empty**, the Power Export settings in the protocol will determine:
                - Whether the file will be saved.
                - The save location.
                - Whether a filename prompt appears.
                - Whether Excel remains open after the export.

        Parameters:
            export_file_path (str): 
                - The **absolute file path** where the Excel file should be exported.
                - If **empty (`""`)**, Gen5 will use **default protocol settings** for exporting.

        Returns:
            None

        Raises:
            - `ValueError`: If `export_file_path` is not a string.
            - `RuntimeError`: If the COM call fails due to:
                - No **Power Export Template** defined in the protocol.
                - An active plate read preventing the export.

        Notes:
            - When `export_file_path` is **provided**:
                - No **dialogs** will be shown (even if enabled in the protocol).
                - The file will be **overwritten** if it already exists.
                - Excel will **close automatically** after exporting.
            - Exporting a plate that is **being calculated** is possible, but may cause delays.

        Example Usage:
            ```python
            biotek.app.power_export("C:\\Exports\\plate_data.xlsx")  # Export to a specific file
            biotek.app.power_export()  # Use default protocol settings for exporting
            ```
        """
        if not isinstance(export_file_path, str):
            logger.error("export_file_path must be a string.")
            raise ValueError("export_file_path must be a string.")

        try:
            # Call the COM method
            self._invoke_method("PowerExport", export_file_path)
            
            if export_file_path:
                logger.info(f"PowerExport executed: File exported to '{export_file_path}'.")
            else:
                logger.info("PowerExport executed using protocol-defined export settings.")

        except RuntimeError as e:
            logger.error(f"Error executing PowerExport: {e}")
            raise RuntimeError(f"PowerExport failed: {e}") from e

        except pythoncom.com_error as e:
            logger.error(f"COM error executing PowerExport: {e}")
            raise RuntimeError(f"COM error executing PowerExport: {e}") from e

        except Exception as ex:
            logger.exception(f"Unexpected error in PowerExport: {ex}")
            raise RuntimeError(f"Unexpected error executing PowerExport: {ex}") from ex

    def get_power_export_names(self, auto_execute_only: bool) -> Optional[List[str]]:
        # Tested
        """
        2.4.2.13 GetPowerExportNames
        Retrieves the list of PowerExport builders that apply to the current plate.

        Parameters:
            auto_execute_only (bool): 
                - **False** → Retrieves **all** PowerExport builders for the plate.
                - **True** → Retrieves only PowerExport builders that **execute automatically** at the end of the read.

        Returns:
            List[str]: A list of applicable PowerExport builder names.
            None: If retrieval fails due to COM errors or unsupported flags.

        Raises:
            ValueError: If `auto_execute_only` is not a boolean.
            RuntimeError: If the COM method invocation fails.

        Example Usage:
            ```python
            # Get all available PowerExport builders
            builders = biotek.app.get_power_export_names(False)

            # Get only PowerExport builders that execute automatically
            auto_builders = biotek.app.get_power_export_names(True)
            ```
        """
        if not isinstance(auto_execute_only, bool):
            logger.error("auto_execute_only must be a boolean.")
            raise ValueError("auto_execute_only must be a boolean.")

        try:
            # Initialize an output VARIANT to store the list of PowerExport builder names.
            pv_names = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Invoke the COM method
            self._invoke_method(
                "GetPowerExportNames",
                VARIANT(pythoncom.VT_BOOL, auto_execute_only),  # Pass auto_execute_only as a boolean
                pv_names,  # Output parameter (BYREF VARIANT)
                result_wanted=False  # Result is returned via pv_names
            )

            # Extract and return the PowerExport builder names
            builder_names = list(pv_names.value) if pv_names.value else []
            logger.info(f"Retrieved PowerExport builders: {builder_names}")

            return builder_names

        except RuntimeError as e:
            logger.error(f"Error retrieving PowerExport names: {e}")
            return None
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving PowerExport names: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving PowerExport names: {ex}")
            return None


    def power_export_ex(self, builder_name: str, export_file_path: Optional[str] = "") -> None:
        """
        2.4.2.14 PowerExportEx
        Exports the current plate to the specified Excel file using a specified Power Export builder.

        Parameters:
            builder_name (str): 
                - The name of the Power Export builder to execute.
                - Use `get_power_export_names()` to retrieve a list of available builders.
                - If an **empty string** is passed, `PowerExportEx` behaves like `power_export()`.

            export_file_path (str, optional): 
                - **Path to save the exported Excel file**.
                - If an **empty string** is provided, the Power Export settings in the protocol determine:
                - If the file will be saved.
                - Where the file will be saved.
                - Whether a filename prompt appears.
                - If Excel remains open after the export.

        Returns:
            None

        Raises:
            ValueError: If `builder_name` is not a string.
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Export using a specific builder and save to a custom file
            biotek.app.power_export_ex("MyCustomBuilder", "C:\\Exports\\plate_export.xlsx")

            # Export using default PowerExport settings
            biotek.app.power_export_ex("", "")
            ```
        """
        if not isinstance(builder_name, str):
            logger.error("builder_name must be a string.")
            raise ValueError("builder_name must be a string.")

        if export_file_path is not None and not isinstance(export_file_path, str):
            logger.error("export_file_path must be a string or None.")
            raise ValueError("export_file_path must be a string or None.")

        try:
            # Invoke the COM method
            self._invoke_method(
                "PowerExportEx",
                VARIANT(pythoncom.VT_BSTR, builder_name),  # Pass the builder name
                VARIANT(pythoncom.VT_BSTR, export_file_path or ""),  # Pass the file path or empty string
                result_wanted=False
            )

            logger.info(f"PowerExportEx executed with Builder='{builder_name}', ExportFilePath='{export_file_path}'")

        except RuntimeError as e:
            logger.error(f"Error executing PowerExportEx with Builder='{builder_name}', ExportFilePath='{export_file_path}': {e}")
            raise
        except pythoncom.com_error as e:
            logger.error(f"COM error executing PowerExportEx: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error executing PowerExportEx: {ex}")
            raise

    
    def get_file_export_names(self, auto_execute_only: bool) -> List[str]:
        # Tested
        """
        2.4.2.16 GetFileExportNames
        List<string> GetFileExportNames(boolean AutoExecuteOnly)

        Returns the list of File Export builders that apply to the Plate and that 
        match the parameters passed to the method.

        Parameters:
            auto_execute_only (bool): 
                False to get the list of all File Export builders that apply to the plate.
                True to get the list of all File Export builders that apply to the plate 
                and that are executed automatically at the end of the read.

        Returns:
            List[str]: A list of applicable File Export builder names.

        Raises:
            PlatePropertyError: If there is an error retrieving the file export names.
            ValueError: If the input parameter is not a boolean.
        """
        if not isinstance(auto_execute_only, bool):
            raise ValueError("AutoExecuteOnly must be a boolean.")

        try:
            # Create a BYREF VARIANT to hold the output array of names
            pvNames = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method with the input parameter
            self._invoke_method(
                "GetFileExportNames",
                VARIANT(pythoncom.VT_BOOL, auto_execute_only),  # Pass as COM-compatible boolean
                pvNames,  # BYREF VARIANT to receive output
                result_wanted=False
            )

            # Extract the list of file export names from the output variant
            if pvNames.value:
                file_export_names = list(pvNames.value)
                logger.info(f"File export names retrieved successfully: {file_export_names}")
                return file_export_names
            else:
                logger.warning("GetFileExportNames returned an empty result.")
                return []

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving file export names: {e}")
            raise PlatePropertyError(f"COM error retrieving File Export Names: {e}") from e
        except RuntimeError as e:
            logger.error(f"Error retrieving file export names: {e}")
            raise PlatePropertyError(f"Failed to retrieve File Export Names: {e}") from e
        except Exception as ex:
            logger.exception(f"Unexpected error during GetFileExportNames: {ex}")
            raise PlatePropertyError(f"Unexpected error retrieving File Export Names: {ex}") from ex


    def file_export_ex(self, builder_name: str, export_file_path: Optional[str] = "") -> None:
        """
        2.4.2.17 FileExportEx
        Exports the current plate to a specified text file using a specified File Export builder.

        Parameters:
            builder_name (str): 
                - The name of the **File Export builder** to execute.
                - Use `get_file_export_names()` to retrieve a list of available builders.
                - If an **empty string** is passed, `file_export_ex` behaves like `file_export()`.

            export_file_path (str, optional): 
                - **Path to save the exported file**.
                - If an **empty string** is provided, the **File Export settings** in the protocol determine:
                - If the file will be saved.
                - Where the file will be saved.
                - Whether a filename prompt appears.

        Returns:
            None

        Raises:
            ValueError: If `builder_name` is not a string.
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Export using a specific builder and save to a custom file
            biotek.app.file_export_ex("MyTextBuilder", "C:\\Exports\\plate_export.txt")

            # Export using default File Export settings
            biotek.app.file_export_ex("", "")
            ```
        """
        if not isinstance(builder_name, str):
            logger.error("builder_name must be a string.")
            raise ValueError("builder_name must be a string.")

        if export_file_path is not None and not isinstance(export_file_path, str):
            logger.error("export_file_path must be a string or None.")
            raise ValueError("export_file_path must be a string or None.")

        try:
            # Invoke the COM method
            self._invoke_method(
                "FileExportEx",
                VARIANT(pythoncom.VT_BSTR, builder_name),  # Pass the builder name
                VARIANT(pythoncom.VT_BSTR, export_file_path or ""),  # Pass the file path or empty string
                result_wanted=False
            )

            logger.info(f"FileExportEx executed with Builder='{builder_name}', ExportFilePath='{export_file_path}'")

        except RuntimeError as e:
            logger.error(f"Error executing FileExportEx with Builder='{builder_name}', ExportFilePath='{export_file_path}': {e}")
            raise
        except pythoncom.com_error as e:
            logger.error(f"COM error executing FileExportEx: {e}")
            raise
        except Exception as ex:
            logger.exception(f"Unexpected error executing FileExportEx: {ex}")
            raise

    def get_report_names(self, auto_execute_only: bool) -> Optional[List[str]]:
        # Tested
        """
        2.4.2.19 GetReportNames
        Retrieves the list of Printed Report builders that apply to the plate.

        Parameters:
            auto_execute_only (bool): 
                - **False**: Retrieves **all** Printed Report builders that apply to the plate.
                - **True**: Retrieves only Printed Report builders that are **executed automatically** at the end of the read.

        Returns:
            List[str]: A list of applicable Printed Report builder names.
            None: If retrieval fails due to a COM error.

        Raises:
            ValueError: If `auto_execute_only` is not a boolean.
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Get all available report builders
            report_builders = biotek.app.get_report_names(False)
            print(report_builders)

            # Get only auto-executed report builders
            auto_report_builders = biotek.app.get_report_names(True)
            print(auto_report_builders)
            ```
        """
        if not isinstance(auto_execute_only, bool):
            logger.error("auto_execute_only must be a boolean.")
            raise ValueError("auto_execute_only must be a boolean.")

        try:
            # Initialize a BYREF VARIANT to store the output SAFEARRAY (list of BSTRs)
            pvNames = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Invoke the COM method
            self._invoke_method(
                "GetReportNames",
                VARIANT(pythoncom.VT_BOOL, auto_execute_only),  # Pass AutoExecuteOnly flag
                pvNames,  # Pass the BYREF VARIANT to hold the results
                result_wanted=True
            )

            # Extract and return the list of report names
            if pvNames.value:
                report_names = list(pvNames.value)
            else:
                report_names = []  # Handle empty case

            logger.info(f"GetReportNames retrieved {len(report_names)} reports: {report_names}")
            return report_names

        except RuntimeError as e:
            logger.error(f"Error retrieving report names: {e}")
            return None
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving report names: {e}")
            return None
        except Exception as e:
            logger.exception(f"Unexpected error retrieving report names: {e}")
            return None
        

    def print_report_ex(self, builder_name: str, show_print_dialog: bool) -> None:
        """
        2.4.2.20 PrintReportEx
        Prints the report defined in the specified builder to the default printer.

        Conditions:
            - The Printed Report builder must be defined in the protocol.
            - The plate should not be read while executing this function.

        Parameters:
            builder_name (str): 
                - Name of the builder to execute. 
                - Use `get_report_names()` to retrieve available report builders.
                - If an empty string (`""`) is passed, `PrintReportEx` behaves like `PrintReport`.

            show_print_dialog (bool):
                - **True**: Displays the standard Windows Print dialog for customization.
                - **False**: Prints directly to the **default printer**.

        Returns:
            None

        Raises:
            ValueError: If `builder_name` is not a string or `show_print_dialog` is not a boolean.
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Print a report using a specific builder with a print dialog
            biotek.app.print_report_ex("Standard Report", True)

            # Print a report without showing the print dialog
            biotek.app.print_report_ex("Summary Report", False)
            ```
        """
        if not isinstance(builder_name, str):
            logger.error("builder_name must be a string.")
            raise ValueError("builder_name must be a string.")

        if not isinstance(show_print_dialog, bool):
            logger.error("show_print_dialog must be a boolean.")
            raise ValueError("show_print_dialog must be a boolean.")

        try:
            # Invoke the COM method
            self._invoke_method(
                "PrintReportEx",
                VARIANT(pythoncom.VT_BSTR, builder_name),  # Report builder name as a BSTR
                VARIANT(pythoncom.VT_BOOL, show_print_dialog),  # Boolean flag for print dialog
                result_wanted=False  # This method does not return a value
            )

            logger.info(f"PrintReportEx executed for builder '{builder_name}' with ShowPrintDlg={show_print_dialog}.")

        except RuntimeError as e:
            logger.error(f"Error executing PrintReportEx for builder '{builder_name}': {e}")
            raise
        except pythoncom.com_error as e:
            logger.error(f"COM error executing PrintReportEx: {e}")
            raise RuntimeError(f"COM error executing PrintReportEx: {e}") from e
        except Exception as e:
            logger.exception(f"Unexpected error executing PrintReportEx: {e}")
            raise RuntimeError(f"Unexpected error executing PrintReportEx: {e}") from e
        
    def delete(self) -> None:
        # Tested
        """s
        2.4.2.21 Delete
        Deletes this plate from the experiment.

        Conditions:
            - The plate should **not** be deleted while it is being read.
            - Deleting a plate that is being calculated may cause a delay.

        Returns:
            None

        Raises:
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Delete a plate from the experiment
            plate.delete()
            ```
        """
        try:
            # Invoke the COM method to delete the plate
            self._invoke_method("Delete", result_wanted=False)

            logger.info("Plate deleted successfully. This plate object is no longer valid.")

        except RuntimeError as e:
            logger.error(f"Error deleting plate: {e}")
            raise
        except pythoncom.com_error as e:
            logger.error(f"COM error deleting plate: {e}")
            raise RuntimeError(f"COM error deleting plate: {e}") from e
        except Exception as e:
            logger.exception(f"Unexpected error deleting plate: {e}")
            raise RuntimeError(f"Unexpected error deleting plate: {e}") from e
        
    import os

    def import_sample_ids(self, file_path: str) -> None:
        """
        2.4.2.22 ImportSampleIDs
        Imports Sample IDs contained in the specified text file.

        Parameters:
            file_path (str): The path to the file containing the names of the sample IDs to import.

        Conditions:
            - The file must contain sample IDs with a **new ID on each line**.
            - The **first line** corresponds to SPL1, the **second to SPL2**, and so on.
            - This method is **not applicable** to panels with unique samples for each protocol.

        Returns:
            None

        Raises:
            ValueError: If the file path is invalid or does not exist.
            RuntimeError: If the COM call fails.

        Example Usage:
            ```python
            # Import sample IDs from a file
            plate.import_sample_ids("C:\\Users\\Lab\\Documents\\sample_ids.txt")
            ```
        """
        # Validate file path
        if not isinstance(file_path, str) or not file_path.strip():
            logger.error("File path must be a non-empty string.")
            raise ValueError("File path must be a non-empty string.")

        if not os.path.exists(file_path):
            logger.error(f"File not found: {file_path}")
            raise ValueError(f"File not found: {file_path}")

        try:
            # Invoke the COM method to import sample IDs
            self._invoke_method("ImportSampleIDs", file_path, result_wanted=False)

            logger.info(f"Sample IDs imported successfully from '{file_path}'.")

        except RuntimeError as e:
            logger.error(f"Error importing Sample IDs from '{file_path}': {e}")
            raise
        except pythoncom.com_error as e:
            logger.error(f"COM error importing Sample IDs from '{file_path}': {e}")
            raise RuntimeError(f"COM error importing Sample IDs: {e}") from e
        except Exception as e:
            logger.exception(f"Unexpected error importing Sample IDs from '{file_path}': {e}")
            raise RuntimeError(f"Unexpected error importing Sample IDs: {e}") from e
            
    def get_data_set_info(self) -> Optional[List[dict]]:
        # Tested
        """
        2.4.2.24 GetDataSetInfo
        Retrieves information on the raw data sets that are created for the current plate.

        Returns:
            List[dict]: A list of dictionaries, each containing dataset information with keys:
                - 'data_set_name' (str)
                - 'decimal_places' (int)
                - 'kinetic_reads' (int)
                - 'kinetic_interval_msec' (int)
                - 'display_msec' (bool)
                - 'spectrum_wavelengths' (int)
                - 'spectrum_start' (int)
                - 'spectrum_step' (int)
                - 'horizontal_reads' (int)
                - 'vertical_reads' (int)

            Returns `None` if retrieval fails.

        Raises:
            RuntimeError: If the COM method invocation fails.
        """

        try:
            # Initialize BYREF VARIANTs with empty SAFEARRAYs for output parameters
            pv_data_set_name = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_decimal_places = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_kinetic_reads = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_kinetic_interval_msec = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_display_msec = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_spectrum_wavelengths = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_spectrum_start = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_spectrum_step = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_horizontal_reads = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pv_vertical_reads = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])

            # Invoke the COM method
            self._invoke_method(
                "GetDataSetInfo",
                pv_data_set_name,
                pv_decimal_places,
                pv_kinetic_reads,
                pv_kinetic_interval_msec,
                pv_display_msec,
                pv_spectrum_wavelengths,
                pv_spectrum_start,
                pv_spectrum_step,
                pv_horizontal_reads,
                pv_vertical_reads,
                result_wanted=False
            )

            # Extract values from the returned VARIANT SAFEARRAYs
            dataset_info_list = []
            num_datasets = len(pv_data_set_name.value) if pv_data_set_name.value else 0

            for i in range(num_datasets):
                dataset_info_list.append({
                    "data_set_name": str(pv_data_set_name.value[i]) if pv_data_set_name.value else "",
                    "decimal_places": int(pv_decimal_places.value[i]) if pv_decimal_places.value else 0,
                    "kinetic_reads": int(pv_kinetic_reads.value[i]) if pv_kinetic_reads.value else 0,
                    "kinetic_interval_msec": int(pv_kinetic_interval_msec.value[i]) if pv_kinetic_interval_msec.value else 0,
                    "display_msec": bool(pv_display_msec.value[i]) if pv_display_msec.value else False,
                    "spectrum_wavelengths": int(pv_spectrum_wavelengths.value[i]) if pv_spectrum_wavelengths.value else 0,
                    "spectrum_start": int(pv_spectrum_start.value[i]) if pv_spectrum_start.value else 0,
                    "spectrum_step": int(pv_spectrum_step.value[i]) if pv_spectrum_step.value else 0,
                    "horizontal_reads": int(pv_horizontal_reads.value[i]) if pv_horizontal_reads.value else 0,
                    "vertical_reads": int(pv_vertical_reads.value[i]) if pv_vertical_reads.value else 0,
                })

            logger.info(f"Retrieved {num_datasets} dataset(s) from GetDataSetInfo.")
            return dataset_info_list if dataset_info_list else None

        except RuntimeError as e:
            logger.error(f"Error retrieving dataset info: {e}")
            return None
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving dataset info: {e}")
            raise RuntimeError(f"COM error retrieving dataset info: {e}") from e
        except Exception as e:
            logger.exception(f"Unexpected error retrieving dataset info: {e}")
            return None
        
    def get_raw_data(self):
        # Tested
        """
        2.4.2.25 GetRawData
        Retrieves a single set or subset of raw data for the plate currently being read.
        
        **IMPORTANT:** Raw data is only available if `Application.DataExportEnabled`
        was set to True **BEFORE** the read started.

        Returns:
            tuple:
                - status_code (int): Gen5GetRawDataStatus integer value.
                - data_dict (dict): Dictionary containing raw data with keys:
                    'dataset_name', 'row', 'column', 'kinetic_index',
                    'wavelength_index', 'horizontal_index', 'vertical_index',
                    'value', 'primary_status', 'secondary_status'

        Each dictionary entry contains a Python list of equal length describing each data point.

        Notes:
            - The data returned by one call to `GetRawData` is **removed** from the plate object.
            - Multiple calls may be needed to fetch all data.
        """

        try:
            # ** Initialize BYREF VARIANTs for output parameters **
            pvDatasetName = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")  # Ensure empty string, not None
            pvRow = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])  # Use VT_VARIANT for dynamic array handling
            pvColumn = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvKineticIndex = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvWavelengthIndex = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvHorizontalIndex = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvVerticalIndex = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvValue = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])  # Use VT_VARIANT for doubles
            pvPrimaryStatus = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])
            pvSecondaryStatus = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, [])

            # ** Log Before Calling**
            logger.debug("Invoking GetRawData... expecting dataset and arrays to be populated.")

            # ** Invoke COM Method **
            status_code = self._invoke_method(
                "GetRawData",
                pvDatasetName,
                pvRow, pvColumn, pvKineticIndex, pvWavelengthIndex,
                pvHorizontalIndex, pvVerticalIndex, pvValue,
                pvPrimaryStatus, pvSecondaryStatus,
                result_wanted=True  # Expecting a status code
            )

            # ** Convert COM VARIANTs to Python lists safely **
            data_dict = {
                "dataset_name": str(pvDatasetName.value) if pvDatasetName.value else "",
                "row": list(pvRow.value) if pvRow.value else [],
                "column": list(pvColumn.value) if pvColumn.value else [],
                "kinetic_index": list(pvKineticIndex.value) if pvKineticIndex.value else [],
                "wavelength_index": list(pvWavelengthIndex.value) if pvWavelengthIndex.value else [],
                "horizontal_index": list(pvHorizontalIndex.value) if pvHorizontalIndex.value else [],
                "vertical_index": list(pvVerticalIndex.value) if pvVerticalIndex.value else [],
                "value": list(pvValue.value) if pvValue.value else [],
                "primary_status": list(pvPrimaryStatus.value) if pvPrimaryStatus.value else [],
                "secondary_status": list(pvSecondaryStatus.value) if pvSecondaryStatus.value else [],
            }

            # ** Log Retrieved Data **
            logger.info(f"Raw data retrieved successfully. Status Code: {status_code}, Dataset: {data_dict['dataset_name']}")
            return status_code, data_dict

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving raw data: {e}")
            return 0, {}  # Return indicative status code and empty dictionary

        except RuntimeError as e:
            logger.error(f"Error retrieving raw data: {e}")
            return 0, {}

        except Exception as ex:
            logger.exception(f"Unexpected error retrieving raw data: {ex}")
            return 0, {}
        
    def get_sample_description(self) -> Optional[str]:
        # Tested
        """
        2.4.2.26 GetSampleDescription
        Retrieves an XML description of the sample on the plate using the BTISampleIDescription XML format.

        :return: A string containing the XML description of the sample if successful, None otherwise.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            # Invoke the COM method
            sample_description = self._invoke_method("GetSampleDescription", result_wanted=True)
            
            if sample_description:
                logger.info(f"Sample description retrieved successfully.")
                return str(sample_description)
            else:
                logger.warning("GetSampleDescription returned an empty string.")
                return None
        except RuntimeError as e:
            logger.error(f"Error retrieving sample description: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving sample description: {ex}")
            return None
        
    def set_sample_description(self, sample_description_xml: str) -> None:
        """
        2.4.2.27 SetSampleDescription
        Configures the description of samples on the plate using the BTISampleIDescription XML format.

        :param sample_description_xml: A string containing the XML description of the sample fields.
        :raises ValueError: If the provided XML string is empty or not a string.
        :raises RuntimeError: If the COM call fails.
        """
        if not isinstance(sample_description_xml, str) or not sample_description_xml.strip():
            logger.error("SampleDescriptionXML must be a non-empty string.")
            raise ValueError("SampleDescriptionXML must be a non-empty string.")

        try:
            # Invoke the COM method
            self._invoke_method("SetSampleDescription", sample_description_xml, result_wanted=False)
            logger.info("Sample description set successfully.")
        except RuntimeError as e:
            logger.error(f"Error setting sample description: {e}")
            raise RuntimeError(f"Failed to set sample description: {e}") from e
        except Exception as ex:
            logger.exception(f"Unexpected error setting sample description: {ex}")
            raise RuntimeError(f"Unexpected error setting sample description: {ex}") from ex


    def set_partial_plate(self, partial_plate_xml: str) -> None:
        # Tested
        """
        2.4.2.28 SetPartialPlate
        void SetPartialPlate (string PartialPlateXML)

        Supports a partial plate definition prior to a plate read.
        The plate’s procedure must be defined to select wells at runtime.

        Conditions:
          - Must be called before the plate is read or aborted.
            (e.g., before StartRead() for discontinuous kinetics or stop/resume.)
          - The plate’s procedure must allow wells to be selected at runtime.
          - The XML must be valid for the current context (labware type, reader, procedure).
          - The partial plate is not used by ValidateProcedure(); Gen5 assumes a full plate there.

        PartialPlateXML:
          - The XML string describing the partial plate definition.
          - The BTIPartialPlate and BTIPartialLabware formats are described in the Gen5 documentation.
          - Random wells can be defined if the procedure supports them.

        Raises:
          - An exception if the plate is already being read/has been read/aborted.
          - An exception if the procedure does not allow runtime well selection.
          - An exception if the XML format is invalid.

        Notes:
          - The method does not check whether the reader actually supports random wells.
          - Max partial plate usage depends on the procedure/reader constraints.
        """
        try:
            # Call the COM method SetPartialPlate with partial_plate_xml.
            self._invoke_method("SetPartialPlate", partial_plate_xml)
            logger.info("Partial plate definition set successfully.")
        except RuntimeError as e:
            logger.error(f"Error setting partial plate definition: {e}")
            raise
    
    def keep_plate_in_after_read(self) -> None:
        """
        2.4.2.29 KeepPlateInAfterRead
        Ensures that the plate remains in the carrier after processing, regardless of the
        'Eject plate when procedure is finished' setting.

        Notes:
            - This method does not modify the experiment’s protocol.
            - This method must be called for each instance of the Plate interface.
            - Once called, this method cannot be reversed for the current Plate interface.
            - This method must be called before the read is initiated; otherwise, it will have no effect.
            - This method is limited to readers with a type equal to or greater than Synergy2 (Reader Type 10).

        :raises RuntimeError: If the COM call fails.
        """
        try:
            # Invoke the COM method
            self._invoke_method("KeepPlateInAfterRead", result_wanted=False)
            logger.info("KeepPlateInAfterRead method called successfully. The plate will remain in the carrier after the read.")
        except RuntimeError as e:
            logger.error(f"Error executing KeepPlateInAfterRead: {e}")
            raise RuntimeError(f"Failed to execute KeepPlateInAfterRead: {e}") from e
        except Exception as ex:
            logger.exception(f"Unexpected error executing KeepPlateInAfterRead: {ex}")
            raise RuntimeError(f"Unexpected error executing KeepPlateInAfterRead: {ex}") from ex

    def get_image_folder_paths(self) -> Optional[List[str]]:
        # Tested
        """
        2.4.2.30 GetImageFolderPaths
        Retrieves the list of image folders that apply to the current plate.

        :return: A list of image folder paths if successful, None otherwise.
        :raises RuntimeError: If the COM call fails.

        Example:
            image_folders = plate.get_image_folder_paths()
            if image_folders:
                print(f"Image Folders: {image_folders}")
            else:
                print("No image folders found or an error occurred.")
        """
        try:
            # Initialize a BYREF VARIANT to store the output SAFEARRAY (list of paths)
            pvPaths = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method
            self._invoke_method("GetImageFolderPaths", pvPaths, result_wanted=False)

            # Extract the list of image folder paths
            image_folders = list(pvPaths.value) if pvPaths.value is not None else []

            logger.info(f"Image folder paths retrieved successfully: {image_folders}")
            return image_folders
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving image folder paths: {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error retrieving image folder paths: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving image folder paths: {ex}")
            return None
    
    def get_data_set_names(self, protocol_id: str = "SINGLE") -> Optional[List[str]]:
        # Tested
        """
        2.4.2.31 GetDataSetNames
        Retrieves the list of supported data sets that are created for the current plate.

        :param protocol_id: The name of the protocol ID in a paneled experiment.
                            For non-paneled experiments, use "SINGLE".
        :return: A list of data set names if successful, None otherwise.
        :raises ValueError: If protocol_id is not a string.
        :raises RuntimeError: If the COM call fails.

        Example:
            data_set_names = plate.get_data_set_names("SINGLE")
            if data_set_names:
                print(f"Data Sets: {data_set_names}")
            else:
                print("No data sets found or an error occurred.")
        """
        if not isinstance(protocol_id, str):
            logger.error("Protocol ID must be a string.")
            raise ValueError("Protocol ID must be a string.")

        try:
            # Initialize a BYREF VARIANT to store the output SAFEARRAY (list of dataset names)
            pvDataSetNames = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method
            self._invoke_method("GetDataSetNames", protocol_id, pvDataSetNames, result_wanted=False)

            # Extract the list of dataset names
            data_set_names = list(pvDataSetNames.value) if pvDataSetNames.value is not None else []

            logger.info(f"Data set names retrieved successfully: {data_set_names}")
            return data_set_names
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving data set names: {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error retrieving data set names: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving data set names: {ex}")
            return None
        
    def get_data_set_info_ex(self, protocol_id: str, data_set_name: str) -> Optional[str]:
        # Tested
        """
        2.4.2.32 GetDataSetInfoEx
        Retrieves information on a specific data set created for the current plate.

        :param protocol_id: The name of the protocol ID in a paneled experiment.
                            For non-paneled experiments, use "SINGLE".
        :param data_set_name: The name of the data set as obtained with a previous call to `GetDataSetNames`.
        :return: A string containing dataset information if successful, None otherwise.
        :raises ValueError: If protocol_id or data_set_name is not a valid string.
        :raises RuntimeError: If the COM call fails.

        Example:
            dataset_info = plate.get_data_set_info_ex("SINGLE", "Absorbance_1")
            if dataset_info:
                print(f"Dataset Info: {dataset_info}")
            else:
                print("No dataset info found or an error occurred.")
        """
        if not isinstance(protocol_id, str) or not isinstance(data_set_name, str):
            logger.error("Protocol ID and Data Set Name must be strings.")
            raise ValueError("Protocol ID and Data Set Name must be strings.")

        try:
            # Call the COM method and retrieve dataset information as a string
            dataset_info = self._invoke_method("GetDataSetInfoEx", protocol_id, data_set_name, result_wanted=True)

            if dataset_info:
                logger.info(f"Dataset info retrieved successfully: {dataset_info}")
            else:
                logger.warning(f"No dataset info found for Protocol: {protocol_id}, DataSet: {data_set_name}")

            return dataset_info
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving dataset info: {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error retrieving dataset info: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving dataset info: {ex}")
            return None
    
    def get_data_set_results(self, protocol_id: str, data_set_name: str, indexes: str) -> Optional[str]:
        """
        2.4.2.33 GetDataSetResults
        Retrieves the content of a data set created for the current plate.

        :param protocol_id: The name of the protocol ID in a paneled experiment.
                            For non-paneled experiments, use "SINGLE".
        :param data_set_name: The name of the data set as obtained with a previous call to `GetDataSetNames`.
        :param indexes: An XML string that lists the values of supported dimension indexes 
                        as previously extracted from the Dimensions token of the XML string returned by `GetDataSetInfoEx`.
        :return: A string containing dataset results in XML format if successful, None otherwise.
        :raises ValueError: If protocol_id, data_set_name, or indexes is not a valid string.
        :raises RuntimeError: If the COM call fails.

        Example:
            dataset_results = plate.get_data_set_results("SINGLE", "Absorbance_1", "<Indexes><Index>1</Index></Indexes>")
            if dataset_results:
                print(f"Dataset Results: {dataset_results}")
            else:
                print("No dataset results found or an error occurred.")
        """
        if not isinstance(protocol_id, str) or not isinstance(data_set_name, str) or not isinstance(indexes, str):
            logger.error("Protocol ID, Data Set Name, and Indexes must be strings.")
            raise ValueError("Protocol ID, Data Set Name, and Indexes must be strings.")

        try:
            # Call the COM method and retrieve dataset results as an XML string
            dataset_results = self._invoke_method("GetDataSetResults", protocol_id, data_set_name, indexes, result_wanted=True)

            if dataset_results:
                logger.info(f"Dataset results retrieved successfully for {data_set_name}: {dataset_results}")
            else:
                logger.warning(f"No dataset results found for Protocol: {protocol_id}, DataSet: {data_set_name}")

            return dataset_results
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving dataset results: {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error retrieving dataset results: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving dataset results: {ex}")
            return None
        
    def get_picture_export_names(self, auto_execute_only: bool) -> Optional[List[str]]:
        # Tested
        """
        2.4.2.34 GetPictureExportNames
        Returns the list of Picture Export builders that apply to the Plate and match the given parameters.

        :param auto_execute_only: 
            - False to get the list of all Picture Export builders that apply to the plate.
            - True to get the list of all Picture Export builders that apply to the plate and that are executed automatically at the end of the read.
        :return: A list of applicable Picture Export builder names, or None if an error occurs.
        :raises ValueError: If `auto_execute_only` is not a boolean.
        :raises RuntimeError: If the COM call fails.

        Example:
            picture_export_names = plate.get_picture_export_names(False)
            if picture_export_names:
                print(f"Available Picture Export Builders: {picture_export_names}")
            else:
                print("No Picture Export builders found or an error occurred.")
        """
        if not isinstance(auto_execute_only, bool):
            logger.error("AutoExecuteOnly must be a boolean.")
            raise ValueError("AutoExecuteOnly must be a boolean.")

        try:
            # Initialize a BYREF VARIANT for output parameter (array of strings)
            pvNames = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method
            self._invoke_method(
                "GetPictureExportNames",
                VARIANT(pythoncom.VT_BOOL, auto_execute_only),  # Convert boolean to COM-compatible type
                pvNames,  # Pass BYREF VARIANT to receive results
                result_wanted=False
            )

            # Extract list of picture export names
            picture_export_names = list(pvNames.value) if pvNames.value else []

            logger.info(f"Picture export names retrieved successfully: {picture_export_names}")
            return picture_export_names
        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving Picture Export names: {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error retrieving Picture Export names: {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error retrieving Picture Export names: {ex}")
            return None
    
    def picture_export(self, builder_name: str) -> Optional[str]:
        """
        2.4.2.35 PictureExport
        Exports the pictures of the current plate using the specified builder name.

        **Conditions:**
            - The Picture Export builder must be defined in the protocol.
            - Executing a report/export of a plate that is being calculated is possible, but some delay may occur before the report/export is generated.

        **Parameters:**
            :param builder_name: 
                - Name of the builder to execute.
                - Use `get_picture_export_names()` to retrieve a list of available builders.

        **Returns:**
            :return: An XML string listing all pathnames and dimensional references (Labware, Well, Kinetic, Montage, Z-Stack info if applicable) 
                    of each presentation image that was generated. Returns `None` if an error occurs.

        **Raises:**
            :raises ValueError: If `builder_name` is not a valid string.
            :raises RuntimeError: If the COM call fails.

        **Example:**
            xml_result = plate.picture_export("MyPictureExportBuilder")
            if xml_result:
                print(f"Picture Export Result: {xml_result}")
            else:
                print("Picture export failed or returned no result.")
        """
        if not isinstance(builder_name, str) or not builder_name.strip():
            logger.error("BuilderName must be a non-empty string.")
            raise ValueError("BuilderName must be a non-empty string.")

        try:
            # Call the COM method to export the picture
            export_result = self._invoke_method(
                "PictureExport",
                builder_name,
                result_wanted=True
            )

            if export_result:
                logger.info(f"Picture export successful. Export details: {export_result}")
                return str(export_result)
            else:
                logger.warning(f"Picture export returned no result for builder '{builder_name}'.")
                return None

        except pythoncom.com_error as e:
            logger.error(f"COM error during PictureExport with builder '{builder_name}': {e}")
            return None
        except RuntimeError as e:
            logger.error(f"Error executing PictureExport with builder '{builder_name}': {e}")
            return None
        except Exception as ex:
            logger.exception(f"Unexpected error during PictureExport with builder '{builder_name}': {ex}")
            return None
        
    def get_movie_export_names(self, auto_execute_only: bool) -> Optional[List[str]]:
        # Tested
        """
        2.4.2.36 GetMovieExportNames
        Returns the list of Movie Export builders that apply to the plate and match the specified parameters.

        **Parameters:**
            :param auto_execute_only: 
                - `False`: Retrieves the list of all Movie Export builders that apply to the plate.
                - `True`: Retrieves only the Movie Export builders that execute automatically at the end of the read.

        **Returns:**
            :return: A list of strings containing the names of applicable Movie Export builders.
                    Returns `None` if an error occurs.

        **Raises:**
            :raises ValueError: If `auto_execute_only` is not a boolean.
            :raises RuntimeError: If the COM call fails.

        **Example:**
            movie_builders = plate.get_movie_export_names(auto_execute_only=False)
            if movie_builders:
                print(f"Available Movie Export Builders: {movie_builders}")
            else:
                print("No Movie Export Builders found.")
        """
        if not isinstance(auto_execute_only, bool):
            logger.error("auto_execute_only must be a boolean.")
            raise ValueError("auto_execute_only must be a boolean.")

        try:
            # Initialize a BYREF VARIANT to store the output SAFEARRAY (list of BSTRs)
            pv_names = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)

            # Call the COM method
            self._invoke_method(
                "GetMovieExportNames",
                auto_execute_only,
                pv_names,  # Pass the BYREF VARIANT to hold the results
                result_wanted=False
            )

            # Extract the list of Movie Export names
            movie_export_names = list(pv_names.value) if pv_names.value is not None else []

            logger.info(f"Movie Export names retrieved successfully: {movie_export_names}")
            return movie_export_names

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving Movie Export names: {e}")
            return None
        except Exception as e:
            logger.exception(f"Unexpected error retrieving Movie Export names: {e}")
            return None
        
    def movie_export(self, builder_name: str) -> Optional[str]:
        """
        2.4.2.37 MovieExport
        Exports the movies of the current plate using the specified builder name.

        **Conditions:**
            - The Movie Export builder must be defined in the protocol.

        **Parameters:**
            :param builder_name: The name of the builder to execute. 
                                (Use `get_movie_export_names()` to retrieve available builders).

        **Returns:**
            :return: An XML string that lists all the pathname and the dimensional references 
                    (Labware, well, kinetic, Montage, Z-Stack info if applicable) of each 
                    video file that was generated.
                    Returns `None` if an error occurs.

        **Raises:**
            :raises ValueError: If `builder_name` is not a valid string.
            :raises RuntimeError: If the COM call fails.

        **Example:**
            xml_output = plate.movie_export("MyMovieBuilder")
            if xml_output:
                print(f"Exported movie XML: {xml_output}")
            else:
                print("Movie export failed.")
        """
        if not isinstance(builder_name, str) or not builder_name.strip():
            logger.error("Builder name must be a non-empty string.")
            raise ValueError("Builder name must be a non-empty string.")

        try:
            # Invoke the COM method to export the movie
            movie_export_xml = self._invoke_method("MovieExport", builder_name, result_wanted=True)

            if movie_export_xml:
                logger.info(f"Movie export successful using builder '{builder_name}'. XML Output: {movie_export_xml}")
            else:
                logger.warning(f"Movie export using builder '{builder_name}' returned an empty response.")

            return movie_export_xml

        except pythoncom.com_error as e:
            logger.error(f"COM error exporting movie using builder '{builder_name}': {e}")
            return None
        except Exception as e:
            logger.exception(f"Unexpected error exporting movie using builder '{builder_name}': {e}")
            return None
        
    def disable_keep_read_process_going_until_calculations_completed(self) -> None:
        """
        2.4.2.38 DisableKeepReadProcessGoingUntilCalculationsCompleted
        Changes the way Gen5 manages data reduction during the read process.

        **Behavior:**
            - By default, Gen5 executes all defined data reduction steps **during the read process**.
            - The `PlateReadMonitor` keeps returning `ReadInProgress=True` for some time after the reader completes the read.
            - If the client application **needs control** over the plate **immediately after the procedure completes**, 
            this method should be called **before** any `StartRead` method.
            - Once `ReadInProgress` is `False`, the OLE client can monitor data reduction progress via `Plate.CalculationStatus`.

        **Usage Scenario:**
            - Use this method **before** invoking any `StartRead` methods.
            - It prevents unnecessary waiting for **non-essential calculations** before regaining control of the plate.

        **Returns:**
            :return: None

        **Raises:**
            :raises RuntimeError: If the COM call fails.
        
        **Example Usage:**
            ```
            biotek_driver.disable_keep_read_process_going_until_calculations_completed()
            biotek_driver.start_read()
            ```
        """
        try:
            # Invoke the COM method to modify read process behavior
            self._invoke_method("DisableKeepReadProcessGoingUntilCalculationsCompleted")
            logger.info("Successfully disabled keeping the read process running until calculations are completed.")
        
        except pythoncom.com_error as e:
            logger.error(f"COM error while disabling read process delay: {e}")
            raise RuntimeError(f"Failed to disable read process delay: {e}") from e
        
        except Exception as e:
            logger.exception(f"Unexpected error while disabling read process delay: {e}")
            raise RuntimeError(f"Unexpected error: {e}") from e

    def get_modifiable_procedure(self) -> str:
        # Tested
        """
        2.4.2.39 GetModifiableProcedure
        string GetModifiableProcedure()

        Returns a BTIModifiableProcedure XML string that summarizes the
        current plate procedure and identifies which fields can be modified
        (via a subsequent call to SetModifiableProcedure).

        Example snippet returned:
            <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
            <BTIModifiableProcedure Version="1.00">
                <Labware>
                    <Name Modifiable="Yes">96 WELL PLATE</Name>
                </Labware>
                <StepList>
                    <ShakeStep>
                        <OrbitalSpeed Modifiable="Yes">Slow</OrbitalSpeed>
                    </ShakeStep>
                    <ReadStep Detection="Fluorescence">
                        <ReadHeight Modifiable="Yes">1</ReadHeight>
                        ...
                    </ReadStep>
                </StepList>
                <DiscontinuousKinetics Selected="Yes" Resolution="Minutes">
                    <EstimatedDuration Modifiable="Yes">720</EstimatedDuration>
                    <EstimatedInterval Modifiable="Yes">60</EstimatedInterval>
                </DiscontinuousKinetics>
            </BTIModifiableProcedure>

        Notes:
          - The COM method returns None or raises an exception on failure.
          - The returned XML must use straight quotes (not curly quotes).
          - The XML details which fields can be updated if you call SetModifiableProcedure.
        """
        try:
            xml_string = self._invoke_method("GetModifiableProcedure", result_wanted=True)
            if xml_string is None:
                logger.info("No modifiable procedure returned (COM returned None).")
                return ""
            return str(xml_string)
        except RuntimeError as e:
            logger.error(f"Error retrieving modifiable procedure: {e}")
            return ""
        
    def set_modifiable_procedure(self, modifiable_procedure_xml: str) -> None:
        """
        2.4.2.40 SetModifiableProcedure
        Updates the procedure of the current plate.

        **Parameters:**
            :param modifiable_procedure_xml: (str)
                - A string representing the `BTIModifiableProcedure XML`.
                - This XML contains the updated procedure configuration.

        **Notes:**
            - Gen5 **throws an exception** if any of the following conditions are met:
                1. **Raw data has already been acquired** for one or more plates.
                2. **The plate is currently being processed**.
                3. **The provided XML is invalid**.
                4. The **number and type** of procedure steps **do not match** the original protocol.
                5. **The plate type changes** to one with a **different number of vessels, rows, or columns**.
                6. **Temperature or gradient values exceed** the supported range of the reader.
                7. The **auto-exposure wells in an image read step** must remain **contained within the plate**.
                8. If the fluorescence gain was initially **set to Auto or Extended**, it **cannot be manually changed**.

            - **No automatic range checks** are performed by this method.
            - **The programmer is responsible** for ensuring the values are compatible with the attached reader.

        **Raises:**
            :raises ValueError: If the `modifiable_procedure_xml` is not a valid string.
            :raises RuntimeError: If the COM call fails due to invalid XML, plate constraints, or protocol mismatches.

        **Example Usage:**
            ```
            xml_string = "<BTIModifiableProcedure>...</BTIModifiableProcedure>"
            biotek_driver.set_modifiable_procedure(xml_string)
            ```
        """

        # Ensure the XML input is a valid string
        if not isinstance(modifiable_procedure_xml, str) or not modifiable_procedure_xml.strip():
            logger.error("SetModifiableProcedure failed: XML must be a non-empty string.")
            raise ValueError("BTIModifiableProcedure XML must be a non-empty string.")

        try:
            # Invoke COM method to update the procedure
            self._invoke_method("SetModifiableProcedure", modifiable_procedure_xml)
            logger.info("Modifiable procedure updated successfully.")

        except pythoncom.com_error as e:
            logger.error(f"COM error while updating the modifiable procedure: {e}")
            raise RuntimeError(f"Failed to update modifiable procedure: {e}") from e

        except Exception as e:
            logger.exception(f"Unexpected error while updating modifiable procedure: {e}")
            raise RuntimeError(f"Unexpected error: {e}") from e
        
        
    def get_data_set_rois_in_well(self, protocol_id: str, dataset_name: str, well_reference_xml: str) -> int:
        """
        2.4.2.41 GetDataSetROIsInWell
        Retrieves the number of Regions of Interest (ROIs) in a particular well for the current plate.

        **Parameters:**
            :param protocol_id: (str)
                - The **name of the protocol ID** in a **paneled experiment**.
                - In **non-paneled experiments**, set to `"SINGLE"`.

            :param dataset_name: (str)
                - The **name of the dataset** as obtained from a previous call to `GetDataSetNames`.

            :param well_reference_xml: (str)
                - An **XML string** describing the well reference (e.g., well A3):
                    ```xml
                    <BTIWellReference Version="1.00">
                        <RowIndex>1</RowIndex>
                        <ColIndex>3</ColIndex>
                    </BTIWellReference>
                    ```

        **Returns:**
            - (int) The **number of ROIs** found in the well.

        **Notes:**
            - **This method must only be used with data sets that have an `ROIIndex` dimension** 
            (as returned by `GetDataSetInfoEx`).
            - **Before a read**, this method **returns 0** for any well.
            - **During/After a read**, this method **returns the number of ROIs** processed in the well.

        **Raises:**
            :raises ValueError: If `protocol_id`, `dataset_name`, or `well_reference_xml` is empty.
            :raises RuntimeError: If the COM call fails due to an invalid dataset, well reference, or Gen5 constraints.

        **Example Usage:**
            ```python
            xml_well = "<BTIWellReference Version='1.00'><RowIndex>1</RowIndex><ColIndex>3</ColIndex></BTIWellReference>"
            roi_count = biotek_driver.get_data_set_rois_in_well("SINGLE", "Fluorescence", xml_well)
            print(f"Number of ROIs in A3: {roi_count}")
            ```
        """

        # Validate input parameters
        if not all(isinstance(param, str) and param.strip() for param in [protocol_id, dataset_name, well_reference_xml]):
            logger.error("GetDataSetROIsInWell failed: All parameters must be non-empty strings.")
            raise ValueError("Protocol ID, Dataset Name, and Well Reference XML must be non-empty strings.")

        try:
            # Invoke the COM method
            roi_count = self._invoke_method("GetDataSetROIsInWell", protocol_id, dataset_name, well_reference_xml, result_wanted=True)

            # Log and return the result
            logger.info(f"Retrieved {roi_count} ROIs for well in dataset '{dataset_name}' (Protocol: {protocol_id}).")
            return int(roi_count)

        except pythoncom.com_error as e:
            logger.error(f"COM error retrieving ROIs for well in dataset '{dataset_name}': {e}")
            raise RuntimeError(f"Failed to retrieve ROIs for well: {e}") from e

        except Exception as e:
            logger.exception(f"Unexpected error retrieving ROIs for well in dataset '{dataset_name}': {e}")
            raise RuntimeError(f"Unexpected error: {e}") from e


class Plates(OLEHandler):
    """
    Wraps the Gen5 'Plates' interface. For example, you could define methods
    or properties here to interact with plate objects, read data, etc.
    """
    def __init__(self, plates_com_object):
        # Pass the plates collection COM object to OLEHandler.
        super().__init__(plates_com_object)
        self._held_plates: List[Plate] = []

    def _hold(self, plate: Optional[Plate]) -> Optional[Plate]:
        """Keep a Plate wrapper so Experiment.close() can drop it."""
        if plate is not None:
            self._held_plates.append(plate)
        return plate

    def release_all_plates(self) -> None:
        """
        Drop Python references to Plate wrappers created from this collection.

        Gen5 invalidates those COM objects when Experiment.Close runs. This does
        not call a Gen5 method; it only clears the wrappers held here.
        """
        for plate in self._held_plates:
            plate._com_object = None
        self._held_plates.clear()
        logger.info("Released held Plate wrappers.")

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------
    @property
    def count(self) -> int:
        """
        2.3.1.1 Count
        Type: long
        Access: Read Only
        Description: The number of plates that the experiment contains.
        """
        try:
            # We can submit the name 'Count' directly to _invoke_property_get.
            value = self._invoke_property_get("Count", result_wanted=True)
            logger.info(f"Plate Count: {value}")
            return int(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving plate count: {e}")
            return 0
        
    @property
    def calibration_count(self) -> int:
        # Tested
        """
        2.3.1.2 CalibrationCount
        Type: long
        Access: Read Only
        Description: The number of calibration plates that the experiment contains.
                     This will be 0 for all experiments except Calibration experiments.
        """
        try:
            # Submit the name 'CalibrationCount' to _invoke_property_get.
            value = self._invoke_property_get("CalibrationCount", result_wanted=True)
            # COM 'long' is typically a Python int
            logger.info(f"Calibration Plate Count: {value}")
            return int(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving CalibrationCount: {e}")
            return 0
      
    # --------------------------------------------------------------------------
    # Methods
    # --------------------------------------------------------------------------

    def add(self) -> Plate:
        # Tested
        """
        2.3.2.1 Add
        Plate Add()

        Adds a new plate to the collection of plates. Returns a Plate object
        reference if successful; returns None if unsuccessful.

        Note:
          - Max number of plates per experiment is 1000.
          - Plates cannot be added to an experiment created from
            a multi-plate assay protocol.
        """
        try:
            # We can submit the name "Add" directly to _invoke_method.
            plate_com_object = self._invoke_method("Add", result_wanted=True)
            if plate_com_object is None:
                logger.error("Failed to add a new plate (COM returned None).")
                return None
            logger.info("Plate successfully added to experiment")
            return self._hold(Plate(plate_com_object))
        except RuntimeError as e:
            logger.error(f"Error adding a new plate: {e}")
            return None
      
    def get_plate(self, index: int) -> Optional[Plate]:
        # Tested
        """
        2.3.2.2 GetPlate
        Retrieves a plate from the collection of plates based on the provided index.
        
        :param index: The 1-based index of the plate to retrieve. Must be >= 1.
        :return: A Plate object if retrieval is successful; otherwise, None.
        :raises ValueError: If the index is less than 1.
        :raises RuntimeError: If the COM call fails.
        """
        if index < 1:
            raise ValueError("Index must be a positive integer starting from 1.")

        try:
            # Call the COM method 'GetPlate' with the provided index.
            plate_com_object = self._invoke_method('GetPlate', index, result_wanted=True)
            
            if plate_com_object is not None:
                logger.info(f"Plate retrieved successfully at index {index}.")
                return self._hold(Plate(plate_com_object))
            else:
                logger.warning(f"GetPlate returned None for index {index}.")
                return None
        except RuntimeError as e:
            logger.error(f"Error retrieving Plate at index {index}: {e}")
            return None

        
    
