# Relatório das etapas 1 a 10

Data: 18/12/2026. Escopo: expansão do `melofin-api` para PF, PJ e Mercado. Os repositórios
`melofin-web` e `melofin-skills` não foram alterados.

## Entregas

| Etapa | Entrega | Commit |
|---|---|---|
| 1 a 4 | Regra RTC 2027 (CRT 3), correção de erros 500, correções contábeis no three-way e na conciliação, erros e exemplos no OpenAPI, versão das regras | `230bf04` |
| 5 | Simulador de financiamento SAC e Price | `fc552d9` |
| 6 | Planejador de metas | `f155509` |
| 7 | Raio-X da fatura (CSV, OFX, PDF) | `d345627` |
| 8 | Moedas, cripto, indicadores e ações | `e33f864` |
| 9 | Relatórios em PDF (PF) | `16c4144` |
| 10 | README, variáveis e este relatório | commit deste arquivo |

## Endpoints

Novos:

- `POST /api/v1/pf/financiamento`, `/pf/metas`, `/pf/fatura`
- `POST /api/v1/pf/financiamento/pdf`, `/pf/metas/pdf`, `/pf/fatura/pdf`
- `GET /api/v1/market/currencies`, `/market/indicators`, `/market/stocks`

Existentes: mesmos caminhos e mesma entrada. Mudanças de comportamento:

- Campos novos: `rules_version`, `matching_rules_version` (three-way), `notices` e `credit_lines`.
- Three-way: nota de homologação não comprova título; nota que não é compra é sinalizada;
  estornos entram com o sinal correto; com XML, extrato fora de BRL é recusado.
- Conciliação: parcelas são consideradas na citação do documento; CSV sem linha legível é recusado.
- RTC: `taxes` sai sempre em ordem alfabética.
- `GET /api/v1/market/quotes`: contrato inalterado.

## Arquivos principais

| Área | Arquivos |
|---|---|
| PF | `app/modules/pf/`, `app/api/pf.py`, `pf_invoice.py`, `app/schemas/pf.py`, `pf_invoice.py` |
| Mercado | `app/modules/market/feed.py`, `providers.py`, `app/api/market_data.py`, `app/schemas/market.py` |
| Relatórios | `app/modules/reports/`, `app/api/pf_reports.py` |
| Contratos | `app/api/contracts.py`, `app/api/examples.py` |
| Regras | `app/rules/rtc/catalog.json`, `app/rules/pf/investments.json`, `categories.json` |
| Configuração | `app/core/config.py`, `render.yaml`, `pyproject.toml`, `README.md` |

## Decisões

- Sem pandas e sem yfinance, por causa dos 512 MB do Render Free.
- Dinheiro em `Decimal`; o servidor recalcula tudo, inclusive nos relatórios.
- PDF: leitura com `pypdf` em processo separado; escrita com `pydyf`. Ambos em Python puro.
- Taxas nunca são presumidas no planejador de metas.
- Simples Nacional fica fora da regra RTC até haver orientação técnica.
- Fontes com redistribuição restrita ou não confirmada ficam desligadas no `render.yaml`. O
  serviço publicado não aplicou o valor de moedas do arquivo: `MELOFIN_FX_FEED_ENABLED=false` foi
  definido direto no painel do Render em 18/12/2026. Confira as variáveis no painel após mudar o
  `render.yaml`.

## Variáveis de ambiente novas

`MELOFIN_FX_FEED_ENABLED`, `MELOFIN_INDICATORS_FEED_ENABLED`, `MELOFIN_BRAPI_TOKEN` e
`MELOFIN_AWESOMEAPI_TOKEN`. Padrões e uso no README. Tokens ficam só no servidor.

Dependências novas: `pypdf==7.4.1` e `pydyf==0.13.0`.

## Testes

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
```

Antes das mudanças: 242 aprovados. Ao final: 446 aprovados, nenhuma falha, 1 aviso de
depreciação do `httpx` no `TestClient`. Rodados no Windows com Python 3.12. Não usam rede.

Além dos testes: o pacote montado inclui módulos e arquivos de regras; uma consulta real a cada
fonte de mercado retornou sem falha; a primeira página de cada relatório foi conferida em imagem.

## Pendências e o que não foi verificado

- **Linux e Render:** em produção, um PDF fictício de uma página foi lido (4,3 s) e um relatório
  de financiamento foi gerado (0,5 s). PDFs grandes, o limite de memória sob carga e o consumo no
  plano gratuito não foram medidos.
- **Indicadores em produção:** em 18/12/2026, meta Selic (432) e IPCA de 12 meses (13522) saíram
  `unavailable` em duas consultas com cinco minutos de intervalo. As outras três séries vieram.
  A causa não foi investigada.
- **Dados reais:** faturas, extratos OFX, categorias e heurísticas não foram calibrados com
  arquivos de bancos.
- **Séries do BCB:** só a 432 foi confirmada no catálogo oficial; 4389, 433, 13522 e 226 foram
  conferidas apenas pela coerência dos valores.
- **Termos de uso:** a brapi proíbe redistribuição sem acordo escrito; os termos da AwesomeAPI
  não foram encontrados; o texto de direitos autorais do BCB não foi lido.
- **Regras tributárias:** conferidas em fontes oficiais em 18/12/2026, sem validação por
  profissional. Revisar até 30/06/2027.
- **Frontend:** o `melofin-web` não exibe os `notices` do three-way nem usa as rotas e os PDFs
  novos. As Skills consomem apenas o que já consumiam.
- **Fora do escopo entregue:** relatórios em PDF para PJ, OCR, CT-e, NFS-e e autenticação.

Nada aqui representa homologação, validação fiscal oficial ou recomendação de investimento.
