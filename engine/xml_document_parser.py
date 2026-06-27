import urllib
from openpyxl import Workbook

import defusedxml.ElementTree as ET

# PRAGMA- BRS
# These are the XML document archive paths.
# To find valid ones, inspect wb._archive.namelist()
ARC_CUSTOMPROPS = 'docProps/custom.xml'
ARC_COREPROPS = 'docProps/core.xml'
ARC_APPPROPS = 'docProps/app.xml'


class xml_document_parser():

    @classmethod
    def parse_custom_properties(cls, wb: Workbook):
        if ARC_CUSTOMPROPS not in wb._archive.namelist():
            return {}
        xml_string = wb._archive.read(ARC_CUSTOMPROPS)
        return cls._parsestring(xml_string)

    @classmethod
    def parse_app_properties(cls, wb: Workbook):
        if ARC_APPPROPS not in wb._archive.namelist():
            return {}
        xml_string = wb._archive.read(ARC_APPPROPS)
        return cls._parsestring(xml_string)

    @classmethod
    def parse_document_properties(cls, wb: Workbook):
        if ARC_COREPROPS not in wb._archive.namelist():
            return {}
        xml_string = wb._archive.read(ARC_COREPROPS)
        return cls._parsestring(xml_string)

    @classmethod
    def _parsestring(cls, xml_string, urlencode=False):
        """Parse an XML string and return the root element"""
        data = {}
        try:
            root = ET.fromstring(xml_string)
            for child in root:
                value = child[0].text if len(child) > 0 else child.text if 'text' in child.__class__.__dict__ else None
                if value is None:
                    continue
                key = None
                if 'name' in child.attrib:
                    key = child.attrib['name']
                elif 'property' in child.attrib:
                    key = child.attrib['property']
                elif 'title' in child.attrib:
                    key = child.attrib['title']
                elif child.attrib == {}:
                    key = child.tag[child.tag.find('}')+1:] or child.tag
                if key is not None:
                    data[key] = urllib.parse.quote_plus(value) if urlencode else value

        except ET.ParseError:
            data = None
        return data
