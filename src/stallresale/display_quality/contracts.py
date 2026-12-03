from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class DisplayQualityGate:
    selector: str
    subject: str
    kind: str
    display_from: int
    display_until: int
    reason: str

    @classmethod
    def read(cls, raw):
        register_row = as_object(raw, 'restriction')
        selector = register_row.get('selector')
        kind = register_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(register_row.get('opens'), 'opens')
        closes = whole(register_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(register_row.get('subject'), 'subject'), kind, opens, closes,
                   key(register_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class DisplayQualityDemand:
    market_aisle: str | None
    visual_class: str | None
    amount: int
    print_width_cm: float | None
    actor: str

    @classmethod
    def read(cls, raw, booth_agent):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['width_cm'], 'width_cm') if 'width_cm' in raw else None
        return cls(district, category, amount, measure, booth_agent)


@dataclass(frozen=True)
class DisplayQualityReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
