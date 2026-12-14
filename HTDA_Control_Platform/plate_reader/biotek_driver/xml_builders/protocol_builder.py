import xml.etree.ElementTree as ET

def build_bti_protocol_xml(
    protocol_type="Calibration",
    calibration_plates=1,
    plate_count=None,
    identical_layout=None,
    temperature_setpoint=37,
    custom_procedure_xml=None,
    columns=12,
    rows=8,
    panel_orientation="DOWN"
):
    # Tested
    """
    Dynamically builds a BTIProtocol XML string.

    :param protocol_type: "Standard", "Calibration", or "MultiPlateAssay".
    :param calibration_plates: Number of calibration plates (only if type="Calibration").
    :param plate_count: Number of plates (only if type="MultiPlateAssay").
    :param identical_layout: "Yes" or "No" (only if type="MultiPlateAssay").
    :param temperature_setpoint: Temperature in °C for the TemperatureStep.
    :param custom_procedure_xml: (Optional) A string containing a <BTIProcedure> element
        that you want to insert directly into the <BTIMethod>.

    :return: A string containing the full BTIProtocol XML representation.
    """

    # Create the root <BTIProtocol> element
    root = ET.Element("BTIProtocol")

    # --------------------------------------------------------------------------
    # <ProtocolType>
    # --------------------------------------------------------------------------
    protocol_type_elem = ET.SubElement(root, "ProtocolType", {"Type": protocol_type})

    if protocol_type == "Calibration":
        ET.SubElement(protocol_type_elem, "CalibrationPlates").text = str(calibration_plates)
    elif protocol_type == "MultiPlateAssay":
        if plate_count is not None:
            ET.SubElement(protocol_type_elem, "PlateCount").text = str(plate_count)
        if identical_layout is not None:
            ET.SubElement(protocol_type_elem, "IdenticalLayout").text = identical_layout

    # --------------------------------------------------------------------------
    # <BTIMethods> -> <BTIMethod Index="1">
    # --------------------------------------------------------------------------
    bti_methods = ET.SubElement(root, "BTIMethods")
    bti_method = ET.SubElement(bti_methods, "BTIMethod", {"Index": "1"})

    # If custom_procedure_xml is provided, parse and append it
    if custom_procedure_xml:
        # Parse the string into an Element
        custom_proc_element = ET.fromstring(custom_procedure_xml)
        # Validate that it's a <BTIProcedure> element
        if custom_proc_element.tag != "BTIProcedure":
            raise ValueError("custom_procedure_xml must contain a <BTIProcedure> root element.")
        # Append it into <BTIMethod>
        bti_method.append(custom_proc_element)

    else:
        # ----------------------------------------------------------------------
        # Build a default BTIProcedure if none is provided
        # ----------------------------------------------------------------------
        bti_procedure = ET.SubElement(bti_method, "BTIProcedure", {"Version": "1.00"})

        labware = ET.SubElement(bti_procedure, "Labware")
        ET.SubElement(labware, "Type").text = "Microplate"
        ET.SubElement(labware, "Name").text = "96 WELL PLATE"
        ET.SubElement(labware, "UseLid").text = "false"

        ET.SubElement(bti_procedure, "WellSelection").text = "PerStep"

        step_list = ET.SubElement(bti_procedure, "StepList")

        # 1) TemperatureStep
        temperature_step = ET.SubElement(step_list, "TemperatureStep")
        ET.SubElement(temperature_step, "Incubate").text = "true"
        ET.SubElement(temperature_step, "SetPointDeg").text = str(temperature_setpoint)
        ET.SubElement(temperature_step, "GradientDeg").text = "0"
        ET.SubElement(temperature_step, "PreHeat").text = "true"

        # 2) KineticStep
        kinetic_step = ET.SubElement(step_list, "KineticStep")
        ET.SubElement(kinetic_step, "Type").text = "MultipleReads"
        ET.SubElement(kinetic_step, "DurationSec").text = "600.000"
        ET.SubElement(kinetic_step, "IntervalSec").text = "60.000"

        # Sub-step list inside KineticStep
        kinetic_sub_steps = ET.SubElement(kinetic_step, "StepList")

        # a) ShakeStep
        shake_step = ET.SubElement(kinetic_sub_steps, "ShakeStep")
        ET.SubElement(shake_step, "Mode").text = "Linear"
        ET.SubElement(shake_step, "DurationSec").text = "1.000"
        ET.SubElement(shake_step, "DisplacementMM").text = "3"

        # b) ReadStep
        read_step = ET.SubElement(kinetic_sub_steps, "ReadStep")
        ET.SubElement(read_step, "Detection").text = "Absorbance"
        ET.SubElement(read_step, "ReadType").text = "EndPoint"
        ET.SubElement(read_step, "Wells").text = "Full Plate"

        measurements = ET.SubElement(read_step, "Measurements")
        measurement = ET.SubElement(measurements, "Measurement", {"Index": "1"})
        ET.SubElement(measurement, "Wavelength").text = "450"

        ET.SubElement(read_step, "ReadSpeed").text = "Normal"
        ET.SubElement(read_step, "DelayAfterPlateMovementMSec").text = "100"
        ET.SubElement(read_step, "MeasurementsPerDataPoint").text = "8"

        # <Options>
        options = ET.SubElement(bti_procedure, "Options")
        ET.SubElement(options, "DiscontinuousKinetics", {"Selected": "false"})
        ET.SubElement(options, "SkipLoadPlateDialog").text = "false"
        ET.SubElement(options, "EjectPlateOnCompletion").text = "true"
        ET.SubElement(options, "ReadPlateBarCode", {"Selected": "false"})

    # Plate layout is only valid for calibration and multi-plate protocols.
    # A Standard protocol that includes an empty layout is rejected by Gen5.
    if protocol_type in ("Calibration", "MultiPlateAssay"):
        bti_plate_layout = ET.SubElement(bti_method, "BTIPlateLayout", {"Version": "1"})
        ET.SubElement(bti_plate_layout, "Columns").text = str(columns)
        ET.SubElement(bti_plate_layout, "Rows").text = str(rows)
        ET.SubElement(bti_plate_layout, "PanelOrientation").text = panel_orientation
        ET.SubElement(bti_plate_layout, "Protocols")

    # Convert the ElementTree to a string with XML declaration
    xml_bytes = ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
        short_empty_elements=False
    )
    xml_str = xml_bytes.decode("utf-8")
    return xml_str


if __name__ == "__main__":
    # EXAMPLE 1: Building a default "Calibration" protocol (no custom procedure)
    calibration_xml = build_bti_protocol_xml(protocol_type="Calibration")
    print("CALIBRATION PROTOCOL XML:\n", calibration_xml)

    # EXAMPLE 2: Building a "Standard" protocol with a custom procedure
    # Suppose you have a procedure XML snippet from a separate builder
    custom_proc = """<BTIProcedure Version="1.00">
        <Labware>
            <Type>Microplate</Type>
            <Name>96 WELL PLATE</Name>
            <UseLid>true</UseLid>
        </Labware>
        <WellSelection>Runtime</WellSelection>
        <StepList>
            <ReadStep>
                <Detection>Absorbance</Detection>
                <ReadType>EndPoint</ReadType>
                <Wells>Full Plate</Wells>
                <!-- etc... -->
            </ReadStep>
        </StepList>
        <Options>
            <DiscontinuousKinetics Selected="false" />
            <SkipLoadPlateDialog>false</SkipLoadPlateDialog>
            <EjectPlateOnCompletion>true</EjectPlateOnCompletion>
            <ReadPlateBarCode Selected="false" />
        </Options>
    </BTIProcedure>
    """

    custom_xml = build_bti_protocol_xml(
        protocol_type="Standard",
        calibration_plates=0,
        custom_procedure_xml=custom_proc
    )
    print("\nSTANDARD PROTOCOL w/ Custom Procedure:\n", custom_xml)
