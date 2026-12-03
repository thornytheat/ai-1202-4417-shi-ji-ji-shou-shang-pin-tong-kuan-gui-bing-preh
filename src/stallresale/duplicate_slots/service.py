from math import isfinite

from ..storage import Problem
from .contracts import DuplicateSlotsCandidate, DuplicateSlotsDecisionInput
from .selection import explain, plan


class DuplicateSlotsDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, resale_entries, resale_hits, signed_price_signals, inquiry, consignor_card_demand, consignor_card, at, placard_events, control=None):
        by_identifier = {resale.consignment_ref: resale for resale in resale_entries}
        resale_candidates = []
        for match in resale_hits:
            item = by_identifier.get(match.consignment_ref)
            signed_price_feature = signed_price_signals.get(match.consignment_ref)
            if item is None or signed_price_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            resale_candidates.append(DuplicateSlotsCandidate(item, match, signed_price_feature))
        environment = DuplicateSlotsDecisionInput(inquiry, consignor_card_demand, at, consignor_card['limit'], consignor_card['subject'],
                                    consignor_card['request_id'], tuple(placard_events), control or {})
        offer_label_selection = plan(tuple(resale_candidates), environment, self.settings)
        self.validate(offer_label_selection, by_identifier, environment)
        offer_label_selection.details['allocation_notes'] = explain(offer_label_selection, resale_candidates, environment)
        return offer_label_selection

    def validate(self, plan_result, indexed, consignor_card):
        accepted = set()
        if len(plan_result.lines) > consignor_card.limit:
            raise Problem('invalid_selection_count','exceeds publication window',409)
        total = 0
        for proposal in plan_result.lines:
            resale_ref = proposal.candidate.consignment_ref
            resale = indexed[resale_ref]
            if resale_ref in accepted:
                raise Problem('invalid_selection_count','duplicate proposal',409)
            if not isfinite(proposal.candidate.feature.value) or proposal.quantity not in range(1,resale.display_units+1):
                raise Problem('invalid_selection_quantity','proposal outside compatible capacity',409)
            total += proposal.quantity
            accepted.add(resale_ref)
        if self.settings.get('collective_amount') and total > consignor_card.demand.amount:
            raise Problem('invalid_selection_quantity','over-allocation',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.consignment_ref for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            resale_ref = span['identifier']
            resale = indexed.get(resale_ref)
            if resale is None or resale.provenance_notes[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(resale_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
