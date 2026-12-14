from ..ole_handler import OLEHandler
from ..utils.util_classes import SystemTestResult
from ..utils.logger import logger  # Import the configured logger


class SystemTestMonitor(OLEHandler):
    """
    Wraps the SystemTestMonitor COM object to monitor and retrieve system test results.
    """

    def __init__(self, com_object):
        """
        Initializes the SystemTestMonitor with the provided COM object.

        :param com_object: The COM object reference to SystemTestMonitor.
        """
        super().__init__(com_object)
        logger.info("SystemTestMonitor initialized.")

    # --------------------------------------------------------------------------
    # Properties 
    # --------------------------------------------------------------------------

    @property
    def test_in_progress(self) -> bool:
        """
        Retrieves the TestInProgress property.

        :return: True if the system test is in progress, False otherwise.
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
    def test_passed(self) -> bool:
        """
        Retrieves the TestPassed property.

        Note: This property should not be accessed until TestInProgress returns False.

        :return: True if the system test passed, False otherwise.
        :raises RuntimeError: If the COM call fails.
        """
        try:
            passed = self._invoke_property_get('TestPassed', result_wanted=True)
            logger.debug(f"TestPassed: {passed}")
            return bool(passed)
        except RuntimeError as e:
            logger.error(f"Error retrieving TestPassed property: {e}")
            raise

    # --------------------------------------------------------------------------
    # Methods 
    # --------------------------------------------------------------------------

    def get_system_test_results(self) -> SystemTestResult:
        """
        Retrieves the results of the system test.

        Note: This method should only be called after the system test has completed.

        :return: A SystemTestResult object containing the test outcome and details.
        :raises RuntimeError: If the COM call fails or if the test is not yet complete.
        """
        try:
            if self.test_in_progress:
                logger.warning("System test is still in progress. Cannot retrieve results yet.")
                raise RuntimeError("System test is still in progress. Wait until it completes before retrieving results.")

            # Retrieve the TestPassed property
            passed = self.test_passed
            logger.debug(f"System test passed: {passed}")

            # Retrieve the system test results string
            results_str = self._invoke_method('GetSystemTestResults', result_wanted=True)
            logger.debug(f"System Test Results: {results_str}")

            return SystemTestResult(
                passed=passed,
                details=str(results_str)
            )

        except RuntimeError as e:
            logger.error(f"Error retrieving system test results: {e}")
            raise
        except Exception as e:
            logger.exception(f"Unexpected error retrieving system test results: {e}")
            raise
