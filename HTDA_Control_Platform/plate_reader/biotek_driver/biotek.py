
import pythoncom
from .utils.constants import DEFAULT_BAUD_RATE, READER_NAME_TO_TYPE
from .utils.bti_status_codes import get_error_message
from .application import Application


class Biotek:
    """
    Main interface to configure and interact with the Biotek/Gen5 reader through COM.
    Now duplicates the same methods from Application, delegating to self.app.
    """
    def __init__(
        self,
        reader_name: str,
        com_port: int = None,
        app_name: str = 'Gen5.Application',
        baud_rate: int = DEFAULT_BAUD_RATE,
        reader_serial: int = None,
        communication: str = 'serial'
    ):
        """
        :param reader_name: The name of the reader (must exist in READER_NAME_TO_TYPE).
        :param com_port: The COM port for serial communication.
        :param app_name: The CLSID or ProgID for the Gen5 application COM server.
        :param baud_rate: Default baud rate for serial connections.
        :param reader_serial: The serial number used for USB communication.
        :param communication: Either 'serial' or 'usb'.
        """

        # Validate reader name
        if reader_name not in READER_NAME_TO_TYPE:
            raise ValueError(
                f"Invalid reader name: {reader_name}. "
                f"Available options: {list(READER_NAME_TO_TYPE.keys())}"
            )

        self.app_name = app_name
        self.reader_type = READER_NAME_TO_TYPE[reader_name]
        self.com_port = com_port
        self.baud_rate = baud_rate
        self.reader_serial = reader_serial

        # Validate parameters based on communication type
        if communication == "serial":
            if not com_port:
                raise ValueError("For serial communication, 'com_port' is required.")
            self.com_port = com_port
        elif communication == "usb":
            if not reader_serial:
                raise ValueError("For USB communication, 'reader_serial' is required.")
            self.reader_serial = reader_serial
        else:
            raise ValueError("Invalid communication type. Use 'serial' or 'usb'.")

        # Initialize the Gen5 Application
        try:
            self.app = Application(app_name)  # Points to the Application class above
            if self.app is None:
                raise RuntimeError("Gen5.Application COM object returned None.")
        except pythoncom.com_error as e:
            raise RuntimeError(f"COM Error: {e}")
        except Exception as ex:
            raise RuntimeError(f"Unexpected error initializing OLE: {ex}")

        # Configure the reader
        self.app.configure_reader(
            communication,
            self.reader_type,
            self.com_port,
            self.baud_rate,
            self.reader_serial
        )

        # Test communication. 1 means the reader answered.
        self.communication_code = self.app.test_reader_communication()
        if self.communication_code != 1:
            self.communication_error = get_error_message(self.communication_code)
        else:
            self.communication_error = None

    # ---------------------------------------------------
    # DUPLICATED METHODS in Biotek (calling self.app.*)
    # ---------------------------------------------------
    
    def configure_reader(self, communication: str, reader_type: int, com_port: int, baud_rate: int, reader_serial: int):
        """
        Duplicate of Application.configure_reader (delegates to self.app).
        """
        self.app.configure_reader(communication, reader_type, com_port, baud_rate, reader_serial)

    def configure_serial_reader(self, reader_type: int, com_port: int, baud_rate: int):
        """Duplicate of Application.configure_serial_reader (delegates)."""
        self.app.configure_serial_reader(reader_type, com_port, baud_rate)

    def configure_usb_reader(self, reader_type: int, reader_serial: int):
        """Duplicate of Application.configure_usb_reader (delegates)."""
        self.app.configure_usb_reader(reader_type, reader_serial)

    def test_reader_communication(self) -> int:
        """Duplicate of Application.test_reader_communication (delegates)."""
        return self.app.test_reader_communication()

    @property
    def gen5_version(self) -> str:
        """Duplicate of Application.gen5_version property (delegates)."""
        return self.app.gen5_version

    def get_reader_status(self) -> int:
        """Duplicate of Application.get_reader_status (delegates)."""
        return self.app.get_reader_status()
    
    def get_current_temperature(self) -> int:
        """Duplicate of Application.get_current_temperature_fp (delegates)."""
        return self.app.get_current_temperature_fp().temperature_value, self.app.get_current_temperature_fp().temperature_status
    
    def get_current_temperature_setpoint(self) -> int:
        """Duplicate of Application.temperature_set_point (delegates)."""
        return self.app.get_temperature_set_point().setpoint, self.app.get_temperature_set_point().gradient
    
    def set_current_temperature_setpoint(self, incubator_state: bool, temperature_set_point: int, gradient: int) -> None:
        """Duplicate of Application.temperature_set_point (delegates).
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
                - Must be within the supported range as per the reader's specifications."""
        self.app.set_temperature_set_point(incubator_state, temperature_set_point, gradient)

    def is_reader_ready(self) -> bool:
        """Duplicate of Application.is_reader_ready (delegates)."""
        return self.app.is_reader_ready()

    def new_experiment(self, protocol_path: str):
        """Duplicate of Application.new_experiment (delegates)."""
        return self.app.new_experiment(protocol_path)

    def carrier_out(self) -> None:
        """Duplicate of Application.carrier_out (delegates)."""
        self.app.carrier_out()

    def carrier_in(self, plate_type_name: str = "96 WELL PLATE", lid_on_plate: bool = True) -> None:
        """Duplicate of Application.carrier_in_ex (delegates).
        :param plate_type_name: The name of the plate type that is on the carrier, if any.
                                An empty string indicates that no plate is on the carrier.
        :param lid_on_plate: Indicates whether or not the plate has a lid.
                            This parameter is only relevant if a non-empty PlateTypeName string is provided.
        """
        self.app.carrier_in_ex(plate_type_name=plate_type_name, lid_on_plate = lid_on_plate)