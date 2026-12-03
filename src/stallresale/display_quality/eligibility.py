from collections import Counter, defaultdict

from ..resale_intent.contracts import fold


def active_policy(gates, at, booth_agent):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.display_from <= at < gate.display_until:
            continue
        if gate.kind == 'allow':
            booth_agent_principal, role = gate.subject.split(':', 1)
            if booth_agent_principal == booth_agent:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(resale, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for resale_name in ('identifier', 'source', 'district', 'category'):
        resale_hits = policies.get((resale_name, getattr(resale, {'identifier': 'consignment_ref', 'district': 'market_aisle', 'category': 'visual_class'}.get(resale_name, resale_name))))
        if resale_hits:
            return sorted(resale_hits)[0]
    return None


def prefilter(resale_entries, gates, consignor_card_terms, consignor_card_demand, at, settings):
    viewer, lock_table = active_policy(gates, at, consignor_card_demand.actor)
    by_result = defaultdict(list)
    for resale_record in resale_entries:
        scopes = set(resale_record.consignor_roles)
        if scopes & viewer:
            suspension = blocked(resale_record, lock_table)
            if suspension is None:
                suspension = structural_reason(resale_record, consignor_card_demand, consignor_card_terms, at)
            if suspension is None:
                suspension = domain_reason(resale_record, consignor_card_demand, settings)
            by_result[suspension].append(resale_record)
    inventory = tuple(by_result.pop(None, ()))
    return inventory, {cause: len(by_result[cause]) for cause in sorted(by_result)}


def structural_reason(resale, consignor_card_demand, consignor_card_terms, at):
    if not resale.display_from <= at < resale.display_until:
        return 'window_closed'
    if consignor_card_demand.market_aisle and resale.market_aisle != consignor_card_demand.market_aisle:
        return 'district_mismatch'
    if consignor_card_demand.visual_class and resale.visual_class != consignor_card_demand.visual_class:
        return 'category_mismatch'
    if resale.display_units <= 0:
        return 'no_capacity'
    source = fold(' '.join((resale.consignment_ref, resale.display_caption, resale.provenance_notes, *resale.display_subjects)))
    if consignor_card_terms.anchors and not all(anchor in source for anchor in consignor_card_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in consignor_card_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(resale, consignor_card_demand, settings):
    if 'owner_hold' in resale.consignment_flags:
        return 'consignment_withdrawn'
    if consignor_card_demand.print_width_cm is not None and resale.print_width_cm < consignor_card_demand.print_width_cm:
        return 'print_width_mismatch'
    return None
