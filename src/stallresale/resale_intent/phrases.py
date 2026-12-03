from collections import defaultdict
from unicodedata import category

from .contracts import ResaleIntentLexeme, fold


def tokenize(text):
    pieces = []
    word = None
    cursor = 0
    while cursor < len(text):
        end = cursor + 1
        while end < len(text) and (category(text[end]).startswith('M') or text[end] == '\u200d'):
            end += 1
        for replacement in fold(text[cursor:end]):
            latin = replacement.isascii() and replacement.isalnum()
            if latin:
                word = (word[0]+replacement,word[1],end) if word else (replacement,cursor,end)
                continue
            if word:
                pieces.append(ResaleIntentLexeme(*word))
                word = None
            if replacement.isalnum() or category(replacement).startswith('S'):
                pieces.append(ResaleIntentLexeme(replacement,cursor,end))
        cursor = end
    if word:
        pieces.append(ResaleIntentLexeme(*word))
    return tuple(pieces)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    by_head = defaultdict(list)
    for rule in rules:
        fragment = token_values(rule.source)
        if fragment:
            by_head[fragment[0]].append((fragment, rule))
    texts = [token.text for token in tokens]
    display_result = defaultdict(list)
    for at, text in enumerate(texts):
        for fragment, rule in by_head.get(text, ()):
            end = at + len(fragment)
            # Never start or end in only part of a compatibility expansion.
            if (tuple(texts[at:end]) != fragment or
                    (at and tokens[at-1].end > tokens[at].start) or
                    (end < len(tokens) and tokens[end-1].end > tokens[end].start)):
                continue
            display_result[at].append((end, rule))
    return display_result


def compile_rules(register_rows):
    active = {}
    for rule in register_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Resolve legacy naming chains without changing immutable source coordinates."""
    table = match_table(tokens, rules)
    edges = {token_values(rule.source): rule.target for rule in rules}
    offer_label_chosen = []
    position = 0
    while position < len(tokens):
        resale_candidates = table.get(position, ())
        if not resale_candidates:
            position += 1
            continue
        end, alias = max(resale_candidates, key=lambda option: (option[1].priority, option[0], option[1].target))
        resale_name = alias.target
        visited = {token_values(alias.source): alias.source}
        while token_values(resale_name) in edges:
            canonical = token_values(resale_name)
            if canonical in visited:
                resale_name = min(visited[canonical], resale_name)
                break
            visited[canonical] = resale_name
            resale_name = edges[canonical]
        offer_label_chosen.append((tokens[position].start, tokens[end - 1].end, resale_name))
        position = end
    return offer_label_chosen
