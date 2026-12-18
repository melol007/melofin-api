"""Rota do Raio-X da Fatura: só HTTP e montagem da resposta."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.contracts import upload_contract
from app.core.errors import AppError, ErrorDetail
from app.core.uploads import UploadedFile, read_uploads
from app.modules.pf import income, xray
from app.modules.pf.statement import (
    Parsed,
    PurchaseSign,
    StatementError,
    extract_pdf_pages,
    parse_pdf_lines,
    read_csv,
    read_ofx,
)
from app.schemas.pf_invoice import (
    BudgetMonth,
    InvoiceEntry,
    InvoiceFile,
    InvoiceIssue,
    InvoiceResponse,
    InvoiceSummary,
    Recurrence,
    Share,
)

MAX_ENTRIES = 5_000
TOP_MERCHANTS = 5

_MESSAGES = {
    "purchase_sign_required": "Informe em purchase_sign qual sinal representa compra.",
    "statement_date_required": "Há datas sem ano. Informe statement_date (fechamento).",
    "pdf_without_text": "O PDF não tem texto selecionável. Não há OCR; envie CSV ou OFX.",
    "pdf_encrypted": "PDF protegido por senha não é aceito.",
    "pdf_too_many_pages": "PDF com páginas demais.",
    "pdf_timeout": "O PDF demorou demais para ser lido.",
    "unsupported_currency": "Apenas faturas em reais são analisadas.",
    "no_entries": "Nenhum lançamento foi reconhecido.",
    "too_many_entries": "Lançamentos acima do limite.",
}
_DEFAULT_MESSAGE = "Arquivo não pôde ser interpretado. Revise o formato e as opções."

router = APIRouter(prefix="/pf", tags=["pessoa-fisica"])


def _error(exc: StatementError) -> AppError:
    if exc.code == "pdf_busy":
        return AppError(429, exc.code, "Outro PDF está sendo lido. Tente novamente.")
    details = [ErrorDetail(field=name, code=exc.code) for name in exc.fields]
    return AppError(422, exc.code, _MESSAGES.get(exc.code, _DEFAULT_MESSAGE), details)


def _read(
    upload: UploadedFile,
    options: dict,
    purchase_sign: PurchaseSign | None,
    statement_date: date | None,
) -> Parsed:
    if upload.extension == ".csv":
        return read_csv(upload.data, options, purchase_sign)
    if upload.extension == ".pdf":
        pages = extract_pdf_pages(upload.data)
        return parse_pdf_lines(pages, statement_date, purchase_sign)
    return read_ofx(upload.data, purchase_sign)


def _shares(rows: list[tuple[str, Decimal, int]], whole: Decimal) -> list[Share]:
    return [
        Share(name=name, total=total, count=count, percent=xray.percent(total, whole))
        for name, total, count in rows
    ]


def _analyze(
    uploads: list[UploadedFile],
    options: dict,
    purchase_sign: PurchaseSign | None,
    statement_date: date | None,
    monthly_budget: Decimal | None,
    declared_total: Decimal | None,
    monthly_income: Decimal | None,
) -> InvoiceResponse:
    files, contents, issues, seen = [], [], [], set()
    total_entries = 0
    for index, upload in enumerate(uploads):
        kind = "ofx" if upload.extension == ".qfx" else upload.extension[1:]
        parsed = Parsed((), ())
        status = "duplicate_file" if upload.sha256 in seen else "read"
        seen.add(upload.sha256)
        if status == "read":
            try:
                parsed = _read(upload, options, purchase_sign, statement_date)
            except StatementError as exc:
                raise _error(exc) from None
        total_entries += len(parsed.entries)
        if total_entries > MAX_ENTRIES:
            raise _error(StatementError("too_many_entries"))
        contents.append(parsed.entries)
        issues += [InvoiceIssue(file=index, position=p, code=c) for p, c in parsed.issues]
        files.append(
            InvoiceFile(
                index=index,
                kind=kind,
                sha256=upload.sha256,
                status=status,
                entries=len(parsed.entries),
            )
        )

    entries = xray.build_entries(contents)
    if not entries:
        raise _error(StatementError("no_entries"))

    zero = Decimal("0.00")
    counted = [e for e in entries if e.counted]
    purchases = sum((e.amount for e in counted if e.kind == "purchase"), zero)
    refunds = -sum((e.amount for e in counted if e.kind == "refund"), zero)
    net = purchases - refunds
    payments = -sum(
        (e.amount for e in entries if e.kind == "payment" and e.duplicate_status != "confirmed"),
        zero,
    )

    categories = sorted(xray.totals_by(entries, lambda e: e.category), key=lambda r: -r[1])
    months = sorted(xray.totals_by(entries, lambda e: f"{e.date:%Y-%m}"))
    merchants = sorted(xray.totals_by(entries, lambda e: e.merchant), key=lambda r: -r[1])
    positive = sum((total for _, total, _ in categories if total > 0), zero)
    merchant_total = sum((total for _, total, _ in merchants if total > 0), zero)
    top = [row for row in merchants if row[1] > 0][:TOP_MERCHANTS]

    budget = []
    if monthly_budget is not None:
        budget = [
            BudgetMonth(
                month=month,
                spent=spent,
                budget=monthly_budget,
                used_percent=xray.percent(spent, monthly_budget),
                exceeded=spent > monthly_budget,
            )
            for month, spent, _ in months
        ]

    analysis = None
    if monthly_income is not None:
        days = (max(e.date for e in entries) - min(e.date for e in entries)).days + 1
        analysis = income.analyze(
            net, [(name, total) for name, total, _ in categories], monthly_income, days
        )

    return InvoiceResponse(
        rules_version=xray.RULES["rules_version"],
        files=files,
        summary=InvoiceSummary(
            period_start=min(e.date for e in entries),
            period_end=max(e.date for e in entries),
            purchases=purchases,
            refunds=refunds,
            net_spending=net,
            payments=payments,
            future_installments=xray.future_installments(entries),
            declared_total=declared_total,
            difference_to_declared=None if declared_total is None else net - declared_total,
        ),
        by_category=_shares(categories, positive),
        by_month=_shares(months, positive),
        top_merchants=_shares(top, merchant_total),
        top_merchants_percent=xray.percent(sum((r[1] for r in top), zero), merchant_total),
        recurring=[Recurrence(**item) for item in xray.recurring(entries)],
        atypical=[e.id for e in entries if e.atypical],
        budget=budget,
        entries=[InvoiceEntry.model_validate(entry) for entry in entries],
        issues=issues,
        income_analysis=analysis,
    )


Column = Annotated[str | None, Form(max_length=100, description="Nome do cabeçalho no CSV")]
Amount = Annotated[Decimal | None, Form(gt=0, le=1_000_000_000, decimal_places=2)]


@router.post(
    "/fatura",
    summary="Analisa faturas de cartão em CSV, OFX ou PDF",
    **upload_contract("invoice"),
)
async def analyze_invoice(
    request: Request,
    files: Annotated[list[UploadFile], File(description="CSV, OFX, QFX ou PDF com texto")],
    purchase_sign: Annotated[PurchaseSign | None, Form()] = None,
    statement_date: Annotated[date | None, Form(description="Fechamento, para PDF")] = None,
    monthly_budget: Amount = None,
    declared_total: Amount = None,
    monthly_income: Amount = None,
    date_column: Column = None,
    amount_column: Column = None,
    description_column: Column = None,
    delimiter: Annotated[Literal[";", ",", "|", "tab"] | None, Form()] = None,
    decimal_format: Annotated[Literal["br", "en"] | None, Form()] = None,
    date_format: Annotated[Literal["iso", "dmy", "mdy"] | None, Form()] = None,
    encoding: Annotated[Literal["utf-8", "cp1252"], Form()] = "utf-8",
) -> InvoiceResponse:
    uploads = await read_uploads(
        files,
        allowed_extensions=(".csv", ".ofx", ".qfx", ".pdf"),
        settings=request.app.state.settings,
    )
    columns = {"date": date_column, "amount": amount_column, "description": description_column}
    options = {
        "mapping": {name: header for name, header in columns.items() if header},
        "delimiter": "\t" if delimiter == "tab" else delimiter,
        "decimal_format": decimal_format,
        "date_format": date_format,
        "encoding": encoding,
    }
    return await run_in_threadpool(
        _analyze, uploads, options, purchase_sign, statement_date, monthly_budget, declared_total,
        monthly_income,
    )
