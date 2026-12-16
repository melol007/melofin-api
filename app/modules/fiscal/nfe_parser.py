"""Leitura endurecida de NF-e (55) e NFC-e (65), leiaute 4.00.

Não valida XSD nem assinatura e não consulta a SEFAZ. Erros fatais levantam NFeParseError;
problemas em campos viram `issues`. Nenhum dos dois carrega conteúdo do arquivo.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from lxml import etree

NFE_NAMESPACE = "http://www.portalfiscal.inf.br/nfe"
SUPPORTED_VERSION = "4.00"
MAX_ITEMS = 990  # limite de itens do leiaute

_DECIMAL = re.compile(r"[0-9]{1,15}(\.[0-9]{1,10})?")
_ACCESS_KEY = re.compile(r"NFe([0-9]{44})")
_DECLARED_ENCODING = re.compile(r"""^<\?xml[^>]*?encoding\s*=\s*["']([^"']+)["']""")


class NFeParseError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ParseIssue:
    code: Literal["missing_field", "invalid_value", "duplicated_element"]
    path: str


@dataclass(frozen=True)
class NFeItem:
    number: str | None
    product_code: str | None = field(repr=False)
    ncm: str | None
    cfop: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    gross: Decimal | None
    discount: Decimal | None
    freight: Decimal | None
    insurance: Decimal | None
    other: Decimal | None
    in_total: bool  # indTot: o item compõe o valor total da nota
    has_ibscbs: bool = False  # presença de imposto/IBSCBS


@dataclass(frozen=True)
class NFeTotals:
    products: Decimal | None
    discount: Decimal | None
    freight: Decimal | None
    insurance: Decimal | None
    other: Decimal | None
    invoice: Decimal | None


@dataclass(frozen=True)
class NFeInstallment:
    due_date: date | None  # cobr/dup/dVenc
    amount: Decimal | None  # cobr/dup/vDup


@dataclass(frozen=True)
class NFeDocument:
    model: Literal["55", "65"]
    version: str
    access_key: str | None = field(repr=False)
    issuer_id: str | None = field(repr=False)
    recipient_id: str | None = field(repr=False)
    series: str | None
    number: str | None
    issued_at: datetime | None
    environment: str | None  # tpAmb: 1 produção, 2 homologação
    has_protocol: bool  # presença de protNFe; não comprova autorização
    items: tuple[NFeItem, ...]
    totals: NFeTotals
    issues: tuple[ParseIssue, ...]
    tax_regime: str | None = None  # emit/CRT, como veio no XML
    purpose: str | None = None  # ide/finNFe
    destination: str | None = None  # ide/idDest
    issuer_name: str | None = field(default=None, repr=False)
    installments: tuple[NFeInstallment, ...] = ()

    @property
    def masked_access_key(self) -> str | None:
        key = self.access_key
        return f"{key[:2]}{'*' * 38}{key[-4:]}" if key else None


def _load(data: bytes) -> etree._Element:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise NFeParseError("invalid_encoding") from None
    declared = _DECLARED_ENCODING.match(text)
    if declared and declared.group(1).lower() != "utf-8":
        raise NFeParseError("invalid_encoding")
    if "<!DOCTYPE" in text:
        raise NFeParseError("dtd_forbidden")

    parser = etree.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        dtd_validation=False,
        no_network=True,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )
    try:
        return etree.fromstring(data, parser)
    except etree.XMLSyntaxError:
        # A mensagem do lxml pode repetir trechos do arquivo.
        raise NFeParseError("malformed_xml") from None


class _Reader:
    def __init__(self) -> None:
        self.issues: list[ParseIssue] = []

    def children(self, parent: etree._Element, name: str) -> list[etree._Element]:
        return parent.findall(f"{{{NFE_NAMESPACE}}}{name}")

    def child(
        self, parent: etree._Element | None, name: str, path: str, required: bool = False
    ) -> etree._Element | None:
        found = [] if parent is None else self.children(parent, name)
        if len(found) > 1:
            self.issues.append(ParseIssue("duplicated_element", path))
        if not found and required:
            self.issues.append(ParseIssue("missing_field", path))
        return found[0] if found else None

    def text(
        self, parent: etree._Element | None, name: str, path: str, required: bool = False
    ) -> str | None:
        element = self.child(parent, name, path)
        value = (element.text or "").strip() if element is not None else ""
        if not value and required:
            self.issues.append(ParseIssue("missing_field", path))
        return value or None

    def decimal(
        self, parent: etree._Element | None, name: str, path: str, required: bool = False
    ) -> Decimal | None:
        value = self.text(parent, name, path, required)
        if value is None:
            return None
        if not _DECIMAL.fullmatch(value):
            self.issues.append(ParseIssue("invalid_value", path))
            return None
        return Decimal(value)

    def timestamp(self, parent: etree._Element | None, name: str, path: str) -> datetime | None:
        value = self.text(parent, name, path, required=True)
        if value is None:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            parsed = None
        if parsed is None or parsed.tzinfo is None:
            self.issues.append(ParseIssue("invalid_value", path))
            return None
        return parsed

    def day(self, parent: etree._Element | None, name: str, path: str) -> date | None:
        value = self.text(parent, name, path)
        if value is None:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            self.issues.append(ParseIssue("invalid_value", path))
            return None

    def installments(self, info: etree._Element) -> tuple[NFeInstallment, ...]:
        billing = self.child(info, "cobr", "cobr")  # grupo opcional
        found = [] if billing is None else self.children(billing, "dup")
        return tuple(
            NFeInstallment(
                self.day(dup, "dVenc", f"cobr/dup[{n}]/dVenc"),
                self.decimal(dup, "vDup", f"cobr/dup[{n}]/vDup"),
            )
            for n, dup in enumerate(found, start=1)
        )

    def tax_id(self, parent: etree._Element | None, path: str) -> str | None:
        return self.text(parent, "CNPJ", f"{path}/CNPJ") or self.text(parent, "CPF", f"{path}/CPF")

    def item(self, det: etree._Element, position: int) -> NFeItem:
        path = f"det[{position}]"
        prod = self.child(det, "prod", f"{path}/prod", required=True)

        def value(name: str, required: bool = False) -> Decimal | None:
            return self.decimal(prod, name, f"{path}/prod/{name}", required)

        def label(name: str) -> str | None:
            return self.text(prod, name, f"{path}/prod/{name}", required=True)

        ind_tot = label("indTot")
        if ind_tot not in (None, "0", "1"):
            self.issues.append(ParseIssue("invalid_value", f"{path}/prod/indTot"))
        taxes = self.child(det, "imposto", f"{path}/imposto")
        ibscbs = self.child(taxes, "IBSCBS", f"{path}/imposto/IBSCBS")
        return NFeItem(
            number=det.get("nItem"),
            product_code=label("cProd"),
            ncm=label("NCM"),
            cfop=label("CFOP"),
            quantity=value("qCom", required=True),
            unit_price=value("vUnCom", required=True),
            gross=value("vProd", required=True),
            discount=value("vDesc"),
            freight=value("vFrete"),
            insurance=value("vSeg"),
            other=value("vOutro"),
            in_total=ind_tot != "0",
            has_ibscbs=ibscbs is not None,
        )


def parse_nfe(data: bytes) -> NFeDocument:
    root = _load(data)
    reader = _Reader()
    tag = etree.QName(root)
    if tag.namespace != NFE_NAMESPACE:
        raise NFeParseError("unsupported_namespace")

    has_protocol = False
    if tag.localname == "nfeProc":
        has_protocol = bool(reader.children(root, "protNFe"))
        notes = reader.children(root, "NFe")
    else:
        notes = [root] if tag.localname == "NFe" else []
    if len(notes) != 1:
        raise NFeParseError("unsupported_document")
    infos = reader.children(notes[0], "infNFe")
    if len(infos) != 1:
        raise NFeParseError("unsupported_document")
    info = infos[0]

    if info.get("versao") != SUPPORTED_VERSION:
        raise NFeParseError("unsupported_version")
    ide = reader.child(info, "ide", "ide", required=True)
    model = reader.text(ide, "mod", "ide/mod")
    if model not in ("55", "65"):
        raise NFeParseError("unsupported_model")

    key_match = _ACCESS_KEY.fullmatch(info.get("Id", ""))
    if not key_match:
        reader.issues.append(ParseIssue("invalid_value", "infNFe/@Id"))

    emit = reader.child(info, "emit", "emit", required=True)
    issuer_id = reader.tax_id(emit, "emit")
    if emit is not None and issuer_id is None:
        reader.issues.append(ParseIssue("missing_field", "emit/CNPJ"))
    dest = reader.child(info, "dest", "dest")  # opcional na NFC-e

    details = reader.children(info, "det")
    if not details:
        reader.issues.append(ParseIssue("missing_field", "det"))
    if len(details) > MAX_ITEMS:
        raise NFeParseError("too_many_items")
    items = tuple(reader.item(det, position) for position, det in enumerate(details, start=1))

    total = reader.child(info, "total", "total", required=True)
    icms = reader.child(total, "ICMSTot", "total/ICMSTot", required=True)

    def amount(name: str) -> Decimal | None:
        return reader.decimal(icms, name, f"total/ICMSTot/{name}", required=True)

    totals = NFeTotals(
        products=amount("vProd"),
        discount=amount("vDesc"),
        freight=amount("vFrete"),
        insurance=amount("vSeg"),
        other=amount("vOutro"),
        invoice=amount("vNF"),
    )

    series = reader.text(ide, "serie", "ide/serie", required=True)
    number = reader.text(ide, "nNF", "ide/nNF", required=True)
    issued_at = reader.timestamp(ide, "dhEmi", "ide/dhEmi")
    environment = reader.text(ide, "tpAmb", "ide/tpAmb", required=True)

    return NFeDocument(
        model=model,
        version=SUPPORTED_VERSION,
        access_key=key_match.group(1) if key_match else None,
        issuer_id=issuer_id,
        recipient_id=reader.tax_id(dest, "dest"),
        series=series,
        number=number,
        issued_at=issued_at,
        environment=environment,
        has_protocol=has_protocol,
        items=items,
        totals=totals,
        tax_regime=reader.text(emit, "CRT", "emit/CRT"),
        purpose=reader.text(ide, "finNFe", "ide/finNFe"),
        destination=reader.text(ide, "idDest", "ide/idDest"),
        issuer_name=reader.text(emit, "xNome", "emit/xNome"),
        installments=reader.installments(info),
        # Por último: as leituras acima ainda podem registrar problemas.
        issues=tuple(reader.issues),
    )
