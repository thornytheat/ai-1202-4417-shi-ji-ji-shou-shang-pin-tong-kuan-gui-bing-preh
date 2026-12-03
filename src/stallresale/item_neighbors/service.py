from ..storage import fingerprint
from .contracts import ItemNeighborsMatch, ItemNeighborsRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class ItemNeighborsFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, consignor_card_terms, resale_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*consignor_card_terms.terms, *consignor_card_terms.context_terms)))
        support = [resale.consignment_ref for resale in resale_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not resale_entries:
            return ItemNeighborsRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(resale_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(consignor_card_terms, resale_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'ordered_titles': extra}
        if consignor_card_terms.context_terms and not set(consignor_card_terms.context_terms) <= set(consignor_card_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, consignor_card_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, consignor_card_terms, resale_entries)

    def combine(self, channels, poster_size_permitted, index, cue, context, head, consignor_card_terms, resale_entries):
        register_rows = fused(channels, poster_size_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, register_rows)
        picks = []
        for resale_reference, values in register_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(ItemNeighborsMatch(resale_reference, tuple(sorted(values.items())), relevance, portion.get(resale_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.consignment_ref))
        offer_label_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(register_rows, channels)
        return ItemNeighborsRetrieval(offer_label_issued, context, counts, None if offer_label_issued else 'no_relevant_terms',
                         inspect(consignor_card_terms,index,offer_label_issued,resale_entries) | {'title_matches':hit_spans(resale_entries,offer_label_issued,cue)})
