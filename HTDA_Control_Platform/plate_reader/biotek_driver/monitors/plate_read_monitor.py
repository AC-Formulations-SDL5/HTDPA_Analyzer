from ..ole_handler import OLEHandler
from ..utils.logger import logger  # Import the configured logger
from typing import List

class PlateReadMonitor(OLEHandler):
    """
    Wraps the PlateReadMonitor interface from the Gen5 COM interface.
    This interface allows the client to query Gen5 during a read
    to determine when the read completes and to retrieve errors
    that occurred during the read.

    Because only one reader is supported in each Gen5 OLE-automated
    instance, only one read can take place at a time.
    """

    def __init__(self, com_object):
        """
        Initializes the PlateReadMonitor with the provided COM object.

        :param com_object: The COM object reference to PlateReadMonitor.
        """
        super().__init__(com_object)
        logger.info("PlateReadMonitor initialized.")

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def read_in_progress(self) -> bool:
        """
        2.5.1.1 ReadInProgress
        Type: boolean
        Access: Read Only

        Description:
          True indicates a read is in progress; otherwise False.

        Notes:
          - Querying ReadInProgress may not return immediately. In some
            situations, Gen5 must wait for the reader to respond, and it
            may take several seconds.
          - If Plate.DisableKeepReadProcessGoingUntilCalculationsCompleted
            has NOT been called, ReadInProgress will return True while
            all defined data reduction steps are executed.
          - If that method HAS been called, only image processing and
            analysis steps will be executed while returning True.
        """
        try:
            val = self._invoke_property_get("ReadInProgress", result_wanted=True)
            logger.debug(f"ReadInProgress: {val}")
            return bool(val)
        except RuntimeError as e:
            logger.error(f"Error retrieving ReadInProgress status: {e}")
            # Default to False on error
            return False

    @property
    def errors_count(self) -> int:
        """
        Retrieves the ErrorsCount property.

        :return: Number of errors that occurred during the read.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            count = self._invoke_property_get('ErrorsCount', result_wanted=True)
            logger.debug(f"ErrorsCount: {count}")
            return int(count)
        except RuntimeError as e:
            logger.error(f"Error retrieving ErrorsCount property: {e}")
            raise

    # --------------------------------------------------------------------------
    # Methods
    # --------------------------------------------------------------------------

    def get_error_code(self, error_index: int) -> int:
        """
        2.5.2.1 GetErrorCode
        Retrieves the numeric value of the error that occurred for the given index.
        An error code of –601 indicates that the error is a reader error.
        To get the specific reader error that occurred, call GetReaderError.

        :param error_index: Index of the error to retrieve.
        :return: Error code corresponding to the ErrorIndex.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            error_code = self._invoke_method('GetErrorCode', error_index, result_wanted=True)
            logger.debug(f"GetErrorCode({error_index}): {error_code}")
            return int(error_code)
        except RuntimeError as e:
            logger.error(f"Error retrieving ErrorCode for index {error_index}: {e}")
            raise RuntimeError(f"Failed to retrieve ErrorCode for index {error_index}: {e}") from e

    def get_error_message(self, error_index: int) -> str:
        """
        2.5.2.2 GetErrorMessage
        Retrieves the text message of the error that occurred for the given index.
        If a reader error occurred, the reader error code and reader error text
        will be included in the error message.

        :param error_index: Index of the error to retrieve.
        :return: Error text corresponding to the ErrorIndex.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            error_message = self._invoke_method('GetErrorMessage', error_index, result_wanted=True)
            logger.debug(f"GetErrorMessage({error_index}): {error_message}")
            return str(error_message)
        except RuntimeError as e:
            logger.error(f"Error retrieving ErrorMessage for index {error_index}: {e}")
            raise RuntimeError(f"Failed to retrieve ErrorMessage for index {error_index}: {e}") from e

    def get_reader_error(self, error_index: int) -> int:
        """
        2.5.2.3 GetReaderError
        Retrieves the numeric value of the reader error that occurred for the given index.
        This is only useful if GetErrorCode returns a value of –601 (BTI_READER_STATUS_ERROR).

        :param error_index: Index of the error to retrieve.
        :return: Reader error code corresponding to the ErrorIndex.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            reader_error = self._invoke_method('GetReaderError', error_index, result_wanted=True)
            logger.debug(f"GetReaderError({error_index}): {reader_error}")
            return int(reader_error)
        except RuntimeError as e:
            logger.error(f"Error retrieving ReaderError for index {error_index}: {e}")
            raise RuntimeError(f"Failed to retrieve ReaderError for index {error_index}: {e}") from e

    def get_all_errors(self) -> List[dict]:
        """
        Retrieves all errors that occurred during the plate read operation.

        :return: A list of dictionaries containing error codes and messages.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            total_errors = self.errors_count
            logger.info(f"Total Errors: {total_errors}")
            errors = []
            for index in range(total_errors):
                error_code = self.get_error_code(index)
                error_message = self.get_error_message(index)
                reader_error = None
                if error_code == -601:
                    reader_error = self.get_reader_error(index)
                errors.append({
                    "error_index": index,
                    "error_code": error_code,
                    "error_message": error_message,
                    "reader_error": reader_error
                })
                logger.debug(f"Retrieved error {index}: {errors[-1]}")
            return errors
        except RuntimeError as e:
            logger.error(f"Error retrieving all errors: {e}")
            raise RuntimeError(f"Failed to retrieve all errors: {e}") from e
