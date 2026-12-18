"""Rota de conciliação: só HTTP e montagem da resposta."""

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.contracts import upload_contract
from app.core.errors import AppError, ErrorDetail
from app.core.uploads import read_upload
from app.modules.reconciliation.csv_parser import CsvError, parse_csv
from app.modules.reconciliation.matching import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    RULES_VERSION,
    MatchingError,
    reconcile,
)
from app.modules.reconciliation.ofx_parser import OfxError, parse_ofx
from app.schemas.reconciliation import (
    AmbiguityOut,
    BankEntry,
    BankIssue,
    CsvInterpretation,
    LedgerEntry,
    LedgerIssue,
    MatchOut,
    ReconciliationResponse,
    Summary,
)

MAX_CANDIDATES_SHOWN = 20

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


def _reconcile(
    ofx_data: bytes,
    csv_data: bytes,
    options: dict,
    window_days: int,
    ledger_sign: Literal["same", "inverted"],
) -> ReconciliationResponse:
    try:
        statement = parse_ofx(ofx_data)
    except OfxError as exc:
        raise AppError(422, exc.code, "OFX não pôde ser analisado.") from None
    try:
        ledger = parse_csv(csv_data, **options)
    except CsvError as exc:
        details = [ErrorDetail(field=name, code=exc.code) for name in exc.fields]
        raise AppError(
            422, exc.code, "CSV não pôde ser interpretado. Revise as opções.", details
        ) from None
    try:
        result = reconcile(
            statement.transactions, ledger.rows, window_days=window_days, ledger_sign=ledger_sign
        )
    except MatchingError as exc:
        raise AppError(422, exc.code, "Não foi possível conciliar os arquivos.") from None

    return ReconciliationResponse(
        rules_version=RULES_VERSION,
        summary=Summary(
            bank_transactions=len(statement.transactions),
            ledger_rows=len(ledger.rows),
            matches=len(result.matches),
            ambiguous=len(result.ambiguous),
            unmatched_bank=len(result.unmatched_bank),
            unmatched_ledger=len(result.unmatched_ledger),
            rejected_bank=len(
                {i.transaction for i in statement.issues if i.code.startswith("invalid")}
            ),
            rejected_ledger=len({i.line for i in ledger.issues}),
        ),
        interpretation=CsvInterpretation(
            delimiter=ledger.delimiter,
            decimal_format=ledger.decimal_format,
            date_format=ledger.date_format,
            ledger_sign=ledger_sign,
            window_days=window_days,
        ),
        bank=[BankEntry.model_validate(item) for item in statement.transactions],
        ledger=[LedgerEntry.model_validate(row) for row in ledger.rows],
        matches=[MatchOut.model_validate(match) for match in result.matches],
        ambiguous=[
            AmbiguityOut(
                side=item.side,
                item=item.item,
                candidates=list(item.candidates[:MAX_CANDIDATES_SHOWN]),
                candidate_count=len(item.candidates),
            )
            for item in result.ambiguous
        ],
        unmatched_bank=list(result.unmatched_bank),
        unmatched_ledger=list(result.unmatched_ledger),
        duplicate_bank=[list(group) for group in result.duplicate_bank],
        duplicate_ledger=[list(group) for group in result.duplicate_ledger],
        bank_issues=[BankIssue.model_validate(issue) for issue in statement.issues],
        ledger_issues=[LedgerIssue.model_validate(issue) for issue in ledger.issues],
    )


Column = Annotated[str | None, Form(max_length=100, description="Nome do cabeçalho no CSV")]


@router.post(
    "/ofx-csv",
    summary="Sugestões de conciliação entre extrato OFX/QFX e razão em CSV",
    **upload_contract("reconciliation"),
)
async def reconcile_ofx_csv(
    request: Request,
    ofx_file: Annotated[UploadFile, File(description="Extrato OFX ou QFX")],
    csv_file: Annotated[UploadFile, File(description="Razão, contas a pagar ou a receber")],
    date_column: Column = None,
    amount_column: Column = None,
    description_column: Column = None,
    document_column: Column = None,
    counterparty_column: Column = None,
    delimiter: Annotated[Literal[";", ",", "|", "tab"] | None, Form()] = None,
    decimal_format: Annotated[Literal["br", "en"] | None, Form()] = None,
    date_format: Annotated[Literal["iso", "dmy", "mdy"] | None, Form()] = None,
    encoding: Annotated[Literal["utf-8", "cp1252"], Form()] = "utf-8",
    window_days: Annotated[int, Form(ge=0, le=MAX_WINDOW_DAYS)] = DEFAULT_WINDOW_DAYS,
    ledger_sign: Annotated[Literal["same", "inverted"], Form()] = "same",
) -> ReconciliationResponse:
    max_bytes = request.app.state.settings.max_upload_bytes
    ofx = await read_upload(ofx_file, allowed_extensions=(".ofx", ".qfx"), max_bytes=max_bytes)
    ledger = await read_upload(csv_file, allowed_extensions=(".csv",), max_bytes=max_bytes)

    columns = {
        "date": date_column,
        "amount": amount_column,
        "description": description_column,
        "document": document_column,
        "counterparty": counterparty_column,
    }
    options = {
        "mapping": {name: header for name, header in columns.items() if header},
        "delimiter": "\t" if delimiter == "tab" else delimiter,
        "decimal_format": decimal_format,
        "date_format": date_format,
        "encoding": encoding,
    }
    return await run_in_threadpool(
        _reconcile, ofx.data, ledger.data, options, window_days, ledger_sign
    )
