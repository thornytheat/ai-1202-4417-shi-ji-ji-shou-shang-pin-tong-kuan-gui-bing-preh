from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'price_cents'
CURRENT = 'cent'
LEGACY = 'yuan'


@dataclass(frozen=True)
class PriceHistoryObservation:
    consignment_ref: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        register_row = as_object(raw, 'observation')
        if register_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(register_row.get('sampled'), 'sampled')
        received = whole(register_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(register_row.get('unit'), 'unit')
        schema = whole(register_row.get('schema'), 'schema', 1, 100)
        signed_price_value = number(register_row.get('value'), 'value')
        return cls(key(register_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, signed_price_value, key(register_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.consignment_ref, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class PriceHistoryFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
