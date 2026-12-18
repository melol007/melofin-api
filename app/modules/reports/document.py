"""Leiaute de relatório A4 sobre o `pydyf`: texto, tabelas, barras e paginação.

Não há HTML nem modelo preenchido pelo usuário: todo texto vai ao PDF como cadeia hexadecimal,
então não pode virar comando. Fontes padrão do PDF (Helvetica), sem arquivos embutidos.
"""

import io
import unicodedata
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import pydyf

_BRASILIA = timezone(timedelta(hours=-3))
WIDTH, HEIGHT, MARGIN = 595, 842, 42
BOTTOM = 56  # espaço do rodapé
_BLUE = (0.07, 0.24, 0.42)
_GRAY = (0.42, 0.45, 0.50)
_STRIPE = (0.95, 0.96, 0.98)
_BLACK = (0, 0, 0)

# Larguras da Helvetica (milésimos do corpo) para os caracteres ASCII 32 a 126.
_WIDTHS = dict(zip(map(chr, range(32, 127)), map(int, (
    "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 "
    "556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 1015 "
    "667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 "
    "944 667 667 611 278 278 278 469 556 333 "
    "556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 "
    "722 500 500 500 334 260 334 584"
).split()), strict=True))  # fmt: skip


def money(value: Decimal) -> str:
    text = f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP):,.2f}"
    return "R$ " + text.translate(str.maketrans(",.", ".,"))


def number(value: Decimal | int) -> str:
    return format(value, "f").replace(".", ",") if isinstance(value, Decimal) else str(value)


def clean(text: object) -> str:
    """Sem caracteres de controle e só o que a fonte padrão representa."""
    plain = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(text))
    return plain.encode("cp1252", "replace").decode("cp1252")


def text_width(text: str, size: float, bold: bool = False) -> float:
    total = sum(_WIDTHS.get(unicodedata.normalize("NFD", c)[0], 556) for c in text)
    return total * size / 1000 * (1.08 if bold else 1)


def fit(text: str, size: float, width: float, bold: bool = False) -> str:
    if text_width(text, size, bold) <= width:
        return text
    while text and text_width(text + "...", size, bold) > width:
        text = text[:-1]
    return text + "..."


def wrap(text: str, size: float, width: float) -> list[str]:
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if text_width(candidate, size) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = fit(word, size, width)
    return [*lines, current] if current else lines


class Report:
    def __init__(self, title: str, rules_version: str, now: datetime | None = None) -> None:
        moment = (now or datetime.now(_BRASILIA)).astimezone(_BRASILIA)
        self.title = title
        self.date = moment.date()
        self._footer = f"Gerado em {moment:%d/%m/%Y %H:%M} (Brasília) · regras {rules_version}"
        self._pages: list[pydyf.Stream] = []
        self._new_page()

    # primitivas

    def _new_page(self) -> None:
        self._page = pydyf.Stream(compress=True)
        self._pages.append(self._page)
        self._rect(0, HEIGHT - 34, WIDTH, 34, _BLUE)
        self._text(MARGIN, HEIGHT - 22, "MeloFin", 13, bold=True, color=(1, 1, 1))
        right = WIDTH - MARGIN - text_width(self.title, 10)
        self._text(right, HEIGHT - 21, self.title, 10, color=(1, 1, 1))
        self.y = HEIGHT - 60

    def _rect(self, x: float, y: float, width: float, height: float, color: tuple) -> None:
        self._page.set_color_rgb(*color)
        self._page.rectangle(x, y, width, height)
        self._page.fill()

    def _text(
        self, x: float, y: float, text: str, size: float, *, bold: bool = False,
        color: tuple = _BLACK, page: pydyf.Stream | None = None,
    ) -> None:  # fmt: skip
        stream = page or self._page
        stream.set_color_rgb(*color)
        stream.begin_text()
        stream.set_font_size("F2" if bold else "F1", size)
        stream.set_text_matrix(1, 0, 0, 1, round(x, 2), round(y, 2))
        stream.show_text(f"<{clean(text).encode('cp1252').hex()}>")
        stream.end_text()

    def _room(self, height: float) -> bool:
        """Abre página se o bloco não couber. Devolve True quando abriu."""
        if self.y - height >= BOTTOM:
            return False
        self._new_page()
        return True

    # blocos

    def heading(self, text: str) -> None:
        self._room(60)  # não deixa o título sozinho no fim da página
        self.y -= 8
        self._text(MARGIN, self.y, text, 12, bold=True, color=_BLUE)
        self.y -= 6
        self._rect(MARGIN, self.y, WIDTH - 2 * MARGIN, 0.8, _BLUE)
        self.y -= 14

    def paragraph(self, text: str, size: float = 9, color: tuple = _BLACK) -> None:
        for line in wrap(clean(text), size, WIDTH - 2 * MARGIN):
            self._room(size + 3)
            self._text(MARGIN, self.y, line, size, color=color)
            self.y -= size + 3
        self.y -= 2

    def bullets(self, items: Sequence[str]) -> None:
        for item in items:
            self.paragraph(f"• {item}")

    def key_values(self, pairs: Sequence[tuple[str, str]]) -> None:
        for label, value in pairs:
            self._room(13)
            self._text(MARGIN, self.y, clean(label), 9, color=_GRAY)
            self._text(MARGIN + 210, self.y, fit(clean(value), 9, 300), 9, bold=True)
            self.y -= 13
        self.y -= 4

    def table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        widths: Sequence[float],
        right: Sequence[int] = (),
    ) -> None:
        """`widths` em fração da área útil; `right`: colunas alinhadas à direita."""
        area = WIDTH - 2 * MARGIN
        columns = [area * share for share in widths]

        def draw(cells: Sequence[str], bold: bool, color: tuple) -> None:
            x = MARGIN
            for index, (cell, width) in enumerate(zip(cells, columns, strict=True)):
                text = fit(clean(cell), 8, width - 8, bold)
                offset = width - 4 - text_width(text, 8, bold) if index in right else 4
                self._text(x + offset, self.y, text, 8, bold=bold, color=color)
                x += width

        def header() -> None:
            draw(headers, True, _BLUE)
            self.y -= 13

        self._room(40)
        header()
        for position, row in enumerate(rows):
            if self._room(12):
                header()
            if position % 2 == 0:
                self._rect(MARGIN, self.y - 3, area, 12, _STRIPE)
            draw(row, False, _BLACK)
            self.y -= 12
        self.y -= 8

    def bars(self, items: Sequence[tuple[str, Decimal]]) -> None:
        """Barras horizontais proporcionais ao maior valor; negativos ficam sem barra."""
        highest = max((value for _, value in items), default=Decimal(0))
        for label, value in items:
            self._room(14)
            self._text(MARGIN, self.y, fit(clean(label), 8, 112), 8)
            share = float(max(value, Decimal(0)) / highest) if highest > 0 else 0
            self._rect(MARGIN + 118, self.y - 2, 290 * share, 9, _BLUE)
            amount = money(value)
            self._text(WIDTH - MARGIN - text_width(amount, 8), self.y, amount, 8)
            self.y -= 14
        self.y -= 8

    def render(self) -> bytes:
        pdf = pydyf.PDF()
        fonts = {}
        for key, name in (("F1", "/Helvetica"), ("F2", "/Helvetica-Bold")):
            font = pydyf.Dictionary({
                "Type": "/Font", "Subtype": "/Type1", "BaseFont": name,
                "Encoding": "/WinAnsiEncoding",
            })  # fmt: skip
            pdf.add_object(font)
            fonts[key] = font.reference
        for number_, page in enumerate(self._pages, start=1):
            self._text(MARGIN, 30, self._footer, 7, color=_GRAY, page=page)
            label = f"Página {number_} de {len(self._pages)}"
            x = WIDTH - MARGIN - text_width(label, 7)
            self._text(x, 30, label, 7, color=_GRAY, page=page)
            pdf.add_object(page)
            pdf.add_page(pydyf.Dictionary({
                "Type": "/Page",
                "Parent": pdf.pages.reference,
                "MediaBox": pydyf.Array([0, 0, WIDTH, HEIGHT]),
                "Contents": page.reference,
                "Resources": pydyf.Dictionary({"Font": pydyf.Dictionary(fonts)}),
            }))  # fmt: skip
        output = io.BytesIO()
        pdf.write(output)
        return output.getvalue()
