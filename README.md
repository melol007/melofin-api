# melofin-api

API de triagem fiscal, conciliação e auditoria, ferramentas de pessoa física e dados de mercado,
com FastAPI e Python 3.12. É um projeto de portfólio voltado a controladoria, auditoria, FP&A e
TaxTech.

**É uma ferramenta de triagem e de preparação de workpapers, não um sistema de registro
contábil.** Nenhuma rota efetua pagamento, altera ERP, transmite obrigação, consulta a SEFAZ
ou emite parecer tributário. Todo resultado precisa de revisão humana.

## Rotas

A documentação interativa fica em `/docs`.

| Rota | Entrada | Saída |
|---|---|---|
| `GET /healthz`, `GET /api/v1/health` | — | estado do serviço |
| `POST /api/v1/fiscal/nfe/analyze` | `file`: XML de NF-e/NFC-e 4.00 ou ZIP de XMLs | campos ausentes, divergências aritméticas, duplicidades |
| `POST /api/v1/rtc/check` | `file`: XML; `reference_date` opcional | alertas de regras IBS/CBS versionadas, com fonte e vigência |
| `POST /api/v1/reconciliation/ofx-csv` | `ofx_file`, `csv_file` | sugestões de conciliação, ambiguidades e não conciliados |
| `POST /api/v1/audit/journal-anomalies` | `file`: CSV; `seed` e limiares | exceções e amostra reproduzível |
| `POST /api/v1/ap/three-way-match` | ao menos duas entre `xml_file`, `csv_file`, `ofx_file` | divergências de fornecedor, documento, valor, vencimento e liquidação |
| `POST /api/v1/pf/financiamento` | JSON | SAC e Price, evolução do saldo e amortização extra |
| `POST /api/v1/pf/metas` | JSON | aportes, prazo e saldo em poupança, CDB e Tesouro Selic |
| `POST /api/v1/pf/fatura` | `files`: CSV, OFX, QFX ou PDF | categorias, parcelas, duplicidades, recorrências |
| `POST /api/v1/pf/{financiamento,metas,fatura}/pdf` | igual à análise | relatório em PDF |
| `POST /api/v1/pf/fatura/excel` | igual à fatura | planilha `.xlsx` com fórmulas e gráficos |
| `GET /api/v1/educacao/guia-pdf` | — | Guia Prático de Investimentos para Iniciantes em PDF |
| `GET /api/v1/market/quotes` | — | cotações de demonstração, isoladas dos módulos contábeis |
| `GET /api/v1/market/currencies` | — | dólar, euro, libra, bitcoin e ethereum em reais |
| `GET /api/v1/market/indicators` | — | meta Selic, CDI, IPCA e TR (Banco Central) |
| `GET /api/v1/market/stocks` | — | principais ações da B3, com atraso |

Erros seguem o formato `{"error": {"code", "message", "details": []}}`, sem stack trace. Em
`/docs`, cada rota de envio lista os erros 400, 413, 415, 422, 429 e 500 e traz um exemplo de
arquivos e resposta. Falha do provedor de cotações não é erro HTTP: vem no campo `failure`.

Toda análise informa a versão dos critérios usados: `rules_version` (e
`matching_rules_version` no three-way match) ou, na RTC, `catalog_version`.

Exemplo com um razão fictício em `razao.csv`:

```
data;valor;documento;fornecedor
14/03/2026;5.000,00;NF 123;Fornecedor Ficticio Ltda
```

```bash
curl -F "file=@razao.csv" -F "seed=42" http://127.0.0.1:8000/api/v1/audit/journal-anomalies
```

Quando cabeçalhos, decimais ou datas do CSV são ambíguos, a API responde 422 e pede o
mapeamento (`date_column`, `amount_column`, `decimal_format`, `date_format` e afins).

## Simulador de financiamento

```json
{"asset_value": "300000.00", "down_payment": "60000.00", "rate_percent": "10.5",
 "rate_period": "annual", "term_months": 360, "system": "both", "monthly_income": "12000.00",
 "extra_amortizations": [{"month": 24, "amount": "10000.00"}], "extra_strategy": "reduce_term"}
```

- Taxa em porcentagem. Anual `effective` (padrão): `(1 + a)^(1/12) - 1`; `nominal`: `a / 12`.
- Parcelas mensais postecipadas. Juros do mês: saldo x taxa, ao centavo (meio para cima).
- Price: `PMT = P x i / (1 - (1 + i)^-n)`. SAC: cota `P / n`. Ambas arredondadas para o
  centavo acima; a última parcela quita o saldo.
- Amortização extra vale depois da parcela do mês, limitada ao saldo. `reduce_term` mantém a
  parcela ou a cota; `reduce_payment` recalcula pelos meses que faltam.
- Limites: prazo de até 420 meses, financiado mínimo de 100,00, taxa mensal de até 100% e, na
  Price, `(1 + i)^n` de até 1000.
- `asset_type` (`auto` ou `imovel`) é opcional e só identifica a simulação.
- `recommended_minimum_income`: maior parcela dividida por 0,30, por sistema.
- `amortization_impact`: meses reduzidos, juros economizados e a queda da parcela no mês
  seguinte à última amortização extra.
- Não inclui seguros, tarifas, IOF nem correção do saldo (TR, IPCA). Não é o CET nem aprovação
  de crédito.

## Planejador de metas

```json
{"initial_amount": "1000.00", "months": 24, "target_amount": "20000.00",
 "rates": {"selic_annual_percent": "10", "tr_monthly_percent": "0",
           "cdi_annual_percent": "9.9", "cdb_percent_of_cdi": "100"}}
```

- Informe ao menos dois entre `monthly_contribution`, `months` e `target_amount`; o que faltar é
  calculado. A meta é comparada com o saldo **líquido**. Limite de 600 meses.
- As taxas vêm de quem chama (as do exemplo são fictícias). Cada cenário só aparece com as suas.
- Poupança: `(1 + adicional) x (1 + TR) - 1`; CDB: fator diário do CDI x percentual, meses de 21
  dias úteis; Tesouro Selic: `(1 + Selic)^(1/12) - 1`.
- IR regressivo por aporte, IOF antes de 30 dias, poupança isenta e custódia B3 do Tesouro Selic
  (0,20% a.a. sobre o que passar de 10.000,00). As regras, com fontes e data de consulta, ficam em
  [`app/rules/pf/investments.json`](app/rules/pf/investments.json); revisar até 30/06/2027.

Quando aporte, prazo e meta vêm juntos e a meta não é alcançada, o cenário traz `action_plan`:
quanto falta, o aporte que cumpre o prazo e em quantos meses o aporte atual chegaria lá.

## Raio-X da fatura

Envie um ou mais arquivos no campo `files` (até 5). Opções: `purchase_sign`, `statement_date`
(PDF com datas sem ano), `monthly_budget`, `declared_total` e as mesmas opções de CSV da
conciliação.

- Sinal normalizado: compra positiva. No CSV com os dois sinais, sem uma linha de pagamento que
  mostre qual é a compra, é preciso informar `purchase_sign`. No OFX, débito é a compra.
- Categorias por termos, em [`app/rules/pf/categories.json`](app/rules/pf/categories.json), com o
  termo usado e a confiança. Sem termo conhecido: `outros`.
- Duplicidade `confirmed` (mesmo FITID, data e valor) sai das somas; `possible` só é apontada.
- Recorrência: mesmo estabelecimento em meses diferentes, com variação de até 10%. Atípico: acima
  de 3 vezes a mediana e de 100,00, a partir de 8 compras.
- PDF: só com texto (sem OCR e sem senha), até 30 páginas, em processo separado com limite de
  15 segundos, um por vez. Linhas com data que não casam viram `issues`.

## Fatura x renda

`monthly_income` (opcional) acrescenta `income_analysis`: percentual da renda comprometido, por
categoria e por grupo (50/30/20). Os tetos são referência de organização, não recomendação.
Períodos acima de 45 dias usam a média mensal.

## Relatórios em PDF

`/pf/financiamento/pdf`, `/pf/metas/pdf` e `/pf/fatura/pdf` recebem exatamente a mesma entrada da
análise e recalculam no servidor: não se envia resultado pronto nem HTML. Cada página traz a data
de geração (horário de Brasília) e a versão das regras. São gerados em memória com `pydyf`
(Python puro) e fontes padrão do PDF; caracteres fora do Windows-1252 saem como `?`. A fatura
lista todos os lançamentos. Os relatórios trazem gráficos vetoriais. Não há PDF para PJ.

Em faturas PDF com o cabeçalho `TRANSAÇÕES` (padrão Nubank), só valem as linhas depois dele
que começam com `DD MMM`, e o pagamento da fatura anterior é ignorado.

## Privacidade e retenção zero

- Os arquivos são processados em memória e descartados após a resposta. Não há banco de dados
  nem gravação de uploads ou resultados.
- Logs não recebem conteúdo de arquivos, CPF/CNPJ, dados bancários ou chave de acesso. O access
  log fica desligado na configuração de deploy.
- Respostas de upload usam `Cache-Control: no-store`.
- Conciliação, auditoria e AP não devolvem nomes, memos ou contas: identificam registros pela
  linha ou posição. A análise de NF-e devolve número, série e chave mascarada.
- O Raio-X da fatura é a exceção: devolve (e imprime no PDF) as descrições dos lançamentos a quem
  enviou o arquivo, porque são o objeto da análise.
- XML com DTD ou entidade externa é recusado. ZIPs são lidos sem extração para o disco, com
  limites de quantidade, tamanho e compressão.

O serviço é público e demonstrativo. **Envie apenas dados fictícios.** A infraestrutura de
hospedagem tem suas próprias políticas, fora do controle desta aplicação.

## Limites

| Item | Limite |
|---|---|
| Arquivo / requisição | 5 MiB / 10 MiB |
| ZIP | 100 membros, 2 MiB cada, 20 MiB descompactado, razão 100 |
| CSV e OFX | 20.000 linhas ou lançamentos |
| Raio-X da fatura | 5 arquivos e 5.000 lançamentos; PDF com 30 páginas e 15 s de leitura |
| Financiamento / metas | 420 meses / 600 meses |
| Envios (`POST`) | 30 por minuto por cliente, 120 no total |

O limite por cliente usa `X-Forwarded-For`, que pode ser falsificado; só o teto global é
garantido. Os contadores zeram quando o processo reinicia.

## Limitações

- Não valida XSD nem assinatura e não consulta autorização de documentos.
- A composição do `vNF` não é conferida. A tolerância aritmética por item é um critério interno.
- O catálogo RTC tem **uma regra** (presença do grupo `IBSCBS`, NT 2025.002-RTC v1.61), com
  duas revisões, ambas só para o regime normal (CRT 3): 03/08/2026 a 31/12/2026 e 01/01/2027 a
  **30/06/2027**. A segunda data é de revisão do catálogo, não um prazo legal; depois dela, a
  regra deixa de se aplicar até ser revisada.
- A NT v1.61 não tem data para ativar essa validação em produção. O Simples Nacional fica fora
  até haver orientação técnica.
- Não há alíquotas, enquadramento ou crédito de IBS/CBS/IS.
- No three-way match, o sinal dos títulos é o do saldo do CSV; o oposto é estorno. Nota de
  homologação não comprova título, e nota de ajuste, devolução, crédito ou débito não é tratada
  como compra. Com XML, extrato em moeda diferente de BRL é recusado.
- CSV sem nenhuma linha legível é recusado (`no_valid_rows`).
- Conciliação e AP são heurísticas, não calibradas com dados reais. Parciais exigem o número do
  documento no extrato. O OFX não foi testado com arquivos de um banco real.
- O CSV aceita uma coluna de valor com sinal; débito e crédito separados não são suportados.
- Sinais de auditoria, inclusive Benford, não provam erro nem fraude.
- CT-e e NFS-e ainda não são suportados.

## Arquitetura

```
app/
  main.py      criação da aplicação e middlewares
  core/        configuração, erros, upload, ZIP, limite de requisições
  api/         rotas HTTP
  schemas/     contratos de entrada e saída
  modules/     lógica de negócio: fiscal, rtc, reconciliation, audit, ap, pf, market, reports
  rules/       regras versionadas em JSON: rtc (IBS/CBS) e pf (tributos e categorias)
tests/         testes com dados sintéticos
docs/          relatório das etapas
```

Valores financeiros dos arquivos usam `Decimal`. Não há IA generativa em tempo de execução.

## Execução local

No PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

## Configuração

| Variável | Padrão | Uso |
|---|---|---|
| `MELOFIN_ENVIRONMENT` | `development` | `development`, `test` ou `production` |
| `MELOFIN_CORS_ALLOWED_ORIGINS` | `https://melofin.tech,https://www.melofin.tech` | lista separada por vírgulas; `*` é recusado |
| `MELOFIN_MARKET_FEED_ENABLED` | `true` (`false` no `render.yaml`) | `false` devolve cotações fictícias |
| `MELOFIN_FX_FEED_ENABLED` | `true` (`false` no `render.yaml`) | moedas e cripto |
| `MELOFIN_INDICATORS_FEED_ENABLED` | `true` | indicadores do Banco Central |
| `MELOFIN_BRAPI_TOKEN` | — | sem ele, só quatro ações de teste |
| `MELOFIN_AWESOMEAPI_TOKEN` | — | opcional; aumenta o limite da fonte |
| `MELOFIN_MAX_UPLOAD_BYTES` | `5242880` | limite por arquivo |
| `MELOFIN_MAX_REQUEST_BYTES` | `10485760` | limite por requisição |

### Cotações

Com o feed ligado, a API consulta a [brapi](https://brapi.dev) para PETR4, MGLU3, VALE3 e
ITUB4, com cache de 4 horas. Os
[termos da brapi](https://brapi.dev/legal/terms-of-use) restringem a redistribuição dos dados:
obtenha autorização antes de ligar o feed em um serviço público.

### Moedas, indicadores e ações

| Rota | Fonte | Cache | Situação para uso público |
|---|---|---|---|
| `/market/currencies` | AwesomeAPI | 5 min | termos de redistribuição não confirmados |
| `/market/indicators` | BCB SGS 432, 4389, 433, 13522, 226 | 6 h | catalogado como ODbL, com atribuição |
| `/market/stocks` | brapi | 12 h | redistribuição exige acordo escrito |

Nada é tempo real. Cada item traz a referência da fonte (`provider_time`, `reference_date` ou
`market_time`), a hora da consulta (`fetched_at`) e a idade. Valor antigo sai como `stale` e, após
o limite, como `unavailable`. Falha do provedor responde 200 com `failure`. Sem feed, os valores
são fictícios e marcados `demo`. No plano gratuito da brapi (1.000 requisições por mês), as dez
ações a cada 12 horas usam cerca de 600, sem contar reinícios do serviço.

## Deploy no Render (Free)

O [render.yaml](render.yaml) descreve o serviço. No painel do Render, crie um Blueprint a
partir do repositório.

- O serviço hiberna após 15 minutos sem tráfego e leva cerca de um minuto para acordar. Não há
  keep-alive artificial.
- O filesystem é efêmero, e o cache de cotações se perde a cada reinício.

Checklist:

- [ ] `pytest` passando no commit publicado
- [ ] `/healthz` responde com `"environment": "production"`
- [ ] `/api/v1/market/quotes` responde com `"mode": "demonstration"`, assim como `stocks` e
  `currencies`; `indicators` responde com `"mode": "live_feed"`
- [ ] Um PDF fictício com texto é lido em `/api/v1/pf/fatura` (o limite de memória só vale no Linux)
- [ ] Um relatório em `/api/v1/pf/financiamento/pdf` abre
- [ ] Um upload fictício funciona e a resposta tem `Cache-Control: no-store`
- [ ] CORS aceita `https://melofin.tech` e recusa outras origens
- [ ] Conferir qual IP chega em `X-Forwarded-For`
- [ ] Revisar a vigência do catálogo RTC e das regras de
  [`app/rules/pf`](app/rules/pf/investments.json) (até 30/06/2027)
