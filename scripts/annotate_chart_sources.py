"""Add provenance to an already-authored embedded chart workbook.

The numeric cells, formulas and chart references are preserved. This is a
targeted OOXML metadata addition to the generated PowerPoint package.
"""

from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

X="http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def main():
    source,destination=map(Path,sys.argv[1:3])
    family=sys.argv[3]
    replacements={}
    with ZipFile(source) as package:
        for name in package.namelist():
            if not name.endswith('.xlsx'):
                continue
            with ZipFile(BytesIO(package.read(name))) as workbook:
                parts={entry.filename:workbook.read(entry.filename) for entry in workbook.infolist()}
            sheet=ET.fromstring(parts['xl/worksheets/sheet1.xml'])
            data=sheet.find(f'{{{X}}}sheetData')
            last=max(int(row.attrib['r']) for row in data)
            row=ET.SubElement(data,f'{{{X}}}row',r=str(last+2))
            cell=ET.SubElement(row,f'{{{X}}}c',r=f'A{last+2}',t='inlineStr')
            inline=ET.SubElement(cell,f'{{{X}}}is')
            ET.SubElement(inline,f'{{{X}}}t').text='Source: Independent dataset audit, reports/dataset-summary.json, daily.files. October 2026. Zero files means the day is missing from the supplied archive.'
            parts['xl/worksheets/sheet1.xml']=ET.tostring(sheet,encoding='utf-8',xml_declaration=True)
            styles=ET.fromstring(parts['xl/styles.xml'])
            for font in styles.findall(f'.//{{{X}}}fonts/{{{X}}}font'):
                font_name=font.find(f'{{{X}}}name')
                if font_name is None:font_name=ET.SubElement(font,f'{{{X}}}name')
                font_name.set('val',family)
                if font.find(f'{{{X}}}sz') is None:ET.SubElement(font,f'{{{X}}}sz',val='10')
            parts['xl/styles.xml']=ET.tostring(styles,encoding='utf-8',xml_declaration=True)
            output=BytesIO()
            with ZipFile(output,'w',ZIP_DEFLATED) as workbook:
                for part,payload in parts.items():workbook.writestr(part,payload)
            replacements[name]=output.getvalue()
        with ZipFile(destination,'w',ZIP_DEFLATED) as result:
            for entry in package.infolist():result.writestr(entry,replacements.get(entry.filename,package.read(entry.filename)))


if __name__=='__main__':main()
