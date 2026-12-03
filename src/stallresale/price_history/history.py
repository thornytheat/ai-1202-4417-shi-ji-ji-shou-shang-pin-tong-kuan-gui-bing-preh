from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, PriceHistoryFeature, PriceHistoryObservation


def reconcile(existing, supplied):
    from collections import Counter

    stable = {PriceHistoryObservation(**schema).unique_key: schema for schema in existing}
    offer_label_issued = defaultdict(Counter)
    notices = []
    positions = defaultdict(list)
    for position, forecast in enumerate(many(supplied, 'rows'), 1):
        try:
            signed_price_value = PriceHistoryObservation.read(forecast)
            offer_label_issued[signed_price_value.unique_key][signed_price_value] += 1
            positions[signed_price_value.unique_key].append(position)
        except Problem as rejected:
            notices.append({'row':position,'reason':rejected.code})
    for identity, votes in offer_label_issued.items():
        accepted = next(iter(votes))
        original = stable.get(identity)
        if len(votes) == 1 and (original is None or PriceHistoryObservation(**original) == accepted):
            stable[identity] = asdict(accepted)
        else:
            for number in positions[identity]:
                notices.append({'row':number,'reason':'conflicting_observation'})
    return [stable[identity] for identity in sorted(stable)], sorted(notices,key=lambda notice:notice['row'])


def normalized(register_row, settings):
    if register_row.schema == 2 and register_row.unit == CURRENT:
        signed_price_value = register_row.value
    elif register_row.schema == 1 and register_row.unit == LEGACY:
        signed_price_value = register_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= signed_price_value <= settings['signal_max']:
        return None
    return round(signed_price_value, 8)


def select(register_history, at, signed_price_baseline, settings):
    from bisect import bisect_right

    timeline = sorted(register_history, key=lambda obs: obs.received)
    until = bisect_right(timeline, at, key=lambda obs: obs.received)
    index = timeline[:until]
    if not index:
        return PriceHistoryFeature(signed_price_baseline, 'baseline', None, 'no_observation_as_of')
    horizon = at - settings['feature_ttl']
    usable = [item for item in index if horizon < item.sampled <= at]
    if not usable:
        return PriceHistoryFeature(signed_price_baseline, 'baseline', None, 'expired_observation')
    converted = {item: normalized(item, settings) for item in usable}
    options = [(item, signed_price_value) for item, signed_price_value in converted.items() if signed_price_value is not None]
    if not options:
        return PriceHistoryFeature(signed_price_baseline, 'baseline', None, 'incompatible_schema')
    return live_feature(options, at, settings)


def live_feature(usable, at, settings):
    from statistics import median

    latest = max(register_row.sampled for register_row, _ in usable)
    votes = {}
    for register_row, signed_price_value in usable:
        if register_row.sampled // 60 != latest // 60:
            continue
        register_previous = votes.get(register_row.origin)
        if register_previous is None or (register_row.sampled, register_row.schema, register_row.received) > (
                register_previous[0].sampled, register_previous[0].schema, register_previous[0].received):
            votes[register_row.origin] = (register_row, signed_price_value)
    amount = round(median(signed_price_value for _, signed_price_value in votes.values()), 8)
    return PriceHistoryFeature(amount, 'median', at - latest, None,
                   tuple(sorted((register_row.origin, register_row.sampled) for register_row, _ in votes.values())))


def partition_observations(register_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    resale_candidates = {resale.consignment_ref: [] for resale in requested}
    for snapshot in register_version.value or ():
        resale_ref = snapshot['consignment_ref']
        if resale_ref in resale_candidates:
            resale_candidates[resale_ref].append(PriceHistoryObservation(**snapshot))
    return resale_candidates


def selection_counts(signed_price_signals):
    active = {key: signed_price_feature for key, signed_price_feature in signed_price_signals.items() if signed_price_feature.reason is None}
    unavailable = [key for key in sorted(signed_price_signals) if key not in active]
    report = {'uses_consignment_base_price': unavailable}
    measured = sorted(item.value for item in active.values())
    report['display_price_cents'] = {'minimum':measured[0], 'maximum':measured[-1]} if measured else None
    report['source_sample_counts'] = {
        key: len(signed_price_feature.observations) for key,signed_price_feature in active.items()
    }
    if signed_price_signals:
        cheaper = min((item.value,key) for key,item in signed_price_signals.items())
        greater = max((item.value,key) for key,item in signed_price_signals.items())
        report['sale_range_in_cents'] = int(greater[0]-cheaper[0])
        report['lowest_consignment_quote'] = cheaper[1]
    else:
        report['sale_range_in_cents'] = None
    report['sources_with_price_updates'] = sorted({origin for register_row in active.values() for origin,_ in register_row.observations})
    return report


def freshness(signed_price_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(signed_price_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
