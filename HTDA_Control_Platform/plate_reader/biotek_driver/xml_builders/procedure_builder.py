import xml.etree.ElementTree as ET

def build_absorbance_procedure_xml(
    version="1.00",
    labware_type="Microplate",
    labware_name="96 WELL PLATE",
    use_lid=True,
    detection="Absorbance",
    read_type="EndPoint",
    wells="Full Plate",
    wavelengths=None,  # Accept multiple wavelengths
    read_speed="Normal",
    delay_ms=100,
    measurements_per_datapoint=8,
    well_selection=None,
    skip_load_dialog=None,
    eject_on_completion=None,
):
    # Tested
    """
    Automates the creation of a BTIProcedure XML for Gen5. Supports multiple wavelengths.

    :param wavelengths:
        A list of numeric wavelengths (e.g., [590, 600, 630]).
        If None or empty, defaults to [590].
    
    Example usage:

        xml_str = build_absorbance_procedure_xml(
            wavelengths=[590, 600],
            read_type="EndPoint",
            detection="Absorbance"
        )
    """
    if not wavelengths:
        wavelengths = [590]  # Default to a single wavelength if none provided

    # 1. Create the root element: <BTIProcedure Version="X">
    root = ET.Element("BTIProcedure", attrib={"Version": version})

    # 2. <Labware>
    labware_elem = ET.SubElement(root, "Labware")
    ET.SubElement(labware_elem, "Type").text = labware_type
    ET.SubElement(labware_elem, "Name").text = labware_name
    ET.SubElement(labware_elem, "UseLid").text = str(use_lid).lower()

    if well_selection:
        ET.SubElement(root, "WellSelection").text = str(well_selection)

    # 4. <StepList> containing the ReadStep
    step_list_elem = ET.SubElement(root, "StepList")
    read_step_elem = ET.SubElement(step_list_elem, "ReadStep")

    #   - <Detection>, <ReadType>, <Wells>
    ET.SubElement(read_step_elem, "Detection").text = detection
    ET.SubElement(read_step_elem, "ReadType").text = read_type
    ET.SubElement(read_step_elem, "Wells").text = wells

    #   - <Measurements>
    measurements_elem = ET.SubElement(read_step_elem, "Measurements")

    # For each wavelength in 'wavelengths', add a <Measurement> element
    for idx, wave in enumerate(wavelengths, start=1):
        measurement_elem = ET.SubElement(measurements_elem, "Measurement", {"Index": str(idx)})
        ET.SubElement(measurement_elem, "Wavelength").text = str(wave)

    #   - <ReadSpeed>, <DelayAfterPlateMovementMSec>, <MeasurementsPerDataPoint>
    ET.SubElement(read_step_elem, "ReadSpeed").text = read_speed
    ET.SubElement(read_step_elem, "DelayAfterPlateMovementMSec").text = str(delay_ms)
    ET.SubElement(read_step_elem, "MeasurementsPerDataPoint").text = str(measurements_per_datapoint)

    if skip_load_dialog is not None or eject_on_completion is not None:
        options_elem = ET.SubElement(root, "Options")
        ET.SubElement(options_elem, "DiscontinuousKinetics", {"Selected": "false"})
        ET.SubElement(options_elem, "SkipLoadPlateDialog").text = "true" if skip_load_dialog else "false"
        ET.SubElement(options_elem, "EjectPlateOnCompletion").text = "true" if eject_on_completion else "false"
        ET.SubElement(options_elem, "ReadPlateBarCode", {"Selected": "false"})

    # Convert the ElementTree to an XML string with declaration
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")


import xml.etree.ElementTree as ET

def build_fluorescence_procedure_xml(
    version="1.00",
    labware_type="Microplate",
    labware_name="96 WELL PLATE",
    use_lid=True,
    read_type="EndPoint",
    wells="Full Plate",
    measurements=None,
    light_source_type="XenonFlash",
    light_source_energy="High",
    light_source_range="Extended",
    read_speed="Normal",
    delay_ms=100,
    measurements_per_datapoint=10,
    top_probe_offset_mm=7,
):
    #tested
    """
    Builds a BTIProcedure XML for a Fluorescence read step.

    Default example (matching your sample):
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <BTIProcedure Version="1.00">
      <Labware>
        <Type>Microplate</Type>
        <Name>96 WELL PLATE</Name>
        <UseLid>true</UseLid>
      </Labware>
      <WellSelection>PerStep</WellSelection>
      <StepList>
        <ReadStep>
          <Detection>Fluorescence</Detection>
          <ReadType>EndPoint</ReadType>
          <Wells>Full Plate</Wells>
          <Measurements>
            <Measurement Index="1">
              <Excitation>485/20</Excitation>
              <Emission>528/20</Emission>
              <Optics>Top</Optics>
              <Gain Mode="Auto" />
            </Measurement>
            <Measurement Index="2">
              <Excitation>485/20</Excitation>
              <Emission>528/20</Emission>
              <Optics>Top</Optics>
              <Gain Mode="Auto" />
            </Measurement>
          </Measurements>
          <LightSource>
            <Type>XenonFlash</Type>
            <Energy>High</Energy>
            <Range>Extended</Range>
          </LightSource>
          <ReadSpeed>Normal</ReadSpeed>
          <DelayAfterPlateMovementMSec>100</DelayAfterPlateMovementMSec>
          <MeasurementsPerDataPoint>10</MeasurementsPerDataPoint>
          <TopProbeOffsetmm>7</TopProbeOffsetmm>
        </ReadStep>
      </StepList>
      <Options>
        <DiscontinuousKinetics Selected="false" />
        <SkipLoadPlateDialog>false</SkipLoadPlateDialog>
        <EjectPlateOnCompletion>true</EjectPlateOnCompletion>
        <UseSlowerCarrierSpeed>false</UseSlowerCarrierSpeed>
        <ReadPlateBarCode Selected="false" />
      </Options>
    </BTIProcedure>

    Parameters:
      measurements (list of dict):
        Each dict represents a single <Measurement>.
        Example:
            [
              {
                "excitation": "485/20",
                "emission":   "528/20",
                "optics":     "Top",
                "gain_mode":  "Auto"
              },
              ...
            ]
      Other parameters control labware, read mode, etc.

    Returns:
      A string containing the BTIProcedure XML.
    """

    # Default measurements matching your sample
    # if user doesn't supply them
    if not measurements:
        measurements = [
            {
                "excitation": "485/20",
                "emission": "528/20",
                "optics": "Top",
                "gain_mode": "Auto"
            },
            {
                "excitation": "485/20",
                "emission": "528/20",
                "optics": "Top",
                "gain_mode": "Auto"
            }
        ]

    # 1) Root element <BTIProcedure Version="X">
    root = ET.Element("BTIProcedure", attrib={"Version": version})

    # 2) <Labware>
    labware_elem = ET.SubElement(root, "Labware")
    ET.SubElement(labware_elem, "Type").text = labware_type
    ET.SubElement(labware_elem, "Name").text = labware_name
    ET.SubElement(labware_elem, "UseLid").text = str(use_lid).lower()

    # 3) <WellSelection>
    #ET.SubElement(root, "WellSelection").text = well_selection

    # 4) <StepList> with a <ReadStep>
    step_list_elem = ET.SubElement(root, "StepList")
    read_step_elem = ET.SubElement(step_list_elem, "ReadStep")

    #   - Detection is always Fluorescence for this builder
    ET.SubElement(read_step_elem, "Detection").text = "Fluorescence"

    #   - <ReadType>
    ET.SubElement(read_step_elem, "ReadType").text = read_type

    #   - <Wells>
    ET.SubElement(read_step_elem, "Wells").text = wells

    #   - <Measurements>
    measurements_elem = ET.SubElement(read_step_elem, "Measurements")
    for idx, meas in enumerate(measurements, start=1):
        m_elem = ET.SubElement(measurements_elem, "Measurement", {"Index": str(idx)})
        ET.SubElement(m_elem, "Excitation").text = meas.get("excitation", "485/20")
        ET.SubElement(m_elem, "Emission").text   = meas.get("emission",   "528/20")
        ET.SubElement(m_elem, "Optics").text     = meas.get("optics",     "Top")

        # <Gain Mode="Auto" /> or a user-defined mode
        gain_mode_value = meas.get("gain_mode", "Auto")
        gain_elem = ET.SubElement(m_elem, "Gain", {"Mode": gain_mode_value})
        # Optionally add other gain-related attributes if needed

    #   - <LightSource>
    light_source_elem = ET.SubElement(read_step_elem, "LightSource")
    ET.SubElement(light_source_elem, "Type").text   = light_source_type
    ET.SubElement(light_source_elem, "Energy").text = light_source_energy
    ET.SubElement(light_source_elem, "Range").text  = light_source_range

    #   - <ReadSpeed>, <DelayAfterPlateMovementMSec>, <MeasurementsPerDataPoint>, <TopProbeOffsetmm>
    ET.SubElement(read_step_elem, "ReadSpeed").text = read_speed
    ET.SubElement(read_step_elem, "DelayAfterPlateMovementMSec").text = str(delay_ms)
    ET.SubElement(read_step_elem, "MeasurementsPerDataPoint").text = str(measurements_per_datapoint)
    ET.SubElement(read_step_elem, "TopProbeOffsetmm").text = str(top_probe_offset_mm)

    # # 5) <Options>
    # options_elem = ET.SubElement(root, "Options")

    # # <DiscontinuousKinetics Selected="true|false" />
    # discontinuous_str = "true" if discontinuous_kinetics else "false"
    # ET.SubElement(options_elem, "DiscontinuousKinetics", {"Selected": discontinuous_str})

    # ET.SubElement(options_elem, "SkipLoadPlateDialog").text = str(skip_load_plate_dialog).lower()
    # ET.SubElement(options_elem, "EjectPlateOnCompletion").text = str(eject_plate_on_completion).lower()
    # ET.SubElement(options_elem, "UseSlowerCarrierSpeed").text = str(use_slower_carrier_speed).lower()

    # barcode_str = "true" if read_plate_barcode else "false"
    # ET.SubElement(options_elem, "ReadPlateBarCode", {"Selected": barcode_str})

    # Convert the ElementTree to a string with XML declaration
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")


if __name__ == "__main__":
    # Example: Two wavelengths, 590 and 600
    procedure_xml = build_absorbance_procedure_xml(
        wavelengths=[590, 600],
        read_type="EndPoint",
        detection="Absorbance"
    )
    print(procedure_xml)

        # Example usage:
    xml_str = build_fluorescence_procedure_xml()
    print(xml_str)
