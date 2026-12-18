"""Conferências internas de triagem sobre documentos já lidos.

Não reproduzem as regras de rejeição da SEFAZ (fórmulas e tolerâncias do MOC ainda não foram
conferidas), por isso todo achado exige revisão humana. Limitações conhecidas: a composição
do vNF não é verificada e itens de serviço (ISSQN) podem gerar falso positivo nas somas.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from app.modules.fiscal.nfe_parser import NFeDocument

# Aumente ao mudar critérios, limiares ou heurísticas: a resposta informa a versão usada.
RULES_VERSION = "2026.12.18-1"
CENT = Decimal("0.01")
ITEM_TOLERANCE = CENT  # critério interno, para absorver arredondamento
# qCom e vUnCom têm até 25 dígitos cada; o contexto padrão (28) não comporta o produto.
_PRODUCT_PRECISION = 60


@dataclass(frozen=True)
class Finding:
    code: Literal[
        "item_amount_mismatch",
        "total_mismatch",
        "duplicated_item_number",
        "duplicated_access_key",
        "duplicated_document_number",
    ]
    path: str
    expected: Decimal | None = None
    found: Decimal | None = None
    documents: tuple[int, ...] = ()  # posições (base 0) no lote
    severity: Literal["human_review_required"] = "human_review_required"


# campo em total/ICMSTot -> (atributo dos totais, atributo do item, tag do item)
_TOTALS = {
    "vProd": ("products", "gross", "vProd"),
    "vDesc": ("discount", "discount", "vDesc"),
    "vFrete": ("freight", "freight", "vFrete"),
    "vSeg": ("insurance", "insurance", "vSeg"),
    "vOutro": ("other", "other", "vOutro"),
}


def check_document(document: NFeDocument) -> list[Finding]:
    findings: list[Finding] = []
    seen_numbers: set[str] = set()

    for position, item in enumerate(document.items, start=1):
        if item.number is not None:
            if item.number in seen_numbers:
                findings.append(Finding("duplicated_item_number", f"det[{position}]/@nItem"))
            seen_numbers.add(item.number)

        if None in (item.quantity, item.unit_price, item.gross):
            continue  # o parser já registrou o problema no campo
        with localcontext(prec=_PRODUCT_PRECISION):
            expected = (item.quantity * item.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
            mismatch = abs(expected - item.gross) > ITEM_TOLERANCE
        if mismatch:
            path = f"det[{position}]/prod/vProd"
            findings.append(Finding("item_amount_mismatch", path, expected, item.gross))

    for tag, (total_name, item_name, item_tag) in _TOTALS.items():
        declared = getattr(document.totals, total_name)
        # Com item ilegível, a soma seria parcial e geraria uma divergência falsa.
        unreadable = any(issue.path.endswith(f"/prod/{item_tag}") for issue in document.issues)
        if declared is None or unreadable or not document.items:
            continue
        summed = sum(
            (
                getattr(item, item_name) or Decimal(0)
                for item in document.items
                if item.in_total or tag != "vProd"
            ),
            Decimal(0),
        )
        if summed != declared:
            path = f"total/ICMSTot/{tag}"
            findings.append(Finding("total_mismatch", path, summed, declared))

    return findings


def check_batch(documents: Sequence[NFeDocument]) -> list[Finding]:
    """Duplicidades entre documentos. Os achados não expõem CNPJ nem chave."""
    keys: dict[str, list[int]] = {}
    numbers: dict[tuple[str, ...], list[int]] = {}

    for index, document in enumerate(documents):
        if document.access_key:
            keys.setdefault(document.access_key, []).append(index)
        identity = (
            document.issuer_id,
            document.model,
            document.series,
            document.number,
            document.environment,
        )
        if all(identity):
            numbers.setdefault(identity, []).append(index)

    findings = [
        Finding("duplicated_access_key", "infNFe/@Id", documents=tuple(indexes))
        for indexes in keys.values()
        if len(indexes) > 1
    ]
    for indexes in numbers.values():
        # Mesma chave repetida já foi apontada acima.
        if len({documents[i].access_key for i in indexes}) > 1:
            findings.append(
                Finding("duplicated_document_number", "ide/nNF", documents=tuple(indexes))
            )
    return findings
