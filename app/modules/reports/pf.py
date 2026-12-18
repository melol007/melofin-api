"""Relatórios de Pessoa Física, montados sobre as respostas calculadas pelo próprio backend."""

from datetime import date, datetime
from decimal import Decimal

from app.modules.reports.document import Report, money, number
from app.schemas.pf import FinancingRequest, FinancingResponse, GoalRequest, GoalResponse
from app.schemas.pf_invoice import InvoiceResponse

MAX_LISTED_ENTRIES = 500
_SYSTEMS = {"sac": "SAC", "price": "Price"}
_PRODUCTS = {"poupanca": "Poupança", "cdb": "CDB", "tesouro_selic": "Tesouro Selic"}
_CATEGORIES = {
    "alimentacao": "Alimentação", "moradia": "Moradia", "transporte": "Transporte",
    "saude": "Saúde", "educacao": "Educação", "lazer": "Lazer", "assinaturas": "Assinaturas",
    "compras": "Compras", "tarifas": "Tarifas", "outros": "Outros",
}  # fmt: skip
_CONFIDENCE = {"high": "alta", "medium": "média", "low": "baixa"}


def _month(value: str) -> str:
    return f"{value[5:7]}/{value[:4]}"


def invoice_report(data: InvoiceResponse, now: datetime | None = None) -> bytes:
    report = Report("Raio-X da fatura", data.rules_version, now)
    summary = data.summary
    report.heading("Resumo")
    pairs = [
        ("Período dos lançamentos", f"{summary.period_start:%d/%m/%Y} a "
         f"{summary.period_end:%d/%m/%Y}"),
        ("Gasto líquido (compras - estornos)", money(summary.net_spending)),
        ("Compras", money(summary.purchases)),
        ("Estornos", money(summary.refunds)),
        ("Pagamentos (fora do gasto)", money(summary.payments)),
        ("Parcelas a vencer (estimativa)", money(summary.future_installments)),
    ]  # fmt: skip
    if summary.declared_total is not None:
        pairs.append(("Total informado da fatura", money(summary.declared_total)))
        pairs.append(("Diferença para o informado", money(summary.difference_to_declared)))
    report.key_values(pairs)

    report.heading("Gastos por categoria")
    report.bars([(_CATEGORIES.get(s.name, s.name), s.total) for s in data.by_category])

    report.heading("Evolução por mês")
    report.bars([(_month(s.name), s.total) for s in data.by_month])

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
    listed = data.entries[:MAX_LISTED_ENTRIES]
    if len(data.entries) > len(listed):
        report.paragraph(
            f"Listados {len(listed)} de {len(data.entries)} lançamentos; os totais usam todos."
        )
    rows = []
    for entry in listed:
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
    pairs = [
        ("Valor do bem", money(request.asset_value)),
        ("Entrada", money(data.down_payment)),
        ("Valor financiado", money(data.financed_amount)),
        ("Taxa mensal usada", f"{number(data.monthly_rate_percent)}%"),
        ("Prazo", f"{data.term_months} meses"),
    ]
    if request.monthly_income is not None:
        pairs.append(("Renda mensal informada", money(request.monthly_income)))
    report.key_values(pairs)

    report.heading("Comparação")
    report.table(
        ["Sistema", "Meses", "1ª parcela", "Última", "Juros totais", "Custo total"],
        [[_SYSTEMS[r.system], str(r.summary.months), money(r.summary.first_payment),
          money(r.summary.last_payment), money(r.summary.total_interest),
          money(r.summary.total_cost)] for r in data.results],
        [0.11, 0.09, 0.19, 0.19, 0.2, 0.22],
        right=(1, 2, 3, 4, 5),
    )  # fmt: skip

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

    report.heading("Comparação")
    report.table(
        ["Produto", "Meses", "Aporte", "Bruto", "IR + IOF", "Custódia", "Líquido"],
        [[_PRODUCTS[s.product], "-" if s.months is None else str(s.months),
          money(s.monthly_contribution), amount(s.gross_balance),
          amount(None if s.income_tax is None else s.income_tax + s.iof),
          amount(s.custody_fee), amount(s.net_balance)] for s in data.scenarios],
        [0.16, 0.08, 0.15, 0.17, 0.14, 0.13, 0.17],
        right=(1, 2, 3, 4, 5, 6),
    )  # fmt: skip
    missed = [_PRODUCTS[s.product] for s in data.scenarios if s.target_reached is False]
    if missed:
        report.paragraph(f"Meta não alcançada no limite de prazo em: {', '.join(missed)}.")

    with_balance = [(_PRODUCTS[s.product], s.net_balance) for s in data.scenarios
                    if s.net_balance is not None]  # fmt: skip
    if with_balance:
        report.heading("Saldo líquido")
        report.bars(with_balance)

    report.heading("Metodologia e limitações")
    report.bullets([*data.assumptions, *data.limitations])
    consulted = date.fromisoformat(data.rules_consulted_on)
    report.heading(f"Fontes das regras (consultadas em {consulted:%d/%m/%Y})")
    for source in data.sources:
        report.paragraph(source.title)
        report.paragraph(source.url, size=7, color=(0.42, 0.45, 0.50))
    return report.render()
