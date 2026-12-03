from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'width_cm'


def words(register_row, field, default=None):
    supplied = register_row.get(field, [] if default is None else default)
    return tuple(sorted({key(signed_price_value, field) for signed_price_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class ConsignmentSheetsEntry:
    consignment_ref: str
    display_caption: str
    provenance_notes: str
    source: str
    market_aisle: str
    visual_class: str
    display_subjects: tuple[str, ...]
    consignor_roles: tuple[str, ...]
    display_from: int
    display_until: int
    display_units: int
    print_width_cm: float
    typical_price_cents: float
    condition_grade: float
    consignment_flags: tuple[str, ...]
    consignment_family: str

    @classmethod
    def read(cls, raw):
        register_row = as_object(raw, 'catalog entry')
        opens = whole(register_row.get('opens'), 'opens')
        closes = whole(register_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            consignment_ref=key(register_row.get('identifier'), 'identifier'), display_caption=key(register_row.get('title'), 'title', 240),
            provenance_notes=key(register_row.get('detail'), 'detail', 3000), source=key(register_row.get('source'), 'source'),
            market_aisle=key(register_row.get('district'), 'district'), visual_class=key(register_row.get('category'), 'category'),
            display_subjects=words(register_row, 'tags'), consignor_roles=words(register_row, 'audience', ['public']),
            display_from=opens, display_until=closes, display_units=whole(register_row.get('capacity'), 'capacity', 0, 1_000_000),
            print_width_cm=number(register_row.get(MEASURE), MEASURE), typical_price_cents=number(register_row.get('fallback'), 'fallback'),
            condition_grade=number(register_row.get('quality'), 'quality', 0.0, 1.0), consignment_flags=words(register_row, 'flags'),
            consignment_family=key(register_row.get('partner', register_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, register_row):
        return cls(**(register_row | {field: tuple(register_row[field]) for field in ('display_subjects', 'consignor_roles', 'consignment_flags')}))


@dataclass(frozen=True)
class ConsignmentSheetsChange:
    row: int
    consignment_ref: str
    sequence: int
    entry: ConsignmentSheetsEntry | None
