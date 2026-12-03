from collections import Counter, defaultdict
from math import log1p

from ..resale_intent.contracts import fold
from ..resale_intent.service import token_values


def reversed_fields(resale_entries):
    counts_by_term = defaultdict(dict)
    sizes = {}
    for offer_label_form in resale_entries:
        words = [*token_values(offer_label_form.display_caption), *token_values(offer_label_form.provenance_notes)]
        terms = Counter(words)
        sizes[offer_label_form.consignment_ref] = len(words)
        for word, signed_price_value in terms.items():
            counts_by_term[word][offer_label_form.consignment_ref] = signed_price_value
    return counts_by_term, sizes


def lexical(postings, lengths, terms):
    from math import log2

    most = max(lengths.values(), default=0)
    if most == 0:
        return {}
    hits = defaultdict(float)
    for query_term, occurrence in sorted(Counter(terms).items()):
        present = postings.get(query_term, {})
        background = log1p(len(lengths)/(len(present) + 1))
        for identity, frequency in present.items():
            local = 1 / (1 + lengths[identity]/most)
            hits[identity] += log2(1 + frequency) * background * local * (1 + log2(occurrence))
    return dict(hits)


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(resale_reference for word in term_set for resale_reference in postings.get(word, {}))
    return {resale_reference: hits[resale_reference] / len(term_set) for resale_reference in identifiers}


def fused(channels, poster_size_permitted, base, limit):
    from bisect import bisect_right
    from .contracts import valid_scores

    combined = {}
    for resale_name, sequence in channels.items():
        values = valid_scores(sequence, poster_size_permitted)
        cumulative = sorted(values.values())
        for resale_ref, confidence in values.items():
            order = len(cumulative) - bisect_right(cumulative, confidence) + 1
            if order <= limit:
                combined.setdefault(resale_ref, {})[resale_name] = 1.0 / (base + order)
    return combined


def secondary(consignor_card_terms, resale_entries, cue):
    scores = {}
    for resale in resale_entries:
        title = token_values(resale.display_caption)
        prior = [0] * (len(title) + 1)
        for token in consignor_card_terms.terms[:64]:
            market_current = [0]
            for column, label in enumerate(title, 1):
                market_current.append(prior[column-1] + 1 if token == label else max(prior[column], market_current[-1]))
            prior = market_current
        if prior[-1] >= min(2, len(consignor_card_terms.terms)):
            scores[resale.consignment_ref] = prior[-1] ** 2 / max(1, len(title))
    return scores

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(resale_entries, edition_key):
    return reversed_fields(resale_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(consignor_card_terms, index, resale_ranked, documents):
    paper = {p.consignment_ref:p for p in documents}
    styles = Counter(paper[offer.consignment_ref].visual_class for offer in resale_ranked)
    return {'consignments_by_style':dict(sorted(styles.items())), 'similar_title_candidates':sum(
        1 for resale_record in resale_ranked if len(resale_record.strengths)>1), 'offer_count':len(resale_ranked)}

def hit_spans(documents, resale_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..resale_intent.service import tokenize

    by_ref = {register_edition.consignment_ref:register_edition for register_edition in documents}
    words = set(cue)
    display_result = {}
    for hit in resale_ranked:
        title = by_ref[hit.consignment_ref].display_caption
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            display_result[hit.consignment_ref] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return display_result
