from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class ItemNeighborsMatch:
    consignment_ref: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {resale_name: round(signed_price_value, 6) for resale_name, signed_price_value in self.strengths}}


@dataclass(frozen=True)
class ItemNeighborsRetrieval:
    matches: tuple[ItemNeighborsMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, poster_size_permitted):
    return {resale_reference: signed_price_value for resale_reference, signed_price_value in scores.items() if resale_reference in poster_size_permitted
            and isfinite(signed_price_value) and signed_price_value > 0}
