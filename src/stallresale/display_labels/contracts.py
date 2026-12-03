from dataclasses import dataclass

from ..storage import Problem, as_object, key


@dataclass(frozen=True)
class DisplayLabelsAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None

    @classmethod
    def read(cls, offer_label_payload):
        register_row = as_object(offer_label_payload, 'feedback')
        description = key(register_row['note'], 'note', 400) if register_row.get('note') else None
        kind = key(register_row.get('kind'), 'kind')
        item = register_row.get('item_id')
        return cls(key(register_row.get('action_id'), 'action_id'), key(register_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description)


@dataclass(frozen=True)
class DisplayLabelsBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str

    def outdated(self, signed_price_observed):
        return sorted(section for section, expected in self.live_versions.items() if signed_price_observed.get(section) != expected)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key}
