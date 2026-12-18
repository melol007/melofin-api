"""Three-way match e a extração que o alimenta, com dados sintéticos."""

from datetime import date
from decimal import Decimal

import pytest

from app.modules.ap.three_way import ThreeWayError, three_way_match
from app.modules.fiscal.nfe_parser import parse_nfe
from app.modules.reconciliation.csv_parser import CsvRow, parse_csv
from app.modules.reconciliation.ofx_parser import OfxTransaction
from tests.test_nfe_parser import ISSUER, nfe_xml

DUE = date(2026, 12, 11)
NAME = "Fornecedor Sintético Ltda"


def invoice(
    total="100.00", installments=((DUE, "100.00"),), number="123", environment="1", purpose="1"
):
    xml = nfe_xml(values=(total,), total=total)
    xml = xml.replace("<tpAmb>2</tpAmb>", f"<tpAmb>{environment}</tpAmb>")
    xml = xml.replace("</mod>", f"</mod><finNFe>{purpose}</finNFe>")
    xml = xml.replace("</CNPJ>", f"</CNPJ><xNome>{NAME}</xNome>", 1)
    xml = xml.replace("<nNF>123</nNF>", f"<nNF>{number}</nNF>")
    dups = "".join(f"<dup><dVenc>{d}</dVenc><vDup>{v}</vDup></dup>" for d, v in installments)
    return parse_nfe(xml.replace("</infNFe>", f"<cobr>{dups}</cobr></infNFe>").encode())


def payable(line=2, amount="100.00", due=DUE, document="NF 123", tax_id=ISSUER, **texts):
    return CsvRow(
        line, date(2026, 12, 1), Decimal(amount), document=document,
        due_date=due, tax_id=tax_id, **texts,
    )  # fmt: skip


def payment(position=1, amount="-100.00", day=DUE, memo=None):
    return OfxTransaction(position, 0, day, Decimal(amount), "BRL", "DEBIT", memo=memo)


def checks(result):
    return (result.supplier, result.document, result.amount, result.due_date, result.settlement)


def test_extraction_of_supplier_installments_and_csv_columns():
    document = invoice()
    assert document.issuer_name == NAME and NAME not in repr(document)
    assert [(i.due_date, i.amount) for i in document.installments] == [(DUE, Decimal("100.00"))]

    content = f"data;valor;vencimento;cnpj\n31/01/2026;1,00;a vista;{ISSUER}\n".encode()
    row = parse_csv(content).rows[0]
    assert (row.due_date, row.invalid_due_date, row.tax_id) == (None, True, ISSUER)
    assert ISSUER not in repr(row)


def test_all_three_sources_agree():
    result = three_way_match([invoice()], [payable()], [payment()])
    assert checks(result.invoices[0]) == ("ok", "ok", "ok", "ok", "paid")
    assert result.invoices[0].payments == (1,)
    assert result.unmatched_payments == result.payables_without_invoice == ()


def test_each_divergence_is_reported():
    row = payable(amount="99.99", due=date(2026, 12, 12), tax_id="11111111111111")
    result = three_way_match([invoice()], [row], [])
    found = result.invoices[0]
    assert checks(found) == ("divergent", "ok", "divergent", "divergent", "not_found")
    assert found.amount_difference == Decimal("-0.01")


@pytest.mark.parametrize(("name", "expected"), [(NAME.upper(), "ok"), ("Outro", "unverified")])
def test_supplier_by_name_is_never_a_definitive_divergence(name, expected):
    result = three_way_match([invoice()], [payable(tax_id=None, counterparty=name)])
    assert result.invoices[0].supplier == expected


def test_installments_and_partial_payment():
    dues = (date(2026, 12, 10), date(2027, 1, 10))
    document = invoice(installments=tuple((d, "50.00") for d in dues))
    rows = [payable(2 + n, "50.00", d, f"123/{n + 1}") for n, d in enumerate(dues)]
    result = three_way_match([document], rows, [payment(amount="-50.00", day=dues[0])])
    found = result.invoices[0]
    assert (found.amount, found.due_date, found.settlement) == ("ok", "ok", "partial")
    assert [p.settlement for p in result.payables] == ["paid", "not_found"]


def test_without_csv_the_installments_are_settled():
    result = three_way_match([invoice()], None, [payment()])
    assert checks(result.invoices[0]) == (
        "not_checked", "not_checked", "not_checked", "not_checked", "paid",
    )  # fmt: skip
    assert result.payables == () and result.invoices[0].payable_lines == ()


def test_without_statement_or_invoices():
    assert three_way_match([invoice()], [payable()]).invoices[0].settlement == "not_checked"
    result = three_way_match(None, [payable()], [payment()])
    assert (result.invoices, result.payables_without_invoice) == ((), ())
    assert result.payables[0].settlement == "paid"


def test_duplicates_and_orphans():
    rows = [payable(2), payable(3), payable(4, document="NF 999")]
    result = three_way_match([invoice(), invoice()], rows)
    assert result.invoices[1].duplicate_of == 1
    assert result.invoices[1].amount == "not_checked"
    assert result.duplicate_payables == ((2, 3),)
    assert result.payables_without_invoice == (4,)


def test_missing_payable_and_unrelated_payment():
    result = three_way_match([invoice()], [], [payment(amount="-7.00")])
    assert result.invoices[0].document == "not_found"
    assert result.unmatched_payments == (1,)


def test_payable_that_fits_two_invoices_is_not_assigned():
    other = parse_nfe(nfe_xml().replace(ISSUER, "8" * 14).replace("1" * 44, "2" * 44).encode())
    result = three_way_match([invoice(), other], [payable(tax_id=None)])
    assert result.ambiguous_payables == (2,)
    assert [i.document for i in result.invoices] == ["unverified", "unverified"]


def test_one_source_is_not_enough():
    with pytest.raises(ThreeWayError, match="at_least_two_sources_required"):
        three_way_match([invoice()])


@pytest.mark.parametrize("sign", ["", "-"], ids=["positive-ledger", "negative-ledger"])
def test_reversal_is_subtracted_in_either_sign_convention(sign):
    credit = "30.00" if sign else "-30.00"
    rows = [payable(2, f"{sign}100.00"), payable(3, credit)]
    result = three_way_match([invoice("70.00", ((DUE, "70.00"),))], rows,
                             [payment(amount="-70.00")])
    found = result.invoices[0]
    assert (found.amount, found.amount_difference) == ("ok", Decimal("0.00"))
    assert (found.due_date, found.settlement) == ("ok", "paid")
    assert result.credit_lines == (3,)
    assert [p.settlement for p in result.payables] == ["paid", "not_checked"]
    assert result.duplicate_payables == ()


def test_full_reversal_is_neither_a_duplicate_nor_a_payment_due():
    rows = [payable(2), payable(3, "-100.00")]
    result = three_way_match([invoice()], rows, [])
    found = result.invoices[0]
    assert (found.amount, found.amount_difference) == ("divergent", Decimal("-100.00"))
    assert found.settlement == "not_checked"
    assert result.duplicate_payables == ()


def test_reversal_that_fits_two_titles_is_not_netted():
    rows = [payable(2, "50.00"), payable(3, "50.00"), payable(4, "-10.00")]
    result = three_way_match(None, rows, [payment(amount="-40.00")])
    assert result.credit_lines == (4,)
    assert [p.settlement for p in result.payables] == ["not_found", "not_found", "not_checked"]


def test_homologation_note_never_confirms_a_document():
    found = three_way_match([invoice(environment="2")], [payable()]).invoices[0]
    assert (found.document, found.notices) == ("unverified", ("homologation_environment",))


@pytest.mark.parametrize("purpose", ["3", "4", "5", "6"])
def test_note_that_is_not_a_purchase_is_not_matched(purpose):
    result = three_way_match([invoice(purpose=purpose)], [payable()], [payment()])
    found = result.invoices[0]
    assert found.notices == ("not_a_purchase",)
    assert checks(found) == ("not_checked",) * 5
    assert result.payables_without_invoice == (2,)


def test_complementary_note_is_still_a_purchase():
    found = three_way_match([invoice(purpose="2")], [payable()]).invoices[0]
    assert (found.document, found.notices) == ("ok", ())


def test_foreign_currency_statement_does_not_settle_an_nfe():
    foreign = OfxTransaction(1, 0, DUE, Decimal("-100.00"), "USD", "DEBIT")
    with pytest.raises(ThreeWayError, match="currency_mismatch"):
        three_way_match([invoice()], None, [foreign])
