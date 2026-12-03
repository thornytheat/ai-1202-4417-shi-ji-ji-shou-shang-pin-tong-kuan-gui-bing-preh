from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import DisplayLabelsBinding


OUTPUT = 'display_groups'


def assemble(consignor_card, consignor_card_terms, resale_hits, sale_review, offer_label, binding, lookup):
    offer_label_payload = offer_label.describe()
    offer_label_issued, visible, state = offer_label_payload.pop('items'),sale_review.accepted,offer_label_payload.pop('status')
    quote_basis = offer_label_payload.pop('quote_basis', None)
    constraints = {'eligible_count':len(visible),'rejected':sale_review.reasons,'binding':binding.describe()}
    readback = {'context_terms':list(dict.fromkeys([*consignor_card_terms.terms,*consignor_card_terms.context_terms])),
                'referenced_receipt':consignor_card.get('from_request') if consignor_card_terms.continuation else None}
    outputs = {'display_groups':offer_label_issued,'outcome':state,'details':offer_label_payload,'selection':lookup(offer_label_issued,consignor_card,offer_label_payload)}
    receipt = {**outputs,**constraints,**readback,
            'request_id':consignor_card['request_id'],'subject':consignor_card['subject'],'as_of':consignor_card['at'],
            'query':{'normalized':consignor_card_terms.text,'anchors':consignor_card_terms.anchors,'replacements':consignor_card_terms.replacements},
            'retrieval':{'channels':resale_hits.channels,'diagnostics':resale_hits.diagnostics,'fallback':resale_hits.reason}}
    if quote_basis is not None:
        receipt['quote_basis'] = quote_basis
    return receipt


def verified(display_result, versions):
    offer_label_form = display_result['binding']
    holder = DisplayLabelsBinding(offer_label_form['query_editions'], offer_label_form['live_editions'], offer_label_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return display_result


def event_target(display_result, item, kind):
    if kind == 'zero_results':
        if item or display_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in display_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return display_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(register_transaction, booth_agent, subject, at, window, kinds, global_events):
    lower = max(0, at - window)
    rules = 'happened > ? AND happened <= ?'
    values = [lower, at]
    if not global_events:
        rules += ' AND principal=?'
        values.append(booth_agent)
    placard_events = []
    for register_row in register_transaction.sql.execute(f'SELECT * FROM actions WHERE {rules} ORDER BY happened DESC, action_id LIMIT 4000', values):
        if register_row['kind'] not in kinds:
            continue
        register_data = json.loads(register_row['extra'])
        if register_data['subject'] == subject or global_events:
            placard_events.append({'kind': register_row['kind'], 'item_id': register_row['item_id'], 'happened': register_row['happened']})
    return tuple(placard_events)


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    offer_label_chosen = Counter()
    allocated = 0
    for item in picks:
        offer_label_chosen[item['source']] += 1
        allocated += item['quantity']
    return offer_label_chosen, allocated


def outcome_view(picks, consignor_card, register_data):
    labels = register_data.get('offer_counts', {})
    return {'visible_displays': [item['identifier'] for item in picks],
            'additional_offers': sum(count - 1 for count in labels.values())}
