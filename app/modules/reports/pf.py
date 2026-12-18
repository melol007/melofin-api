"""Relatórios de Pessoa Física, montados sobre as respostas calculadas pelo próprio backend."""

from datetime import date, datetime
from decimal import Decimal

from app.modules.pf import goals
from app.modules.reports.document import Report, money, number
from app.schemas.pf import FinancingRequest, FinancingResponse, GoalRequest, GoalResponse, Scenario
from app.schemas.pf_invoice import InvoiceResponse

_SYSTEMS = {"sac": "SAC", "price": "Price"}
_ASSETS = {"auto": "Automóvel", "imovel": "Imóvel"}
_PRODUCTS = {"poupanca": "Poupança", "cdb": "CDB", "tesouro_selic": "Tesouro Selic"}
CATEGORIES = {
    "alimentacao": "Alimentação", "moradia": "Moradia", "transporte": "Transporte",
    "saude": "Saúde", "educacao": "Educação", "lazer": "Lazer", "assinaturas": "Assinaturas",
    "compras": "Compras", "seguros": "Seguros", "tarifas": "Tarifas", "outros": "Outros",
}  # fmt: skip
_ICON_BY_LABEL = {label: key for key, label in CATEGORIES.items()}
_GROUPS = {"essenciais": "Essenciais", "estilo_de_vida": "Estilo de vida", "poupanca": "Sobra para poupar"}
_STATUS = {"equilibrada": "Equilibrada", "atencao": "Atenção"}
_CONFIDENCE = {"high": "alta", "medium": "média", "low": "baixa"}


def _month(value: str) -> str:
    return f"{value[5:7]}/{value[:4]}"


def _installments(data: InvoiceResponse) -> list[list[str]]:
    """Parcelas que ainda vencem, pela parcela mais recente de cada compra."""
    latest: dict = {}
    for entry in data.entries:
        if entry.kind != "purchase" or not entry.installment_total:
            continue
        if entry.duplicate_status == "confirmed":
            continue
        key = (entry.merchant, entry.installment_total, entry.amount)
        if key not in latest or entry.installment_number > latest[key].installment_number:
            latest[key] = entry
    rows = []
    for entry in latest.values():
        left = entry.installment_total - entry.installment_number
        if left > 0:
            rows.append([entry.description, f"{entry.installment_number}/{entry.installment_total}",
                         str(left), money(entry.amount), money(entry.amount * left)])  # fmt: skip
    return rows


def _impact(data: InvoiceResponse) -> str:
    """O que os números significam para o orçamento, sem recomendar nada."""
    parts = []
    over = [b for b in data.budget if b.exceeded]
    if over:
        excess = sum((b.spent - b.budget for b in over), Decimal(0))
        parts.append(f"{money(excess)} acima do orçamento informado.")
    if data.recurring:
        yearly = sum((r.typical_amount for r in data.recurring), Decimal(0)) * 12
        parts.append(f"As recorrências somam {money(yearly)} em 12 meses.")
    future = data.summary.future_installments
    if future > 0:
        parts.append(f"{money(future)} dos próximos meses já estão em parcelas.")
    return " ".join(parts) or "Sem orçamento, recorrências ou parcelas para estimar o impacto."


def _diagnosis(data: InvoiceResponse) -> list[tuple[str, str]]:
    """Fatos tirados da própria análise; não é recomendação."""
    improve = []
    if data.by_category:
        top = data.by_category[0]
        improve.append(
            f"{CATEGORIES.get(top.name, top.name)} é o maior grupo de gastos, com "
            f"{number(top.percent)}% do total."
        )
    if data.atypical:
        improve.append(f"{len(data.atypical)} compra(s) bem acima do seu padrão: confira.")
    possible = sum(e.duplicate_status == "possible" for e in data.entries)
    if possible:
        improve.append(f"{possible} lançamento(s) com cara de repetição.")

    future = data.summary.future_installments
    installments = (
        f"Há cerca de {money(future)} em parcelas a vencer depois deste período."
        if future > 0
        else "Nenhuma parcela futura identificada."
    )
    if data.recurring:
        total = sum((r.typical_amount for r in data.recurring), Decimal(0))
        names = ", ".join(r.merchant for r in data.recurring[:4])
        recurring = f"{len(data.recurring)} cobrança(s), cerca de {money(total)} por mês: {names}."
    else:
        recurring = "Nenhuma identificada. É preciso ver a cobrança em mais de um mês."
    if data.budget:
        over = [_month(b.month) for b in data.budget if b.exceeded]
        goal = (
            f"Orçamento de {money(data.budget[0].budget)} por mês: "
            + (f"acima em {', '.join(over)}." if over else "dentro em todos os meses.")
        )
    else:
        goal = "Nenhum orçamento informado. Informe um para acompanhar a meta mensal."
    return [
        ("Onde melhorar", " ".join(improve) or "Nada a destacar."),
        ("Comprometimento futuro", installments),
        ("Assinaturas e recorrências", recurring),
        ("Status da meta", goal),
        ("Impacto na meta", _impact(data)),
    ]


def _income(report: Report, data: InvoiceResponse) -> None:
    analysis = data.income_analysis
    if analysis is None:
        return
    report.heading("Fatura x renda mensal")
    report.cards(
        [
            ("Renda comprometida", f"{number(analysis.committed_percent)}%",
             f"{money(analysis.monthly_total)} por mês"),
            ("Renda líquida informada", money(analysis.monthly_income), ""),
            ("Sobra depois da fatura", money(analysis.remaining), ""),
        ],
        icons=["meta", "cartao", "calendario"],
    )  # fmt: skip
    report.table(
        ["Grupo", "% da renda", "Referência", "Situação"],
        [[_GROUPS[g.name], f"{number(g.percent)}%",
          ("mínimo " if g.name == "poupanca" else "até ") + f"{number(g.limit_percent)}%",
          _STATUS[g.status]] for g in analysis.groups],
        [0.4, 0.2, 0.2, 0.2],
        right=(1, 2),
    )  # fmt: skip
    if analysis.categories:
        report.table(
            ["Categoria", "Por mês", "% da renda", "Teto", "Situação"],
            [[CATEGORIES.get(c.name, c.name), money(c.monthly_total), f"{number(c.percent)}%",
              f"{number(c.limit_percent)}%", _STATUS[c.status]] for c in analysis.categories],
            [0.32, 0.2, 0.17, 0.12, 0.19],
            right=(1, 2, 3),
            icons=[c.name for c in analysis.categories],
        )  # fmt: skip
    months = analysis.months_considered
    average = f" Média de {months} meses." if months > 1 else ""
    report.paragraph(analysis.note + average, 8, (0.42, 0.45, 0.50))


def invoice_report(data: InvoiceResponse, now: datetime | None = None) -> bytes:
    report = Report("Raio-X da fatura", data.rules_version, now)
    summary = data.summary
    report.title_block(
        "Raio-X da fatura",
        f"Lançamentos de {summary.period_start:%d/%m/%Y} a {summary.period_end:%d/%m/%Y}.",
    )
    report.banner(
        "Gasto líquido no período", money(summary.net_spending), "Compras menos estornos."
    )
    report.cards(
        [
            ("Compras", money(summary.purchases), ""),
            ("Estornos", money(summary.refunds), "abatidos do gasto"),
            ("Pagamentos", money(summary.payments), "fora do gasto"),
            ("Parcelas a vencer", money(summary.future_installments), "estimativa"),
            ("Lançamentos", str(len(data.entries)), f"{len(data.files)} arquivo(s)"),
            ("Recorrências", str(len(data.recurring)), "cobranças que se repetem"),
        ],
        icons=["compras", "estorno", "cartao", "calendario", "lista", "assinaturas"],
    )
    if summary.declared_total is not None:
        report.key_values([
            ("Total informado da fatura", money(summary.declared_total)),
            ("Diferença para o informado", money(summary.difference_to_declared)),
        ])  # fmt: skip

    report.heading("Gastos por categoria")
    report.donut([(CATEGORIES.get(s.name, s.name), s.total) for s in data.by_category], "no período",
                 _ICON_BY_LABEL)

    _income(report, data)

    report.heading("Evolução por mês")
    report.bars([(_month(s.name), s.total) for s in data.by_month])

    report.heading("Diagnóstico")
    report.callouts(
        _diagnosis(data), icons=["alerta", "calendario", "assinaturas", "meta", "meta"]
    )

    installments = _installments(data)
    if installments:
        report.heading("Parcelamentos futuros")
        report.table(
            ["Compra", "Parcela", "Faltam", "Valor", "A vencer"],
            installments,
            [0.44, 0.11, 0.1, 0.16, 0.19],
            right=(1, 2, 3, 4),
        )

    report.heading("Maiores estabelecimentos")
    report.paragraph(f"Os maiores somam {number(data.top_merchants_percent)}% do gasto.")
    report.table(
        ["Estabelecimento", "Lançamentos", "Total", "%"],
        [[s.name, str(s.count), money(s.total), number(s.percent)] for s in data.top_merchants],
        [0.5, 0.15, 0.22, 0.13],
        right=(1, 2, 3),
    )

    if data.budget:
        report.heading("Orçamento")
        report.table(
            ["Mês", "Gasto", "Orçamento", "Uso", "Situação"],
            [[_month(b.month), money(b.spent), money(b.budget), f"{number(b.used_percent)}%",
              "acima" if b.exceeded else "dentro"] for b in data.budget],
            [0.15, 0.25, 0.25, 0.15, 0.2],
            right=(1, 2, 3),
        )  # fmt: skip

    if data.recurring:
        report.heading("Possíveis cobranças recorrentes")
        report.table(
            ["Estabelecimento", "Meses", "Valor típico", "Confiança"],
            [[r.merchant, str(len(r.months)), money(r.typical_amount), _CONFIDENCE[r.confidence]]
             for r in data.recurring],
            [0.5, 0.12, 0.22, 0.16],
            right=(1, 2),
        )  # fmt: skip

    report.heading("Lançamentos")
    rows = []
    for entry in data.entries:
        notes = []
        if entry.installment_total:
            notes.append(f"parc. {entry.installment_number}/{entry.installment_total}")
        if entry.duplicate_status:
            notes.append(
                "repetido" if entry.duplicate_status == "confirmed" else "possível repetição"
            )
        if entry.atypical:
            notes.append("atípico")
        if entry.kind != "purchase":
            notes.append("estorno" if entry.kind == "refund" else "pagamento")
        category = "-" if entry.kind == "payment" else CATEGORIES.get(entry.category, "")
        rows.append([f"{entry.date:%d/%m/%y}", entry.description, category, money(entry.amount),
                     ", ".join(notes)])  # fmt: skip
    report.table(
        ["Data", "Descrição", "Categoria", "Valor", "Observações"],
        rows,
        [0.11, 0.36, 0.16, 0.16, 0.21],
        right=(3,),
    )

    report.heading("Metodologia e limitações")
    if data.issues:
        report.paragraph(f"{len(data.issues)} linha(s) dos arquivos não foram reconhecidas.")
    report.bullets(data.limitations)
    return report.render()


def financing_report(
    request: FinancingRequest, data: FinancingResponse, now: datetime | None = None
) -> bytes:
    report = Report("Simulação de financiamento", data.rules_version, now)
    report.title_block(
        "Simulação de financiamento",
        f"{_ASSETS.get(data.asset_type, 'Bem')} de {money(request.asset_value)} em "
        f"{data.term_months} meses.",
    )
    smallest = min(data.results, key=lambda r: r.recommended_minimum_income)
    report.banner(
        "Renda líquida mínima sugerida (parcela em até 30% da renda)",
        money(smallest.recommended_minimum_income),
        f"Pela tabela {_SYSTEMS[smallest.system]}, a que exige menos renda nesta simulação.",
    )
    report.heading("Dados da simulação")
    kind = _ASSETS.get(data.asset_type, "Valor do bem")
    report.cards(
        [
            (kind, money(request.asset_value), "valor do bem"),
            ("Entrada", money(data.down_payment), ""),
            ("Valor financiado", money(data.financed_amount), ""),
            ("Taxa mensal usada", f"{number(data.monthly_rate_percent.normalize())}%", ""),
            ("Prazo", f"{data.term_months} meses", ""),
        ]
        + (
            [("Renda mensal informada", money(request.monthly_income), "")]
            if request.monthly_income is not None
            else []
        )
    )

    strategy = "reduzir o prazo" if request.extra_strategy == "reduce_term" else "reduzir a parcela"
    extras = request.extra_amortizations or []
    report.heading("Resumo das condições")
    report.key_values(
        [
            ("Sistemas simulados", " e ".join(_SYSTEMS[r.system] for r in data.results)),
            (
                "Taxa informada",
                f"{number(request.rate_percent)}% "
                + ("ao mês" if request.rate_period == "monthly" else "ao ano"),
            ),
            ("Entrada sobre o bem",
             f"{number((data.down_payment * 100 / request.asset_value).quantize(Decimal('0.1')))}%"),
            (
                "Amortizações extras",
                f"{len(extras)}, para {strategy}" if extras else "Nenhuma",
            ),
        ]
    )

    report.heading("Renda mínima por sistema")
    report.cards(
        [
            (
                f"{_SYSTEMS[r.system]}: renda líquida mínima",
                money(r.recommended_minimum_income),
                f"maior parcela ({money(r.summary.highest_payment)}) em 30% da renda",
            )
            for r in data.results
        ],
        columns=2,
    )

    with_impact = [r for r in data.results if r.amortization_impact]
    if with_impact:
        report.heading("Efeito das amortizações extras")
        cards = []
        for r in with_impact:
            impact, name = r.amortization_impact, _SYSTEMS[r.system]
            cards += [
                (f"{name}: juros economizados", money(impact.interest_saved), ""),
                (f"{name}: prazo reduzido", f"{impact.months_reduced} mês(es)", ""),
                (
                    f"{name}: queda na parcela",
                    money(impact.payment_reduction),
                    f"no mês {impact.reference_month}" if impact.reference_month else "",
                ),
            ]
        report.cards(cards)

    report.heading("Comparação")
    report.table(
        ["Sistema", "Meses", "1ª parcela", "Última", "Juros totais", "Custo total"],
        [[_SYSTEMS[r.system], str(r.summary.months), money(r.summary.first_payment),
          money(r.summary.last_payment), money(r.summary.total_interest),
          money(r.summary.total_cost)] for r in data.results],
        [0.11, 0.09, 0.19, 0.19, 0.2, 0.22],
        right=(1, 2, 3, 4, 5),
    )  # fmt: skip
    names = [_SYSTEMS[r.system] for r in data.results]
    report.grouped(
        [
            ("Primeira parcela", [r.summary.first_payment for r in data.results]),
            ("Última parcela", [r.summary.last_payment for r in data.results]),
        ],
        names,
    )
    report.grouped(
        [
            ("Juros totais", [r.summary.total_interest for r in data.results]),
            ("Custo total", [r.summary.total_cost for r in data.results]),
        ],
        names,
    )
    report.heading("Parcela ao longo do prazo")
    report.lines(
        [(_SYSTEMS[r.system], [row.payment for row in r.schedule]) for r in data.results]
    )

    for result in data.results:
        name = _SYSTEMS[result.system]
        report.heading(f"{name}: saldo devedor")
        step = max(1, -(-len(result.schedule) // 20))
        points = [row for row in result.schedule if row.month % step == 0]
        if not points or points[-1].month != result.schedule[-1].month:
            points.append(result.schedule[-1])
        start = [("Início", data.financed_amount)]
        report.bars(start + [(f"Mês {row.month}", row.balance) for row in points])
        if result.income_commitment:
            commitment = result.income_commitment
            report.paragraph(
                f"Comprometimento de renda: {number(commitment.first_payment_percent)}% na "
                f"primeira parcela e {number(commitment.highest_payment_percent)}% na maior. "
                f"{commitment.note}"
            )
        if result.extra_effect:
            effect = result.extra_effect
            report.paragraph(
                f"Amortizações extras de {money(result.summary.total_extra_amortization)}: "
                f"economia de {money(effect.interest_saved)} em juros e "
                f"{effect.months_saved} mês(es) a menos."
            )
        report.heading(f"{name}: parcelas")
        report.table(
            ["Mês", "Parcela", "Juros", "Amortização", "Extra", "Saldo"],
            [[str(row.month), money(row.payment), money(row.interest), money(row.amortization),
              money(row.extra_amortization), money(row.balance)] for row in result.schedule],
            [0.08, 0.18, 0.17, 0.19, 0.17, 0.21],
            right=(0, 1, 2, 3, 4, 5),
        )  # fmt: skip

    report.heading("Metodologia e limitações")
    report.bullets([*data.assumptions, *data.limitations])
    return report.render()


def _date_after(start: date, months: int) -> str:
    total = start.month - 1 + months
    return f"{total % 12 + 1:02d}/{start.year + total // 12}"


def _evolution(request: GoalRequest, scenario: Scenario) -> list[tuple[str, list[Decimal]]]:
    """Total investido e rendimento líquido em até 12 momentos, com resgate em cada um."""
    product = next(
        p for p in goals.build_products(
            request.rates.selic_annual_percent, request.rates.tr_monthly_percent,
            request.rates.cdi_annual_percent, request.rates.cdb_percent_of_cdi,
        ) if p.key == scenario.product
    )  # fmt: skip
    total = scenario.months
    count = min(12, total)
    items = []
    for index in range(1, count + 1):
        month = round(total * index / count)
        outcome = goals.project(
            product, request.initial_amount, scenario.monthly_contribution, month
        )
        items.append((f"mês {month}", [outcome.total_contributed, outcome.net_gain]))
    return items


def _action_plan(report: Report, request: GoalRequest, data: GoalResponse) -> None:
    missed = [s for s in data.scenarios if s.action_plan]
    if not missed:
        return
    report.heading("Plano de ação: como chegar lá")
    report.paragraph(
        f"No prazo de {request.months} meses, com {money(request.monthly_contribution)} por mês, "
        f"a meta de {money(request.target_amount)} não é alcançada nos produtos abaixo."
    )
    items = []
    for scenario in missed:
        plan = scenario.action_plan
        later = (
            f"{plan.months_needed} meses, em {_date_after(report.date, plan.months_needed)}"
            if plan.months_needed is not None
            else f"mais de {goals.MAX_MONTHS} meses"
        )
        extra = plan.required_contribution - scenario.monthly_contribution
        items.append((
            _PRODUCTS[scenario.product],
            f"Faltam {money(plan.shortfall)}. Para cumprir o prazo, aporte "
            f"{money(plan.required_contribution)} por mês ({money(extra)} a mais). Mantendo o "
            f"aporte atual, a meta chega em {later}.",
        ))  # fmt: skip
    report.callouts(items)


def goals_report(request: GoalRequest, data: GoalResponse, now: datetime | None = None) -> bytes:
    report = Report("Planejamento de meta", data.rules_version, now)
    subtitle = (
        f"Meta líquida de {money(request.target_amount)}."
        if request.target_amount is not None
        else "Projeção do saldo em cada produto."
    )
    report.title_block("Planejamento de meta", subtitle)
    reached = [s for s in data.scenarios if s.net_balance is not None]
    best = max(reached, key=lambda s: s.net_balance) if reached else None
    if best:
        report.banner(
            f"Maior saldo líquido: {_PRODUCTS[best.product]}",
            money(best.net_balance),
            f"Em {best.months} meses ({_date_after(report.date, best.months)}), com "
            f"{money(best.monthly_contribution)} por mês.",
        )

    report.heading("Dados informados")
    pairs = [("Valor inicial", money(request.initial_amount))]
    if request.monthly_contribution is not None:
        pairs.append(("Aporte mensal", money(request.monthly_contribution)))
    if request.months is not None:
        pairs.append(("Prazo", f"{request.months} meses"))
    if request.target_amount is not None:
        pairs.append(("Meta líquida", money(request.target_amount)))
    labels = {
        "selic_annual_percent": ("Selic", "% a.a."),
        "tr_monthly_percent": ("TR", "% ao mês"),
        "cdi_annual_percent": ("CDI", "% a.a."),
        "cdb_percent_of_cdi": ("CDB", "% do CDI"),
    }
    for field, (label, unit) in labels.items():
        value: Decimal | None = getattr(request.rates, field)
        if value is not None:
            pairs.append((f"{label} informada", f"{number(value)}{unit}"))
    report.key_values(pairs)

    def amount(value: Decimal | None) -> str:
        return "-" if value is None else money(value)

    _action_plan(report, request, data)

    if best:
        report.heading(f"Evolução patrimonial: {_PRODUCTS[best.product]}")
        report.columns(_evolution(request, best), ["Total investido", "Rendimento líquido"])
        report.paragraph("Cada coluna considera o resgate naquele mês, já sem IR, IOF e custódia.")
        report.heading("Total investido e rendimento líquido por produto")
        report.stacked(
            [(_PRODUCTS[s.product], [s.total_contributed, s.net_gain]) for s in reached],
            ["Total investido", "Rendimento líquido"],
        )

    report.heading("Comparação")
    metrics = [
        ("Prazo (meses)", lambda s: "-" if s.months is None else str(s.months)),
        ("Aporte mensal", lambda s: money(s.monthly_contribution)),
        ("Taxa mensal", lambda s: f"{number(s.monthly_rate_percent.normalize())}%"),
        ("Total aportado", lambda s: amount(s.total_contributed)),
        ("Saldo bruto", lambda s: amount(s.gross_balance)),
        ("IOF", lambda s: amount(s.iof)),
        ("Imposto de renda", lambda s: amount(s.income_tax)),
        ("Custódia", lambda s: amount(s.custody_fee)),
        ("Saldo líquido", lambda s: amount(s.net_balance)),
        ("Rendimento líquido", lambda s: amount(s.net_gain)),
    ]
    count = len(data.scenarios)
    report.table(
        ["", *(_PRODUCTS[s.product] for s in data.scenarios)],
        [[label, *(value(s) for s in data.scenarios)] for label, value in metrics],
        [0.25, *([0.75 / count] * count)],
        right=tuple(range(1, count + 1)),
    )
    missed = [_PRODUCTS[s.product] for s in data.scenarios if s.target_reached is False]
    if missed:
        report.paragraph(f"Meta não alcançada em: {', '.join(missed)}.")

    report.heading("Metodologia e limitações")
    report.bullets([*data.assumptions, *data.limitations])
    consulted = date.fromisoformat(data.rules_consulted_on)
    report.heading(f"Fontes das regras (consultadas em {consulted:%d/%m/%Y})")
    for source in data.sources:
        report.paragraph(source.title)
        report.paragraph(source.url, size=7, color=(0.42, 0.45, 0.50))
    return report.render()
