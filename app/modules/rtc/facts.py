"""Traduz um NFeDocument para os fatos usados pelo motor da RTC."""

from app.modules.fiscal.nfe_parser import NFeDocument
from app.modules.rtc.engine import DocumentFacts

# fato do catálogo -> (atributo do documento, valores previstos no leiaute)
_CONTEXT = {
    "crt": ("tax_regime", {"1", "2", "3", "4"}),
    "finNFe": ("purpose", {"1", "2", "3", "4", "5", "6"}),
    "idDest": ("destination", {"1", "2", "3"}),
}


def facts_from_nfe(document: NFeDocument) -> DocumentFacts:
    # Valor ausente ou desconhecido fica de fora: o motor pede revisão em vez de excluir a regra.
    context = {
        fact: value
        for fact, (attribute, allowed) in _CONTEXT.items()
        if (value := getattr(document, attribute)) in allowed
    }
    item_fields = tuple(
        frozenset({"imposto/IBSCBS"}) if item.has_ibscbs else frozenset()
        for item in document.items
    )
    return DocumentFacts(document.model, context, frozenset(), item_fields)
