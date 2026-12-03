from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class ConsignmentSheetsCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, register_transaction, offer_label_form):
        label = key(offer_label_form.get('draft'),'draft')
        register_version = whole(offer_label_form.get('expected_generation'),'expected_generation')
        resale_candidate = register_transaction.edition('catalog',generation=register_version)
        if register_version != resale_candidate.generation:
            raise Problem('unknown_generation',str(register_version),404)
        snapshot, offer_label_rejects, advances = consolidate(offer_label_form.get('changes'),resale_candidate.value or {})
        if register_transaction.edition('catalog').generation != register_version:
            try:
                register_transaction.prepared(label)
            except Problem as missing:
                if missing.code != 'draft_missing':
                    raise
                clock = register_transaction.edition('catalog').generation
                raise Problem('stale_generation',f'catalog head is {clock}',409) from None
        deck = dict(snapshot=snapshot,refused=offer_label_rejects,updates=advances)
        register_transaction.draft(label,register_version,deck)
        return dict(draft=label,base=register_version,updated=advances,rejected=offer_label_rejects)

    def publish(self, register_transaction, offer_label_form):
        resale_ref = key(offer_label_form.get('draft'),'draft')
        valid_from = whole(offer_label_form.get('effective_at'),'effective_at')
        baseline, queued, confirmed = register_transaction.prepared(resale_ref)
        if confirmed is not None:
            committed = register_transaction.edition('catalog',generation=confirmed)
            same_schedule = committed.starts == valid_from
            if not same_schedule:
                raise Problem('publication_conflict',resale_ref,409)
            return {'draft':resale_ref,'edition':committed.marker}
        changes = queued['updates']
        if len(changes) == 0:
            raise Problem('no_catalog_changes','catalog checkpoint must advance to publish',409)
        stamped = register_transaction.append('catalog',baseline,valid_from,queued['snapshot'])
        register_transaction.mark_promoted(resale_ref,stamped.generation)
        return {'draft':resale_ref,'edition':stamped.marker}

    def restore(self, register_transaction, offer_label_form):
        desired = whole(offer_label_form.get('target_generation'), 'target_generation', 1)
        baseline = register_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = register_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        register_edition = register_transaction.append('catalog', offer_label_form.get('expected_generation'), offer_label_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': register_edition.marker}

    def at(self, register_transaction, at):
        register_version = register_transaction.edition('catalog', at=at)
        return register_version.marker, self.snapshots.load(register_version)
