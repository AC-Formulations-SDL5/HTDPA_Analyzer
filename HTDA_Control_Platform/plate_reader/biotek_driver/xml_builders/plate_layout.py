import xml.etree.ElementTree as ET
from xml.dom import minidom

def prettify_xml(element):
    """Prettify the XML for better readability."""
    rough_string = ET.tostring(element, encoding="utf-8")
    reparsed = minidom.parseString(rough_string)
    return reparsed.toprettyxml(indent="  ")

def create_bti_plate_layout(columns, rows, panel_orientation=None, protocols=[]):
    """Build the BTIPlateLayout XML."""
    # Root element
    root = ET.Element("BTIPlateLayout", Version="1")

    # Add Columns and Rows
    columns_elem = ET.SubElement(root, "Columns")
    columns_elem.text = str(columns)

    rows_elem = ET.SubElement(root, "Rows")
    rows_elem.text = str(rows)

    # Add optional PanelOrientation
    if panel_orientation:
        panel_orientation_elem = ET.SubElement(root, "PanelOrientation")
        panel_orientation_elem.text = panel_orientation

    # Add Protocols
    protocols_elem = ET.SubElement(root, "Protocols")
    for protocol in protocols:
        protocol_elem = ET.SubElement(protocols_elem, "Protocol", ID=protocol.get("ID", "SINGLE"))

        # Optional PathName
        if "PathName" in protocol:
            pathname_elem = ET.SubElement(protocol_elem, "PathName")
            pathname_elem.text = protocol["PathName"]

        # Optional TopRow, LeftColumn, BottomRow, RightColumn
        top_row_elem = ET.SubElement(protocol_elem, "TopRow")
        top_row_elem.text = protocol.get("TopRow", "")

        left_column_elem = ET.SubElement(protocol_elem, "LeftColumn")
        left_column_elem.text = str(protocol.get("LeftColumn", ""))

        bottom_row_elem = ET.SubElement(protocol_elem, "BottomRow")
        bottom_row_elem.text = protocol.get("BottomRow", "")

        right_column_elem = ET.SubElement(protocol_elem, "RightColumn")
        right_column_elem.text = str(protocol.get("RightColumn", ""))

        # Add WellTypes
        well_types_elem = ET.SubElement(protocol_elem, "WellTypes")
        for well_type in protocol.get("WellTypes", []):
            well_type_elem = ET.SubElement(well_types_elem, "WellType", Type=well_type.get("Type", ""))

            id_prefix_elem = ET.SubElement(well_type_elem, "IDPrefix")
            id_prefix_elem.text = well_type.get("IDPrefix", "")

            hide_well_type_elem = ET.SubElement(well_type_elem, "HideWellType")
            hide_well_type_elem.text = well_type.get("HideWellType", "")

            replicates_elem = ET.SubElement(well_type_elem, "Replicates")
            replicates_elem.text = str(well_type.get("Replicates", ""))

            color_sequence_elem = ET.SubElement(well_type_elem, "ColorSequence")
            for color in well_type.get("ColorSequence", []):
                rgb_color_elem = ET.SubElement(color_sequence_elem, "RGBColor")
                rgb_color_elem.text = color

            color_sequence_bk_elem = ET.SubElement(well_type_elem, "ColorSequenceBk")
            for color in well_type.get("ColorSequenceBk", []):
                rgb_color_bk_elem = ET.SubElement(color_sequence_bk_elem, "RGBColor")
                rgb_color_bk_elem.text = color

            conc_dil_type_elem = ET.SubElement(well_type_elem, "ConcDilType")
            conc_dil_type_elem.text = well_type.get("ConcDilType", "")

            conc_dil_unit_elem = ET.SubElement(well_type_elem, "ConcDilUnit")
            conc_dil_unit_elem.text = well_type.get("ConcDilUnit", "")

            conc_dil_values_elem = ET.SubElement(well_type_elem, "ConcDilValues")
            for value in well_type.get("ConcDilValues", []):
                conc_dil_value_elem = ET.SubElement(conc_dil_values_elem, "ConcDilValue", Value=str(value))

            # Add WellIDs
            well_ids_elem = ET.SubElement(well_type_elem, "WellIDs")
            for well_id in well_type.get("WellIDs", []):
                well_id_elem = ET.SubElement(well_ids_elem, "WellID", ID=well_id.get("ID", ""))

                index_elem = ET.SubElement(well_id_elem, "Index")
                index_elem.text = str(well_id.get("Index", ""))

                name_elem = ET.SubElement(well_id_elem, "Name")
                name_elem.text = well_id.get("Name", "")

                replicates_elem = ET.SubElement(well_id_elem, "Replicates")
                replicates_elem.text = str(well_id.get("Replicates", ""))

                rgb_color_elem = ET.SubElement(well_id_elem, "RGBColor")
                rgb_color_elem.text = well_id.get("RGBColor", "")

                rgb_color_bk_elem = ET.SubElement(well_id_elem, "RGBColorBk")
                rgb_color_bk_elem.text = well_id.get("RGBColorBk", "")

                conc_dil_type_elem = ET.SubElement(well_id_elem, "ConcDilType")
                conc_dil_type_elem.text = well_id.get("ConcDilType", "")

                conc_dil_unit_elem = ET.SubElement(well_id_elem, "ConcDilUnit")
                conc_dil_unit_elem.text = well_id.get("ConcDilUnit", "")

                conc_dil_values_elem = ET.SubElement(well_id_elem, "ConcDilValues")
                for value in well_id.get("ConcDilValues", []):
                    conc_dil_value_elem = ET.SubElement(conc_dil_values_elem, "ConcDilValue", Value=str(value))

        # Add WellAssignments
        well_assignments_elem = ET.SubElement(protocol_elem, "WellAssignments")
        for well in protocol.get("WellAssignments", []):
            well_elem = ET.SubElement(well_assignments_elem, "Well", Coordinate=well.get("Coordinate", ""))

            well_id_elem = ET.SubElement(well_elem, "WellID")
            well_id_elem.text = well.get("WellID", "")

            conc_dil_value_elem = ET.SubElement(well_elem, "ConcDilValue")
            conc_dil_value_elem.text = str(well.get("ConcDilValue", ""))

    # Convert the tree to a prettified XML string
    return prettify_xml(root)

# Example usage
protocols = [
    {
        "ID": "SINGLE",
        "PathName": "NonPaneledExample",
        "WellTypes": [],
        "WellAssignments": []
    }
]

xml_output = create_bti_plate_layout(columns=12, rows=8, panel_orientation=None, protocols=protocols)

# Save or print the XML
with open("bti_plate_layout.xml", "w") as f:
    f.write(xml_output)

print(xml_output)
