"""Author the editable working report with python-docx from audited facts.

Authoring dependency: python-docx 1.2.0. It is not a runtime dependency of the
validation/evaluation tools. Run with the document-authoring runtime.
"""

from pathlib import Path
import json
import re

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/"deliverables"


def hyperlink(paragraph, text, url):
    link=OxmlElement("w:hyperlink")
    link.set(qn("r:id"),paragraph.part.relate_to(url,RT.HYPERLINK,is_external=True))
    run=OxmlElement("w:r")
    properties=OxmlElement("w:rPr")
    color=OxmlElement("w:color");color.set(qn("w:val"),"205782");properties.append(color)
    fonts=OxmlElement("w:rFonts")
    for name in ["ascii","hAnsi","eastAsia","cs"]:fonts.set(qn("w:"+name),"Times New Roman")
    properties.append(fonts)
    run.append(properties)
    node=OxmlElement("w:t");node.text=text;run.append(node);link.append(run)
    paragraph._p.append(link)


def table(document, headers, rows, widths):
    t=document.add_table(rows=1,cols=len(headers))
    t.autofit=False
    for cell,width in zip(t.rows[0].cells,widths):cell.width=Inches(width)
    for i,text in enumerate(headers):t.rows[0].cells[i].text=text
    repeat=OxmlElement("w:tblHeader");t.rows[0]._tr.get_or_add_trPr().append(repeat)
    for row in rows:
        cells=t.add_row().cells
        for cell,text,width in zip(cells,row,widths):cell.text=str(text);cell.width=Inches(width)
    for ri,row in enumerate(t.rows):
        for cell in row.cells:
            tcpr=cell._tc.get_or_add_tcPr()
            borders=OxmlElement("w:tcBorders")
            for name in ["top","left","bottom","right"]:
                edge=OxmlElement("w:"+name);edge.set(qn("w:val"),"single");edge.set(qn("w:sz"),"4");edge.set(qn("w:color"),"D9D9D9");borders.append(edge)
            tcpr.append(borders)
            if ri==0:
                shading=OxmlElement("w:shd");shading.set(qn("w:fill"),"E8EDF2");tcpr.append(shading)
            for p in cell.paragraphs:
                p.paragraph_format.space_after=Pt(4)
                p.paragraph_format.space_before=Pt(4)
                for run in p.runs:run.bold=ri==0;run.font.size=Pt(11)
    return t


def main():
    data=json.loads((ROOT/"reports/dataset-summary.json").read_text())
    verification=json.loads((ROOT/"reports/verification/clean-cpu-final.json").read_text())
    number=int(re.search(r"Ran (\d+) tests",verification["checks"][0]["stderr"]).group(1))
    public_verification={"python":verification["python"],"scope":verification["scope"],
        "verified_at_utc":verification["created_at_utc"],"tests_passed":number,"passed":verification["passed"],
        "external_runtime_dependencies":[],"full_team_pipeline_verified":False,
        "missing_team_deliverables":verification["team_readiness"]["steps"]}
    (ROOT/"reports/participant-1-verification.json").write_text(json.dumps(public_verification,ensure_ascii=False,indent=2)+"\n")
    DEST.mkdir(exist_ok=True)
    doc=Document()
    section=doc.sections[0]
    section.page_width=Inches(8.5);section.page_height=Inches(11)
    section.top_margin=section.bottom_margin=section.left_margin=section.right_margin=Inches(1)
    for name in ["Normal","Title","Heading 1","Heading 2","List Bullet","List Number","Header","Footer"]:
        s=doc.styles[name]
        s.font.name="Times New Roman";s.font.color.rgb=RGBColor(0,0,0)
        s.font.size=Pt(12 if name not in ["Title","Heading 1","Heading 2","Header","Footer"] else {"Title":19,"Heading 1":15,"Heading 2":13,"Header":10,"Footer":10}[name])
        fonts=s.element.get_or_add_rPr().rFonts
        for attr in ["asciiTheme","hAnsiTheme","eastAsiaTheme","cstheme"]:fonts.attrib.pop(qn("w:"+attr),None)
    normal=doc.styles["Normal"].paragraph_format
    normal.line_spacing=1.1;normal.space_after=Pt(6)
    for name in ["Heading 1","Heading 2"]:
        doc.styles[name].paragraph_format.keep_with_next=True
        doc.styles[name].paragraph_format.space_before=Pt(12)
        doc.styles[name].paragraph_format.space_after=Pt(6)
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):border.set(qn("w:val"),"nil")
    footer=section.footer.paragraphs[0]
    footer.add_run("MarketScreener, рабочий черновик")
    tab=OxmlElement("w:ptab")
    for k,v in [("alignment","right"),("relativeTo","margin"),("leader","none")]:tab.set(qn("w:"+k),v)
    footer.add_run()._r.append(tab)
    field=OxmlElement("w:fldSimple");field.set(qn("w:instr"),"PAGE");footer._p.append(field)
    doc.add_heading("MarketScreener Часть 1",0)
    p=doc.add_paragraph("Рабочий отчёт команды из четырёх человек")
    p.runs[0].italic=True
    doc.add_paragraph("Готова инфраструктура независимой оценки и воспроизводимого запуска. Финальная оценка обученной рыночной модели ожидает разметку, модель и сквозной тест остальных участников.")
    doc.add_heading("Задача и подтверждённые данные",1)
    doc.add_paragraph("Сервис должен определять направление на минутных данных: SELL_HOLD, NEUTRAL, BUY_HOLD. Вход модели содержит 64 завершённые свечи. Разметка создаётся самостоятельно без triple barrier и signal_barrier.")
    table(doc,["Показатель","Результат"],[
        ["CSV-файлы",f"{data['files']:,}".replace(","," ")],["Минутные наблюдения",f"{data['rows']:,}".replace(","," ")],
        ["Инструменты",data["symbols"]],["Доступные дни октября 2026",data["available_days"]],
        ["Проверка SHA-256","Все файлы совпали"],["Внутренние пропуски",f"{data['internal_missing_minutes']} минут"],
        ["Свечи с нулевым объёмом",f"{data['zero_volume_percent']:.2f}%".replace(".",",")]], [3.9,2.6])
    doc.add_paragraph("Отсутствуют 16 и 28–31 октября. Пропуски прерывают допустимые окна. Источники: независимый аудит, переносимый манифест и повторная проверка контрольных сумм исходного пакета.")
    p=doc.add_paragraph("Код и материалы: ");hyperlink(p,"репозиторий проекта","https://github.com/MaximTrofimenko/marketscreener-direction-state")
    doc.add_page_break()
    doc.add_heading("Время и независимость оценки",1)
    doc.add_paragraph("Рабочая трактовка timestamp — начало свечи. Время готовности полной свечи и прогноза наступает через минуту. Привязка timestamp и отсутствие пересчёта RD с будущими данными требуют проверки на примере API.")
    table(doc,["Выборка","Дни октября UTC","Использование"],[
        ["Train","1–15","Обучение и преобразования"],["Validation","17–21","Выбор решения"],["Test","22–27","Независимая оценка"]],[1.2,1.7,3.6])
    doc.add_paragraph("Границы задаются по времени готовности свечи. Начало включается, конец исключается. Первые 10 минут validation/test составляют embargo. Пример исключается, если его метка становится доступна на границе конца интервала или позже.")
    doc.add_heading("Передача данных между модулями",1)
    doc.add_paragraph("Таблица меток сохраняет инструмент, время свечи, класс, время доступности метки, непрерывный участок, пригодность и причину исключения. Неизвестное будущее остаётся исключением, а не классом NEUTRAL.")
    doc.add_paragraph("Таблица прогнозов содержит статус, версию модели и схемы, класс и вероятности SELL_HOLD, NEUTRAL, BUY_HOLD. Отказы и отсутствующие ответы учитываются отдельно. Порядок данных: инструмент, затем время.")
    doc.add_paragraph("Внутренний запрос включает реальные времена точек, чтобы проверять разрывы. Внешний транспорт и платформенные поля заполняются после подтверждения API-контракта. JSON Schemas и эталонный валидатор уже подготовлены.")
    doc.add_page_break()
    doc.add_heading("Метрики и фиксация релиза",1)
    doc.add_paragraph("Оценщик сравнивает модель с наиболее частым классом на train и методом на правилах. Для всех вариантов используется один ожидаемый индекс примеров. Числа искусственных fixtures служат только проверке арифметики.")
    table(doc,["Вариант","Результат на рыночных данных"],[
        ["Модель","Ожидается обученный артефакт и прогнозы"],
        ["Most frequent","Ожидаются прогнозы baseline"],
        ["Метод на правилах","Ожидаются прогнозы baseline"]],[2.1,4.4])
    doc.add_paragraph("Отчёт включает precision, recall, F1 классов, Macro F1, confusion matrix, покрытие и accuracy с пропусками как ошибками. Есть срезы по дням и инструментам, длительности состояний, ложные переключения и задержка.")
    doc.add_paragraph("Перед test сохраняются контрольные суммы данных, модели, определений, исходников и конфигураций. Изменённый повтор требует причины и остаётся в журнале. Подбор решения по просмотренному test нарушает независимость.")
    doc.add_heading("Проверка инфраструктуры",1)
    doc.add_paragraph(f"В отдельном CPU-окружении Python {verification['python']} прошли {number} автоматические проверки. Runtime-зависимости кода участника 1 ограничены стандартной библиотекой. Полное обучение и сервис пока не проверены, поскольку соответствующие модули не переданы.")
    doc.add_paragraph("Точное описание формул: docs/metrics.md. Протокол test: docs/final-evaluation.md. Доказательство текущей проверки: reports/participant-1-verification.json.")
    doc.add_page_break()
    doc.add_heading("Команда и завершение работы",1)
    table(doc,["Участник","Ответственность"],[
        ["1, тимлид","Репозиторий, контракты, разбиение, оценка, сдача"],
        ["2","Данные, непрерывные участки, метки"],["3","Признаки, baseline, обучение, модель"],
        ["4","Сервис, получатель, сквозная проверка"]],[1.3,5.2])
    doc.add_paragraph("Имена и фактический вклад участников 2–4 команда дополняет перед защитой. Для приглашений с правом записи нужны их GitHub-логины.")
    for text in ["Получить разметку с зафиксированными правилами и исключениями.",
                 "Получить модель с преобразованиями и прогнозы двух baseline.",
                 "Повторить полный цикл и сквозной тест с реальной моделью.",
                 "Зафиксировать релиз, выполнить test и обновить результаты.",
                 "Дополнить слайды и вклад команды, проверить ссылки и провести репетицию."]:
        doc.add_paragraph(text,style="List Number")
    doc.add_heading("Ограничения",1)
    doc.add_paragraph("Доступен один месяц с пропусками и различной активностью инструментов. Перекрывающиеся окна зависимы. Время timestamp и свойства RD требуют проверки на API. До финального сравнения преимущество модели над baseline не установлено.")
    doc.add_paragraph("Источники требований: задание кейса, части 1–3, и уточнения руководителя. Числовые факты: reports/dataset-summary.json. Статус работы: docs/participant-1-status.md.")
    doc.core_properties.author="Команда MarketScreener"
    doc.core_properties.title="MarketScreener Часть 1 Рабочий отчёт"
    doc.save(DEST/"project-report-draft.docx")
    print(json.dumps({"document":str(DEST/"project-report-draft.docx"),"verified_tests":number}))


if __name__=="__main__":
    main()
