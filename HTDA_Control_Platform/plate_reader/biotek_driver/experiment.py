from .ole_handler import OLEHandler
from .plates import Plates, Plate
from .utils.logger import logger  # Import the configured logger
from typing import Optional

class Experiment(OLEHandler):
    """
    Wraps an Experiment COM object returned from the Gen5 Application.
    """

    def __init__(self, experiment_reference):
        super().__init__(experiment_reference)
        # Optionally keep track of plates or plate objects in a list if needed
        self._plate_objects = []
        self._plates_object = None
        logger.info("Experiment interface initialized.")

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def plates(self) -> Optional[Plates]:
        # Tested
        """
        Lazily retrieve the 'Plates' interface, store it, and return it.
        Once .close() is called, this interface becomes invalid.
        """
        if not self._plates_object:
            try:
                dispatch_id = self._get_ids_of_names("Plates")
                plates_com_object = self._invoke_property_get(dispatch_id, result_wanted=True)
                if plates_com_object is not None:
                    # Wrap in a custom Plates class
                    self._plates_object = Plates(plates_com_object)
                    logger.info("Plates interface retrieved and wrapped successfully.")
                else:
                    logger.warning("Failed to retrieve Plates interface (COM returned None).")
            except RuntimeError as e:
                logger.error(f"Error retrieving Plates interface: {e}")
        return self._plates_object

    @property
    def protocol_type(self) -> str:
        # Tested
        """
        Get the protocol type of the experiment.

        Possible values: "Standard", "Calibration", "Multi-Plate", or "Unknown".
        """
        protocol_type_map = {0: "Standard", 1: "Calibration", 2: "Multi-Plate"}
        try:
            dispatch_id = self._get_ids_of_names('ProtocolType')
            protocol_value = self._invoke_property_get(dispatch_id, result_wanted=True)
            protocol_str = protocol_type_map.get(protocol_value, f"Unknown protocol type: {protocol_value}")
            logger.info(f"Protocol Type: {protocol_str}")
            return protocol_str
        except RuntimeError as e:
            logger.error(f"Error retrieving protocol type: {e}")
            return "Unknown"

    @property
    def auto_save(self) -> bool:
        # Tested
        """
        2.2.1.2 AutoSave
        Type: boolean
        Access: Read Only
        Description: Indicates if the "Auto Save" option for the experiment is enabled.

        :return: True if Auto Save is enabled, False otherwise.
        """
        try:
            value = self._invoke_property_get('AutoSave', result_wanted=True)
            logger.info(f"AutoSave: {value}")
            return bool(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving AutoSave property: {e}")
            return False  # Default to False or choose an appropriate sentinel

    @property
    def auto_print_report(self) -> bool:
        # Tested
        """
        2.2.1.3 AutoPrintReport
        NOTE: This property was used for Gen5 1.00 through Gen5 1.15.
              For Gen5 2.00 and newer versions, use Plate.GetReportNames instead.
        Type: boolean
        Access: Read Only
        Description: Indicates if the "Auto Print" option for the experiment is enabled.

        :return: True if Auto Print Report is enabled, False otherwise.
        """
        try:
            value = self._invoke_property_get('AutoPrintReport', result_wanted=True)
            logger.info(f"AutoPrintReport: {value}")
            return bool(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving AutoPrintReport property: {e}")
            return False  # Default to False or choose an appropriate sentinel

    @property
    def auto_file_export(self) -> bool:
        # Tested
        """
        2.2.1.4 AutoFileExport
        NOTE: This property was used for Gen5 1.00 through Gen5 1.15.
              For Gen5 2.00 and newer versions, use Plate.GetFileExportNames instead.
        Type: boolean
        Access: Read Only
        Description: Indicates if the "Auto File Export" option for the experiment is enabled.

        :return: True if Auto File Export is enabled, False otherwise.
        """
        try:
            value = self._invoke_property_get('AutoFileExport', result_wanted=True)
            logger.info(f"AutoFileExport: {value}")
            return bool(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving AutoFileExport property: {e}")
            return False  # Default to False or choose an appropriate sentinel

    @property
    def auto_power_export(self) -> bool:
        # Tested
        """
        2.2.1.5 AutoPowerExport
        NOTE: This property was used for Gen5 1.00 through Gen5 1.15.
              For Gen5 2.00 and newer versions, use Plate.GetPowerExportNames instead.
        Type: boolean
        Access: Read Only
        Description: Indicates if the "Auto Power Export" option for the experiment is enabled.

        :return: True if Auto Power Export is enabled, False otherwise.
        """
        try:
            value = self._invoke_property_get('AutoPowerExport', result_wanted=True)
            logger.info(f"AutoPowerExport: {value}")
            return bool(value)
        except RuntimeError as e:
            logger.error(f"Error retrieving AutoPowerExport property: {e}")
            return False  # Default to False or choose an appropriate sentinel

    # --------------------------------------------------------------------------
    # Methods 
    # --------------------------------------------------------------------------

    def save(self) -> None:
        """Save the experiment to its current location."""
        try:
            self._invoke_method('Save')
            logger.info("Experiment saved successfully.")
        except RuntimeError as e:
            logger.error(f"Error saving experiment: {e}")

    def save_as(self, file_path: str) -> None:
        """
        Saves the experiment to a specified location (file or database path).
        Overwrites any existing file at that location.
        """
        try:
            self._invoke_method('SaveAs', file_path)
            logger.info(f"Experiment saved as: {file_path}")
        except RuntimeError as e:
            logger.error(f"Error saving experiment to {file_path}: {e}")

    def close(self) -> None:
        # Tested
        """
        2.2.2.1 Close
        Closes the experiment, invalidating all Plates/Plate objects derived from it.

        Notes:
          - If a read is in progress (or calculation in progress), closing may be delayed.
          - If the experiment is modified and 'CreateTempFileIfUnsavedExperiment' is true, 
            Gen5 may save a temporary file and raise an OLE exception.
          - After 'close()' is called, you must discard this Experiment object, plus all
            Plates and Plate objects you retrieved from it.

        If you attempt to call methods on them after closing, you'll get COM errors.
        """
        try:
            # Optionally release references to plates/plate objects (in Python, typically
            # you just set them to None so they're garbage-collected). 
            if self._plates_object:
                self._plates_object.release_all_plates()  # If your Plates class supports release
                self._plates_object = None

            self._invoke_method('Close')
            logger.info("Experiment closed successfully. "
                        "All derived Plate(s) references are now invalid; discard them.")
        except RuntimeError as e:
            logger.error(f"Error closing experiment: {e}")

    def get_plate_layout(self, protocol_id: str = "") -> str:
        # Tested
        """
        Retrieves an XML description of the plate layout (BTIPlateLayout format).

        :param protocol_id:
          - Must be "" in a standard (non-paneled) experiment.
          - If paneled:
              * "" => retrieve panel layout
              * non-empty => must match a protocol ID in the panel
        :return: A string containing the BTIPlateLayout XML, or "" if none.
        """
        try:
            layout_xml = self._invoke_method('GetPlateLayout', protocol_id, result_wanted=True)
            if layout_xml is None:
                logger.warning("No plate layout returned (possibly unsupported).")
                return ""
            logger.info(f"Plate layout retrieved successfully for protocol ID '{protocol_id}'.")
            return str(layout_xml)
        except RuntimeError as e:
            logger.error(f"Error retrieving plate layout for protocol '{protocol_id}': {e}")
            return ""

    def set_plate_layout(self, layout_xml: str) -> None:
        # Tested
        """
        2.2.2.5 SetPlateLayout
        void SetPlateLayout(string PlateLayoutXML)

        Configures the plate layout for the experiment using the BTIPlateLayout XML format.

        Conditions:
          - Not supported with Multi-Plate Assay protocols
          - Not supported with Calibration protocols
          - Not supported with Gen5 CL experiments
          - None of the plates in the experiment must use a Custom Plate Layout

        :param layout_xml:
          XML string describing a Plate Layout (BTIPlateLayout format).
        :raises RuntimeError:
          If Gen5 rejects the layout (e.g., wrong format, protocol constraints).
        """
        try:
            self._invoke_method('SetPlateLayout', layout_xml)
            logger.info("Plate layout set successfully.")
        except RuntimeError as e:
            logger.error(f"Error setting plate layout: {e}")

    def get_sample_identification(self) -> str:
        # Tested
        """
        2.2.2.6 GetSampleIdentification
        string GetSampleIdentification()

        Returns an XML description of the Sample Fields supported
        by the plate layout (BTISampleIdentification format).

        Conditions:
          - Not supported with Multi-Plate Assay protocols
          - Not supported with Calibration protocols

        :return: The BTISampleIdentification XML as a string,
                 or an empty string if none.
        """
        try:
            xml_string = self._invoke_method('GetSampleIdentification', result_wanted=True)
            if xml_string is None:
                logger.warning("No sample identification XML returned.")
                return ""
            logger.info("Sample identification retrieved successfully.")
            return str(xml_string)
        except RuntimeError as e:
            logger.error(f"Error retrieving sample identification: {e}")
            return ""

    def set_sample_identification(self, sample_identification_xml: str) -> None:
        """
        2.2.2.7 SetSampleIdentification
        void SetSampleIdentification(string SampleIdentificationXML)

        Configures the Sample Fields supported by the plate layout of the experiment,
        using the BTISampleIdentification XML format.

        Conditions:
          - Not supported with Multi-Plate Assay protocols
          - Not supported with Calibration protocols
          - Not supported with Gen5 CL experiments

        :param sample_identification_xml:
            An XML string describing Sample Fields (BTISampleIdentification).
        """
        try:
            self._invoke_method('SetSampleIdentification', sample_identification_xml)
            logger.info("Sample identification set successfully.")
        except RuntimeError as e:
            logger.error(f"Error setting sample identification: {e}")
