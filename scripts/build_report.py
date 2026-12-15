"""Build the maintained Markdown report as Word without modifying model receipts."""
import argparse
import re
from pathlib import Path
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
REPO = 'https://github.com/MaximTrofimenko/marketscreener-direction-state/blob/codex/final-delivery/'


def inline(p, value):
    for part in re.split(r'(\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|`[^`]+`)', value):
        match = re.fullmatch(r'\[([^\]]+)\]\(([^)]+)\)', part)
        if match:
            label, target = match.groups()
            if not target.startswith(('https://', 'http://')):
                target = REPO + target.removeprefix('../')
            node = OxmlElement('w:hyperlink')
            node.set(qn('r:id'), p.part.relate_to(target, RT.HYPERLINK, is_external=True))
            run = OxmlElement('w:r'); props = OxmlElement('w:rPr')
            color = OxmlElement('w:color'); color.set(qn('w:val'), '205880'); props.append(color)
            run.append(props); text = OxmlElement('w:t'); text.text = label
            run.append(text); node.append(run); p._p.append(node)
        else:
            run = p.add_run(part.strip('*`') if part.startswith(('**', '`')) else part)
            run.bold = part.startswith('**')


def add_table(doc, lines):
    rows = [[c.strip() for c in line.strip().strip('|').split('|')] for line in lines]
    rows = [r for r in rows if not all(re.fullmatch(r':?-+:?', c) for c in r)]
    t = doc.add_table(rows=0, cols=len(rows[0])); t.autofit = False
    widths = [1.55, 4.95] if len(rows[0]) == 2 else [2.4, 1.35, 1.35, 1.4] if len(rows[0]) == 4 else [6.5 / len(rows[0])] * len(rows[0])
    for column, width in zip(t.columns, widths): column.width = Inches(width)
    for i, values in enumerate(rows):
        row = t.add_row(); trpr = row._tr.get_or_add_trPr(); trpr.append(OxmlElement('w:cantSplit'))
        if i == 0: trpr.append(OxmlElement('w:tblHeader'))
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = Inches(width); inline(cell.paragraphs[0], value)
            props = cell._tc.get_or_add_tcPr(); borders = OxmlElement('w:tcBorders')
            for side in ('top', 'left', 'bottom', 'right'):
                border = OxmlElement('w:' + side)
                for k, v in (('val', 'single'), ('sz', '4'), ('color', 'D9D9D9')): border.set(qn('w:' + k), v)
                borders.append(border)
            props.append(borders)
            if i == 0:
                shade = OxmlElement('w:shd'); shade.set(qn('w:fill'), 'E8EDF2'); props.append(shade)
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(4)
                for run in p.runs: run.font.size = Pt(11); run.bold = i == 0
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def build(source, output):
    doc = Document(); s = doc.sections[0]
    s.page_width, s.page_height = Inches(8.5), Inches(11)
    s.top_margin = s.bottom_margin = s.left_margin = s.right_margin = Inches(1)
    for name, size in (('Normal', 12), ('Title', 19), ('Heading 1', 15), ('Heading 2', 13), ('List Bullet', 12), ('List Number', 12), ('Footer', 10)):
        style = doc.styles[name]
        style.font.name, style.font.size, style.font.color.rgb = 'Times New Roman', Pt(size), RGBColor(0, 0, 0)
        for key in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme', 'cstheme'):
            style.element.get_or_add_rPr().rFonts.attrib.pop(qn('w:' + key), None)
    doc.styles['Normal'].paragraph_format.line_spacing = 1.1
    doc.styles['Normal'].paragraph_format.space_after = Pt(6)
    for name in ('Heading 1', 'Heading 2'):
        doc.styles[name].paragraph_format.keep_with_next = True
        doc.styles[name].paragraph_format.space_before = Pt(12)
    for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'): border.set(qn('w:val'), 'nil')
    footer = s.footer.paragraphs[0]; footer.add_run('MarketScreener, часть 1')
    tab = OxmlElement('w:ptab')
    for k, v in (('alignment', 'right'), ('relativeTo', 'margin'), ('leader', 'none')): tab.set(qn('w:' + k), v)
    footer.add_run()._r.append(tab)
    field = OxmlElement('w:fldSimple'); field.set(qn('w:instr'), 'PAGE'); footer._p.append(field)
    lines = source.read_text(encoding='utf-8').splitlines(); i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].strip().startswith('|'): rows.append(lines[i]); i += 1
            add_table(doc, rows); continue
        if line.startswith('#'):
            level = len(line) - len(line.lstrip('#')); doc.add_heading(line.lstrip('# '), min(level - 1, 2))
        elif line:
            if line.startswith('- '): inline(doc.add_paragraph(style='List Bullet'), line[2:])
            elif re.match(r'\d+\. ', line): inline(doc.add_paragraph(style='List Number'), re.sub(r'^\d+\. ', '', line))
            else: inline(doc.add_paragraph(), line)
        i += 1
    doc.core_properties.author = 'Команда MarketScreener'
    doc.core_properties.title = 'MarketScreener. Итоговый отчёт по части 1'
    output.parent.mkdir(parents=True, exist_ok=True); doc.save(output); print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'docs/project-report.md')
    parser.add_argument('--output', type=Path, default=ROOT / 'deliverables/project-report-final.docx')
    args = parser.parse_args(); build(args.input, args.output)
