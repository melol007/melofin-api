"""Rotas fiscais: só HTTP e montagem da resposta."""

from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.contracts import upload_contract
from app.core.errors import AppError
from app.core.uploads import UploadedFile, read_upload
from app.core.zip_safety import read_zip
from app.modules.fiscal.nfe_checks import RULES_VERSION, check_batch, check_document
from app.modules.fiscal.nfe_parser import NFeDocument, NFeParseError, parse_nfe
from app.schemas.fiscal import DocumentResult, FindingOut, Issue, NFeAnalysisResponse, Summary

MAX_ENTRIES_PER_DOCUMENT = 100  # evita respostas gigantes

router = APIRouter(prefix="/fiscal", tags=["fiscal"])


def _analyze(upload: UploadedFile) -> NFeAnalysisResponse:
    is_zip = upload.extension == ".zip"
    files = read_zip(upload.data, allowed_extensions=(".xml",)) if is_zip else [upload]

    results: list[DocumentResult] = []
    documents: list[NFeDocument] = []
    positions: list[int] = []  # índice no lote de cada documento lido
    issue_count = finding_count = 0

    for index, file in enumerate(files):
        try:
            document = parse_nfe(file.data)
        except NFeParseError as exc:
            if not is_zip:
                raise AppError(422, exc.code, "XML não pôde ser analisado.") from None
            results.append(
                DocumentResult(index=index, sha256=file.sha256, status="rejected",
                               error_code=exc.code)
            )
            continue

        findings = check_document(document)
        issue_count += len(document.issues)
        finding_count += len(findings)
        documents.append(document)
        positions.append(index)
        results.append(
            DocumentResult(
                index=index,
                sha256=file.sha256,
                status="parsed",
                model=document.model,
                series=document.series,
                number=document.number,
                masked_access_key=document.masked_access_key,
                issued_at=document.issued_at,
                environment=document.environment,
                has_protocol=document.has_protocol,
                item_count=len(document.items),
                invoice_total=document.totals.invoice,
                issues=[Issue.model_validate(i) for i in document.issues[:MAX_ENTRIES_PER_DOCUMENT]],
                findings=[
                    FindingOut.model_validate(f) for f in findings[:MAX_ENTRIES_PER_DOCUMENT]
                ],
                truncated=max(len(document.issues), len(findings)) > MAX_ENTRIES_PER_DOCUMENT,
            )
        )

    batch = [FindingOut.model_validate(f) for f in check_batch(documents)]
    for finding in batch:
        finding.documents = [positions[i] for i in finding.documents]

    return NFeAnalysisResponse(
        rules_version=RULES_VERSION,
        summary=Summary(
            received=len(files),
            parsed=len(documents),
            rejected=len(files) - len(documents),
            issues=issue_count,
            findings=finding_count + len(batch),
        ),
        documents=results,
        batch_findings=batch,
    )


@router.post(
    "/nfe/analyze",
    summary="Triagem de NF-e/NFC-e (um XML ou um ZIP de XMLs)",
    **upload_contract("nfe"),
)
async def analyze_nfe(
    request: Request,
    file: Annotated[UploadFile, File(description="XML 4.00 ou ZIP contendo apenas XMLs")],
) -> NFeAnalysisResponse:
    upload = await read_upload(
        file,
        allowed_extensions=(".xml", ".zip"),
        max_bytes=request.app.state.settings.max_upload_bytes,
    )
    # Parsing é CPU: fora do event loop.
    return await run_in_threadpool(_analyze, upload)
