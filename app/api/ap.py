"""Rota do three-way match: só HTTP e montagem da resposta."""

from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.contracts import upload_contract
from app.core.errors import AppError, ErrorDetail
from app.core.uploads import UploadedFile, read_upload
from app.core.zip_safety import read_zip
from app.modules.ap.three_way import RULES_VERSION, ThreeWayError, three_way_match
from app.modules.fiscal.nfe_parser import NFeDocument, NFeParseError, parse_nfe
from app.modules.reconciliation.csv_parser import CsvError, parse_csv
from app.modules.reconciliation.matching import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    MatchingError,
)
from app.modules.reconciliation.matching import RULES_VERSION as MATCHING_RULES_VERSION
from app.modules.reconciliation.ofx_parser import OfxError, parse_ofx
from app.schemas.ap import (
    InvoiceMatch,
    InvoiceSource,
    PayableOut,
    PaymentOut,
    RowIssueOut,
    ThreeWayResponse,
)

router = APIRouter(prefix="/ap", tags=["accounts-payable"])


def _read_invoices(upload: UploadedFile) -> tuple[list[InvoiceSource], list[NFeDocument]]:
    is_zip = upload.extension == ".zip"
    files = read_zip(upload.data, allowed_extensions=(".xml",)) if is_zip else [upload]
    sources: list[InvoiceSource] = []
    documents: list[NFeDocument] = []
    for index, file in enumerate(files):
        try:
            document = parse_nfe(file.data)
        except NFeParseError as exc:
            sources.append(InvoiceSource(index=index, sha256=file.sha256, error_code=exc.code))
            continue
        documents.append(document)
        sources.append(
            InvoiceSource(
                index=index,
                sha256=file.sha256,
                number=document.number,
                masked_access_key=document.masked_access_key,
                total=document.totals.invoice,
                parse_issues=len(document.issues),
            )
        )
    if not documents:
        # Sem nenhuma nota, todos os títulos pareceriam "sem nota".
        codes = {source.error_code for source in sources}
        code = codes.pop() if len(codes) == 1 else "no_valid_invoice"
        raise AppError(422, code, "Nenhum XML pôde ser analisado.")
    return sources, documents


def _match(
    xml: UploadedFile | None,
    csv: UploadedFile | None,
    ofx: UploadedFile | None,
    options: dict,
    window_days: int,
) -> ThreeWayResponse:
    documents_out: list[InvoiceSource] = []
    invoices = payables = bank = None
    row_issues: list[RowIssueOut] = []

    if xml:
        documents_out, invoices = _read_invoices(xml)
    if csv:
        try:
            ledger = parse_csv(csv.data, **options)
        except CsvError as exc:
            details = [ErrorDetail(field=name, code=exc.code) for name in exc.fields]
            raise AppError(
                422, exc.code, "CSV não pôde ser interpretado. Revise as opções.", details
            ) from None
        payables = ledger.rows
        row_issues += [RowIssueOut(source="csv", position=i.line, code=i.code)
                       for i in ledger.issues]  # fmt: skip
    if ofx:
        try:
            statement = parse_ofx(ofx.data)
        except OfxError as exc:
            raise AppError(422, exc.code, "OFX não pôde ser analisado.") from None
        bank = statement.transactions
        row_issues += [RowIssueOut(source="ofx", position=i.transaction, code=i.code)
                       for i in statement.issues]  # fmt: skip

    try:
        result = three_way_match(invoices, payables, bank, window_days=window_days)
    except (ThreeWayError, MatchingError) as exc:
        raise AppError(422, exc.code, "Não foi possível relacionar os arquivos.") from None

    # O algoritmo numera só as notas lidas; a resposta usa o índice do arquivo enviado.
    index_of = [source.index for source in documents_out if source.error_code is None]
    matches = []
    for item in result.invoices:
        values = asdict(item)
        position = values.pop("invoice")
        if item.duplicate_of is not None:
            values["duplicate_of"] = index_of[item.duplicate_of - 1]
        matches.append(InvoiceMatch(index=index_of[position - 1], **values))

    settled = {item.line: item for item in result.payables}
    by_position = {item.position: item for item in bank or ()}
    rejected_rows = any(i.code.startswith("invalid") or i.code == "column_count_mismatch"
                        for i in row_issues)  # fmt: skip

    return ThreeWayResponse(
        rules_version=RULES_VERSION,
        matching_rules_version=MATCHING_RULES_VERSION,
        sources=[name for name, file in (("xml", xml), ("csv", csv), ("ofx", ofx)) if file],
        documents=documents_out,
        invoices=matches,
        payables=[
            PayableOut(
                line=row.line,
                date=row.date,
                due_date=row.due_date,
                amount=row.amount,
                settlement=settled[row.line].settlement,
                payments=list(settled[row.line].payments),
            )
            for row in payables or ()
        ],
        payables_without_invoice=list(result.payables_without_invoice),
        credit_lines=list(result.credit_lines),
        ambiguous_payables=list(result.ambiguous_payables),
        duplicate_payables=[list(group) for group in result.duplicate_payables],
        unmatched_payments=[
            PaymentOut.model_validate(by_position[p]) for p in result.unmatched_payments
        ],
        row_issues=row_issues,
        incomplete=rejected_rows or len(index_of) < len(documents_out),
    )


Column = Annotated[str | None, Form(max_length=100, description="Nome do cabeçalho no CSV")]


@router.post(
    "/three-way-match",
    summary="Relaciona XML de compra, contas a pagar em CSV e extrato OFX (ao menos dois)",
    **upload_contract("three_way"),
)
async def three_way(
    request: Request,
    xml_file: Annotated[UploadFile | None, File(description="XML de NF-e ou ZIP de XMLs")] = None,
    csv_file: Annotated[UploadFile | None, File(description="Contas a pagar")] = None,
    ofx_file: Annotated[UploadFile | None, File(description="Extrato OFX ou QFX")] = None,
    date_column: Column = None,
    amount_column: Column = None,
    description_column: Column = None,
    document_column: Column = None,
    counterparty_column: Column = None,
    due_date_column: Column = None,
    tax_id_column: Column = None,
    delimiter: Annotated[Literal[";", ",", "|", "tab"] | None, Form()] = None,
    decimal_format: Annotated[Literal["br", "en"] | None, Form()] = None,
    date_format: Annotated[Literal["iso", "dmy", "mdy"] | None, Form()] = None,
    encoding: Annotated[Literal["utf-8", "cp1252"], Form()] = "utf-8",
    window_days: Annotated[int, Form(ge=0, le=MAX_WINDOW_DAYS)] = DEFAULT_WINDOW_DAYS,
) -> ThreeWayResponse:
    if sum(file is not None for file in (xml_file, csv_file, ofx_file)) < 2:
        raise AppError(422, "at_least_two_sources_required", "Envie ao menos duas fontes.")

    max_bytes = request.app.state.settings.max_upload_bytes

    async def read(file: UploadFile | None, extensions: tuple[str, ...]) -> UploadedFile | None:
        if file is None:
            return None
        return await read_upload(file, allowed_extensions=extensions, max_bytes=max_bytes)

    xml = await read(xml_file, (".xml", ".zip"))
    csv = await read(csv_file, (".csv",))
    ofx = await read(ofx_file, (".ofx", ".qfx"))

    columns = {
        "date": date_column,
        "amount": amount_column,
        "description": description_column,
        "document": document_column,
        "counterparty": counterparty_column,
        "due_date": due_date_column,
        "tax_id": tax_id_column,
    }
    options = {
        "mapping": {name: header for name, header in columns.items() if header},
        "delimiter": "\t" if delimiter == "tab" else delimiter,
        "decimal_format": decimal_format,
        "date_format": date_format,
        "encoding": encoding,
    }
    return await run_in_threadpool(_match, xml, csv, ofx, options, window_days)
