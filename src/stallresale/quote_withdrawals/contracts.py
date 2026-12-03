from dataclasses import dataclass

from ..storage import Problem, as_object, key, whole

FIELD = 'price_cents'

# Stable quote-basis vocabulary persisted on every re-issued receipt.
BASIS_REPRESENTATIVE_MEASURED = 'representative_measured'
BASIS_SAME_STYLE_ADJUSTED = 'same_style_condition_adjusted'
BASIS_CATALOG_FALLBACK = 'catalog_fallback'

BASIS_LABELS = {
    BASIS_REPRESENTATIVE_MEASURED: '代表件自身实测报价',
    BASIS_SAME_STYLE_ADJUSTED: '同款同簇实测报价（按品相校正）',
    BASIS_CATALOG_FALLBACK: '目录同款兜底估价（无有效实测）',
}

POLICY_VERSION = 'condition_aligned_same_style_v1'


@dataclass(frozen=True)
class QuoteWithdrawal:
    """One idempotent withdrawal order for a measured price quote."""

    withdrawal_id: str
    identifier: str
    effective_at: int | None
    reason: str
    coordinates: dict | None
    document: dict

    @classmethod
    def read(cls, raw):
        document = as_object(raw, 'quote withdrawal')
        withdrawal_id = key(document.get('withdrawal_id')
                            or document.get('withdrawal_no')
                            or document.get('withdrawal_number')
                            or document.get('id'), 'withdrawal_id', 120)
        identifier = key(document.get('identifier')
                         or document.get('consignment_ref')
                         or document.get('item_id'), 'identifier', 120)
        effective_value = document.get('effective_at', document.get('at'))
        effective_at = whole(effective_value, 'effective_at') if effective_value is not None else None
        reason = key(document.get('reason') or 'measured_quote_withdrawn', 'reason', 120)

        coordinates = {}
        target = document.get('target') or document.get('observation') or document.get('quote')
        if target is not None:
            if not isinstance(target, dict):
                raise Problem('object_required', 'target must be an object')
            for field_name in ('sampled', 'received', 'schema', 'origin', 'unit', 'value', 'field'):
                if field_name in target:
                    coordinates[field_name] = target[field_name]
        # The observation coordinates may also be flattened onto the withdrawal document.
        for field_name in ('sampled', 'received', 'schema'):
            if field_name in document:
                coordinates[field_name] = whole(document[field_name], field_name)
        if 'origin' in document:
            coordinates['origin'] = key(document['origin'], 'origin', 120)
        if 'unit' in document:
            coordinates['unit'] = key(document['unit'], 'unit', 32)
        if 'value' in document and 'value' not in coordinates:
            coordinates['value'] = document['value']
        if 'field' in document and 'field' not in coordinates:
            coordinates['field'] = key(document['field'], 'field', 32)
        if coordinates.get('field') not in (None, FIELD):
            raise Problem('unknown_feature', FIELD)
        return cls(withdrawal_id, identifier, effective_at, reason, coordinates or None, document)

    def exact_key(self):
        """Return the observation unique key when all coordinates for one row are supplied."""
        if not self.coordinates:
            return None
        coords = self.coordinates
        try:
            return (self.identifier, int(coords['sampled']), int(coords['received']),
                    int(coords['schema']), str(coords['origin']))
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True)
class QuoteBasis:
    """The adjudicated quote basis for one re-issued slot."""

    kind: str
    value: float
    representative: str
    label: str | None = None
    unit: str = 'cent'
    policy: str = POLICY_VERSION
    evidence: tuple[dict, ...] = ()
    adjustment: dict | None = None
    warning: str | None = None

    def describe(self):
        return {
            'kind': self.kind,
            'label': self.label or BASIS_LABELS.get(self.kind, self.kind),
            'policy': self.policy,
            'representative': self.representative,
            'quote_cents': self.value,
            'unit': self.unit,
            'evidence': [dict(item) for item in self.evidence],
            'condition_adjustment': self.adjustment,
            'warning': self.warning,
        }
