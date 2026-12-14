import pythoncom

class OLEHandler:
    """
    Handles low-level OLE method/property invocation.
    """

    def __init__(self, com_object):
        self._com_object = com_object

    def _get_ids_of_names(self, func_name: str) -> int:
        """
        Retrieve the function ID (Dispatch ID) for a given OLE method name.
        """
        try:
            return self._com_object.GetIDsOfNames(func_name)
        except pythoncom.com_error as e:
            raise RuntimeError(f"Failed to get function ID for '{func_name}': {e}")

    def _invoke_method(self, name_or_id, *args, result_wanted: bool = False):
        """
        Invoke an OLE method by **name** or **dispatch ID**, optionally returning results.

        :param name_or_id: Either a string (the OLE method name) or an integer (the dispatch ID).
        :param args: Positional arguments passed to the OLE method.
        :param result_wanted: Whether to return a result from the method call.
        :return: The result of the invocation if `result_wanted` is True.
        """
        # Determine whether 'name_or_id' is already an ID or a name that must be resolved
        if isinstance(name_or_id, int):
            dispatch_id = name_or_id
        else:
            # It's a string, so we look up the ID
            dispatch_id = self._get_ids_of_names(name_or_id)

        try:
            return self._com_object.Invoke(
                dispatch_id, 0x0, pythoncom.DISPATCH_METHOD, result_wanted, *args
            )
        except pythoncom.com_error as e:
            msg = (
                f"Failed to invoke method with "
                f"{'dispatch ID' if isinstance(name_or_id, int) else 'name'} "
                f"'{name_or_id}': {e}"
            )
            raise RuntimeError(msg)

    def _invoke_property_get(self, name_or_id, result_wanted: bool = False):
        """
        Retrieve an OLE property value using **name** or **dispatch ID**.

        :param name_or_id: Either a string (the OLE property name) or an integer (the dispatch ID).
        :param result_wanted: Whether to return a result from the property.
        :return: The property value if `result_wanted` is True.
        """
        if isinstance(name_or_id, int):
            dispatch_id = name_or_id
        else:
            dispatch_id = self._get_ids_of_names(name_or_id)

        try:
            return self._com_object.Invoke(
                dispatch_id, 0x0, pythoncom.DISPATCH_PROPERTYGET, result_wanted
            )
        except pythoncom.com_error as e:
            msg = (
                f"Failed to get property with "
                f"{'dispatch ID' if isinstance(name_or_id, int) else 'name'} "
                f"'{name_or_id}': {e}"
            )
            raise RuntimeError(msg)
        
    def _invoke_property_put(self, name_or_id, value):
        """
        Set an OLE property value by **name** or **dispatch ID**.
        """
        if isinstance(name_or_id, int):
            dispatch_id = name_or_id
        else:
            dispatch_id = self._get_ids_of_names(name_or_id)

        try:
            return self._com_object.Invoke(
                dispatch_id,
                0x0,
                pythoncom.DISPATCH_PROPERTYPUT,
                True,  # Typically True for a property put
                value
            )
        except pythoncom.com_error as e:
            which = "dispatch ID" if isinstance(name_or_id, int) else "name"
            raise RuntimeError(f"Failed to put property with {which} '{name_or_id}': {e}")

