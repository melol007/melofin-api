"""Rotas de Pessoa Física: só HTTP e montagem da resposta."""

from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter

from app.api.contracts import json_contract
from app.core.errors import AppError
from app.modules.pf.financing import (
    MIN_FINANCED,
    RULES_VERSION,
    FinancingError,
    Schedule,
    System,
    build_schedule,
    monthly_rate,
)
from app.schemas.pf import (
    ExtraEffect,
    FinancingRequest,
    FinancingResponse,
    FinancingSummary,
    IncomeCommitment,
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
        effect = None
        if extras:
            baseline = build_schedule(system, financed, rate, request.term_months)
            effect = ExtraEffect(
                without_extra=_summary(baseline, down_payment),
                interest_saved=baseline.total_interest - schedule.total_interest,
                months_saved=baseline.months - schedule.months,
            )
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
