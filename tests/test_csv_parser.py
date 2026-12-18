"""Leitura de CSV com dados sintéticos."""

from datetime import date
from decimal import Decimal

import pytest

from app.modules.reconciliation.csv_parser import MAX_ROWS, CsvError, RowIssue, parse_csv


def csv_bytes(*lines: str, encoding: str = "utf-8") -> bytes:
    return "\r\n".join(lines).encode(encoding)


def error(data: bytes, **options) -> CsvError:
    with pytest.raises(CsvError) as caught:
        parse_csv(data, **options)
    return caught.value


def test_brazilian_export_keeps_every_cent_and_sign():
    result = parse_csv(
        csv_bytes(
            "Data;Histórico;Valor;Fornecedor",
            "31/01/2026;Fictício A;1.234,56;Empresa X",
            "01/02/2026;Fictício B;-0,10;",
            "02/02/2026;Fictício C;(0,20);Empresa Y",
            "03/02/2026;Fictício D;R$ 999.999.999.999,99-;Empresa Z",
        )
    )
    assert [row.amount for row in result.rows] == [
        Decimal("1234.56"), Decimal("-0.10"), Decimal("-0.20"), Decimal("-999999999999.99")
    ]
    assert result.rows[0].date == date(2026, 1, 31)
    assert (result.delimiter, result.decimal_format, result.date_format) == (";", "br", "dmy")
    assert result.rows[1].counterparty is None
    assert "Empresa" not in repr(result.rows)


def test_english_numbers_iso_dates_and_quoted_delimiter():
    result = parse_csv(csv_bytes("date,amount,memo", '2026-03-04,"1,234.50","a, b"'))
    assert result.rows[0].amount == Decimal("1234.50")
    assert (result.rows[0].description, result.decimal_format) == ("a, b", "en")


@pytest.mark.parametrize(
    ("lines", "code"),
    [
        (("data;valor", "01/02/2026;1,00"), "ambiguous_date_format"),
        (("data;valor", "31/01/2026;1,00", "01/31/2026;1,00"), "inconsistent_date_format"),
        (("data;valor", "31/01/2026;1.234"), "ambiguous_decimal_format"),
        (("data;valor", "31/01/2026;1,50", "31/01/2026;1.50"), "inconsistent_decimal_format"),
    ],
    ids=["date", "mixed-dates", "number", "mixed-numbers"],
)
def test_ambiguity_is_never_guessed(lines, code):
    assert error(csv_bytes(*lines)).code == code


def test_ambiguity_is_solved_by_explicit_options():
    data = csv_bytes("data;valor", "01/02/2026;1.234")
    brazilian = parse_csv(data, date_format="dmy", decimal_format="br").rows[0]
    assert (brazilian.date, brazilian.amount) == (date(2026, 2, 1), Decimal("1234"))
    assert parse_csv(data, date_format="mdy", decimal_format="br").rows[0].date == date(2026, 1, 2)


def test_ambiguous_headers_require_mapping():
    data = csv_bytes("data;valor;montante", "2026-01-01;1,00;2,00")
    assert error(data).fields == ("amount",)
    assert parse_csv(data, mapping={"amount": "Montante"}).rows[0].amount == Decimal("2.00")


def test_unknown_headers_require_mapping():
    data = csv_bytes("quando;quanto", "2026-01-01;1,00")
    assert error(data).fields == ("date", "amount")
    mapped = parse_csv(data, mapping={"date": "quando", "amount": "quanto"})
    assert mapped.rows[0].amount == Decimal("1.00")


def test_bad_rows_are_reported_by_line_and_skipped():
    result = parse_csv(
        csv_bytes(
            "data;valor",
            "31/01/2026;1,00",
            "",
            "30/02/2026;1,00",
            "31/01/2026;abc",
            "31/01/2026",
            "31/01/2026;1,005",
        )
    )
    assert len(result.rows) == 1
    assert result.issues == (
        RowIssue(4, "invalid_date"),
        RowIssue(5, "invalid_amount"),
        RowIssue(6, "column_count_mismatch"),
        RowIssue(7, "invalid_amount"),
    )


def test_encoding_must_be_declared_when_not_utf8():
    data = csv_bytes("Data;Descrição;Valor", "31/01/2026;ação;1,00", encoding="cp1252")
    assert error(data).code == "invalid_encoding"
    assert parse_csv(data, encoding="cp1252").rows[0].description == "ação"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (csv_bytes("data;valor"), "no_data_rows"),
        (csv_bytes("data;valor", '31/01/2026;"1,00'), "malformed_csv"),
        (csv_bytes("data;Data;valor", "a;b;c"), "duplicated_header"),
        (csv_bytes("valor", "1,00"), "delimiter_required"),
        (csv_bytes("data;valor", *["2026-01-01;1,00"] * (MAX_ROWS + 1)), "too_many_rows"),
    ],
    ids=["empty", "quote", "header", "delimiter", "rows"],
)
def test_structural_errors(data, code):
    assert error(data).code == code


@pytest.mark.parametrize("delimiter", [None, ";"], ids=["detected", "informed"])
def test_cr_only_line_breaks_are_read(delimiter):
    result = parse_csv(b"data;valor\r14/03/2026;1,00\r15/03/2026;2,00\r", delimiter=delimiter)
    assert [row.amount for row in result.rows] == [Decimal("1.00"), Decimal("2.00")]


@pytest.mark.parametrize("delimiter", [None, ";"], ids=["detected", "informed"])
def test_oversized_header_is_malformed(delimiter):
    data = b"data;valor;" + b"x" * 200_000 + b"\n14/03/2026;1,00;y"
    assert error(data, delimiter=delimiter).code == "malformed_csv"


def test_file_without_any_readable_row_is_an_error():
    failure = error(csv_bytes("data;valor", "14-03-2026;1,00", "15-03-2026;x"))
    assert (failure.code, failure.fields) == ("no_valid_rows", ("amount", "date"))
