"""Adjudicate how a same-style slot is re-issued after a quote withdrawal.

The policy keeps every still-sellable same-style cluster on the board instead of
silently suspending the slot.  When the representative's own last measurement is
gone it prefers remaining measured quotes from the same clustered design, but
aligns them to the representative's condition grade so cross-grade price spreads
are not carried into the slot quote raw.  Only when the cluster has no live
measurement does it fall back to the catalog ``fallback`` price, explicitly
labelled as an unmeasured estimate.
"""

from dataclasses import replace
from statistics import median

from ..price_history.contracts import PriceHistoryFeature
from .contracts import (BASIS_CATALOG_FALLBACK, BASIS_REPRESENTATIVE_MEASURED,
                        BASIS_SAME_STYLE_ADJUSTED, POLICY_VERSION, QuoteBasis)


def _evidence_for(candidate):
    feature = candidate.feature
    return tuple({
        'identifier': candidate.consignment_ref,
        'origin': origin,
        'sampled': sampled,
        'value_cents': feature.value,
        'quality': candidate.entry.condition_grade,
    } for origin, sampled in feature.observations)


def align_peer(peer, head_quality, settings):
    """Align one peer's measured quote to the representative's condition grade."""
    peer_quality = peer.entry.condition_grade
    elasticity = float(settings.get('condition_elasticity', 1.0))
    grade_delta = round(head_quality - peer_quality, 6)
    raw = float(peer.feature.value)
    aligned = round(raw * (1.0 + elasticity * grade_delta), 8)
    cap = settings.get('condition_adjustment_cap')
    if cap is not None:
        cap = float(cap)
        lower = round(raw * (1.0 - cap), 8)
        upper = round(raw * (1.0 + cap), 8)
        aligned = round(min(upper, max(lower, aligned)), 8)
    return {
        'identifier': peer.consignment_ref,
        'quality': peer_quality,
        'raw_quote_cents': raw,
        'grade_delta': grade_delta,
        'alignment': f'linear_quality_x_elasticity_{elasticity:g}',
        'aligned_quote_cents': aligned,
    }


def adjudicate_cluster(cluster, settings):
    """Return the explicit quote basis for one grouped same-design cluster."""
    head = cluster[0]
    head_entry = head.entry
    head_feature = head.feature

    # Tier 1: the representative itself still has a live, non-withdrawn measurement.
    if head_feature.reason is None:
        return QuoteBasis(
            BASIS_REPRESENTATIVE_MEASURED, float(head_feature.value), head.consignment_ref,
            evidence=_evidence_for(head))

    # Tier 2: the representative's quote was withdrawn/expired; use live same-cluster
    # measurements with an explicit condition-grade alignment.
    peers = [candidate for candidate in cluster[1:] if candidate.feature.reason is None]
    if peers:
        alignment = [align_peer(peer, head_entry.condition_grade, settings) for peer in peers]
        final_value = round(median(item['aligned_quote_cents'] for item in alignment), 8)
        band = float(settings.get('condition_band', 0.12))
        worst_gap = max(abs(item['grade_delta']) for item in alignment)
        warning = ('same_style_quotes_cross_condition_grades' if worst_gap > band
                   else 'same_style_quotes_within_condition_band')
        evidence = tuple(record for peer in peers for record in _evidence_for(peer))
        return QuoteBasis(
            BASIS_SAME_STYLE_ADJUSTED, final_value, head.consignment_ref,
            evidence=evidence,
            adjustment={'method': 'linear_quality_alignment',
                        'policy': POLICY_VERSION,
                        'elasticity': float(settings.get('condition_elasticity', 1.0)),
                        'head_quality': head_entry.condition_grade,
                        'condition_band': band,
                        'peers': alignment},
            warning=warning)

    # Tier 3: no live measurement anywhere in the cluster; keep the slot and label
    # the catalog baseline as an estimate rather than a measured quote.
    return QuoteBasis(
        BASIS_CATALOG_FALLBACK, float(head_entry.typical_price_cents), head.consignment_ref,
        warning='cluster_has_no_live_measurement')


def attach_basis(line, basis):
    """Attach the basis and make the line's signals block carry the adjudicated quote."""
    if basis.kind == BASIS_SAME_STYLE_ADJUSTED:
        observations = tuple(sorted({(item['origin'], item['sampled'])
                                     for item in basis.evidence if 'origin' in item}))
        effective_feature = PriceHistoryFeature(
            basis.value, basis.kind, line.candidate.feature.age, None, observations)
        candidate = replace(line.candidate, feature=effective_feature)
        return replace(line, candidate=candidate, quote_basis=basis)
    return replace(line, quote_basis=basis)
