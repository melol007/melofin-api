"""Raio-X da fatura: leitura, categorias, duplicidades e rota. Só dados fictícios."""

import io
import zlib
from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.modules.pf import statement, xray

URL = "/api/v1/pf/fatura"


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="test")))


def make_pdf(pages: list[list[str]]) -> bytes:
    """PDF mínimo com texto em Helvetica, uma linha por item."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        text = "BT /F1 9 Tf 40 800 Td 12 TL " + "".join(f"({line}) Tj T* " for line in lines)
        data = zlib.compress((text + "ET").encode("ascii"))
        number = len(objects) + 1
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                       b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (number + 1))
        objects.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data)
                       + data + b"\nendstream")
        kids.append(b"%d 0 R" % number)
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(kids))
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for index, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % index + body + b"\nendobj\n")
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    out.write(b"".join(b"%010d 00000 n \n" % offset for offset in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1))
    out.write(b"startxref\n%d\n%%%%EOF" % start)
    return out.getvalue()


def ofx(*transactions: str, currency: str = "BRL") -> bytes:
    body = "".join(
        f"<STMTTRN><TRNTYPE>OTHER<DTPOSTED>{when}<TRNAMT>{amount}<FITID>{fit}<MEMO>{memo}</STMTTRN>"
        for when, amount, fit, memo in (t.split("|") for t in transactions)
    )
    return (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\n"
        "CHARSET:1252\nCOMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n"
        "<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS>"
        f"<CURDEF>{currency}<BANKTRANLIST>{body}</BANKTRANLIST>"
        "</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>"
    ).encode()


def post(client, *files, **data):
    return client.post(URL, files=[("files", item) for item in files], data=data)


def csv(*lines: str, name: str = "f.csv") -> tuple[str, bytes]:
    return name, "\n".join(["data;descricao;valor", *lines]).encode()


@pytest.mark.parametrize(
    ("text", "category", "confidence"),
    [
        ("NETFLIX.COM", "assinaturas", "high"),
        ("SUPERMERCADO BOM PRECO", "alimentacao", "medium"),
        ("UBER *TRIP", "transporte", "high"),
        ("ANUIDADE DIFERENCIADA", "tarifas", "medium"),
        ("BARBEARIA DO JOAO", "outros", "low"),
        ("POSTO E RESTAURANTE", "alimentacao", "low"),
        ("Atacado Esperança 12", "alimentacao", "high"),
        ("99 Food *Pedido", "alimentacao", "high"),
        ("99 *Corrida", "transporte", "high"),
        ("PG *Dia 0231", "alimentacao", "high"),
        ("Amazon Prime", "assinaturas", "high"),
        ("Azul Seguros", "seguros", "high"),
        ("Azul Linhas Aereas", "transporte", "high"),
        ("Drogaria São Paulo", "saude", "high"),
        ("Magazine Luiza", "compras", "high"),
        ("C&A Modas", "compras", "high"),
        ("BOM DIA BAZAR", "outros", "low"),
        ("LOJA 99", "compras", "medium"),
    ],
)
def test_categories_are_explained_by_a_term(text, category, confidence):
    found, level, rule = xray.categorize(xray.normalize(text))
    assert (found, level) == (category, confidence)
    assert (rule is None) == (category == "outros")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("LOJA X - PARCELA 2/10", (2, 10, "LOJA X")),
        ("LOJA X PARC 03 DE 12", (3, 12, "LOJA X")),
        ("LOJA X 1/3", (1, 3, "LOJA X")),
        ("LOJA X 11/03", None),
        ("LOJA 24/7 CENTRO", None),
        ("LOJA X 1/1", None),
    ],
)
def test_installments(text, expected):
    assert xray.installment(text) == expected


def test_payments_and_refunds_are_separated_from_spending(client):
    body = post(client, csv(
        "10/11/2026;Loja Ficticia;200,00",
        "12/11/2026;Estorno Loja Ficticia;-50,00",
        "20/11/2026;Pagamento de fatura;-500,00",
    ), monthly_budget="100", declared_total="150.00").json()
    summary = body["summary"]
    assert (summary["purchases"], summary["refunds"], summary["net_spending"]) == (
        "200.00", "50.00", "150.00")
    assert (summary["payments"], summary["difference_to_declared"]) == ("500.00", "0.00")
    assert body["budget"][0]["used_percent"] == "150.00"
    assert body["budget"][0]["exceeded"] is True


def test_mixed_signs_without_evidence_are_not_guessed(client):
    files = csv("13/11/2026;Loja;-200,00", "14/11/2026;Loja;50,00")
    response = post(client, files)
    assert (response.status_code, response.json()["error"]["code"]) == (
        422, "purchase_sign_required")
    body = post(client, files, purchase_sign="negative").json()
    assert body["summary"]["net_spending"] == "150.00"


def test_possible_duplicates_stay_in_the_total(client):
    line = "25/11/2026;Padaria Ficticia;8,00"
    body = post(client, csv(line, line)).json()
    assert [e["duplicate_status"] for e in body["entries"]] == [None, "possible"]
    assert body["summary"]["net_spending"] == "16.00"


def test_same_fitid_across_files_is_counted_once(client):
    first = ofx("20261105|-10.00|A1|PADARIA")
    second = ofx("20261105|-10.00|A1|PADARIA", "20261106|-5.00|A2|PADARIA")
    body = post(client, ("a.ofx", first), ("b.ofx", second), ("c.ofx", first)).json()
    assert [f["status"] for f in body["files"]] == ["read", "read", "duplicate_file"]
    assert [e["duplicate_status"] for e in body["entries"]] == [None, "confirmed", None]
    assert body["summary"]["net_spending"] == "15.00"


def test_recurrence_installments_and_atypical(client):
    lines = [f"05/{month:02d}/2026;NETFLIX.COM;39,90" for month in (9, 10, 11)]
    lines += [f"1{i}/11/2026;Mercado {i};50,00" for i in range(6)]
    lines += ["20/11/2026;Loja Ficticia Parcela 2/5;900,00"]
    body = post(client, csv(*lines)).json()
    assert body["recurring"][0]["merchant"] == "NETFLIX.COM"
    assert body["recurring"][0]["confidence"] == "high"
    assert body["summary"]["future_installments"] == "2700.00"
    assert body["atypical"] == [9]
    assert [m["name"] for m in body["by_month"]] == ["2026-09", "2026-10", "2026-11"]


def test_pdf_is_read_with_year_taken_from_the_closing_date(client):
    pdf = make_pdf([["FATURA FICTICIA", "28/12 SUPERMERCADO FICTICIO 1.234,56",
                     "05 JAN UBER TRIP R$ 20,00", "06/01 PAGAMENTO RECEBIDO -100,00",
                     "07/01 linha sem valor"]])
    body = post(client, ("f.pdf", pdf), statement_date="2027-01-10").json()
    assert [e["date"] for e in body["entries"]] == ["2026-12-28", "2027-01-05", "2027-01-06"]
    assert [e["amount"] for e in body["entries"]] == ["1234.56", "20.00", "-100.00"]
    assert body["summary"]["net_spending"] == "1254.56"
    assert [i["code"] for i in body["issues"]] == ["unrecognized_line"]


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (make_pdf([["28/12 LOJA 1,00"]]), 422, "statement_date_required"),
        (make_pdf([[]]), 422, "pdf_without_text"),
        (make_pdf([["SEM LANCAMENTOS"]]), 422, "no_entries"),
        (make_pdf([[]] * 31), 422, "pdf_too_many_pages"),
        (b"%PDF-1.4 quebrado", 422, "pdf_invalid"),
        (b"nao sou pdf", 415, "content_mismatch"),
    ],
)
def test_pdf_errors(client, content, status, code):
    response = post(client, ("f.pdf", content))
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


def test_encrypted_pdf_is_refused(client):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["x"]]))))
    writer.encrypt("senha-ficticia", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    response = post(client, ("f.pdf", out.getvalue()))
    assert response.json()["error"]["code"] == "pdf_encrypted"


def test_slow_pdf_is_killed(monkeypatch):
    monkeypatch.setattr(statement, "PDF_TIMEOUT_SECONDS", 0.001)
    with pytest.raises(statement.StatementError, match="pdf_timeout"):
        statement.extract_pdf_pages(make_pdf([["x"]]))


def test_statement_with_transactions_header_closes_on_the_exact_total():
    summary = """RESUMO DA FATURA ATUAL
07 DEZ Alternativas de pagamento R$ 500,00
10 DEZ Parcele a sua fatura 12x R$ 180,00
14 JAN Próximas faturas R$ 183,33
01/12 Limites disponíveis 9.000,00"""
    transactions = """TRANSAÇÕES DE 07 NOV A 07 DEZ                 VALORES EM R$
FULANO DE TAL                                  R$ 1.580,65
14 NOV    •••• 1234 Loja Ficticia - Parcela 4/6          R$ 183,33
20 NOV    •••• 1234 Mercado Ficticio                     R$ 1.000,00
25 NOV    •••• 1234 Uber Ficticio - NuPay                R$ 407,58
26 NOV    Estorno de Uber Ficticio - NuPay               −R$ 10,26
Pagamentos e Financiamentos                              -R$ 1.766,99
05 DEZ    99 FOOD LTDA                                   R$ 30,85
07 DEZ    Pagamento em 07 DEZ                            −R$ 1.797,84
07 DEZ    Pagamento recebido                             -R$ 1.797,84"""
    parsed = statement.parse_pdf_lines([summary, transactions], date(2026, 12, 14), None)
    amounts = [entry.amount for entry in parsed.entries]
    assert amounts == [D("183.33"), D("1000.00"), D("407.58"), D("-10.26"), D("30.85")]
    assert sum(amounts) == D("1611.50")
    assert parsed.entries[0].description == "Loja Ficticia - Parcela 4/6"
    assert parsed.issues == ()


def test_typographic_minus_is_negative_without_the_header():
    parsed = statement.parse_pdf_lines(
        ["05/12 ESTORNO LOJA −R$ 10,00"], date(2026, 12, 14), None
    )
    assert [entry.amount for entry in parsed.entries] == [D("-10.00")]


def test_invalid_date_in_pdf_is_reported():
    parsed = statement.parse_pdf_lines(["31/02 LOJA 1,00"], date(2026, 3, 1), None)
    assert (parsed.entries, parsed.issues) == ((), ((1, "invalid_date"),))


@pytest.mark.parametrize(
    ("files", "code"),
    [
        ((("a.ofx", ofx("20261105|-1.00|A|X", currency="USD")),), "unsupported_currency"),
        ((("a.csv", b"data;valor\n13/11/2026;1,00"),), "mapping_required"),
        ((("a.csv", b"data;descricao;valor\n13/11/2026;X;abc"),), "no_valid_rows"),
    ],
)
def test_file_errors_do_not_echo_content(client, files, code):
    response = post(client, *files)
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


def test_amounts_stay_decimal():
    raw = statement.RawEntry(1, date(2026, 11, 1), D("0.10"), "X")
    entries = xray.build_entries([[raw, raw, raw]])
    assert sum(e.amount for e in entries) == D("0.30")
