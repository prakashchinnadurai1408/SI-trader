"""Optional reviews stay bound to server results, without executing a strategy twice."""
from unittest import TestCase
from unittest.mock import patch
import time
from nifty100_weekly.nifty100_adapter import strategy_reviews as reviews
from nifty100_weekly.nifty100_adapter.llm_connections import ProviderTimeout
from tests import test_weekly_api as weekly


def reviewer(model,instructions,inputs,schema,**options):
    refs=list(inputs['strategy_evidence'])[:1]
    if instructions.startswith('You are Maker'):
        return {'focus':['momentum'],'evidence_refs':refs}
    if instructions.startswith('You are Checker'):
        return {'issues':['liquidity'],'avoid_symbols':['BBB'] if 'BBB' in inputs['strategy_symbols'] else [],
            'reject_strategy':False,'evidence_refs':refs}
    return {'verdict':'research_only','research_symbols':inputs['surviving_symbols'][:1],'evidence_refs':refs}


class ReviewRegistry(TestCase):
    def setUp(self): self.store=reviews.StrategyReviews()
    def capture(self):
        self.original={'market':{'asOf':'2026-11-27'},'basket':[{'symbol':'AAA','price':100},{'symbol':'BBB','price':200}],
            'parameterRunReport':{'complete':5,'total':48,'rows':[{'key':str(i),'available':0,'expected':100,'ready':False} for i in range(48)]}}
        result=self.store.capture('owner','/api/strategy',{},self.original)
        return result['strategyReviewRuns'][0]['id']

    def test_frozen_evidence_all_48_counts_and_each_role_share_snapshot(self):
        identifier=self.capture(); self.original['basket'][0]['price']=999
        with patch.object(reviews,'agent',side_effect=reviewer) as model:
            result=self.store.review('owner',identifier,'fixture')
        calls=[call.args[2] for call in model.call_args_list]
        self.assertEqual(len(calls),3)
        self.assertEqual(len({call['snapshotHash'] for call in calls}),1)
        evidence={v['path']:v['value'] for v in calls[0]['strategy_evidence'].values()}
        self.assertEqual(evidence['basket'][0]['price'],100)
        self.assertEqual(len(evidence['parameterCoverage']),48)
        self.assertEqual(result['checker']['avoidSymbols'],['BBB'])
        self.assertEqual(result['umpire']['researchSymbols'],['AAA'])
        self.assertTrue(result['readOnly']);self.assertFalse(result['tradeEligible'])

    def test_foreign_expired_and_forged_identifiers_are_rejected_before_inference(self):
        identifier=self.capture()
        with patch.object(reviews,'agent') as model:
            for owner,identifier2 in (('another',identifier),('owner','forged')):
                with self.assertRaises(ValueError): self.store.review(owner,identifier2,'fixture')
            self.store.ttl=0
            with self.assertRaises(ValueError): self.store.review('owner',identifier,'fixture')
        model.assert_not_called()

    def test_monthly_baseline_and_each_variant_keep_their_historical_artifacts(self):
        result=self.store.capture('owner','/api/monthly-comparison',{'run':True},
            {'readiness':{'ready':True,'start':'2019-01','end':'2023-12'},'bundleId':'frozen',
             'comparisons':[{'variant':variant,'baseline_net_cagr_pct':1,'challenger_net_cagr_pct':index} for index,variant in enumerate(('defensive','sector','downside'))]})
        self.assertEqual([run['label'] for run in result['strategyReviewRuns']],['Monthly baseline','defensive','sector','downside'])
        hashes=[]
        with patch.object(reviews,'agent',side_effect=reviewer):
            for run in result['strategyReviewRuns']:
                report=self.store.review('owner',run['id'],'fixture');hashes.append(report['snapshotHash'])
        self.assertEqual(len(set(hashes)),4)

    def test_every_exposed_result_and_workspace_candidate_can_be_registered(self):
        for route in reviews.ROUTES.keys()-{'/api/monthly-comparison','/api/workspace'}:
            with self.subTest(route=route):
                self.assertTrue(self.store.capture('owner',route,{}, {'status':'research_only'})['strategyReviewRuns'])
        result=self.store.capture('owner','/api/workspace',{'action':'load'},
            {'candidates':[{'name':name,'selected_stocks':['AAA']} for name in ('MA one','MA two')]})
        self.assertEqual(len(result['strategyReviewRuns']),2)
        self.assertNotIn('strategyReviewRuns',self.store.capture('owner','/api/workspace',{'action':'paper'},{}))

    def test_archived_decision_retains_original_dates_sources_and_vetoes(self):
        original={'symbol':'AAA','decisionDate':'2020-01-31','knownOn':'2020-01-20','bundleId':'original',
            'failedChecks':['legal_cases'],'vetoes':{'legal_cases':True},'factors':{'momentum':1},'declaredSources':{'prices':'Archived source'}}
        result=self.store.capture('owner','/api/research-replay',{},original)
        with patch.object(reviews,'agent',side_effect=reviewer) as model:
            self.store.review('owner',result['strategyReviewRuns'][0]['id'],'fixture')
        fields={v['path']:v['value'] for v in model.call_args.args[2]['strategy_evidence'].values()}
        self.assertEqual(fields['decisionDate'],'2020-01-31')
        self.assertEqual(fields['knownOn'],'2020-01-20')
        self.assertTrue(fields['vetoes']['legal_cases'])
        self.assertEqual(fields['declaredSources'],{'prices':'Archived source'})

    def test_invented_citations_and_checker_bypass_fail_closed(self):
        identifier=self.capture()
        for mode in ('citation','bypass'):
            def invalid(model,instructions,inputs,schema,**options):
                result=reviewer(model,instructions,inputs,schema,**options)
                if mode=='citation': result['evidence_refs']=['invented']
                elif instructions.startswith('You are Umpire'): result['research_symbols']=['BBB']
                return result
            with self.subTest(mode=mode),patch.object(reviews,'agent',side_effect=invalid),self.assertRaises(ValueError):
                self.store.review('owner',identifier,'fixture')


class OptionalReviewAPI(TestCase):
    setUp=weekly.WeeklyAPI.setUp
    close_server=weekly.WeeklyAPI.close_server
    request=weekly.WeeklyAPI.request

    def test_background_review_retry_keeps_original_weekly_run_and_never_reloads_market(self):
        status,plan=self.request();self.assertEqual(status,200)
        identifier=plan['strategyReviewRuns'][0]['id']
        body={'model':'fixture','runId':identifier,'evidence':{'forged':'ignored'}}
        with patch.object(reviews,'agent',side_effect=ProviderTimeout('Optional review timeout')):
            self.assertEqual(self.request('/api/strategy-review',body)[0],504)
        with patch.object(reviews,'agent',side_effect=reviewer),patch('nifty100_weekly.nifty100_adapter.web_app.load_nifty100',side_effect=AssertionError('Review must not fetch a new snapshot')):
            status,job=self.request('/api/research-jobs',{'route':'/api/strategy-review','body':body,'requestId':'c'*32})
            self.assertEqual(status,202)
            for _ in range(200):
                result=self.request('/api/research-jobs/status',{'id':job['id']})[1]
                if result['state'] in ('succeeded','failed'): break
                time.sleep(.01)
        self.assertEqual(result['state'],'succeeded',result)
        self.assertTrue(result['result']['readOnly']);self.assertFalse(result['result']['tradeEligible'])
        self.assertEqual(self.planner.call_count,1)
        self.assertEqual(self.request('/api/strategy-review',{'model':'fixture','runId':'forged'})[0],400)
