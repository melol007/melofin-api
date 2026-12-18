"""Leitura e normalização de CSV financeiro (razão, contas a pagar e a receber).

Nada ambíguo é adivinhado: delimitador, colunas, formato de número e de data que não possam
ser determinados pelo próprio arquivo precisam ser informados. Erros e problemas de linha
não carregam o conteúdo das células.
"""

import csv
import io
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

MAX_ROWS = 20_000
DELIMITERS = (";", ",", "\t", "|")
REQUIRED_FIELDS = ("date", "amount")

DecimalFormat = Literal["br", "en"]  # 1.234,56 | 1,234.56
DateFormat = Literal["iso", "dmy", "mdy"]
Encoding = Literal["utf-8", "cp1252"]

# Cabeçalhos normalizados (sem acento, caixa ou pontuação) reconhecidos sem mapeamento.
_ALIASES = {
    "date": {"data", "date", "data lancamento", "data do lancamento", "data pagamento"},
    "amount": {"valor", "amount", "montante", "valor r"},
    "description": {"descricao", "historico", "description", "memo"},
    "document": {"documento", "numero documento", "nota fiscal", "nf", "document"},
    "counterparty": {"fornecedor", "cliente", "favorecido", "contraparte", "counterparty"},
    "account": {"conta", "conta contabil", "account"},
    "due_date": {"vencimento", "data vencimento", "data de vencimento", "due date"},
    "tax_id": {"cnpj", "cnpj fornecedor", "cnpj cpf", "cpf cnpj", "tax id"},
}
# Ambíguos, não bloqueiam a leitura: ficam sem uso até serem mapeados.
_LENIENT_FIELDS = {"account", "due_date", "tax_id"}
_NUMBER = {
    "br": re.compile(r"([0-9]{1,3}(\.[0-9]{3})+|[0-9]{1,15})(,[0-9]{1,2})?"),
    "en": re.compile(r"([0-9]{1,3}(,[0-9]{3})+|[0-9]{1,15})(\.[0-9]{1,2})?"),
}
_ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_SLASH_DATE = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})")


class CsvError(Exception):
    """Erro que impede a leitura. `fields` traz nomes canônicos, nunca conteúdo."""

    def __init__(self, code: str, fields: Sequence[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.fields = tuple(fields)


@dataclass(frozen=True)
class RowIssue:
    line: int
    code: Literal["column_count_mismatch", "invalid_date", "invalid_amount"]


@dataclass(frozen=True)
class CsvRow:
    line: int
    date: date
    amount: Decimal
    description: str | None = field(default=None, repr=False)
    document: str | None = field(default=None, repr=False)
    counterparty: str | None = field(default=None, repr=False)
    account: str | None = field(default=None, repr=False)
    due_date: date | None = None
    invalid_due_date: bool = False  # preenchido, mas ilegível
    tax_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class CsvResult:
    rows: tuple[CsvRow, ...]
    issues: tuple[RowIssue, ...]
    delimiter: str
    decimal_format: DecimalFormat
    date_format: DateFormat


def _decode(data: bytes, encoding: Encoding) -> str:
    try:
        return data.decode("utf-8-sig" if encoding == "utf-8" else "cp1252")
    except UnicodeDecodeError:
        raise CsvError("invalid_encoding") from None


def _records(text: str, delimiter: str) -> list[tuple[int, list[str]]]:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    records = []
    try:
        for cells in reader:
            if any(cell.strip() for cell in cells):
                records.append((reader.line_num, [cell.strip() for cell in cells]))
            if len(records) > MAX_ROWS + 1:
                raise CsvError("too_many_rows")
    except csv.Error:
        raise CsvError("malformed_csv") from None
    return records


def _detect_delimiter(text: str) -> str:
    header = re.split(r"[\r\n]", text.lstrip(), maxsplit=1)[0]  # aceita LF, CRLF e CR
    try:
        found = [d for d in DELIMITERS if len(next(csv.reader([header], delimiter=d), [])) > 1]
    except csv.Error:  # por exemplo, um campo acima do limite do módulo csv
        raise CsvError("malformed_csv") from None
    if len(found) != 1:
        raise CsvError("delimiter_required")
    return found[0]


def _normalize(header: str) -> str:
    plain = unicodedata.normalize("NFKD", header).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", plain.lower()))


def _map_columns(
    headers: list[str], mapping: Mapping[str, str], extra: Mapping[str, set[str]]
) -> dict[str, int]:
    names = [_normalize(header) for header in headers]
    if len(set(names)) != len(names):
        raise CsvError("duplicated_header")
    if unknown := set(mapping) - set(_ALIASES):
        raise CsvError("unknown_mapping_field", sorted(unknown))

    columns: dict[str, int] = {}
    unresolved = []
    for canonical, aliases in _ALIASES.items():
        aliases = aliases | extra.get(canonical, set())
        if canonical in mapping:
            wanted = _normalize(mapping[canonical])
            matches = [i for i, name in enumerate(names) if name == wanted]
        else:
            matches = [i for i, name in enumerate(names) if name in aliases]
        if len(matches) == 1:
            columns[canonical] = matches[0]
        elif (
            (matches and canonical not in _LENIENT_FIELDS)
            or canonical in mapping
            or canonical in REQUIRED_FIELDS
        ):
            unresolved.append(canonical)
    if unresolved:
        raise CsvError("mapping_required", unresolved)
    if len(set(columns.values())) != len(columns):
        raise CsvError("mapping_required", sorted(columns))
    return columns


def _split_sign(value: str) -> tuple[bool, str]:
    """Aceita -1,00, 1,00-, (1,00) e o prefixo R$."""
    text = value.replace("R$", "").replace(" ", "").replace(" ", "")
    if text.startswith("(") and text.endswith(")"):
        return True, text[1:-1]
    if text.startswith("-"):
        return True, text[1:]
    if text.endswith("-"):
        return True, text[:-1]
    return False, text


def _detect_decimal_format(values: Sequence[str]) -> DecimalFormat:
    evidence: set[DecimalFormat] = set()
    ambiguous = False
    for value in values:
        digits = _split_sign(value)[1]
        separators = [char for char in digits if char in ".,"]
        if not separators:
            continue
        last = separators[-1]
        decimals = len(digits) - digits.rfind(last) - 1
        if len(set(separators)) == 2:
            evidence.add("br" if last == "," else "en")
        elif len(separators) > 1:  # separador repetido é de milhar
            evidence.add("en" if last == "," else "br")
        elif decimals != 3:
            evidence.add("br" if last == "," else "en")
        else:
            ambiguous = True  # "1.234" pode ser mil ou um vírgula
    if len(evidence) > 1:
        raise CsvError("inconsistent_decimal_format", ["amount"])
    if not evidence and ambiguous:
        raise CsvError("ambiguous_decimal_format", ["amount"])
    return evidence.pop() if evidence else "br"  # só inteiros: indiferente


def _detect_date_format(values: Sequence[str]) -> DateFormat:
    matches = [m for value in values if (m := _SLASH_DATE.fullmatch(value))]
    if not matches:
        return "iso"
    day_first = any(int(m[1]) > 12 for m in matches)
    month_first = any(int(m[2]) > 12 for m in matches)
    if day_first and month_first:
        raise CsvError("inconsistent_date_format", ["date"])
    if not day_first and not month_first:
        raise CsvError("ambiguous_date_format", ["date"])
    return "dmy" if day_first else "mdy"


def _parse_amount(value: str, style: DecimalFormat) -> Decimal | None:
    negative, digits = _split_sign(value)
    if not _NUMBER[style].fullmatch(digits):
        return None
    thousands, decimal_mark = (".", ",") if style == "br" else (",", ".")
    amount = Decimal(digits.replace(thousands, "").replace(decimal_mark, "."))
    return -amount if negative else amount


def _parse_date(value: str, style: DateFormat) -> date | None:
    match = (_ISO_DATE if style == "iso" else _SLASH_DATE).fullmatch(value)
    if not match:
        return None
    first, second, third = (int(part) for part in match.groups())
    try:
        if style == "iso":
            return date(first, second, third)
        day, month = (first, second) if style == "dmy" else (second, first)
        return date(third, month, day)
    except ValueError:
        return None


def parse_csv(
    data: bytes,
    *,
    mapping: Mapping[str, str] | None = None,
    delimiter: str | None = None,
    decimal_format: DecimalFormat | None = None,
    date_format: DateFormat | None = None,
    encoding: Encoding = "utf-8",
    extra_aliases: Mapping[str, set[str]] | None = None,
) -> CsvResult:
    text = _decode(data, encoding)
    if delimiter is None:
        delimiter = _detect_delimiter(text)
    elif delimiter not in DELIMITERS:
        raise CsvError("unsupported_delimiter")

    records = _records(text, delimiter)
    if len(records) < 2:
        raise CsvError("no_data_rows")
    (_, headers), body = records[0], records[1:]
    columns = _map_columns(headers, mapping or {}, extra_aliases or {})

    complete = [cells for _, cells in body if len(cells) == len(headers)]
    if decimal_format is None:
        decimal_format = _detect_decimal_format([c[columns["amount"]] for c in complete])
    if date_format is None:
        dated = [columns[name] for name in ("date", "due_date") if name in columns]
        date_format = _detect_date_format([c[i] for c in complete for i in dated])

    rows: list[CsvRow] = []
    issues: list[RowIssue] = []
    for line, cells in body:
        if len(cells) != len(headers):
            issues.append(RowIssue(line, "column_count_mismatch"))
            continue
        parsed_date = _parse_date(cells[columns["date"]], date_format)
        amount = _parse_amount(cells[columns["amount"]], decimal_format)
        if parsed_date is None:
            issues.append(RowIssue(line, "invalid_date"))
        if amount is None:
            issues.append(RowIssue(line, "invalid_amount"))
        if parsed_date is None or amount is None:
            continue
        texts = {
            name: cells[columns[name]] or None
            for name in ("description", "document", "counterparty", "account", "tax_id")
            if name in columns
        }
        raw_due = cells[columns["due_date"]] if "due_date" in columns else ""
        # Só com vencimentos ISO e datas em barra (ou o inverso) o formato difere.
        due = _parse_date(raw_due, date_format) or _parse_date(raw_due, "iso")
        texts["due_date"] = due
        texts["invalid_due_date"] = bool(raw_due) and due is None
        rows.append(CsvRow(line, parsed_date, amount, **texts))

    if not rows:
        # Uma análise vazia pareceria "nada a apontar".
        columns_at_fault = {i.code.removeprefix("invalid_") for i in issues
                            if i.code.startswith("invalid_")}  # fmt: skip
        raise CsvError("no_valid_rows", sorted(columns_at_fault))
    return CsvResult(tuple(rows), tuple(issues), delimiter, decimal_format, date_format)
