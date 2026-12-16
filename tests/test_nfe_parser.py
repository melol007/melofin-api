"""Parser NF-e/NFC-e com XML sintético: CNPJ e chave de acesso fictícios."""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.fiscal.nfe_parser import NFE_NAMESPACE, NFeParseError, ParseIssue, parse_nfe

KEY = "1" * 44
ISSUER = "99999999999999"
ITEM = (
    '<det nItem="{n}"><prod><cProd>P{n}</cProd><NCM>00000000</NCM><CFOP>5102</CFOP>'
    "<qCom>1.0000</qCom><vUnCom>{v}</vUnCom><vProd>{v}</vProd><indTot>1</indTot></prod></det>"
)


def nfe_xml(model="55", values=("10.00",), total="10.00", protocol=True) -> str:
    items = "".join(ITEM.format(n=n, v=v) for n, v in enumerate(values, start=1))
    note = (
        f'<NFe><infNFe Id="NFe{KEY}" versao="4.00">'
        f"<ide><mod>{model}</mod><serie>1</serie><nNF>123</nNF>"
        "<dhEmi>2026-12-01T10:00:00-03:00</dhEmi><tpAmb>2</tpAmb></ide>"
        f"<emit><CNPJ>{ISSUER}</CNPJ></emit>{items}"
        f"<total><ICMSTot><vProd>{total}</vProd><vDesc>0.00</vDesc><vFrete>0.00</vFrete>"
        f"<vSeg>0.00</vSeg><vOutro>0.00</vOutro><vNF>{total}</vNF></ICMSTot></total>"
        "</infNFe></NFe>"
    )
    body = f"{note}<protNFe/>" if protocol else note
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<nfeProc xmlns="{NFE_NAMESPACE}" versao="4.00">{body}</nfeProc>'
    )


def error_code(xml: str | bytes) -> str:
    with pytest.raises(NFeParseError) as caught:
        parse_nfe(xml if isinstance(xml, bytes) else xml.encode())
    return caught.value.code


@pytest.mark.parametrize("model", ["55", "65"])
def test_parses_supported_models(model):
    document = parse_nfe(nfe_xml(model=model).encode())
    assert (document.model, document.number, document.has_protocol) == (model, "123", True)
    assert document.issued_at.utcoffset() == timedelta(hours=-3)
    assert document.recipient_id is None
    assert document.issues == ()


def test_accepts_nfe_root_with_bom_and_prefixed_namespace():
    xml = nfe_xml(protocol=False).split("?>", 1)[1]
    xml = xml.split(">", 1)[1].removesuffix("</nfeProc>")
    xml = xml.replace("<NFe>", f'<NFe xmlns="{NFE_NAMESPACE}">')
    assert parse_nfe(b"\xef\xbb\xbf" + xml.encode()).has_protocol is False

    prefixed = f'<n:NFe xmlns:n="{NFE_NAMESPACE}"/>'
    assert error_code(prefixed) == "unsupported_document"


def test_amounts_keep_every_cent():
    document = parse_nfe(nfe_xml(values=("0.10", "0.20"), total="999999999999.99").encode())
    assert sum(item.gross for item in document.items) == Decimal("0.30")
    assert document.totals.invoice == Decimal("999999999999.99")


def test_sensitive_values_are_masked_and_kept_out_of_repr():
    document = parse_nfe(nfe_xml().encode())
    assert document.masked_access_key == "11" + "*" * 38 + "1111"
    assert KEY not in repr(document)
    assert ISSUER not in repr(document)


@pytest.mark.parametrize(
    ("old", "new", "issue"),
    [
        ("<nNF>123</nNF>", "", ParseIssue("missing_field", "ide/nNF")),
        (
            "<vNF>10.00</vNF>",
            "<vNF>10,00</vNF>",
            ParseIssue("invalid_value", "total/ICMSTot/vNF"),
        ),
        ("<qCom>1.0000</qCom>", "<qCom>-1</qCom>", ParseIssue("invalid_value", "det[1]/prod/qCom")),
        ("-03:00</dhEmi>", "</dhEmi>", ParseIssue("invalid_value", "ide/dhEmi")),
        (
            "<serie>1</serie>",
            "<serie>1</serie><serie>2</serie>",
            ParseIssue("duplicated_element", "ide/serie"),
        ),
        (f"NFe{KEY}", "NFe123", ParseIssue("invalid_value", "infNFe/@Id")),
    ],
    ids=["missing", "comma-decimal", "negative", "naive-date", "duplicated", "bad-key"],
)
def test_field_problems_become_issues(old, new, issue):
    assert issue in parse_nfe(nfe_xml().replace(old, new).encode()).issues


@pytest.mark.parametrize(
    "doctype",
    [
        '<!DOCTYPE nfeProc [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
        '<!DOCTYPE nfeProc [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>',
        '<!DOCTYPE nfeProc SYSTEM "http://example.invalid/x.dtd">',
    ],
    ids=["xxe", "expansion", "external-dtd"],
)
def test_dtd_is_rejected(doctype):
    assert error_code(nfe_xml().replace("?>", f"?>{doctype}", 1)) == "dtd_forbidden"


@pytest.mark.parametrize(
    ("xml", "code"),
    [
        ("<nfeProc>", "malformed_xml"),
        ("<nfeProc/>", "unsupported_namespace"),
        (f'<CTe xmlns="{NFE_NAMESPACE}"/>', "unsupported_document"),
        (nfe_xml(model="57"), "unsupported_model"),
        (nfe_xml().replace('Id="NFe' + KEY + '" versao="4.00"', 'versao="3.10"'),
         "unsupported_version"),
        (nfe_xml().replace("UTF-8", "ISO-8859-1"), "invalid_encoding"),
        (nfe_xml().encode("utf-16"), "invalid_encoding"),
        (nfe_xml(values=("1.00",) * 991), "too_many_items"),
    ],
    ids=["malformed", "namespace", "root", "model", "version", "declared", "utf16", "items"],
)
def test_fatal_errors(xml, code):
    assert error_code(xml) == code
