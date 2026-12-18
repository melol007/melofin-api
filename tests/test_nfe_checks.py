"""Conferências aritméticas e de duplicidade, com XML sintético."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

import pytest

from app.modules.fiscal.nfe_checks import check_batch, check_document
from app.modules.fiscal.nfe_parser import parse_nfe
from tests.test_nfe_parser import KEY, nfe_xml


def parse(xml: str):
    return parse_nfe(xml.encode())


def test_consistent_document_has_no_findings():
    document = parse(nfe_xml(values=("0.10", "0.20"), total="0.30"))
    assert check_document(document) == []


def test_total_mismatch_is_reported_to_the_cent():
    findings = check_document(parse(nfe_xml(values=("0.10", "0.20"), total="0.31")))
    products = next(f for f in findings if f.path == "total/ICMSTot/vProd")
    assert (products.expected, products.found) == (Decimal("0.30"), Decimal("0.31"))
    assert products.severity == "human_review_required"


@pytest.mark.parametrize(("gross", "flagged"), [("10.01", False), ("10.02", True)])
def test_item_tolerance(gross, flagged):
    xml = nfe_xml().replace("<vProd>10.00</vProd><indTot>", f"<vProd>{gross}</vProd><indTot>")
    codes = [f.code for f in check_document(parse(xml))]
    assert ("item_amount_mismatch" in codes) is flagged


def test_item_outside_total_is_not_summed():
    xml = nfe_xml(values=("10.00", "5.00"), total="10.00")
    head, tail = xml.rsplit("<indTot>1</indTot>", 1)
    assert check_document(parse(f"{head}<indTot>0</indTot>{tail}")) == []


def test_unreadable_item_value_does_not_create_false_mismatch():
    xml = nfe_xml().replace("<vProd>10.00</vProd><indTot>", "<vProd>x</vProd><indTot>")
    assert check_document(parse(xml)) == []


def test_duplicated_item_number():
    xml = nfe_xml(values=("5.00", "5.00")).replace('nItem="2"', 'nItem="1"')
    assert [f.code for f in check_document(parse(xml))] == ["duplicated_item_number"]


def test_batch_duplicates_without_exposing_identifiers():
    original = parse(nfe_xml())
    other_key = parse(nfe_xml().replace(KEY, "2" * 44))

    same_key = check_batch([original, original])
    assert [(f.code, f.documents) for f in same_key] == [("duplicated_access_key", (0, 1))]

    same_number = check_batch([original, other_key])
    assert [f.code for f in same_number] == ["duplicated_document_number"]
    assert KEY not in repr(same_key + same_number)

    next_number = parse(nfe_xml().replace("<nNF>123</nNF>", "<nNF>124</nNF>").replace(KEY, "3" * 44))
    assert check_batch([original, next_number]) == []


@pytest.mark.parametrize("value", ["999999999999999", "999999999999999.9999999999"])
def test_huge_quantity_and_price_are_compared_exactly(value):
    xml = nfe_xml().replace("<qCom>1.0000</qCom><vUnCom>10.00</vUnCom>",
                            f"<qCom>{value}</qCom><vUnCom>{value}</vUnCom>")
    finding = next(f for f in check_document(parse(xml)) if f.code == "item_amount_mismatch")
    with localcontext(prec=60):
        assert finding.expected == (Decimal(value) * Decimal(value)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
