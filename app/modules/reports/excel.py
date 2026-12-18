"""Planilha do Raio-X da fatura: resumo com fórmulas, gráficos nativos e base em tabela."""

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.table import Table, TableStyleInfo

from app.modules.pf.income import CATEGORY_LIMITS
from app.modules.reports.pf import CATEGORIES
from app.schemas.pf_invoice import InvoiceResponse

_INK, _TEAL, _SOFT, _LINE = "111827", "0F5E59", "F8FAFC", "E2E8F0"
_MONEY = '"R$" #,##0.00;-"R$" #,##0.00'
_PERCENT = "0.0%"
_KINDS = {"purchase": "Compra", "refund": "Estorno", "payment": "Pagamento"}
DATA = "Lançamentos Detalhados"
SUMMARY = "Resumo & Dinâmica"


def _text(cell, value: str) -> None:
    """Texto vindo do arquivo enviado nunca vira fórmula."""
    cell.value = ILLEGAL_CHARACTERS_RE.sub(" ", value)
    cell.data_type = "s"


def _header(sheet, row: int, titles: list[str]) -> None:
    for column, title in enumerate(titles, start=1):
        cell = sheet.cell(row, column, title)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=_INK)
        cell.alignment = Alignment(vertical="center")
        cell.border = Border(bottom=Side(style="medium", color=_TEAL))


def _title(sheet, row: int, text: str) -> None:
    sheet.cell(row, 1, text).font = Font(bold=True, size=12, color=_INK)


def _value(sheet, row: int, column: int, value, number_format: str) -> None:
    cell = sheet.cell(row, column, value)
    cell.number_format = number_format
    cell.fill = PatternFill("solid", fgColor=_SOFT)
    cell.border = Border(bottom=Side(style="thin", color=_LINE))


def _entries(sheet, data: InvoiceResponse) -> int:
    _header(sheet, 1, ["Data", "Descrição", "Estabelecimento", "Categoria", "Tipo", "Valor",
                       "Parcela", "Observações"])  # fmt: skip
    for row, entry in enumerate(data.entries, start=2):
        # Pagamentos e repetidos confirmados ganham rótulo próprio: assim as somas por
        # categoria batem com a análise sem critérios extras.
        if entry.duplicate_status == "confirmed":
            category = "Repetido (fora da soma)"
        elif entry.kind == "payment":
            category = "Pagamento"
        else:
            category = CATEGORIES.get(entry.category, "Outros")
        notes = []
        if entry.duplicate_status == "possible":
            notes.append("possível repetição")
        if entry.atypical:
            notes.append("atípico")
        sheet.cell(row, 1, entry.date).number_format = "DD/MM/YYYY"
        _text(sheet.cell(row, 2), entry.description)
        _text(sheet.cell(row, 3), entry.merchant)
        sheet.cell(row, 4, category)
        sheet.cell(row, 5, _KINDS[entry.kind])
        sheet.cell(row, 6, entry.amount).number_format = _MONEY
        if entry.installment_total:
            _text(sheet.cell(row, 7), f"{entry.installment_number}/{entry.installment_total}")
        sheet.cell(row, 8, ", ".join(notes) or None)
    last = len(data.entries) + 1
    table = Table(displayName="Lancamentos", ref=f"A1:H{last}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
    sheet.add_table(table)
    sheet.freeze_panes = "A2"
    for column, width in zip("ABCDEFGH", (13, 44, 30, 24, 12, 16, 10, 22), strict=True):
        sheet.column_dimensions[column].width = width
    return last


def _summary(sheet, data: InvoiceResponse, last: int) -> None:
    def column(letter: str) -> str:
        return f"'{DATA}'!${letter}$2:${letter}${last}"

    category, kind, amount = column("D"), column("E"), column("F")
    analysis = data.income_analysis
    sheet.sheet_view.showGridLines = False
    for row, (text, size, color, fill) in enumerate(
        (
            ("MeloFin Tech", 20, "FFFFFF", _INK),
            (
                f"Raio-X da fatura · {data.summary.period_start:%d/%m/%Y} a "
                f"{data.summary.period_end:%d/%m/%Y}",
                11, "FFFFFF", _TEAL,
            ),
        ),
        start=1,
    ):  # fmt: skip
        for index in range(1, 8):
            sheet.cell(row, index).fill = PatternFill("solid", fgColor=fill)
        sheet.cell(row, 1, text).font = Font(bold=True, size=size, color=color)
        sheet.row_dimensions[row].height = 30 if row == 1 else 18

    names = [CATEGORIES.get(share.name, "Outros") for share in data.by_category]
    keys = [share.name for share in data.by_category]
    first = 13
    end = first + len(names) - 1

    _title(sheet, 4, "Indicadores principais")
    kpis = [
        ("Gasto líquido", f"=SUM(B{first}:B{end})", _MONEY),
        ("Compras", f'=SUMIFS({amount},{kind},"Compra",{category},"<>Repetido*")', _MONEY),
        ("Estornos", f'=-SUMIFS({amount},{kind},"Estorno",{category},"<>Repetido*")', _MONEY),
        ("Parcelas a vencer (estimativa)", data.summary.future_installments, _MONEY),
        ("Lançamentos", f"=COUNTA({kind})", "0"),
    ]
    for row, (label, formula, number_format) in enumerate(kpis, start=5):
        sheet.cell(row, 1, label)
        _value(sheet, row, 2, formula, number_format)

    if analysis:
        sheet.cell(4, 4, "Fatura x renda mensal").font = Font(bold=True, size=12, color=_INK)
        rows = [
            ("Renda líquida mensal", analysis.monthly_income, _MONEY),
            ("Meses considerados", analysis.months_considered, "0"),
            ("Fatura por mês", "=B5/E6", _MONEY),
            ("Renda comprometida", "=IF(E5>0,E7/E5,0)", _PERCENT),
            ("Sobra depois da fatura", "=E5-E7", _MONEY),
        ]
        for row, (label, formula, number_format) in enumerate(rows, start=5):
            sheet.cell(row, 4, label)
            _value(sheet, row, 5, formula, number_format)

    _title(sheet, 11, "Dinâmica por categoria")
    titles = ["Categoria", "Total", "Lançamentos", "% do total"]
    if analysis:
        titles += ["% da renda (mês)", "Teto de referência", "Situação"]
    _header(sheet, first - 1, titles)
    for row, (name, key) in enumerate(zip(names, keys, strict=True), start=first):
        sheet.cell(row, 1, name)
        _value(sheet, row, 2, f"=SUMIF({category},A{row},{amount})", _MONEY)
        _value(sheet, row, 3, f"=COUNTIF({category},A{row})", "0")
        share = f'=IF(B{row}>0,B{row}/SUMIF($B${first}:$B${end},">0"),0)'
        _value(sheet, row, 4, share, _PERCENT)
        if analysis:
            limit = Decimal(CATEGORY_LIMITS.get(key, CATEGORY_LIMITS["outros"])[1]) / 100
            _value(sheet, row, 5, f"=MAX(B{row},0)/$E$6/$E$5", _PERCENT)
            _value(sheet, row, 6, limit, "0%")
            _value(sheet, row, 7, f'=IF(E{row}<=F{row},"Equilibrada","Atenção")', "General")
    total = end + 1
    sheet.cell(total, 1, "Total").font = Font(bold=True)
    for index, letter in ((2, "B"), (3, "C"), (4, "D")):
        cell = sheet.cell(total, index, f"=SUM({letter}{first}:{letter}{end})")
        cell.font = Font(bold=True)
        cell.number_format = (_MONEY, "0", _PERCENT)[index - 2]
    if analysis:
        sheet.cell(total + 1, 1, analysis.note).font = Font(italic=True, size=9, color="64748B")

    labels = Reference(sheet, min_col=1, min_row=first, max_row=end)
    values = Reference(sheet, min_col=2, min_row=first - 1, max_row=end)
    pie = PieChart()
    pie.title = "Participação por categoria"
    bar = BarChart()
    bar.type = "bar"
    bar.title = "Gasto por categoria (R$)"
    bar.legend = None
    for chart, anchor in ((pie, f"A{total + 3}"), (bar, f"D{total + 3}")):
        chart.add_data(values, titles_from_data=True)
        chart.set_categories(labels)
        chart.width, chart.height = 12, 8
        sheet.add_chart(chart, anchor)
    # Só o essencial nos rótulos: o Excel liga série e categoria quando nada é dito.
    off = {"showLegendKey": False, "showCatName": False, "showSerName": False}
    pie.dataLabels = DataLabelList(showPercent=True, showVal=False, **off)
    bar.dataLabels = DataLabelList(showVal=True, showPercent=False, **off)
    bar.dataLabels.numFmt = _MONEY
    bar.series[0].graphicalProperties.solidFill = _TEAL
    bar.x_axis.delete = False
    bar.y_axis.delete = True  # os valores já estão nas barras
    bar.y_axis.majorGridlines = None
    bar.y_axis.scaling.min = 0
    # Folga à direita para o rótulo da maior barra.
    bar.y_axis.scaling.max = float(max(share.total for share in data.by_category)) * 1.3 or None
    pie.title.overlay = bar.title.overlay = False
    bar.x_axis.scaling.orientation = "maxMin"

    for letter, width in zip("ABCDEFG", (32, 18, 14, 26, 18, 18, 14), strict=True):
        sheet.column_dimensions[letter].width = width
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True


def invoice_workbook(data: InvoiceResponse) -> bytes:
    book = Workbook()
    summary = book.active
    summary.title = SUMMARY
    last = _entries(book.create_sheet(DATA), data)
    _summary(summary, data, last)
    book.calculation.fullCalcOnLoad = True
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
