from ..ole_handler import OLEHandler
from ..utils.util_classes import MonoCalTestResults
from ..utils.logger import logger  # Import the configured logger


class MonoCalTestMonitor(OLEHandler):
    """
    Wraps the MonoCalTestMonitor COM object to monitor and retrieve mono calibration test results.
    """

    def __init__(self, com_object):
        """
        Initializes the MonoCalTestMonitor with the provided COM object.

        :param com_object: The COM object reference to MonoCalTestMonitor.
        """
        super().__init__(com_object)
        logger.info("MonoCalTestMonitor initialized.")

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def test_in_progress(self) -> bool:
        """
        Retrieves the TestInProgress property.

        :return: True if the mono calibration test is in progress, False otherwise.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            in_progress = self._invoke_property_get('TestInProgress', result_wanted=True)
            logger.debug(f"TestInProgress: {in_progress}")
            return bool(in_progress)
        except RuntimeError as e:
            logger.error(f"Error retrieving TestInProgress property: {e}")
            raise

    @property
    def test_successful(self) -> bool:
        """
        Retrieves the TestSuccessful property.

        Note: This property should not be accessed until TestInProgress returns False.

        :return: True if the mono calibration test was successful, False otherwise.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            successful = self._invoke_property_get('TestSuccessful', result_wanted=True)
            logger.debug(f"TestSuccessful: {successful}")
            return bool(successful)
        except RuntimeError as e:
            logger.error(f"Error retrieving TestSuccessful property: {e}")
            raise

    # --------------------------------------------------------------------------
    # Methods
    # --------------------------------------------------------------------------

    def get_error_message(self) -> str:
        """
        Retrieves the error message from the mono calibration test.

        Note: This method should only be called if TestSuccessful returns False.

        :return: A string containing the error message.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            error_message = self._invoke_method('GetErrorMessage', result_wanted=True)
            logger.debug(f"Mono Calibration Test Error Message: {error_message}")
            return str(error_message)
        except RuntimeError as e:
            logger.error(f"Error retrieving error message: {e}")
            raise

    def get_mono_cal_test_result(self) -> MonoCalTestResults:
        """
        Retrieves the results of the mono calibration test.

        :return: A MonoCalTestResult object containing the test outcome and error message if applicable.
        :raises RuntimeError: If the COM call fails or if the test is still in progress.
        """
        try:
            if self.test_in_progress:
                logger.warning("Mono calibration test is still in progress. Cannot retrieve results yet.")
                raise RuntimeError("Mono calibration test is still in progress. Wait until it completes before retrieving results.")

            successful = self.test_successful
            logger.debug(f"Mono calibration test successful: {successful}")

            error_message = ""
            if not successful:
                error_message = self.get_error_message()
                logger.debug(f"Mono calibration test failed with error: {error_message}")

            return MonoCalTestResults(
                successful=successful,
                error_message=error_message
            )

        except RuntimeError as e:
            logger.error(f"Error retrieving mono calibration test result: {e}")
            raise
        except Exception as e:
            logger.exception(f"Unexpected error retrieving mono calibration test result: {e}")
            raise
