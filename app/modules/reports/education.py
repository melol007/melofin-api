"""Guia Prático de Investimentos para Iniciantes: material didático, sem dados de quem baixa.

Os números são de um cenário hipotético fixo e saem do mesmo motor do planejador de metas.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.modules.pf.goals import build_products, project
from app.modules.reports.document import Report, money, number

CONTENT_VERSION = "2026.12.18-2"
SELIC, TR, CDI = Decimal("13.75"), Decimal("0.1417"), Decimal("13.65")
INFLATION = Decimal("4.50")
AMOUNT = Decimal("1000.00")


def _round(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def examples() -> dict[str, Decimal]:
    """Um ano de R$ 1.000,00 em cada produto, já líquido de IR."""
    products = {p.key: p for p in build_products(SELIC, TR, CDI, Decimal(100))}
    gains = {key: project(item, AMOUNT, Decimal(0), 12).net_gain for key, item in products.items()}
    factor = 1 + INFLATION / 100
    return {
        **gains,
        "basket_next_year": _round(AMOUNT * factor),
        "idle_power": _round(AMOUNT / factor),
        "real_rate": _round(((1 + SELIC / 100) / factor - 1) * 100),
    }


def education_guide(now: datetime | None = None) -> bytes:
    data = examples()
    report = Report("Guia de Investimentos", CONTENT_VERSION, now)
    report.title_block(
        "Guia Prático de Investimentos para Iniciantes",
        "MeloFin Tech · do primeiro conceito à primeira aplicação, em português claro.",
    )

    report.heading("1. Os pilares da economia")
    report.callouts(
        [
            ("Taxa Selic", "É a taxa básica de juros do país. O Copom, do Banco Central, define a "
             "meta a cada 45 dias. Quando ela sobe, o crédito fica mais caro e a renda fixa "
             "tende a render mais."),
            ("CDI", "Taxa dos empréstimos de um dia entre bancos. Anda muito perto da Selic e é "
             "a régua da renda fixa: \"100% do CDI\" quer dizer render o mesmo que ele."),
            ("Inflação (IPCA)", "Índice oficial de preços, medido pelo IBGE. Se os preços sobem, "
             "o mesmo dinheiro compra menos."),
            ("Juro real", "O que sobra do rendimento depois de descontar a inflação. É ele que "
             "diz se o seu poder de compra aumentou. A conta é (1 + juro) / (1 + inflação) - 1."),
        ],
        icons=["tarifas", "lista", "compras", "meta"],
    )
    report.paragraph(
        f"Exemplo hipotético, com inflação de {number(INFLATION)}% em um ano: uma cesta que custa "
        f"{money(AMOUNT)} hoje passa a custar {money(data['basket_next_year'])}. Se você deixar "
        f"{money(AMOUNT)} parados na conta, o saldo continua igual, mas compra apenas o que hoje "
        f"custaria {money(data['idle_power'])}."
    )
    report.paragraph(
        f"Com a Selic em {number(SELIC)}% ao ano e essa inflação, o juro real antes de impostos "
        f"seria de cerca de {number(data['real_rate'])}% ao ano."
    )
    report.paragraph(f"Quanto rendem {money(AMOUNT)} em 1 ano, neste cenário:")
    report.table(
        ["Aplicação", "Imposto de Renda", "Rendimento líquido"],
        [
            ["Poupança", "Isenta", money(data["poupanca"])],
            ["Tesouro Selic", "17,5% sobre o rendimento", money(data["tesouro_selic"])],
            ["CDB 100% do CDI", "17,5% sobre o rendimento", money(data["cdb"])],
        ],
        [0.35, 0.40, 0.25],
        right=[2],
    )

    report.heading("2. Quem regula e protege o seu dinheiro")
    report.callouts(
        [
            ("CVM", "A Comissão de Valores Mobiliários fiscaliza o mercado de capitais: empresas "
             "na bolsa, fundos, ofertas e quem presta serviço de investimento. Atua contra "
             "fraudes, mas não garante retorno nem devolve perdas de mercado."),
            ("Banco Central (BCB)", "Fiscaliza bancos, financeiras e meios de pagamento, e conduz "
             "a política de juros para controlar a inflação."),
            ("B3", "A Bolsa do Brasil. É onde ações e FIIs são negociados e onde ficam "
             "registrados muitos títulos, inclusive os do Tesouro Direto."),
            ("FGC", "O Fundo Garantidor de Créditos cobre até R$ 250 mil por CPF em cada "
             "instituição ou conglomerado, com teto de R$ 1 milhão a cada 4 anos. Vale para "
             "conta, poupança, CDB, LCI e LCA. Não cobre ações, FIIs, fundos nem Tesouro."),
        ],
        icons=["alerta", "moradia", "lista", "seguros"],
    )

    report.heading("3. Onde investir na prática")
    report.paragraph(
        "Renda fixa tem regra de rendimento conhecida na aplicação. Renda variável muda de preço "
        "todo dia: pode render mais, e também pode dar prejuízo."
    )
    report.table(
        ["Produto", "Liquidez", "Risco", "Imposto para pessoa física", "Para que serve"],
        [
            ["Tesouro Selic", "Diária", "Baixo", "Tabela regressiva", "Reserva"],
            ["CDB 100% CDI", "Varia por título", "Baixo, com FGC", "Tabela regressiva", "Reserva, se diário"],
            ["LCI / LCA", "Após carência", "Baixo, com FGC", "Depende da emissão**", "Médio prazo"],
            ["Ações", "Venda em bolsa", "Alto", "15% sobre o lucro*", "Longo prazo"],
            ["FIIs", "Venda em bolsa", "Médio a alto", "Renda isenta*", "Renda mensal"],
        ],
        [0.17, 0.18, 0.18, 0.27, 0.20],
    )
    report.paragraph(
        "* Ações: em operações comuns, há isenção quando as vendas do mês somam até R$ 20 mil; "
        "day trade paga 20%. FIIs: o rendimento mensal é isento quando o fundo cumpre os "
        "requisitos legais; o lucro na venda das cotas paga 20%.", 8,
    )
    report.paragraph(
        "** LCI e LCA emitidas e integralizadas até 31/12/2026 são isentas de IR para pessoa "
        "física, mesmo se negociadas depois. As emitidas a partir de 01/01/2027 têm IR retido "
        "de 5% sobre o rendimento (Lei 15.588/2026, arts. 36, 38 e 40). A mudança também "
        "vale para CRI e CRA.", 8,
    )
    report.paragraph("Tabela regressiva do Imposto de Renda (sobre o rendimento):")
    report.table(
        ["Tempo aplicado", "Alíquota"],
        [["Até 180 dias", "22,5%"], ["De 181 a 360 dias", "20%"],
         ["De 361 a 720 dias", "17,5%"], ["Acima de 720 dias", "15%"]],
        [0.6, 0.4],
        right=[1],
    )
    report.paragraph(
        "Resgates com menos de 30 dias ainda pagam IOF sobre o rendimento. O Tesouro Selic tem "
        "taxa de custódia da B3 de 0,20% ao ano sobre o que passa de R$ 10 mil."
    )

    report.heading("4. Checklist do primeiro investimento")
    report.bullets(
        [
            "Quitar ou renegociar dívidas caras, como rotativo do cartão e cheque especial.",
            "Anotar quanto entra e quanto sai por mês.",
            "Definir a reserva de emergência: em geral, de 3 a 6 meses de gastos.",
            "Escolher o objetivo e o prazo antes de escolher o produto.",
            "Abrir conta em instituição autorizada pelo Banco Central ou pela CVM.",
            "Conferir prazo de resgate, imposto, taxas e cobertura do FGC.",
            "Desconfiar de promessa de ganho alto e garantido.",
            "Começar com um valor pequeno e repetir todo mês.",
        ]
    )

    report.heading("Aviso")
    report.paragraph(
        "Material exclusivamente educativo. Não é recomendação de compra ou venda, oferta ou "
        "consultoria de valores mobiliários, atividades que exigem registro na CVM. Os números "
        "são hipotéticos e rentabilidade passada ou simulada não garante resultado futuro. "
        "Regras de impostos e de proteção mudam: confira as fontes oficiais (gov.br/cvm, "
        "bcb.gov.br, fgc.org.br e tesourodireto.com.br) antes de decidir."
    )
    return report.render()
