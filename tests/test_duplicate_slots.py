from dataclasses import replace
import unittest

from stallresale.fixtures import load_scenario, load_settings
from stallresale.consignment_sheets.contracts import ConsignmentSheetsEntry
from stallresale.display_quality.contracts import DisplayQualityDemand
from stallresale.resale_intent.contracts import ResaleIntentInquiry
from stallresale.resale_intent.service import token_values
from stallresale.price_history.contracts import PriceHistoryFeature
from stallresale.item_neighbors.contracts import ItemNeighborsMatch
from stallresale.duplicate_slots.contracts import DuplicateSlotsCandidate, DuplicateSlotsDecisionInput
from stallresale.duplicate_slots.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(DuplicateSlotsCandidate(ConsignmentSheetsEntry.read(row), ItemNeighborsMatch(row['identifier'],(),0.17,0.85),
                                          PriceHistoryFeature(value,'live',0,None))
                                for row, value in zip(rows, (2500, 2100, 4200)))
        first = scenario['query']
        terms = token_values('纸品寄售')
        self.view = DuplicateSlotsDecisionInput(ResaleIntentInquiry('纸品寄售', terms, (), (), (), (), {}), DisplayQualityDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'display_grouped')
        self.assertTrue(result.lines)
        supplied = {item.consignment_ref:item.entry.display_units for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.consignment_ref] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        view = self.decide()
        self.assertEqual(view.details['suppressed'],1)
        self.assertEqual(view.details['offer_counts'][self.candidates[0].consignment_ref],2)

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.consignment_ref:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
