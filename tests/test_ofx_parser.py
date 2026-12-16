"""Leitura de OFX com extratos sintéticos."""

import time
from datetime import date
from decimal import Decimal

import pytest

from app.modules.reconciliation.ofx_parser import OfxError, OfxIssue, parse_ofx

HEADER = (
    "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\nENCODING:USASCII\r\n"
    "CHARSET:1252\r\nCOMPRESSION:NONE\r\nOLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n"
)


def trn(amount="-10.50", day="20260131", fitid="A1", extra="") -> str:
    return (
        f"<STMTTRN>\n<TRNTYPE>DEBIT\n<DTPOSTED>{day}\n<TRNAMT>{amount}\n"
        f"<FITID>{fitid}\n{extra}</STMTTRN>\n"
    )


def ofx(*transactions: str, header: str = HEADER) -> bytes:
    body = (
        "<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL\n"
        "<BANKACCTFROM><ACCTID>000123456</BANKACCTFROM>\n"
        f"<BANKTRANLIST>\n{''.join(transactions)}</BANKTRANLIST>\n"
        "</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
    )
    return (header + body).encode("cp1252")


def error_code(data: bytes) -> str:
    with pytest.raises(OfxError) as caught:
        parse_ofx(data)
    return caught.value.code


def test_sgml_statement_with_cp1252_text_and_timezone():
    result = parse_ofx(
        ofx(
            trn(day="20260131120000[-3:BRT]", extra="<MEMO>Pagamento fictício &amp; cia\n"),
            trn(amount="1234,56", fitid="A2"),
        )
    )
    first, second = result.transactions
    assert (first.date, first.amount) == (date(2026, 1, 31), Decimal("-10.50"))
    assert (first.currency, first.kind, first.memo) == (
        "BRL", "DEBIT", "Pagamento fictício & cia"
    )
    assert second.amount == Decimal("1234.56")
    assert result.issues == ()
    assert "fictício" not in repr(result)
    assert "000123456" not in repr(result)


def test_tags_out_of_order_and_empty_leaf():
    shuffled = (
        "<STMTTRN><MEMO>\n<FITID>B1\n<TRNAMT>5.00\n<NAME>Empresa X\n"
        "<DTPOSTED>20260201\n</STMTTRN>\n"
    )
    item = parse_ofx(ofx(shuffled)).transactions[0]
    assert (item.fit_id, item.amount, item.name, item.memo) == (
        "B1", Decimal("5.00"), "Empresa X", None
    )


def test_xml_version_2():
    header = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<?OFX OFXHEADER="200" VERSION="220" '
        'SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
    )
    body = ofx("<STMTTRN><DTPOSTED>20260201</DTPOSTED><TRNAMT>1.00</TRNAMT>"
               "<FITID>C1</FITID></STMTTRN>", header="").decode("cp1252")
    body = body.replace("<CURDEF>BRL\n", "<CURDEF>BRL</CURDEF>").replace(
        "<ACCTID>000123456", "<ACCTID>000123456</ACCTID>"
    )
    assert parse_ofx((header + body).encode()).transactions[0].amount == Decimal("1.00")


def test_row_problems_are_reported_by_position():
    result = parse_ofx(
        ofx(
            trn(fitid="X"),
            trn(fitid="X"),
            trn(fitid=""),
            trn(day="20261350", fitid="Y"),
            trn(amount="1.234,56", fitid="Z"),
        )
    )
    assert [t.position for t in result.transactions] == [1, 2, 3]
    assert result.issues == (
        OfxIssue(2, "duplicated_fitid"),
        OfxIssue(3, "missing_fitid"),
        OfxIssue(4, "invalid_date"),
        OfxIssue(5, "invalid_amount"),
    )


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"texto qualquer", "invalid_header"),
        (ofx(trn(), header="CABECALHO:1\n"), "invalid_header"),
        (ofx(trn()).replace(b"CHARSET:1252", b"CHARSET:XPTO"), "invalid_header"),
        (ofx(trn(), header='<!DOCTYPE x [<!ENTITY a "b">]>' + HEADER), "dtd_forbidden"),
        (ofx(trn(extra="<MEMO><![CDATA[x]]>\n")), "unsupported_cdata"),
        (ofx(trn()).replace(b"</STMTRS>", b""), "malformed_ofx"),
        (ofx(trn()).replace(b"STMTRS>", b"OUTRA>"), "no_statement"),
    ],
    ids=["text", "header", "charset", "dtd", "cdata", "unclosed", "no-statement"],
)
def test_fatal_errors(data, code):
    assert error_code(data) == code


def test_invalid_header_with_huge_whitespace_fails_fast():
    data = b"x" + b" " * 3_000_000 + b"\n<OFX></OFX>"
    started = time.perf_counter()
    assert error_code(data) == "invalid_header"
    assert time.perf_counter() - started < 2
