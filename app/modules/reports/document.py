"""Leiaute de relatório A4 sobre o `pydyf`: marca, cartões, tabelas, gráficos e paginação.

Não há HTML nem modelo preenchido pelo usuário: todo texto vai ao PDF como cadeia hexadecimal,
então não pode virar comando. Fontes padrão do PDF (Helvetica), sem arquivos embutidos.
"""

import io
import math
import re
import unicodedata
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import pydyf

from app.modules.reports import logo

_BRASILIA = timezone(timedelta(hours=-3))
WIDTH, HEIGHT, MARGIN = 595, 842, 42
BOTTOM = 56  # espaço do rodapé


def _rgb(code: str) -> tuple[float, float, float]:
    return tuple(round(int(code[i : i + 2], 16) / 255, 4) for i in (0, 2, 4))


_TEAL = _rgb("0f5e59")
_GRAPHITE = _rgb("18181b")
_WHITE = (1, 1, 1)
_BORDER = _rgb("e4e4e7")
_SHADOW = _rgb("efeff1")
_INK = _rgb("111827")  # cor da logo
_REST = _rgb("a1a1aa")
# Séries em ordem fixa (paleta categórica padrão, segura para daltonismo).
PALETTE = tuple(map(_rgb, ("257de0", "f47230", "00b894", "f2a600", "ee7fac", "008a17", "6a4ce2")))
_GRAY = (0.42, 0.45, 0.50)
_STRIPE = _rgb("f7f9f9")
_SOFT = _rgb("e7f0ef")  # teal suave dos cabeçalhos de tabela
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


def _path_commands(data: str):
    """Converte o subconjunto de SVG da logo (M H V L Q Z) em comandos de linha e Bézier."""
    tokens = re.findall(r"[MHVLQZ]|-?\d+(?:\.\d+)?", data)
    index, command = 0, ""
    x = y = 0.0

    def take() -> float:
        nonlocal index
        index += 1
        return float(tokens[index - 1])

    while index < len(tokens):
        if tokens[index].isalpha():
            command = tokens[index]
            index += 1
        if command == "Z":
            yield ("Z",)
            continue
        if command == "Q":
            qx, qy, nx, ny = take(), take(), take(), take()
            yield ("C", x + (qx - x) * 2 / 3, y + (qy - y) * 2 / 3,
                   nx + (qx - nx) * 2 / 3, ny + (qy - ny) * 2 / 3, nx, ny)  # fmt: skip
            x, y = nx, ny
            continue
        if command == "H":
            x = take()
        elif command == "V":
            y = take()
        else:
            x, y = take(), take()
        yield ("M" if command == "M" else "L", x, y)
        if command == "M":
            command = "L"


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
        self._logo(MARGIN, HEIGHT - 52, 22)
        for text, y, size, bold, color in (
            ("MeloFin Tech", HEIGHT - 36, 7.5, True, _TEAL),
            (self.title, HEIGHT - 49, 10.5, True, _INK),
        ):
            x = WIDTH - MARGIN - text_width(text, size, bold)
            self._text(x, y, text, size, bold=bold, color=color)
        self._rect(MARGIN, HEIGHT - 66, WIDTH - 2 * MARGIN, 1.4, _TEAL)
        self.y = HEIGHT - 94

    def _logo(self, x: float, y: float, height: float) -> None:
        """Vetor da logo do site; `y` é a base e a largura segue a proporção 569 x 96."""
        scale = height / 96

        def place(px: float, py: float) -> tuple[float, float]:
            return round(x + (px - 166) * scale, 3), round(y + (178 - py) * scale, 3)

        self._page.set_color_rgb(*_INK)
        pairs = [tuple(map(float, pair.split(","))) for pair in logo.SYMBOL.split()]
        # O símbolo vem numa grade própria: translate(150 66) scale(8).
        points = [place(150 + px * 8, 66 + py * 8) for px, py in pairs]
        self._page.move_to(*points[0])
        for point in points[1:]:
            self._page.line_to(*point)
        self._page.close()
        self._page.fill()
        for data in (logo.WORDMARK, logo.TLD):
            for command, *values in _path_commands(data):
                if command == "M":
                    self._page.move_to(*place(*values))
                elif command == "L":
                    self._page.line_to(*place(*values))
                elif command == "C":
                    self._page.curve_to(
                        *place(*values[0:2]), *place(*values[2:4]), *place(*values[4:6])
                    )
                else:
                    self._page.close()
            self._page.fill()

    def _rect(self, x: float, y: float, width: float, height: float, color: tuple) -> None:
        self._page.set_color_rgb(*color)
        self._page.rectangle(x, y, width, height)
        self._page.fill()

    def _line(self, points: Sequence[tuple[float, float]], color: tuple, width: float) -> None:
        self._page.set_color_rgb(*color, stroke=True)
        self._page.set_line_width(width)
        self._page.move_to(*points[0])
        for point in points[1:]:
            self._page.line_to(*point)
        self._page.stroke()

    def _card(self, x: float, y: float, width: float, height: float) -> None:
        """Cartão com sombra, borda e faixa lateral; `y` é a base."""
        self._rect(x + 2, y - 2, width, height, _SHADOW)
        self._rect(x, y, width, height, _WHITE)
        corners = [(x, y), (x + width, y), (x + width, y + height), (x, y + height), (x, y)]
        self._line(corners, _BORDER, 0.8)
        self._rect(x, y, 3, height, _TEAL)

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

    def title_block(self, title: str, subtitle: str) -> None:
        self._text(MARGIN, self.y, clean(title), 19, bold=True, color=_INK)
        self.y -= 16
        self.paragraph(subtitle, 9.5, _GRAY)
        self.y -= 4

    def banner(self, label: str, value: str, note: str) -> None:
        """Número principal em um quadro escuro, para o dado que decide a leitura."""
        height = 62
        self._room(height + 12)
        base = self.y - height + 10
        self._rect(MARGIN, base, WIDTH - 2 * MARGIN, height, _TEAL)
        self._text(MARGIN + 16, base + 45, clean(label), 8.5, bold=True, color=_WHITE)
        self._text(MARGIN + 16, base + 22, clean(value), 20, bold=True, color=_WHITE)
        self._text(MARGIN + 16, base + 9, fit(clean(note), 8, WIDTH - 2 * MARGIN - 32), 8,
                   color=_WHITE)  # fmt: skip
        self.y -= height + 12

    def columns(
        self, items: Sequence[tuple[str, Sequence[Decimal]]], names: Sequence[str]
    ) -> None:
        """Colunas empilhadas por período, para mostrar a evolução. Negativos contam como zero."""
        highest = max((sum(max(v, Decimal(0)) for v in values) for _, values in items), default=0)
        if highest <= 0:
            return
        height, left = 130, MARGIN + 66
        slot = (WIDTH - MARGIN - left) / len(items)
        self._room(height + 50)
        self._legend(names, PALETTE)
        base = self.y - height
        for share in (0, 0.5, 1):
            y = base + height * share
            self._line([(left, y), (WIDTH - MARGIN, y)], _BORDER, 0.6)
            label = money(highest * Decimal(str(share)))
            self._text(left - 6 - text_width(label, 7), y - 2, label, 7, color=_GRAY)
        for index, (label, values) in enumerate(items):
            x, y = left + slot * index + slot * 0.2, base
            for value, color in zip(values, PALETTE, strict=False):
                part = height * float(max(value, Decimal(0)) / highest)
                if part > 0:
                    self._rect(x, y, slot * 0.6, part, color)
                    y += part
            center = x + slot * 0.3
            self._text(center - text_width(label, 7) / 2, base - 11, label, 7, color=_GRAY)
        self.y = base - 28

    def heading(self, text: str) -> None:
        self._room(80)  # não deixa o título sozinho no fim da página
        self.y -= 8
        self._rect(MARGIN, self.y - 1, 3, 12, _TEAL)
        self._text(MARGIN + 9, self.y, text, 12, bold=True, color=_GRAPHITE)
        self.y -= 7
        self._rect(MARGIN, self.y, WIDTH - 2 * MARGIN, 0.6, _BORDER)
        self.y -= 16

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
            self._rect(MARGIN, self.y - 5, area, 16, _SOFT)
            draw(headers, True, _TEAL)
            self.y -= 17

        self._room(48)
        header()
        for position, row in enumerate(rows):
            if self._room(14):
                header()
            if position % 2 == 1:
                self._rect(MARGIN, self.y - 4, area, 14, _STRIPE)
            draw(row, False, _BLACK)
            self.y -= 14
        self._rect(MARGIN, self.y + 9, area, 0.6, _BORDER)
        self.y -= 8

    def bars(self, items: Sequence[tuple[str, Decimal]]) -> None:
        """Barras horizontais proporcionais ao maior valor; negativos ficam sem barra."""
        highest = max((value for _, value in items), default=Decimal(0))
        for label, value in items:
            self._room(14)
            self._text(MARGIN, self.y, fit(clean(label), 8, 112), 8)
            share = float(max(value, Decimal(0)) / highest) if highest > 0 else 0
            self._rect(MARGIN + 118, self.y - 2, 290 * share, 9, _TEAL)
            amount = money(value)
            self._text(WIDTH - MARGIN - text_width(amount, 8), self.y, amount, 8)
            self.y -= 14
        self.y -= 8

    def cards(self, items: Sequence[tuple[str, str, str]], columns: int = 3) -> None:
        """Indicadores em destaque: (rótulo, valor, observação)."""
        gap, height = 10, 54
        width = (WIDTH - 2 * MARGIN - gap * (columns - 1)) / columns
        for start in range(0, len(items), columns):
            self._room(height + gap)
            base = self.y - height + 10
            for index, (label, value, note) in enumerate(items[start : start + columns]):
                x = MARGIN + index * (width + gap)
                self._card(x, base, width, height)
                self._text(x + 12, base + 39, fit(clean(label), 7.5, width - 20), 7.5, color=_GRAY)
                size = 14.0
                while size > 8 and text_width(value, size, True) > width - 20:
                    size -= 0.5
                self._text(x + 12, base + 21, clean(value), size, bold=True, color=_GRAPHITE)
                self._text(x + 12, base + 8, fit(clean(note), 7, width - 20), 7, color=_GRAY)
            self.y -= height + gap
        self.y -= 4

    def callouts(self, items: Sequence[tuple[str, str]]) -> None:
        """Quadros de texto, dois por linha: (título, texto)."""
        gap = 10
        width = (WIDTH - 2 * MARGIN - gap) / 2
        for start in range(0, len(items), 2):
            row = [(title, wrap(clean(text), 8, width - 22)) for title, text in items[start : start + 2]]
            height = 30 + 11 * max(len(lines) for _, lines in row)
            self._room(height + gap)
            base = self.y - height + 10
            for index, (title, lines) in enumerate(row):
                x = MARGIN + index * (width + gap)
                self._card(x, base, width, height)
                self._text(x + 12, base + height - 15, clean(title), 9, bold=True, color=_TEAL)
                for number_, line in enumerate(lines):
                    self._text(x + 12, base + height - 30 - 11 * number_, line, 8)
            self.y -= height + gap
        self.y -= 4

    def _legend(self, names: Sequence[str], colors: Sequence[tuple]) -> None:
        x = MARGIN
        for name, color in zip(names, colors, strict=False):
            self._rect(x, self.y - 1, 8, 8, color)
            self._text(x + 12, self.y, clean(name), 8)
            x += 30 + text_width(clean(name), 8)
        self.y -= 16

    def _slice(self, cx: float, cy: float, start: float, end: float, color: tuple) -> None:
        """Setor de rosca entre dois ângulos (radianos, a partir das 12 h, no sentido horário)."""
        outer, inner = 68.0, 42.0

        def point(radius: float, angle: float) -> tuple[float, float]:
            return cx + radius * math.sin(angle), cy + radius * math.cos(angle)

        def arc(radius: float, first: float, last: float) -> None:
            steps = max(1, math.ceil(abs(last - first) / (math.pi / 2)))
            step = (last - first) / steps
            handle = 4 / 3 * math.tan(step / 4) * radius  # Bézier que aproxima o arco
            for index in range(steps):
                a, b = first + index * step, first + (index + 1) * step
                x0, y0 = point(radius, a)
                x3, y3 = point(radius, b)
                self._page.curve_to(
                    x0 + handle * math.cos(a), y0 - handle * math.sin(a),
                    x3 - handle * math.cos(b), y3 + handle * math.sin(b),
                    x3, y3,
                )  # fmt: skip

        self._page.set_color_rgb(*color)
        self._page.move_to(*point(outer, start))
        arc(outer, start, end)
        self._page.line_to(*point(inner, end))
        arc(inner, end, start)
        self._page.close()
        self._page.fill()

    def donut(self, items: Sequence[tuple[str, Decimal]], caption: str) -> None:
        """Rosca com legenda (valor e %). Além de 7 fatias, o resto vira "Demais"."""
        parts = sorted(((n, v) for n, v in items if v > 0), key=lambda item: -item[1])
        colors = list(PALETTE[: len(parts)])
        if len(parts) > len(PALETTE):
            rest = sum((v for _, v in parts[len(PALETTE) :]), Decimal(0))
            parts = [*parts[: len(PALETTE)], ("Demais categorias", rest)]
            colors.append(_REST)
        total = sum((v for _, v in parts), Decimal(0))
        if total <= 0:
            self.paragraph("Sem gastos positivos para o gráfico.")
            return
        self._room(160)
        cx, cy = MARGIN + 76, self.y - 66
        angle = 0.0
        for (_, value), color in zip(parts, colors, strict=True):
            end = angle + 2 * math.pi * float(value / total)
            self._slice(cx, cy, angle, end, color)
            if len(parts) > 1:  # fresta branca entre fatias
                edge = [(cx + r * math.sin(angle), cy + r * math.cos(angle)) for r in (41, 69)]
                self._line(edge, _WHITE, 1.5)
            if value / total >= Decimal("0.06"):
                middle = (angle + end) / 2
                label = f"{(value * 100 / total).quantize(Decimal(1), ROUND_HALF_UP)}%"
                x = cx + 55 * math.sin(middle) - text_width(label, 7.5, True) / 2
                self._text(x, cy + 55 * math.cos(middle) - 2.5, label, 7.5, bold=True, color=_WHITE)
            angle = end
        amount = money(total)
        self._text(cx - text_width(amount, 9, True) / 2, cy - 1, amount, 9, bold=True)
        self._text(cx - text_width(caption, 7) / 2, cy - 12, caption, 7, color=_GRAY)
        y = cy + 8 * len(parts) - 8
        for (label, value), color in zip(parts, colors, strict=True):
            self._rect(MARGIN + 176, y - 1, 8, 8, color)
            self._text(MARGIN + 190, y, fit(clean(label), 8.5, 150), 8.5)
            amount = money(value)
            self._text(MARGIN + 430 - text_width(amount, 8.5), y, amount, 8.5)
            share = number((value * 100 / total).quantize(Decimal("0.1"), ROUND_HALF_UP)) + "%"
            self._text(WIDTH - MARGIN - text_width(share, 8.5, True), y, share, 8.5, bold=True)
            y -= 16
        self.y -= 160

    def stacked(
        self, items: Sequence[tuple[str, Sequence[Decimal]]], names: Sequence[str]
    ) -> None:
        """Barras horizontais empilhadas, com o total à direita. Negativos contam como zero."""
        highest = max((sum(max(v, Decimal(0)) for v in values) for _, values in items), default=0)
        self._room(30 + 20 * len(items))
        self._legend(names, PALETTE)
        for label, values in items:
            self._text(MARGIN, self.y, fit(clean(label), 8, 90), 8)
            x = MARGIN + 96
            for value, color in zip(values, PALETTE, strict=False):
                width = 330 * float(max(value, Decimal(0)) / highest) if highest > 0 else 0
                if width > 0:
                    self._rect(x, self.y - 3, width, 13, color)
                    x += width + 1.5
            amount = money(sum(values, Decimal(0)))
            self._text(WIDTH - MARGIN - text_width(amount, 8, True), self.y, amount, 8, bold=True)
            self.y -= 20
        self.y -= 8

    def grouped(
        self, items: Sequence[tuple[str, Sequence[Decimal]]], names: Sequence[str]
    ) -> None:
        """Uma barra por série em cada grupo, na mesma escala."""
        highest = max((v for _, values in items for v in values), default=Decimal(0))
        self._room(30)
        self._legend(names, PALETTE)
        for label, values in items:
            self._room(12 * len(values) + 8)
            self._text(MARGIN, self.y, fit(clean(label), 8, 112), 8)
            for value, color in zip(values, PALETTE, strict=False):
                width = 290 * float(max(value, Decimal(0)) / highest) if highest > 0 else 0
                self._rect(MARGIN + 118, self.y - 2, width, 9, color)
                amount = money(value)
                self._text(WIDTH - MARGIN - text_width(amount, 8), self.y, amount, 8)
                self.y -= 12
            self.y -= 8
        self.y -= 4

    def lines(self, series: Sequence[tuple[str, Sequence[Decimal]]]) -> None:
        """Gráfico de linhas por mês (a partir do 1), com o eixo começando em zero."""
        highest = max((v for _, values in series for v in values), default=Decimal(0))
        months = max((len(values) for _, values in series), default=0)
        if highest <= 0 or months == 0:
            return
        height, left = 120, MARGIN + 66
        width = WIDTH - MARGIN - left
        self._room(height + 50)
        self._legend([name for name, _ in series], PALETTE)
        base = self.y - height
        for share in (0, 0.5, 1):
            y = base + height * share
            self._line([(left, y), (left + width, y)], _BORDER, 0.6)
            label = money(highest * Decimal(str(share)))
            self._text(left - 6 - text_width(label, 7), y - 2, label, 7, color=_GRAY)
        for (_, values), color in zip(series, PALETTE, strict=False):
            points = [
                (left + width * index / max(months - 1, 1), base + height * float(value / highest))
                for index, value in enumerate(values)
            ]
            self._line(points if len(points) > 1 else points * 2, color, 1.6)
        self._text(left, base - 11, "Mês 1", 7, color=_GRAY)
        end = f"Mês {months}"
        self._text(left + width - text_width(end, 7), base - 11, end, 7, color=_GRAY)
        self.y = base - 28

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
            self._page = page
            self._rect(MARGIN, 42, WIDTH - 2 * MARGIN, 0.6, _TEAL)
            self._text(MARGIN, 30, "melofin.tech", 8, bold=True, color=_TEAL)
            self._text(MARGIN + 62, 30, self._footer, 7, color=_GRAY)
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
