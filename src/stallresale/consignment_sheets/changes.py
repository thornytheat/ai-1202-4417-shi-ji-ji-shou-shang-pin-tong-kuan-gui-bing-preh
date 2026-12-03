from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import ConsignmentSheetsChange, ConsignmentSheetsEntry


def change_feed(register_rows):
    accepted = defaultdict(list)
    offer_label_rejects = []
    for line, raw in enumerate(many(register_rows, 'changes'), 1):
        try:
            register_row = as_object(raw, 'change')
            resale_reference = key(register_row.get('identifier'), 'identifier')
            operation = register_row.get('operation')
            sequence = whole(register_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            resale = ConsignmentSheetsEntry.read(register_row) if operation == 'upsert' else None
            accepted[resale_reference].append(ConsignmentSheetsChange(line, resale_reference, sequence, resale))
        except Problem as error:
            offer_label_rejects.append({'row': line, 'reason': error.code})
    return accepted, offer_label_rejects


def consolidate(register_rows, register_previous):
    from ..storage import fingerprint

    changes, errors = change_feed(register_rows)
    proposals = {}
    for resale_reference, mutations in changes.items():
        momentum = max(item.sequence for item in mutations)
        actionable = {item.row: asdict(item.entry) if item.entry else None
                      for item in mutations if item.sequence == momentum}
        fingerprints = {fingerprint(register_data) for register_data in actionable.values()}
        if len(fingerprints) != 1:
            errors.extend({'row': position, 'reason': 'conflicting_change'} for position in actionable)
            continue
        accepted_at = min(actionable)
        offer_label_payload = actionable[accepted_at]
        known = register_previous.get(resale_reference)
        if known is None or momentum > known['sequence']:
            proposals[resale_reference] = {'sequence': momentum, 'entry': offer_label_payload}
        elif momentum != known['sequence'] or fingerprint(offer_label_payload) not in {fingerprint(known['entry'])}:
            errors.append({'row': accepted_at, 'reason': 'stale_row_sequence'})
    return register_previous | proposals, sorted(errors, key=lambda issue: issue['row']), sorted(proposals)


def restore_heads(prior, latest):
    return dict((resale_ref, {
        'sequence': max(*(snapshot[resale_ref]['sequence'] for snapshot in (prior,latest) if resale_ref in snapshot), 0),
        'entry': prior.get(resale_ref, {}).get('entry'),
    }) for resale_ref in set(prior) | set(latest))


def visible_entries(register_version):
    source = register_version.value or {}
    return tuple(ConsignmentSheetsEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
