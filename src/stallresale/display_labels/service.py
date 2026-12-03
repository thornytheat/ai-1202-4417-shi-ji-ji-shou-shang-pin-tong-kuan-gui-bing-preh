import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, occurrences, outcome_view, verified
from .contracts import DisplayLabelsAction


class DisplayLabelsReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, consignor_card):
        # An omitted time stays absent from the retry signature.
        return fingerprint(consignor_card)

    def cached(self, register_transaction, booth_agent, request_id, digest, editions):
        register_previous = register_transaction.receipt(booth_agent, request_id)
        if register_previous is None:
            return None
        token, display_result = register_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(display_result, editions)

    def retrieve(self, register_transaction, booth_agent, request_id, editions):
        stored = register_transaction.receipt(booth_agent, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, register_transaction, booth_agent, consignor_card, digest, consignor_card_terms, resale_hits, sale_review, offer_label, binding):
        display_result = assemble(consignor_card, consignor_card_terms, resale_hits, sale_review, offer_label, binding, outcome_view)
        register_transaction.save_receipt(booth_agent, consignor_card['request_id'], digest, display_result)
        return json.loads(encoded(display_result))

    def recheck(self, register_transaction, display_result, booth_agent, now, register, sale_constraints):
        saved = {line['identifier'] for line in display_result['display_groups']}
        if not saved:
            return display_result
        generation = display_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = register.at(register_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = register.at(register_transaction, display_result['as_of'])[1]
        targets = tuple(resale for resale in current_entries if resale.consignment_ref in saved)
        poster_size_permitted = sale_constraints.covers(register_transaction, booth_agent, targets, now)
        if saved != poster_size_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return display_result

    def history(self, register_transaction, booth_agent, subject, at):
        return occurrences(register_transaction, booth_agent, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def feedback(self, register_transaction, booth_agent, raw, time, editions, recheck):
        action = DisplayLabelsAction.read(raw)
        if self.settings['shared_history'] and booth_agent not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        register_previous = register_transaction.action(booth_agent, action.action_id)
        if register_previous is not None:
            if json.loads(register_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': register_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(register_transaction, booth_agent, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        poster_size_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        register_transaction.save_action(booth_agent, action.action_id, action.request_id, poster_size_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
