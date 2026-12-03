from .history import freshness, partition_observations, reconcile, select, selection_counts


class PriceHistoryObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, register_transaction, offer_label_form):
        latest = register_transaction.edition('observations')
        register_rows, offer_label_rejects = reconcile(latest.value or (), offer_label_form.get('rows'))
        actual = register_transaction.append('observations', offer_label_form.get('expected_generation'), offer_label_form.get('effective_at'), register_rows)
        return {'edition': actual.marker, 'stored': len(register_rows), 'rejected': offer_label_rejects}

    def at(self, register_transaction, resale_entries, as_of):
        published = register_transaction.edition('observations', at=as_of)
        grouped = partition_observations(published, resale_entries)
        withdrawn_keys = register_transaction.withdrawal_keys(as_of)
        values = {}
        for item in resale_entries:
            series = [observation for observation in grouped[item.consignment_ref]
                      if observation.unique_key not in withdrawn_keys]
            values[item.consignment_ref] = select(series, as_of, item.typical_price_cents, self.settings)
        return published.marker, values

    def withdraw(self, register_transaction, document, clock=None):
        # Lazy import keeps the price-history package independent of the recall package.
        from ..quote_withdrawals.service import QuoteWithdrawalService
        return QuoteWithdrawalService(self.settings, clock).apply(register_transaction, document)
