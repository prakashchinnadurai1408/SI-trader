"""Real committee orchestration; only the paid model transport is replaced."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch
import pandas as pd

from nifty100_weekly.nifty100_adapter import research_committee as committee
from nifty100_weekly.nifty100_adapter import full_catalogue as catalogue
from nifty100_weekly.nifty100_adapter.llm_connections import ProviderTimeout


def fixture():
    frame=pd.DataFrame([dict(symbol=s,industry='Tech',close=100.,price_momentum_daily=-1.,
        price_momentum_weekly=10.-i,daily_turnover_crore=100.) for i,s in enumerate(('AAA','BBB','HELD'))])
    records={key:{} for key in catalogue.PARAMETERS}
    def add(key,symbol,value):
        records[key][symbol]={'symbol':symbol,'value':value,'asOf':'2026-11-27','source':'https://www.nseindia.com/fixture'}
    for i,symbol in enumerate(frame.symbol):
        add('price_momentum_weekly',symbol,10.-i)
        add('liquidity_floor',symbol,100.)
        add('company_news',symbol,f'Dated issuer release for {symbol}')
        add('promoter_pledging_pct',symbol,30 if symbol=='HELD' else 10)
    parameters=[dict(key=key,role=definition.role_type.value,label=definition.display_name,
        available=len(records[key]),expected=1 if key in catalogue.MARKET_FACTORS else len(frame),
        ready=len(records[key])==len(frame),invalid=0,conflicts=0) for key,definition in catalogue.PARAMETERS.items()]
    evidence={'market':{'asOf':'2026-11-27','source':'NSE fixture'},'ready':False,'complete':4,'total':48,
        'parameters':parameters,'errors':[]}
    return frame,evidence,records


def fixture_agent(model,instructions,inputs,schema,**options):
    refs=inputs['source_evidence']
    if instructions.startswith('You are Maker'):
        return {'candidates':['AAA','BBB'],'evidence_refs':['E:AAA:price_momentum_weekly','E:BBB:company_news']}
    if instructions.startswith('You are Checker'):
        return {'avoid':['BBB'],'review_exits':['HELD'],'scenarios':['drawdown'],'reject_strategy':False,
            'evidence_refs':['E:BBB:price_momentum_weekly','E:HELD:promoter_pledging_pct']}
    return {'priorities':[{'symbol':'AAA','weight':8}],'review_exits':['HELD'],
        'evidence_refs':['E:AAA:price_momentum_weekly','E:HELD:promoter_pledging_pct']}


class CommitteeEvidence(TestCase):
    def run_review(self):
        return committee.review_agents(*fixture(),'fixture','Research',['HELD','OUTSIDE'])

    def test_three_roles_receive_sources_dates_all_48_counts_and_prior_decisions(self):
        with patch.object(committee,'agent',side_effect=fixture_agent) as model:
            result=self.run_review()
        self.assertEqual(model.call_count,3)
        maker,checker,umpire=[call.args[2] for call in model.call_args_list]
        for inputs in (maker,checker,umpire):
            self.assertEqual(len(inputs['catalogue']),48)
            self.assertFalse(inputs['full_data_ready'])
            self.assertTrue(all(ref['asOf'] and ref['source'] for ref in inputs['source_evidence'].values()))
        self.assertNotIn('HELD',maker['candidate_symbols'])
        self.assertEqual(checker['maker_candidates'],['AAA','BBB'])
        self.assertEqual(umpire['surviving_candidates'],['AAA'])
        self.assertIn('legal_cases_directors',maker['candidates'][0]['missing_risk_keys'])
        self.assertEqual([p['symbol'] for p in result['researchPriorities']],['AAA'])
        self.assertEqual(result['reviewExits'][0]['symbol'],'HELD')
        self.assertEqual(result['outsideUniverseHoldings'],['OUTSIDE'])
        self.assertEqual(result['evidenceAudit']['parametersEvaluated'],48)
        self.assertEqual(len(result['evidenceAudit']['agents']),3)
        self.assertEqual(len(result['evidenceAudit']['snapshotHash']),64)
        self.assertFalse(result['tradeEligible'])
        self.assertIn(committee.SCENARIOS['unverified_risk'],result['scenarios'])
        self.assertEqual(model.call_args.kwargs['context_window'],32768)

    def test_umpire_cannot_reintroduce_checker_exclusion_or_bad_weight(self):
        for item in ({'symbol':'BBB','weight':5},{'symbol':'AAA','weight':11},{'symbol':'AAA','weight':True}):
            def malicious(model,instructions,inputs,schema,**kwargs):
                result=fixture_agent(model,instructions,inputs,schema,**kwargs)
                if instructions.startswith('You are Umpire'):
                    result['priorities']=[item]
                return result
            with self.subTest(item=item),patch.object(committee,'agent',side_effect=malicious),self.assertRaises(ValueError):
                self.run_review()

    def test_each_role_rejects_invented_or_cross_stock_citations(self):
        for role,refs in (('Maker',['invented']),('Checker',['E:AAA:company_news']),('Umpire',[])):
            def invalid(model,instructions,inputs,schema,**kwargs):
                if 'original_decision' in inputs:
                    return {'evidence_refs':refs}
                result=fixture_agent(model,instructions,inputs,schema,**kwargs)
                if instructions.startswith('You are '+role):
                    result['evidence_refs']=refs
                return result
            with self.subTest(role=role),patch.object(committee,'agent',side_effect=invalid),self.assertRaises(ValueError):
                self.run_review()

    def test_citation_repair_is_bounded_and_cannot_change_the_original_decisions(self):
        def repair(model,instructions,inputs,schema,**kwargs):
            if 'original_decision' in inputs:
                return {'candidates':['HELD'],'evidence_refs':['E:AAA:company_news','E:BBB:company_news']}
            response=fixture_agent(model,instructions,inputs,schema,**kwargs)
            if instructions.startswith('You are Maker'):
                response['evidence_refs']=[]
            return response
        with patch.object(committee,'agent',side_effect=repair) as model:
            result=self.run_review()
        self.assertEqual(result['maker'],['AAA','BBB'])
        self.assertEqual(model.call_count,4)
        self.assertTrue(result['evidenceAudit']['agents'][0]['citationRepaired'])

    def test_grouped_reference_schema_requires_a_valid_reference_for_each_issuer(self):
        def grouped(model,instructions,inputs,schema,**kwargs):
            response=fixture_agent(model,instructions,inputs,schema,**kwargs)
            contract=schema['properties']['evidence_refs']
            self.assertEqual(set(contract['required']),set(contract['properties']))
            return {**response,'evidence_refs':{symbol:entry['enum'][0] for symbol,entry in contract['properties'].items()}}
        with patch.object(committee,'agent',side_effect=grouped):
            result=self.run_review()
        self.assertEqual(len(result['evidenceAudit']['agents'][0]['references']),2)
        self.assertTrue(all(not role['citationRepaired'] for role in result['evidenceAudit']['agents']))

    def test_future_stale_and_invalid_records_cannot_clear_risk_or_enter_prompts(self):
        frame,evidence,records=fixture()
        records['legal_cases_directors']['AAA']={'value':False,'asOf':'2026-11-28','source':'https://fixture'}
        records['promoter_pledging_pct']['AAA']['asOf']='2025-01-01'
        records['company_news']['AAA']['stale']=True
        records['liquidity_floor']['BBB']['value']=-1
        cleaned=committee.current_records(records,evidence)
        for key,symbol in (('legal_cases_directors','AAA'),('promoter_pledging_pct','AAA'),('company_news','AAA'),('liquidity_floor','BBB')):
            self.assertNotIn(symbol,cleaned[key])
        self.assertTrue(catalogue.passes('promoter_pledging_pct',catalogue.RoleType.VETO,25))
        self.assertFalse(catalogue.passes('promoter_pledging_pct',catalogue.RoleType.VETO,25.1))

    def test_liquidity_only_skips_model_and_is_not_reported_as_completed(self):
        frame,evidence,records=fixture()
        records['price_momentum_weekly']={}
        records['midcap_liquidity_score']={s:{'value':50.,'asOf':'2026-11-27','source':'https://fixture'} for s in frame.symbol}
        with patch.object(committee,'agent') as model:
            result=committee.review_agents(frame,evidence,records,'fixture','Research',[])
        model.assert_not_called()
        self.assertEqual(result['agentRunStatus'],'skipped')
        self.assertEqual(result['researchPriorities'],[])

    def test_provider_timeout_aborts_chain_and_next_review_can_succeed(self):
        def failure(model,instructions,*args,**kwargs):
            if instructions.startswith('You are Checker'):
                raise ProviderTimeout('Fixture checker timeout')
            return fixture_agent(model,instructions,*args,**kwargs)
        with patch.object(committee,'agent',side_effect=failure) as model,self.assertRaises(ProviderTimeout):
            self.run_review()
        self.assertEqual(model.call_count,2)
        with patch.object(committee,'agent',side_effect=fixture_agent):
            self.assertEqual(self.run_review()['agentRunStatus'],'completed')
