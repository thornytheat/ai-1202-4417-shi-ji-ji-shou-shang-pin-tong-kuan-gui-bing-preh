from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import DisplayQualityGate, DisplayQualityReview
from .eligibility import prefilter


def compiled_gates(register_rows):
    warnings = []
    parsed = []
    for position, register_row in enumerate(many(register_rows, 'rules'), 1):
        try:
            gate = DisplayQualityGate.read(register_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    ordered = sorted(parsed, key=lambda rule: (rule.selector, rule.subject, rule.kind, rule.reason, rule.display_from, rule.display_until))
    compiled = []
    for register_row in ordered:
        signature = (register_row.selector,register_row.subject,register_row.kind,register_row.reason)
        if compiled:
            prior = compiled[-1]
            register_previous = (prior.selector,prior.subject,prior.kind,prior.reason)
            if register_previous == signature and prior.display_until >= register_row.display_from:
                compiled[-1] = DisplayQualityGate(*signature[:2], signature[2], prior.display_from, max(prior.display_until,register_row.display_until), signature[-1])
                continue
        compiled.append(register_row)
    return compiled, warnings



class DisplayQualityRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, register_transaction, offer_label_form):
        rules = offer_label_form.get('rules')
        parsed, offer_label_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if offer_label_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {offer_label_rejects}')
        register_edition = register_transaction.append('restrictions', offer_label_form.get('expected_generation'), offer_label_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': register_edition.marker, 'rules': len(parsed), 'rejected': offer_label_rejects}

    def apply(self, register_transaction, resale_entries, consignor_card_terms, consignor_card_demand, at):
        register_edition = register_transaction.edition('restrictions', at=at)
        gates = tuple(DisplayQualityGate(**rule) for rule in register_edition.value or ())
        offer_label_issued, offer_label_rejects = prefilter(resale_entries, gates, consignor_card_terms, consignor_card_demand, at, self.settings)
        return DisplayQualityReview(offer_label_issued, offer_label_rejects, register_edition.marker)

    def covers(self, register_transaction, booth_agent_principal, resale_entries, at):
        from .eligibility import active_policy, blocked

        stored = register_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(DisplayQualityGate(**register_row) for register_row in stored.value or ()), at, booth_agent_principal)
        return {resale.consignment_ref for resale in resale_entries if resale.display_from <= at < resale.display_until and
                grants.intersection(resale.consignor_roles) and not blocked(resale, suspended)}
