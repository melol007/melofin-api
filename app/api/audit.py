"""Rota do Audit Lens: só HTTP e montagem da resposta."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.contracts import upload_contract
from app.core.errors import AppError, ErrorDetail
from app.core.uploads import UploadedFile, read_upload
from app.modules.audit.journal import (
    MAX_SAMPLE_SIZE,
    MIN_ROUND_MULTIPLE,
    RULES_VERSION,
    AuditParameters,
    analyze_journal,
)
from app.modules.reconciliation.csv_parser import CsvError, parse_csv
from app.schemas.audit import (
    BenfordOut,
    FindingOut,
    JournalAnalysisResponse,
    ParametersOut,
    RowIssueOut,
    SampleEntry,
)

MAX_FINDINGS = 500
MAX_LINES_PER_FINDING = 500

router = APIRouter(prefix="/audit", tags=["audit"])


def _analyze(
    upload: UploadedFile, options: dict, parameters: AuditParameters
) -> JournalAnalysisResponse:
    try:
        journal = parse_csv(upload.data, **options)
    except CsvError as exc:
        details = [ErrorDetail(field=name, code=exc.code) for name in exc.fields]
        raise AppError(
            422, exc.code, "CSV não pôde ser interpretado. Revise as opções.", details
        ) from None

    report = analyze_journal(journal.rows, parameters)
    rows = {row.line: row for row in journal.rows}
    return JournalAnalysisResponse(
        rules_version=RULES_VERSION,
        file_sha256=upload.sha256,
        rows_analyzed=len(journal.rows),
        rows_rejected=len({issue.line for issue in journal.issues}),
        total_absolute=report.total_absolute,
        delimiter=journal.delimiter,
        decimal_format=journal.decimal_format,
        date_format=journal.date_format,
        parameters=ParametersOut.model_validate(parameters),
        findings=[
            FindingOut(
                code=finding.code,
                lines=list(finding.lines[:MAX_LINES_PER_FINDING]),
                line_count=len(finding.lines),
                metric=finding.metric,
            )
            for finding in report.findings[:MAX_FINDINGS]
        ],
        finding_count=len(report.findings),
        not_evaluated=list(report.not_evaluated),
        benford=BenfordOut.model_validate(report.benford),
        sample=[SampleEntry.model_validate(rows[line]) for line in report.sample],
        row_issues=[RowIssueOut.model_validate(issue) for issue in journal.issues],
    )


Column = Annotated[str | None, Form(max_length=100, description="Nome do cabeçalho no CSV")]


@router.post(
    "/journal-anomalies",
    summary="Exceções e amostra reproduzível a partir de um CSV de lançamentos",
    **upload_contract("audit"),
)
async def journal_anomalies(
    request: Request,
    file: Annotated[UploadFile, File(description="CSV de lançamentos")],
    date_column: Column = None,
    amount_column: Column = None,
    description_column: Column = None,
    document_column: Column = None,
    counterparty_column: Column = None,
    account_column: Column = None,
    delimiter: Annotated[Literal[";", ",", "|", "tab"] | None, Form()] = None,
    decimal_format: Annotated[Literal["br", "en"] | None, Form()] = None,
    date_format: Annotated[Literal["iso", "dmy", "mdy"] | None, Form()] = None,
    encoding: Annotated[Literal["utf-8", "cp1252"], Form()] = "utf-8",
    seed: Annotated[int, Form(ge=0, le=2**32)] = 0,
    sample_size: Annotated[int, Form(ge=0, le=MAX_SAMPLE_SIZE)] = 25,
    outlier_threshold: Annotated[Decimal, Form(gt=0, le=1000)] = Decimal("3.5"),
    round_multiple: Annotated[Decimal, Form(ge=MIN_ROUND_MULTIPLE, le=10**12)] = Decimal("1000"),
    concentration_threshold: Annotated[Decimal, Form(gt=0, le=1)] = Decimal("0.20"),
) -> JournalAnalysisResponse:
    upload = await read_upload(
        file,
        allowed_extensions=(".csv",),
        max_bytes=request.app.state.settings.max_upload_bytes,
    )
    columns = {
        "date": date_column,
        "amount": amount_column,
        "description": description_column,
        "document": document_column,
        "counterparty": counterparty_column,
        "account": account_column,
    }
    options = {
        "mapping": {name: header for name, header in columns.items() if header},
        "delimiter": "\t" if delimiter == "tab" else delimiter,
        "decimal_format": decimal_format,
        "date_format": date_format,
        "encoding": encoding,
    }
    parameters = AuditParameters(
        seed=seed,
        sample_size=sample_size,
        outlier_threshold=outlier_threshold,
        round_multiple=round_multiple,
        concentration_threshold=concentration_threshold,
    )
    return await run_in_threadpool(_analyze, upload, options, parameters)
