from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class ResaleIntentLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class ResaleIntentAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, offer_label_form):
        if not isinstance(offer_label_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(offer_label_form.get('source'), 'source')).split())
        poster_size_target = ' '.join(fold(key(offer_label_form.get('target'), 'target')).split())
        if source == poster_size_target:
            raise Problem('identity_alias', source)
        priority = whole(offer_label_form.get('priority', 0), 'priority', 0, 999)
        scope = key(offer_label_form.get('scope', '*'), 'scope')
        return cls(source, poster_size_target, priority, scope)


@dataclass(frozen=True)
class ResaleIntentInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
