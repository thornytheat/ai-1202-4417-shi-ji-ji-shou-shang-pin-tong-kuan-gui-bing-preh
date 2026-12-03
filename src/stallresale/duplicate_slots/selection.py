from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import DuplicateSlotsDecision, DuplicateSlotsLine


def ordered(resale_candidates, penalty):
    return sorted(resale_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.consignment_ref))


def allocate(resale_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for resale_candidate in resale_candidates:
        allocated = min(remaining, resale_candidate.entry.display_units)
        if allocated > 0:
            accepted.append(DuplicateSlotsLine(resale_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(stall_records, limit, quantity, why):
    return tuple(DuplicateSlotsLine(item, quantity, why) for item in stall_records[:limit])


def diversify(stall_records, limit, per_group, attribute, penalty):
    remaining = list(stall_records)
    used = Counter()
    offer_label_issued = []
    while remaining and len(offer_label_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.consignment_ref))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        offer_label_issued.append(choice)
    return offer_label_issued, dict(used)


def plan(resale_candidates, view, settings):
    if not resale_candidates:
        return DuplicateSlotsDecision(reasons={'no_candidates': 1})
    return decide(resale_candidates, view, settings)


from ..resale_intent.service import token_values
from ..quote_withdrawals.basis import POLICY_VERSION, adjudicate_cluster, attach_basis


def decide(resale_candidates, view, settings):
    keywords = {item.consignment_ref: frozenset(token_values(item.entry.display_caption)) for item in resale_candidates}
    groups = []
    for resale_candidate in ordered(resale_candidates, lambda item: (-item.entry.condition_grade, item.feature.value)):
        market_current = keywords[resale_candidate.consignment_ref]
        for cluster in groups:
            reference = cluster[0]
            register_previous = keywords[reference.consignment_ref]
            if resale_candidate.entry.visual_class == reference.entry.visual_class and len(market_current & register_previous) >= (
                    len(market_current | register_previous) * settings['duplicate_overlap']):
                cluster.append(resale_candidate)
                break
        else:
            groups.append([resale_candidate])
    offer_label_issued = groups[:view.limit]
    counts = {cluster[0].consignment_ref: len(cluster) for cluster in offer_label_issued}
    lines = []
    basis_slots = []
    for cluster in offer_label_issued:
        basis = adjudicate_cluster(tuple(cluster), settings)
        line = attach_basis(DuplicateSlotsLine(cluster[0], 1, 'representative_of_same_design'), basis)
        lines.append(line)
        basis_slots.append(basis.describe())
    details = {'offer_counts': counts, 'suppressed': len(resale_candidates) - len(groups),
               'quote_basis': {'policy': POLICY_VERSION, 'slots': basis_slots}}
    return DuplicateSlotsDecision(tuple(lines), 'display_grouped', details=details)


def explain(plan, resale_candidates, view):
    aggregate = Counter()
    for line in plan.lines:
        aggregate[line.candidate.entry.visual_class] += plan.details['offer_counts'][line.candidate.consignment_ref]
    widths = [offer.candidate.entry.print_width_cm for offer in plan.lines]
    return {'grouped_consignments_by_type':dict(aggregate),'largest_poster_cm':max(widths,default=None),
            'live_consignment_count':len(resale_candidates)}
