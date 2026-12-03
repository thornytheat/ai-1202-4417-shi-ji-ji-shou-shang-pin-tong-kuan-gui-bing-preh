import json
from time import time

from ..storage import Problem, fingerprint
from ..price_history.contracts import PriceHistoryObservation
from .contracts import QuoteWithdrawal


class QuoteWithdrawalService:
    """Apply idempotent measured-quote withdrawals and expose the tombstone set."""

    def __init__(self, settings, clock=None):
        self.settings = settings
        self.clock = clock or (lambda: int(time()))

    def apply(self, journal, raw):
        withdrawal = QuoteWithdrawal.read(raw)
        document = withdrawal.document
        digest = fingerprint(document)
        recorded_at = self.clock()
        effective_at = withdrawal.effective_at if withdrawal.effective_at is not None else recorded_at

        previous = journal.withdrawal(withdrawal.withdrawal_id)
        if previous is not None:
            if previous['digest'] != digest:
                raise Problem('withdrawal_conflict',
                              f"withdrawal id {withdrawal.withdrawal_id} was already used for a different document",
                              409)
            stored = json.loads(previous['result'])
            # Verbatim retry: the withdrawal takes effect exactly once; replay only reports it.
            return {**stored, 'duplicate': True}

        withdrawn = self._resolve_target(journal, withdrawal)
        # We hold the write lock for this whole transaction, so this count is exact
        # for the row we are about to insert.
        withdrawals_active = len(journal.withdrawals(effective_at)) + 1
        result = {
            'withdrawal_id': withdrawal.withdrawal_id,
            'duplicate': False,
            'effect': 'measured_quote_withdrawn',
            'reason': withdrawal.reason,
            'effective_at': effective_at,
            'recorded_at': recorded_at,
            'withdrawn': withdrawn,
            'withdrawals_active': withdrawals_active,
        }
        journal.save_withdrawal(
            withdrawal_id=withdrawal.withdrawal_id, digest=digest,
            identifier=withdrawal.identifier, target_key=json.dumps(withdrawn['unique_key'],
                                                                     ensure_ascii=False),
            effective_at=effective_at, recorded_at=recorded_at, document=document, result=result)
        return result

    def _resolve_target(self, journal, withdrawal):
        edition = journal.edition('observations')
        rows = edition.value or ()
        for row in rows:
            if row.get('consignment_ref') == withdrawal.identifier:
                break
        else:
            raise Problem('withdrawal_target_missing',
                          f"no measured quote is registered for {withdrawal.identifier}", 404)
        exact_key = withdrawal.exact_key()
        if exact_key is not None:
            for row in rows:
                if row.get('consignment_ref') != withdrawal.identifier:
                    continue
                if PriceHistoryObservation(**row).unique_key == exact_key:
                    chosen = row
                    break
            else:
                raise Problem('withdrawal_target_missing',
                              f"measured quote {list(exact_key)} is not registered", 404)
        else:
            # No coordinates: withdraw the latest measured row of the representative.
            candidate_rows = [row for row in rows
                              if row.get('consignment_ref') == withdrawal.identifier]
            chosen = max(candidate_rows,
                         key=lambda row: (row['sampled'], row['received'], row['schema'], row['origin']))
        observation = PriceHistoryObservation(**chosen)
        return {
            'identifier': observation.consignment_ref,
            'unique_key': list(observation.unique_key),
            'quote': {
                'field': 'price_cents', 'value': observation.value, 'unit': observation.unit,
                'schema': observation.schema, 'sampled': observation.sampled,
                'received': observation.received, 'origin': observation.origin,
            },
        }

    def keys_as_of(self, journal, at):
        return journal.withdrawal_keys(at)

    def marker(self, journal, at):
        """Version marker for retrieval fingerprints and receipt evidence."""
        rows = journal.withdrawals(at)
        payload = [{'withdrawal_id': row['withdrawal_id'], 'target_key': row['target_key'],
                    'effective_at': row['effective_at']} for row in rows]
        return {'generation': len(rows), 'digest': fingerprint(payload)}
