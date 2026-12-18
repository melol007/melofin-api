"""Exemplos do OpenAPI. Dados fictícios; `tests/test_contracts.py` confere que os arquivos
de request produzem exatamente as responses abaixo."""

import json

REQUESTS = {
    "invoice": {
        "files": ("fatura.csv", """\
date,title,amount
2026-10-05,NETFLIX.COM,39.90
2026-11-05,NETFLIX.COM,39.90
2026-11-12,Supermercado Ficticio,250.00
2026-11-15,Loja Ficticia - Parcela 2/3,100.00
2026-11-20,Pagamento recebido,-300.00"""),
    },
    "nfe": {
        "file": ("nota.xml", """\
<NFe xmlns="http://www.portalfiscal.inf.br/nfe">
<infNFe Id="NFe11111111111111111111111111111111111111111111" versao="4.00">
<ide><mod>55</mod><serie>1</serie><nNF>123</nNF><dhEmi>2026-12-01T10:00:00-03:00</dhEmi><tpAmb>1</tpAmb></ide>
<emit><CNPJ>99999999999999</CNPJ><xNome>Fornecedor Ficticio Ltda</xNome></emit>
<det nItem="1"><prod><cProd>A1</cProd><NCM>00000000</NCM><CFOP>5102</CFOP><qCom>1.0000</qCom><vUnCom>100.00</vUnCom><vProd>100.00</vProd><indTot>1</indTot></prod></det>
<total><ICMSTot><vProd>100.01</vProd><vDesc>0.00</vDesc><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vOutro>0.00</vOutro><vNF>100.01</vNF></ICMSTot></total>
</infNFe>
</NFe>"""),
    },
    "rtc": {
        "file": ("nota.xml", """\
<NFe xmlns="http://www.portalfiscal.inf.br/nfe">
<infNFe Id="NFe11111111111111111111111111111111111111111111" versao="4.00">
<ide><mod>55</mod><serie>1</serie><nNF>123</nNF><dhEmi>2026-12-01T10:00:00-03:00</dhEmi><tpAmb>1</tpAmb><finNFe>1</finNFe><idDest>1</idDest></ide>
<emit><CNPJ>99999999999999</CNPJ><xNome>Fornecedor Ficticio Ltda</xNome><CRT>3</CRT></emit>
<det nItem="1"><prod><cProd>A1</cProd><NCM>00000000</NCM><CFOP>5102</CFOP><qCom>1.0000</qCom><vUnCom>100.00</vUnCom><vProd>100.00</vProd><indTot>1</indTot></prod></det>
<total><ICMSTot><vProd>100.00</vProd><vDesc>0.00</vDesc><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vOutro>0.00</vOutro><vNF>100.00</vNF></ICMSTot></total>
</infNFe>
</NFe>"""),
    },
    "reconciliation": {
        "ofx_file": ("extrato.ofx", """\
OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKTRANLIST>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261211
<TRNAMT>-100.00
<FITID>A1
<MEMO>PAGTO NF 123
</STMTTRN>
</BANKTRANLIST>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""),
        "csv_file": ("razao.csv", """\
data;valor;documento
2026-12-11;-100,00;NF 123
"""),
    },
    "audit": {
        "file": ("razao.csv", """\
data;valor;documento;fornecedor
14/12/2026;5.000,00;NF 123;Fornecedor Ficticio Ltda
"""),
    },
    "three_way": {
        "xml_file": ("nota.xml", """\
<NFe xmlns="http://www.portalfiscal.inf.br/nfe">
<infNFe Id="NFe11111111111111111111111111111111111111111111" versao="4.00">
<ide><mod>55</mod><serie>1</serie><nNF>123</nNF><dhEmi>2026-12-01T10:00:00-03:00</dhEmi><tpAmb>1</tpAmb></ide>
<emit><CNPJ>99999999999999</CNPJ><xNome>Fornecedor Ficticio Ltda</xNome></emit>
<det nItem="1"><prod><cProd>A1</cProd><NCM>00000000</NCM><CFOP>5102</CFOP><qCom>1.0000</qCom><vUnCom>100.00</vUnCom><vProd>100.00</vProd><indTot>1</indTot></prod></det>
<total><ICMSTot><vProd>100.00</vProd><vDesc>0.00</vDesc><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vOutro>0.00</vOutro><vNF>100.00</vNF></ICMSTot></total>
</infNFe>
</NFe>"""),
        "csv_file": ("titulos.csv", """\
data;valor;documento;cnpj;vencimento
01/12/2026;100,00;NF 123;99999999999999;15/12/2026
"""),
        "ofx_file": ("extrato.ofx", """\
OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKTRANLIST>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261211
<TRNAMT>-100.00
<FITID>A1
<MEMO>PAGTO NF 123
</STMTTRN>
</BANKTRANLIST>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""),
    },
}

JSON_REQUESTS = {
    "financing": {"asset_value": "1500.00", "down_payment": "300.00", "rate_percent": "1", "rate_period": "monthly", "term_months": 3, "system": "both", "monthly_income": "5000.00"},
    "goals": {"initial_amount": "1000.00", "monthly_contribution": "500.00", "months": 3, "target_amount": "2500.00", "rates": {"selic_annual_percent": "10", "tr_monthly_percent": "0", "cdi_annual_percent": "9.9", "cdb_percent_of_cdi": "100"}},
}

RESPONSES = {
    "invoice": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "files": [
    {
      "index": 0,
      "kind": "csv",
      "sha256": "48a1d97c33462eb11968beef0b7e6510f921ed9870e647ba7a1e5e260a52f1e1",
      "status": "read",
      "entries": 5
    }
  ],
  "summary": {
    "period_start": "2026-10-05",
    "period_end": "2026-11-20",
    "purchases": "429.80",
    "refunds": "0.00",
    "net_spending": "429.80",
    "payments": "300.00",
    "future_installments": "100.00",
    "declared_total": null,
    "difference_to_declared": null
  },
  "by_category": [
    {
      "name": "alimentacao",
      "total": "250.00",
      "count": 1,
      "percent": "58.17"
    },
    {
      "name": "compras",
      "total": "100.00",
      "count": 1,
      "percent": "23.27"
    },
    {
      "name": "assinaturas",
      "total": "79.80",
      "count": 2,
      "percent": "18.57"
    }
  ],
  "by_month": [
    {
      "name": "2026-10",
      "total": "39.90",
      "count": 1,
      "percent": "9.28"
    },
    {
      "name": "2026-11",
      "total": "389.90",
      "count": 3,
      "percent": "90.72"
    }
  ],
  "top_merchants": [
    {
      "name": "SUPERMERCADO FICTICIO",
      "total": "250.00",
      "count": 1,
      "percent": "58.17"
    },
    {
      "name": "LOJA FICTICIA",
      "total": "100.00",
      "count": 1,
      "percent": "23.27"
    },
    {
      "name": "NETFLIX.COM",
      "total": "79.80",
      "count": 2,
      "percent": "18.57"
    }
  ],
  "top_merchants_percent": "100.00",
  "recurring": [
    {
      "merchant": "NETFLIX.COM",
      "months": [
        "2026-10",
        "2026-11"
      ],
      "typical_amount": "39.90",
      "confidence": "medium",
      "entries": [
        0,
        1
      ]
    }
  ],
  "atypical": [],
  "budget": [],
  "entries": [
    {
      "id": 0,
      "file": 0,
      "position": 2,
      "date": "2026-10-05",
      "amount": "39.90",
      "description": "NETFLIX.COM",
      "merchant": "NETFLIX.COM",
      "kind": "purchase",
      "category": "assinaturas",
      "category_confidence": "high",
      "matched_rule": "NETFLIX",
      "installment_number": null,
      "installment_total": null,
      "duplicate_of": null,
      "duplicate_status": null,
      "atypical": false
    },
    {
      "id": 1,
      "file": 0,
      "position": 3,
      "date": "2026-11-05",
      "amount": "39.90",
      "description": "NETFLIX.COM",
      "merchant": "NETFLIX.COM",
      "kind": "purchase",
      "category": "assinaturas",
      "category_confidence": "high",
      "matched_rule": "NETFLIX",
      "installment_number": null,
      "installment_total": null,
      "duplicate_of": null,
      "duplicate_status": null,
      "atypical": false
    },
    {
      "id": 2,
      "file": 0,
      "position": 4,
      "date": "2026-11-12",
      "amount": "250.00",
      "description": "Supermercado Ficticio",
      "merchant": "SUPERMERCADO FICTICIO",
      "kind": "purchase",
      "category": "alimentacao",
      "category_confidence": "medium",
      "matched_rule": "SUPERMERCADO",
      "installment_number": null,
      "installment_total": null,
      "duplicate_of": null,
      "duplicate_status": null,
      "atypical": false
    },
    {
      "id": 3,
      "file": 0,
      "position": 5,
      "date": "2026-11-15",
      "amount": "100.00",
      "description": "Loja Ficticia - Parcela 2/3",
      "merchant": "LOJA FICTICIA",
      "kind": "purchase",
      "category": "compras",
      "category_confidence": "medium",
      "matched_rule": "LOJA",
      "installment_number": 2,
      "installment_total": 3,
      "duplicate_of": null,
      "duplicate_status": null,
      "atypical": false
    },
    {
      "id": 4,
      "file": 0,
      "position": 6,
      "date": "2026-11-20",
      "amount": "-300.00",
      "description": "Pagamento recebido",
      "merchant": "PAGAMENTO RECEBIDO",
      "kind": "payment",
      "category": "outros",
      "category_confidence": "low",
      "matched_rule": null,
      "installment_number": null,
      "installment_total": null,
      "duplicate_of": null,
      "duplicate_status": null,
      "atypical": false
    }
  ],
  "issues": [],
  "income_analysis": null,
  "limitations": [
    "Categorias são sugeridas por termos na descrição e podem estar erradas.",
    "PDF é lido por texto, sem OCR; o leiaute pode fazer linhas passarem despercebidas. Confira o total com o da fatura.",
    "Recorrências, valores atípicos e parcelas futuras são indícios, não confirmação.",
    "Nada é armazenado: cada envio é analisado sozinho. Não é recomendação financeira."
  ]
}
"""),

    "nfe": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "summary": {
    "received": 1,
    "parsed": 1,
    "rejected": 0,
    "issues": 0,
    "findings": 1
  },
  "documents": [
    {
      "index": 0,
      "sha256": "3669fad9171ac59741f48ebed2110d99280355d3ffe21d9f19550a1971e25b17",
      "status": "parsed",
      "error_code": null,
      "model": "55",
      "series": "1",
      "number": "123",
      "masked_access_key": "11**************************************1111",
      "issued_at": "2026-12-01T10:00:00-03:00",
      "environment": "1",
      "has_protocol": false,
      "item_count": 1,
      "invoice_total": "100.01",
      "issues": [],
      "findings": [
        {
          "code": "total_mismatch",
          "path": "total/ICMSTot/vProd",
          "severity": "human_review_required",
          "expected": "100.00",
          "found": "100.01",
          "documents": []
        }
      ],
      "truncated": false
    }
  ],
  "batch_findings": [],
  "xsd_validation": "not_performed",
  "signature_validation": "not_performed",
  "sefaz_authorization": "not_checked",
  "limitations": [
    "Triagem técnica: não é parecer tributário nem comprova autorização do documento.",
    "XSD, assinatura digital e situação na SEFAZ não são verificados.",
    "A composição do vNF não é conferida; itens de serviço podem gerar falso positivo nas somas."
  ]
}
"""),
    "rtc": json.loads(r"""
{
  "catalog_version": "2026.12.18-1",
  "reference_date": "2026-12-01",
  "reference_date_source": "issue_date",
  "model": "55",
  "context": {
    "crt": "3",
    "finNFe": "1",
    "idDest": "1"
  },
  "item_count": 1,
  "status": "alerts",
  "applied_rules": [
    {
      "rule_id": "NFE-IBSCBS-GRUPO",
      "revision": 1,
      "effective_from": "2026-08-03",
      "effective_to": "2026-12-31",
      "taxes": [
        "CBS",
        "IBS"
      ],
      "scope": "Operação interna ou interestadual, finalidade normal, emitente do regime normal (CRT 3), fatos geradores de 2026",
      "source": {
        "url": "https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=YtdheW9Fohk=",
        "act": "NT 2025.002-RTC v1.61 (dez/2026); datas do Ato Conjunto RFB/CGIBS nº 4/2026, alterado pelo nº 7/2026",
        "provision": "NT: regra de validação UB12-10. Ato Conjunto nº 4: art. 1º, I, II e §§ 1º a 3º",
        "consulted_on": "2026-12-16"
      }
    }
  ],
  "alerts": [
    {
      "code": "required_field_missing",
      "severity": "human_review_required",
      "items": [
        1
      ],
      "message": "Grupo IBSCBS não informado no item. Confirmar: a NT marca a rejeição UB12-10 em produção como implementação futura (o histórico da própria nota cita 03/08/2026). Combustíveis sujeitos à tributação monofásica são exceção.",
      "rule": {
        "rule_id": "NFE-IBSCBS-GRUPO",
        "revision": 1,
        "effective_from": "2026-08-03",
        "effective_to": "2026-12-31",
        "taxes": [
          "CBS",
          "IBS"
        ],
        "scope": "Operação interna ou interestadual, finalidade normal, emitente do regime normal (CRT 3), fatos geradores de 2026",
        "source": {
          "url": "https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=YtdheW9Fohk=",
          "act": "NT 2025.002-RTC v1.61 (dez/2026); datas do Ato Conjunto RFB/CGIBS nº 4/2026, alterado pelo nº 7/2026",
          "provision": "NT: regra de validação UB12-10. Ato Conjunto nº 4: art. 1º, I, II e §§ 1º a 3º",
          "consulted_on": "2026-12-16"
        }
      }
    }
  ],
  "limitations": [
    "Verifica somente as regras listadas em applied_rules; não é parecer nem atesta conformidade.",
    "Não calcula IBS, CBS ou IS e não julga alíquota, classificação ou crédito.",
    "A data de emissão pode não coincidir com a data do fato gerador; informe reference_date."
  ]
}
"""),
    "reconciliation": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "summary": {
    "bank_transactions": 1,
    "ledger_rows": 1,
    "matches": 1,
    "ambiguous": 0,
    "unmatched_bank": 0,
    "unmatched_ledger": 0,
    "rejected_bank": 0,
    "rejected_ledger": 0
  },
  "interpretation": {
    "delimiter": ";",
    "decimal_format": "br",
    "date_format": "iso",
    "ledger_sign": "same",
    "window_days": 3
  },
  "bank": [
    {
      "position": 1,
      "statement": 0,
      "date": "2026-12-11",
      "amount": "-100.00",
      "currency": "BRL"
    }
  ],
  "ledger": [
    {
      "line": 2,
      "date": "2026-12-11",
      "amount": "-100.00"
    }
  ],
  "matches": [
    {
      "kind": "one_to_one",
      "basis": "reference",
      "bank": [
        1
      ],
      "ledger": [
        2
      ],
      "difference": "0.00"
    }
  ],
  "ambiguous": [],
  "unmatched_bank": [],
  "unmatched_ledger": [],
  "duplicate_bank": [],
  "duplicate_ledger": [],
  "bank_issues": [],
  "ledger_issues": [],
  "limitations": [
    "São sugestões para revisão: nenhum lançamento é dado como conciliado.",
    "Parciais e agrupamentos exigem o número do documento no texto do extrato.",
    "Colunas separadas de débito e crédito não são suportadas."
  ]
}
"""),
    "audit": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "file_sha256": "037c9fe44ac2ee4e69a19d3ab464dac44c15ee51babd1b5e1313caed6e6275b1",
  "rows_analyzed": 1,
  "rows_rejected": 0,
  "total_absolute": "5000.00",
  "delimiter": ";",
  "decimal_format": "br",
  "date_format": "dmy",
  "parameters": {
    "seed": 0,
    "sample_size": 25,
    "outlier_threshold": "3.5",
    "round_multiple": "1000",
    "concentration_threshold": "0.20"
  },
  "findings": [
    {
      "code": "round_amount",
      "lines": [
        2
      ],
      "line_count": 1,
      "metric": null
    },
    {
      "code": "counterparty_concentration",
      "lines": [
        2
      ],
      "line_count": 1,
      "metric": "1.0000"
    }
  ],
  "finding_count": 2,
  "not_evaluated": [
    "high_amount_outlier",
    "account_concentration"
  ],
  "benford": {
    "status": "insufficient_data",
    "rows": 1,
    "observed": [],
    "expected": [],
    "mean_absolute_deviation": null,
    "note": "Sinal exploratório; não é evidência de fraude."
  },
  "sample": [
    {
      "line": 2,
      "date": "2026-12-14",
      "amount": "5000.00"
    }
  ],
  "row_issues": [],
  "limitations": [
    "Sinais de triagem para revisão: não provam erro nem fraude.",
    "Feriados não são considerados; fim de semana é sábado e domingo.",
    "Em partida dobrada, débito e crédito podem aparecer como documento repetido.",
    "A amostra depende da numeração das linhas: guarde o file_sha256 junto com a seed."
  ]
}
"""),
    "three_way": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "matching_rules_version": "2026.12.18-1",
  "sources": [
    "xml",
    "csv",
    "ofx"
  ],
  "documents": [
    {
      "index": 0,
      "sha256": "975399ba636aaccdb8accd0452ee08472081c25bdf01992f96bd730f4214229a",
      "error_code": null,
      "number": "123",
      "masked_access_key": "11**************************************1111",
      "total": "100.00",
      "parse_issues": 0
    }
  ],
  "invoices": [
    {
      "index": 0,
      "duplicate_of": null,
      "payable_lines": [
        2
      ],
      "supplier": "ok",
      "document": "ok",
      "amount": "ok",
      "due_date": "not_checked",
      "settlement": "paid_off_date",
      "amount_difference": "0.00",
      "payments": [
        1
      ],
      "notices": []
    }
  ],
  "payables": [
    {
      "line": 2,
      "date": "2026-12-01",
      "due_date": "2026-12-15",
      "amount": "100.00",
      "settlement": "paid_off_date",
      "payments": [
        1
      ]
    }
  ],
  "payables_without_invoice": [],
  "credit_lines": [],
  "ambiguous_payables": [],
  "duplicate_payables": [],
  "unmatched_payments": [],
  "row_issues": [],
  "incomplete": false,
  "limitations": [
    "Triagem para revisão: nada é pago, baixado ou dado como conciliado.",
    "Retenções, descontos e juros aparecem como divergência de valor.",
    "O título é ligado à nota pelo primeiro número do documento.",
    "O sinal dos títulos é o do saldo do CSV; o sinal oposto é tratado como estorno.",
    "Estorno só é abatido na liquidação quando há um único título com o mesmo documento.",
    "Nota de ajuste, devolução, crédito ou débito não é relacionada como compra.",
    "Não há validação de XSD, assinatura ou autorização na SEFAZ."
  ]
}
"""),
    "financing": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "financed_amount": "1200.00",
  "down_payment": "300.00",
  "monthly_rate_percent": "1.00000000",
  "term_months": 3,
  "asset_type": null,
  "results": [
    {
      "system": "sac",
      "summary": {
        "months": 3,
        "first_payment": "412.00",
        "last_payment": "404.00",
        "highest_payment": "412.00",
        "total_interest": "24.00",
        "total_extra_amortization": "0",
        "total_paid": "1224.00",
        "total_cost": "1524.00"
      },
      "income_commitment": {
        "first_payment_percent": "8.24",
        "highest_payment_percent": "8.24",
        "note": "Estimativa sobre a renda informada; não é aprovação de crédito."
      },
      "extra_effect": null,
      "recommended_minimum_income": "1373.34",
      "amortization_impact": null,
      "schedule": [
        {
          "month": 1,
          "payment": "412.00",
          "interest": "12.00",
          "amortization": "400.00",
          "extra_amortization": "0",
          "balance": "800.00"
        },
        {
          "month": 2,
          "payment": "408.00",
          "interest": "8.00",
          "amortization": "400.00",
          "extra_amortization": "0",
          "balance": "400.00"
        },
        {
          "month": 3,
          "payment": "404.00",
          "interest": "4.00",
          "amortization": "400.00",
          "extra_amortization": "0",
          "balance": "0.00"
        }
      ]
    },
    {
      "system": "price",
      "summary": {
        "months": 3,
        "first_payment": "408.03",
        "last_payment": "408.02",
        "highest_payment": "408.03",
        "total_interest": "24.08",
        "total_extra_amortization": "0",
        "total_paid": "1224.08",
        "total_cost": "1524.08"
      },
      "income_commitment": {
        "first_payment_percent": "8.16",
        "highest_payment_percent": "8.16",
        "note": "Estimativa sobre a renda informada; não é aprovação de crédito."
      },
      "extra_effect": null,
      "recommended_minimum_income": "1360.10",
      "amortization_impact": null,
      "schedule": [
        {
          "month": 1,
          "payment": "408.03",
          "interest": "12.00",
          "amortization": "396.03",
          "extra_amortization": "0",
          "balance": "803.97"
        },
        {
          "month": 2,
          "payment": "408.03",
          "interest": "8.04",
          "amortization": "399.99",
          "extra_amortization": "0",
          "balance": "403.98"
        },
        {
          "month": 3,
          "payment": "408.02",
          "interest": "4.04",
          "amortization": "403.98",
          "extra_amortization": "0",
          "balance": "0.00"
        }
      ]
    }
  ],
  "assumptions": [
    "Parcelas mensais postecipadas; juros arredondados ao centavo em cada mês.",
    "Parcela ou cota arredondada para o centavo acima; a última quita o saldo."
  ],
  "limitations": [
    "Simulação: não é proposta, oferta nem aprovação de crédito.",
    "Não inclui seguros, tarifas, IOF ou correção do saldo (TR, IPCA); não é o CET.",
    "O contrato da instituição pode usar outra data, contagem de dias ou arredondamento."
  ]
}
"""),
    "goals": json.loads(r"""
{
  "rules_version": "2026.12.18-1",
  "rules_consulted_on": "2026-12-18",
  "solved_for": "balance",
  "scenarios": [
    {
      "product": "poupanca",
      "monthly_rate_percent": "0.50000000",
      "target_reached": true,
      "months": 3,
      "monthly_contribution": "500.00",
      "total_contributed": "2500.00",
      "gross_balance": "2522.59",
      "iof": "0.00",
      "income_tax": "0.00",
      "custody_fee": "0.00",
      "net_balance": "2522.59",
      "net_gain": "22.59",
      "action_plan": null,
      "evolution": [
        {
          "month": 1,
          "contributed": "1500.00",
          "gross_balance": "1505.00"
        },
        {
          "month": 2,
          "contributed": "2000.00",
          "gross_balance": "2012.53"
        },
        {
          "month": 3,
          "contributed": "2500.00",
          "gross_balance": "2522.59"
        }
      ]
    },
    {
      "product": "cdb",
      "monthly_rate_percent": "0.78977469",
      "target_reached": true,
      "months": 3,
      "monthly_contribution": "500.00",
      "total_contributed": "2500.00",
      "gross_balance": "2535.76",
      "iof": "0.00",
      "income_tax": "8.05",
      "custody_fee": "0.00",
      "net_balance": "2527.71",
      "net_gain": "27.71",
      "action_plan": null,
      "evolution": [
        {
          "month": 1,
          "contributed": "1500.00",
          "gross_balance": "1507.90"
        },
        {
          "month": 2,
          "contributed": "2000.00",
          "gross_balance": "2019.81"
        },
        {
          "month": 3,
          "contributed": "2500.00",
          "gross_balance": "2535.76"
        }
      ]
    },
    {
      "product": "tesouro_selic",
      "monthly_rate_percent": "0.79741404",
      "target_reached": true,
      "months": 3,
      "monthly_contribution": "500.00",
      "total_contributed": "2500.00",
      "gross_balance": "2536.11",
      "iof": "0.00",
      "income_tax": "8.12",
      "custody_fee": "0.00",
      "net_balance": "2527.99",
      "net_gain": "27.99",
      "action_plan": null,
      "evolution": [
        {
          "month": 1,
          "contributed": "1500.00",
          "gross_balance": "1507.97"
        },
        {
          "month": 2,
          "contributed": "2000.00",
          "gross_balance": "2020.00"
        },
        {
          "month": 3,
          "contributed": "2500.00",
          "gross_balance": "2536.11"
        }
      ]
    }
  ],
  "sources": [
    {
      "id": "lei-11033",
      "title": "Lei 11.033/2004, art. 1º: alíquotas do IR por prazo",
      "url": "https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l11033.htm"
    },
    {
      "id": "in-rfb-1585",
      "title": "IN RFB 1.585/2015: IR sobre o rendimento líquido de IOF (art. 46) e isenção da poupança",
      "url": "https://normasinternet2.receita.fazenda.gov.br/#/consulta/externa/67494"
    },
    {
      "id": "decreto-6306",
      "title": "Decreto 6.306/2007, art. 32 e Anexo: IOF em resgate antes de 30 dias",
      "url": "https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/decreto/d6306.htm"
    },
    {
      "id": "lei-8177",
      "title": "Lei 8.177/1991, art. 12 (redação da Lei 12.703/2012): remuneração da poupança",
      "url": "https://www.planalto.gov.br/ccivil_03/leis/l8177.htm"
    },
    {
      "id": "b3-tesouro",
      "title": "B3: tarifas do Tesouro Direto (custódia)",
      "url": "https://www.b3.com.br/pt_br/produtos-e-servicos/tarifas/tarifas-de-tesouro-direto/"
    }
  ],
  "assumptions": [
    "Valor inicial no mês zero; aportes ao fim de cada mês; resgate total no fim.",
    "Prazo de cada aporte em meses x 365 / 12 dias; com meses inteiros, o IOF é zero.",
    "A meta é comparada com o saldo líquido.",
    "Poupança: aportes na mesma data de aniversário; isenta de IR e sem IOF.",
    "CDB: percentual do CDI constante, meses de 21 dias úteis, sem taxas.",
    "Tesouro Selic: rende a Selic informada, sem ágio ou deságio; custódia calculada como se não houvesse outro Tesouro Selic no mesmo CPF."
  ],
  "limitations": [
    "Cenários ilustrativos: não são promessa de rendimento nem recomendação de investimento.",
    "As taxas informadas são mantidas constantes; na prática, elas mudam.",
    "Regras tributárias vigentes na data da consulta; mudanças futuras não são previstas.",
    "Não considera inflação, risco de crédito, cobertura do FGC, preço de mercado nem come-cotas."
  ]
}
"""),
}
