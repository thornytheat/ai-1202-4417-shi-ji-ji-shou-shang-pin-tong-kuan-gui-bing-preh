from dataclasses import replace
from time import time

from .storage import ResaleLedger, Problem, as_object, fingerprint, key, number, whole
from .resale_intent.service import ResaleIntentRewriter
from .consignment_sheets.service import ConsignmentSheetsCatalog
from .display_quality.contracts import DisplayQualityDemand
from .display_quality.service import DisplayQualityRestrictions
from .item_neighbors.service import ItemNeighborsFinder
from .price_history.service import PriceHistoryObservations, freshness, selection_counts
from .duplicate_slots.service import DuplicateSlotsDeskDecision
from .display_labels.contracts import DisplayLabelsBinding
from .display_labels.service import DisplayLabelsReceipts
from .quote_withdrawals.service import QuoteWithdrawalService



class ResaleDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = ResaleLedger(path)
        self.rewrite = ResaleIntentRewriter()
        self.catalog = ConsignmentSheetsCatalog()
        self.policies = DisplayQualityRestrictions(settings)
        self.finder = ItemNeighborsFinder(settings)
        self.features = PriceHistoryObservations(settings)
        self.decider = DuplicateSlotsDeskDecision(settings)
        self.receipts = DisplayLabelsReceipts(settings)
        self.withdrawals = QuoteWithdrawalService(settings, self.clock)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append,
                         'quote_withdrawal': self.withdrawals.apply,
                         'quote_withdrawals': self.withdrawals.apply,
                         'withdraw_quote': self.withdrawals.apply,
                         'withdraw_observation': self.withdrawals.apply,
                         'quote_recall': self.withdrawals.apply,
                         'recall_quote': self.withdrawals.apply,
                         'withdrawal': self.withdrawals.apply,
                         'withdraw': self.withdrawals.apply}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, offer_label_form):
        sale_endpoint = self.commands.get(action)
        if sale_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as register_transaction:
            return sale_endpoint(register_transaction, as_object(offer_label_form, 'administrative document'))

    def withdraw_quote(self, offer_label_form):
        """Apply one idempotent measured-quote withdrawal order."""
        with self.ledger.transaction(writing=True) as register_transaction:
            return self.withdrawals.apply(register_transaction, as_object(offer_label_form, 'quote withdrawal'))

    def editions(self):
        with self.ledger.transaction() as register_transaction:
            now = self.clock()
            return {resale_name: {'active': register_transaction.edition(resale_name, at=now).marker, 'head': register_transaction.edition(resale_name).marker}
                    for resale_name in self.streams}

    def _live(self, register_transaction, now):
        live = {resale_name: register_transaction.edition(resale_name, at=now).marker for resale_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, offer_label_form, now):
        register_data = as_object(offer_label_form, 'query')
        poster_size_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'width_cm', 'from_request', 'experiment'}
        unknown = sorted(register_data.keys() - poster_size_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        display_result = {resale_name: key(register_data[resale_name], resale_name) for resale_name in ('scope', 'district', 'category', 'from_request', 'experiment') if resale_name in register_data}
        display_result['request_id'] = key(register_data.get('request_id'), 'request_id')
        display_result['subject'] = key(register_data.get('subject', display_result['request_id']), 'subject')
        display_result['text'] = key(register_data.get('text'), 'text', 420)
        display_result['limit'] = whole(register_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        display_result['amount'] = whole(register_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'width_cm' in register_data:
            display_result['width_cm'] = number(register_data['width_cm'], 'width_cm')
        if 'at' in register_data:
            display_result['at'] = whole(register_data['at'], 'at', high=now)
        return display_result

    def search(self, offer_label_form, booth_agent):
        booth_agent = key(booth_agent, 'actor')
        with self.ledger.transaction(writing=True) as register_transaction:
            now = self.clock()
            consignor_card = self._request(offer_label_form, now)
            digest = self.receipts.request_key(consignor_card)
            consignor_card.setdefault('at', now)
            live = self._live(register_transaction, now)
            existing = self.receipts.cached(register_transaction, booth_agent, consignor_card['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(register_transaction, existing, booth_agent, now, self.catalog, self.policies)
            return self.execute(register_transaction, booth_agent, consignor_card, now, live, digest)

    def candidates_at(self, register_transaction, consignor_card_demand, as_of, now):
        register_version, resale_entries = self.catalog.at(register_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(register_transaction, consignor_card_demand.actor, resale_entries, now)
            resale_entries = tuple(item for item in resale_entries if item.consignment_ref in permitted)
            if self.settings['citations']:
                market_current = {item.consignment_ref: item for item in self.catalog.at(register_transaction, now)[1]}
                resale_entries = tuple(item for item in resale_entries if market_current.get(item.consignment_ref) == item)
        return register_version, resale_entries

    def execute(self, sql, user, inquiry, wall_time, authority, signature):
        at = inquiry['at']
        consignor_card = DisplayQualityDemand.read(inquiry,user)
        base, documents = self.candidates_at(sql,consignor_card,at,wall_time)
        context = ()
        reference = inquiry.get('from_request')
        if reference:
            saved = self.receipts.retrieve(sql,user,reference,authority)
            if saved['subject'] != inquiry['subject'] or saved['as_of'] > at:
                raise Problem('invalid_conversation','prior receipt is not in this decision history',409)
            context = self.receipts.recheck(sql,saved,user,wall_time,self.catalog,self.policies)['context_terms']
        words = self.rewrite.prepare(sql,inquiry,at,context)
        eligible = self.policies.apply(sql,documents,words,consignor_card,at)
        withdrawal_marker = self.withdrawals.marker(sql, at)
        signed_price_observed = {'catalog':base,'lexicon':words.edition,'restrictions':eligible.edition,
                                 'quote_withdrawals':withdrawal_marker}
        combined = self.finder.search(words,eligible.accepted,signed_price_observed)
        as_index = {resale_record.consignment_ref:resale_record for resale_record in eligible.accepted}
        shortlist = [as_index[item.consignment_ref] for item in combined.matches]
        signed_price_observed['observations'], contextual = self.features.at(sql,shortlist,at)
        offered = self.decide_live(sql, consignor_card, inquiry, authority, signed_price_observed, wall_time, words, combined, shortlist, contextual)
        proof = DisplayLabelsBinding(signed_price_observed,authority,combined.context_key)
        return self.receipts.write(sql,user,inquiry,signature,words,combined,eligible,offered,proof)

    def decide_live(self, register_transaction, consignor_card_demand, consignor_card, live, revisions, now, words, recall, resale_entries, values):
        when = consignor_card['at']
        placard_events = self.receipts.history(register_transaction, consignor_card_demand.actor, consignor_card['subject'], when)
        trial = self.experiments
        control = trial.assignment(register_transaction, consignor_card, consignor_card_demand, when, now) if trial else None
        picked = self.decider.choose(resale_entries,recall.matches,values,words,consignor_card_demand,consignor_card,when,placard_events,control)
        if trial and picked.lines:
            revisions['experiments'] = live['experiments']
            trial.log_display(register_transaction,control,picked.details['routing'],now)
        picked.details['signal_summary'] = selection_counts(values)
        picked.details['signal_freshness'] = freshness(values,self.settings['feature_ttl'])
        return picked

    def receipt(self, booth_agent, request_id):
        with self.ledger.transaction() as register_transaction:
            now = self.clock()
            display_result = self.receipts.retrieve(register_transaction, booth_agent, key(request_id, 'request_id'), self._live(register_transaction, now))
            return self.receipts.recheck(register_transaction, display_result, booth_agent, now, self.catalog, self.policies)

    def feedback(self, booth_agent, offer_label_form):
        with self.ledger.transaction(writing=True) as register_transaction:
            now = self.clock()
            return self.receipts.feedback(register_transaction, booth_agent, offer_label_form, now, self._live(register_transaction, now),
                                          lambda display_result: self.receipts.recheck(register_transaction, display_result, booth_agent, now, self.catalog, self.policies))
