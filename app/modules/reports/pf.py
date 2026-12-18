"""Relatórios de Pessoa Física, montados sobre as respostas calculadas pelo próprio backend."""

from datetime import date, datetime
from decimal import Decimal

from app.modules.reports.document import Report, money, number
from app.schemas.pf import FinancingRequest, FinancingResponse, GoalRequest, GoalResponse
from app.schemas.pf_invoice import InvoiceResponse

_SYSTEMS = {"sac": "SAC", "price": "Price"}
_ASSETS = {"auto": "Automóvel", "imovel": "Imóvel"}
_PRODUCTS = {"poupanca": "Poupança", "cdb": "CDB", "tesouro_selic": "Tesouro Selic"}
_CATEGORIES = {
    "alimentacao": "Alimentação", "moradia": "Moradia", "transporte": "Transporte",
    "saude": "Saúde", "educacao": "Educação", "lazer": "Lazer", "assinaturas": "Assinaturas",
    "compras": "Compras", "tarifas": "Tarifas", "outros": "Outros",
}  # fmt: skip
_CONFIDENCE = {"high": "alta", "medium": "média", "low": "baixa"}


def _month(value: str) -> str:
    return f"{value[5:7]}/{value[:4]}"


def _diagnosis(data: InvoiceResponse) -> list[tuple[str, str]]:
    """Fatos tirados da própria análise; não é recomendação."""
    improve = []
    if data.by_category:
        top = data.by_category[0]
        improve.append(
            f"{_CATEGORIES.get(top.name, top.name)} é o maior grupo de gastos, com "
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
    ]


def invoice_report(data: InvoiceResponse, now: datetime | None = None) -> bytes:
    report = Report("Raio-X da fatura", data.rules_version, now)
    summary = data.summary
    report.heading("Resumo")
    report.paragraph(
        f"Lançamentos de {summary.period_start:%d/%m/%Y} a {summary.period_end:%d/%m/%Y}."
    )
    report.cards(
        [
            ("Gasto líquido", money(summary.net_spending), "compras menos estornos"),
            ("Compras", money(summary.purchases), ""),
            ("Estornos", money(summary.refunds), "abatidos do gasto"),
            ("Pagamentos", money(summary.payments), "fora do gasto"),
            ("Parcelas a vencer", money(summary.future_installments), "estimativa"),
            ("Lançamentos", str(len(data.entries)), f"{len(data.files)} arquivo(s)"),
        ]
    )
    if summary.declared_total is not None:
        report.key_values([
            ("Total informado da fatura", money(summary.declared_total)),
            ("Diferença para o informado", money(summary.difference_to_declared)),
        ])  # fmt: skip

    report.heading("Gastos por categoria")
    report.donut([(_CATEGORIES.get(s.name, s.name), s.total) for s in data.by_category], "no período")

    report.heading("Evolução por mês")
    report.bars([(_month(s.name), s.total) for s in data.by_month])

    report.heading("Diagnóstico")
    report.callouts(_diagnosis(data))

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
        category = "-" if entry.kind == "payment" else _CATEGORIES.get(entry.category, "")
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

    report.heading("Renda mínima sugerida")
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


def goals_report(request: GoalRequest, data: GoalResponse, now: datetime | None = None) -> bytes:
    report = Report("Planejamento de meta", data.rules_version, now)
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

    reached = [s for s in data.scenarios if s.net_balance is not None]
    if reached:
        report.heading("Resultado")
        report.cards(
            [
                (_PRODUCTS[s.product], money(s.net_balance), f"líquido em {s.months} meses")
                for s in reached
            ]
        )
        report.heading("Total aportado e rendimento líquido")
        report.stacked(
            [(_PRODUCTS[s.product], [s.total_contributed, s.net_gain]) for s in reached],
            ["Total aportado", "Rendimento líquido"],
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
