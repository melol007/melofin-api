"""Rotas de Pessoa Física: só HTTP e montagem da resposta."""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from fastapi import APIRouter

from app.api.contracts import json_contract
from app.core.errors import AppError
from app.modules.pf import goals
from app.modules.pf.financing import (
    MIN_FINANCED,
    RULES_VERSION,
    FinancingError,
    Schedule,
    Strategy,
    System,
    build_schedule,
    monthly_rate,
)
from app.schemas.pf import (
    ActionPlan,
    AmortizationImpact,
    EvolutionPoint,
    ExtraEffect,
    FinancingRequest,
    FinancingResponse,
    FinancingSummary,
    GoalRates,
    GoalRequest,
    GoalResponse,
    IncomeCommitment,
    RuleSource,
    Scenario,
    ScheduleRow,
    SystemResult,
)

_ERRORS = {
    "down_payment_too_high": "A entrada deve ser menor que o valor do bem.",
    "financed_amount_too_small": "O valor financiado deve ser de ao menos 100,00.",
    "duplicated_extra_month": "Há mais de uma amortização extra no mesmo mês.",
    "extra_month_out_of_range": "Amortização extra em mês posterior ao prazo.",
    "monthly_rate_out_of_range": "A taxa mensal equivalente passa de 100%.",
    "rate_term_out_of_range": (
        "Taxa e prazo altos demais para a tabela Price. Reduza o prazo ou simule só o SAC."
    ),
    "term_out_of_range": "Prazo fora do limite.",
    "no_scenario": (
        "Informe as taxas de ao menos um cenário: Selic (Tesouro Selic), Selic e TR (poupança) "
        "ou CDI e percentual do CDI (CDB)."
    ),
}

_STRATEGY_TEXT = {
    "reduce_term": "Amortização extra reduz o prazo: a parcela (Price) ou a cota (SAC) não muda.",
    "reduce_payment": "Amortização extra reduz a parcela: o prazo final é mantido.",
}

router = APIRouter(prefix="/pf", tags=["pessoa-fisica"])


def _percent(part: Decimal, whole: Decimal) -> Decimal:
    return (part * 100 / whole).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _summary(schedule: Schedule, down_payment: Decimal) -> FinancingSummary:
    payments = [row.payment for row in schedule.rows]
    return FinancingSummary(
        months=schedule.months,
        first_payment=payments[0],
        last_payment=payments[-1],
        highest_payment=max(payments),
        total_interest=schedule.total_interest,
        total_extra_amortization=schedule.total_extra,
        total_paid=schedule.total_paid,
        total_cost=down_payment + schedule.total_paid,
    )


# Regra de mercado: a parcela não deve passar de 30% da renda líquida.
INCOME_SHARE = Decimal("0.30")


def _impact(
    baseline: Schedule, schedule: Schedule, last_extra: int, strategy: Strategy
) -> AmortizationImpact:
    before = after = month = None
    reduction = Decimal("0.00")
    # A última parcela só acerta centavos e o saldo que sobra: não serve de comparação.
    if last_extra < schedule.months - 1:
        month = last_extra + 1
        before = baseline.rows[last_extra].payment
        after = schedule.rows[last_extra].payment
        reduction = before - after
    return AmortizationImpact(
        strategy=strategy,
        months_reduced=baseline.months - schedule.months,
        interest_saved=baseline.total_interest - schedule.total_interest,
        reference_month=month,
        payment_without_extra=before,
        payment_with_extra=after,
        payment_reduction=reduction,
    )


def _simulate(request: FinancingRequest) -> FinancingResponse:
    if request.down_payment >= request.asset_value:
        raise FinancingError("down_payment_too_high")
    financed = (request.asset_value - request.down_payment).quantize(Decimal("0.01"))
    if financed < MIN_FINANCED:
        raise FinancingError("financed_amount_too_small")

    extras = {item.month: item.amount for item in request.extra_amortizations}
    if len(extras) != len(request.extra_amortizations):
        raise FinancingError("duplicated_extra_month")
    if any(month > request.term_months for month in extras):
        raise FinancingError("extra_month_out_of_range")

    rate = monthly_rate(request.rate_percent, request.rate_period, request.annual_rate_type)
    down_payment = request.down_payment.quantize(Decimal("0.01"))
    systems: tuple[System, ...] = (
        ("sac", "price") if request.system == "both" else (request.system,)
    )

    results = []
    for system in systems:
        schedule = build_schedule(
            system, financed, rate, request.term_months, extras, request.extra_strategy
        )
        summary = _summary(schedule, down_payment)
        effect = impact = None
        if extras:
            baseline = build_schedule(system, financed, rate, request.term_months)
            effect = ExtraEffect(
                without_extra=_summary(baseline, down_payment),
                interest_saved=baseline.total_interest - schedule.total_interest,
                months_saved=baseline.months - schedule.months,
            )
            impact = _impact(baseline, schedule, max(extras), request.extra_strategy)
        commitment = None
        if request.monthly_income is not None:
            commitment = IncomeCommitment(
                first_payment_percent=_percent(summary.first_payment, request.monthly_income),
                highest_payment_percent=_percent(summary.highest_payment, request.monthly_income),
            )
        results.append(
            SystemResult(
                system=system,
                summary=summary,
                income_commitment=commitment,
                extra_effect=effect,
                recommended_minimum_income=(summary.highest_payment / INCOME_SHARE).quantize(
                    Decimal("0.01"), rounding=ROUND_CEILING
                ),
                amortization_impact=impact,
                schedule=[ScheduleRow.model_validate(row) for row in schedule.rows],
            )
        )

    assumptions = [
        "Parcelas mensais postecipadas; juros arredondados ao centavo em cada mês.",
        "Parcela ou cota arredondada para o centavo acima; a última quita o saldo.",
    ]
    if request.rate_period == "annual":
        assumptions.append(
            "Taxa anual efetiva convertida para a equivalente mensal."
            if request.annual_rate_type == "effective"
            else "Taxa anual nominal dividida por 12."
        )
    if extras:
        assumptions.append(_STRATEGY_TEXT[request.extra_strategy])

    return FinancingResponse(
        rules_version=RULES_VERSION,
        financed_amount=financed,
        down_payment=down_payment,
        monthly_rate_percent=(rate * 100).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP),
        term_months=request.term_months,
        asset_type=request.asset_type,
        results=results,
        assumptions=assumptions,
    )


# `def` comum: o FastAPI roda o cálculo fora do event loop.
@router.post(
    "/financiamento",
    summary="Simula um financiamento pelos sistemas SAC e Price",
    **json_contract("financing"),
)
def simulate_financing(request: FinancingRequest) -> FinancingResponse:
    try:
        return _simulate(request)
    except FinancingError as exc:
        raise AppError(422, exc.code, _ERRORS[exc.code]) from None


def goal_products(rates: GoalRates) -> list[goals.Product]:
    return goals.build_products(
        rates.selic_annual_percent,
        rates.tr_monthly_percent,
        rates.cdi_annual_percent,
        rates.cdb_percent_of_cdi,
    )


def _scenario(request: GoalRequest, product: goals.Product) -> Scenario:
    initial, target = request.initial_amount, request.target_amount
    months, contribution = request.months, request.monthly_contribution
    if contribution is None:
        contribution = goals.required_contribution(product, initial, target, months)
    elif months is None:
        months = goals.months_to_target(product, initial, contribution, target)

    values: dict = dict.fromkeys(
        (
            "total_contributed",
            "gross_balance",
            "iof",
            "income_tax",
            "custody_fee",
            "net_balance",
            "net_gain",
        )
    )
    points = []
    if months is not None:
        outcome = goals.project(product, initial, contribution, months)
        values = {name: getattr(outcome, name) for name in values}
        points = [
            EvolutionPoint(month=month, contributed=applied, gross_balance=gross)
            for month, applied, gross in goals.evolution(product, initial, contribution, months)
        ]
    reached = None
    if target is not None:
        reached = months is not None and values["net_balance"] >= target
    plan = None
    # Só há prazo a cumprir quando aporte, prazo e meta vieram juntos.
    if reached is False and request.months is not None:
        required = goals.required_contribution(product, initial, target, months)
        plan = ActionPlan(
            shortfall=target - values["net_balance"],
            required_contribution=required,
            months_needed=goals.months_to_target(product, initial, contribution, target),
        )
    return Scenario(
        product=product.key,
        monthly_rate_percent=(product.monthly_rate * 100).quantize(
            Decimal("0.00000001"), rounding=ROUND_HALF_UP
        ),
        target_reached=reached,
        months=months,
        monthly_contribution=contribution.quantize(Decimal("0.01")),
        evolution=points,
        action_plan=plan,
        **values,
    )


_PRODUCT_TEXT = {
    "poupanca": "Poupança: aportes na mesma data de aniversário; isenta de IR e sem IOF.",
    "cdb": "CDB: percentual do CDI constante, meses de 21 dias úteis, sem taxas.",
    "tesouro_selic": (
        "Tesouro Selic: rende a Selic informada, sem ágio ou deságio; custódia calculada como se "
        "não houvesse outro Tesouro Selic no mesmo CPF."
    ),
}


@router.post(
    "/metas",
    summary="Projeta uma meta em poupança, CDB e Tesouro Selic, bruto e líquido",
    **json_contract("goals", field="months"),
)
def plan_goal(request: GoalRequest) -> GoalResponse:
    products = goal_products(request.rates)
    if not products:
        raise AppError(422, "no_scenario", _ERRORS["no_scenario"])
    if request.monthly_contribution is None:
        solved_for = "monthly_contribution"
    else:
        solved_for = "months" if request.months is None else "balance"
    return GoalResponse(
        rules_version=goals.RULES["rules_version"],
        rules_consulted_on=goals.RULES["consulted_on"],
        solved_for=solved_for,
        scenarios=[_scenario(request, product) for product in products],
        sources=[RuleSource(**source) for source in goals.RULES["sources"]],
        assumptions=[
            "Valor inicial no mês zero; aportes ao fim de cada mês; resgate total no fim.",
            "Prazo de cada aporte em meses x 365 / 12 dias; com meses inteiros, o IOF é zero.",
            "A meta é comparada com o saldo líquido.",
            *(_PRODUCT_TEXT[product.key] for product in products),
        ],
    )
