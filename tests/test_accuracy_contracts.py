"""Deterministic correctness tests; these do not measure market prediction accuracy."""
from copy import deepcopy
from unittest import TestCase
from nifty100_weekly.nifty100_adapter import full_catalogue as catalogue
from nifty100_weekly.nifty100_adapter.research_committee import current_records
from tests.research_fixture import complete_research
from tests import test_weekly_api as weekly
from unittest.mock import patch


class AccuracyContracts(TestCase):
    def test_boolean_filter_failure_is_consistent_in_catalogue_and_backtester(self):
        from nifty100_weekly.nifty100_adapter.backtest.weekly_backtester import ScoreCalculator
        import numpy as np
        for key,definition in catalogue.PARAMETERS.items():
            if definition.role_type!=catalogue.RoleType.FILTER or key in catalogue.THRESHOLDS or key in catalogue.RATES:
                continue
            for value in (False,np.bool_(False)):
                with self.subTest(key=key,value=value):
                    self.assertFalse(ScoreCalculator().apply_filters({key:value}))
            self.assertTrue(ScoreCalculator().apply_filters({key:True}))
            self.assertFalse(catalogue.passes(key,definition.role_type,False))

    def test_liquidity_floor_matches_catalogue_and_backtester_at_boundary(self):
        from nifty100_weekly.nifty100_adapter.backtest.weekly_backtester import ScoreCalculator
        key='liquidity_floor';definition=catalogue.PARAMETERS[key]
        for value,expected in ((0.,False),(24.99,False),(25.,True),(25.01,True)):
            with self.subTest(value=value):
                self.assertEqual(catalogue.passes(key,definition.role_type,value),expected)
                self.assertEqual(ScoreCalculator().apply_filters({key:value}),expected)

    def test_each_of_48_contracts_accepts_fixture_and_rejects_wrong_type(self):
        _,evidence,records=complete_research(100)
        self.assertEqual(len(records),48)
        for key,definition in catalogue.PARAMETERS.items():
            with self.subTest(key=key):
                self.assertTrue(all(catalogue.valid_value(key,definition.role_type,r['value']) for r in records[key].values()))
                self.assertFalse(catalogue.valid_value(key,definition.role_type,None))
                self.assertFalse(catalogue.valid_value(key,definition.role_type,{}))
        self.assertEqual(len(current_records(records,evidence)),48)

    def test_each_parameter_missing_future_stale_or_undated_cannot_be_cleared(self):
        _,evidence,original=complete_research()
        for key in catalogue.PARAMETERS:
            lookup='*' if key in catalogue.MARKET_FACTORS else 'TEST000'
            for mutation in ({'asOf':'2027-01-01'},{'asOf':'2000-01-01'},{'source':''},{'value':None}):
                with self.subTest(key=key,mutation=mutation):
                    records=deepcopy(original);records[key][lookup].update(mutation)
                    self.assertNotIn(lookup,current_records(records,evidence)[key])
            records=deepcopy(original);records[key].pop(lookup)
            result=catalogue.score_individual_stock('TEST000',records,evidence)
            self.assertFalse(result['tradeEligible']);self.assertIn(key,result['missing_parameters'])

    def test_individual_scores_distinguish_signal_strength_and_match_ranking_direction(self):
        _,evidence,records=complete_research()
        weak=catalogue.score_individual_stock('TEST000',records,evidence)
        strong=catalogue.score_individual_stock('TEST002',records,evidence)
        self.assertLess(weak['normalized_score'],strong['normalized_score'])
        self.assertEqual(strong['normalized_score'],100.)
        # P/E is lower-is-stronger; ties use average percentile ranks.
        key='pe_ratio_vs_sector'
        records[key]['TEST000']['value']=records[key]['TEST002']['value']
        result=catalogue.score_individual_stock('TEST000',records,evidence)
        self.assertIn('83.33%',result['parameter_outcomes'][key]['outcome'])

    def test_nonfinite_score_is_missing_and_every_risk_failure_blocks(self):
        _,evidence,original=complete_research()
        for key,d in catalogue.PARAMETERS.items():
            lookup='*' if key in catalogue.MARKET_FACTORS else 'TEST000'
            if d.role_type==catalogue.RoleType.SCORE:
                for invalid in (float('nan'),float('inf'),True):
                    with self.subTest(key=key,invalid=invalid):
                        records=deepcopy(original);records[key][lookup]['value']=invalid
                        self.assertFalse(catalogue.score_individual_stock('TEST000',records,evidence)['tradeEligible'])
            if d.role_type in (catalogue.RoleType.FILTER,catalogue.RoleType.VETO) and key not in catalogue.RATES:
                if key in ('promoter_holding_pct','debt_equity_ratio','interest_coverage'):
                    # These definitions contain admissible data ranges, not a
                    # configured investment cutoff. Do not invent policy here.
                    continue
                value=({'liquidity_floor':0.,'debt_equity_ratio':1e6,'interest_coverage':0.,
                    'promoter_holding_pct':0.,'promoter_pledging_pct':100.,'cost_vs_edge_check':-1.}.get(key,
                    d.role_type==catalogue.RoleType.VETO))
                with self.subTest(key=key,value=value):
                    self.assertFalse(catalogue.passes(key,d.role_type,value))
                    records=deepcopy(original);records[key][lookup]['value']=value
                    self.assertFalse(catalogue.score_individual_stock('TEST000',records,evidence)['tradeEligible'])


class AccuracyAPI(TestCase):
    setUp=weekly.WeeklyAPI.setUp
    close_server=weekly.WeeklyAPI.close_server
    request=weekly.WeeklyAPI.request

    def test_individual_endpoint_is_reachable_and_partial_evidence_cannot_enable_trade(self):
        frame,evidence,records=complete_research()
        with patch('nifty100_weekly.nifty100_adapter.web_app.readiness',return_value=(evidence,records)):
            status,result=self.request('/api/individual-stock-score',{'symbol':'TEST002'})
        self.assertEqual(status,200,result)
        self.assertEqual(len(result['parameter_outcomes']),48)
        self.assertEqual(result['normalized_score'],100.)
        evidence['ready']=False;evidence['complete']=5
        with patch('nifty100_weekly.nifty100_adapter.web_app.readiness',return_value=(evidence,records)):
            status,result=self.request('/api/individual-stock-score',{'symbol':'TEST002'})
        self.assertEqual(status,200,result)
        self.assertEqual(result['status'],'blocked');self.assertFalse(result['tradeEligible'])
        self.assertEqual(result['complete'],5)
