from dataclasses import dataclass, field


@dataclass(frozen=True)
class DuplicateSlotsCandidate:
    entry: object
    match: object
    feature: object

    @property
    def consignment_ref(self):
        return self.entry.consignment_ref


@dataclass(frozen=True)
class DuplicateSlotsLine:
    candidate: DuplicateSlotsCandidate
    quantity: int
    reason: str
    quote_basis: object | None = None

    def describe(self):
        resale_record = self.candidate.entry
        return {'identifier': resale_record.consignment_ref, 'title': resale_record.display_caption, 'source': resale_record.source,
                'district': resale_record.market_aisle, 'category': resale_record.visual_class, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': resale_record.display_units, 'width_cm': resale_record.print_width_cm,
                'until': resale_record.display_until, 'signals': self.candidate.feature.describe(),
                'quote_basis': self.quote_basis.describe() if self.quote_basis is not None else None,
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class DuplicateSlotsDecision:
    lines: tuple[DuplicateSlotsLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class DuplicateSlotsDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
