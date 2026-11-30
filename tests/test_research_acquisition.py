"""Coverage must follow dated issuer evidence, never discovery-page counts."""
from datetime import date, datetime
import io
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

import pandas as pd

from nifty100_weekly.nifty100_adapter import full_catalogue as catalogue
from nifty100_weekly.nifty100_adapter.evidence_hunter import gap_plan
from nifty100_weekly.nifty100_adapter.data import price_research as prices
from nifty100_weekly.nifty100_adapter.data import catalogue_evidence as evidence
from nifty100_weekly.nifty100_adapter.data.nse_market import MARKET_TIME


class ResearchAcquisition(TestCase):
    def setUp(self):
        self.day = date(2026, 11, 27)
        self.cutoff = datetime(2026, 11, 27, 20, tzinfo=MARKET_TIME)
        self.frame = pd.DataFrame([
            dict(symbol='A', isin='ISA', industry='Tech', close=120., daily_turnover_crore=30., price_momentum_weekly=-2.),
            dict(symbol='B', isin='ISB', industry='Tech', close=200., daily_turnover_crore=40., price_momentum_weekly=2.)])
        self.frame.attrs['nse_instruments'] = (('ISA','A','EQ'),('ISB','B','EQ'))
        self.frame.attrs['nse_price_history'] = {'A': [
            {'date': f'2026-11-{day}', 'close': 100.} for day in (20,23,24,25,26,27)]}

    def test_unadjusted_horizons_match_isin_and_missing_history_stays_missing(self):
        def archive(day, _):
            if day.year == 2025:
                return {('ISA','A','EQ'):(100.,100.), ('OLD-ISIN','B','EQ'):(100.,100.)}
            return {('ISA','A','EQ'):(150.,100.), ('ISB','B','EQ'):(100.,100.)}
        with patch.object(prices, 'archived_session', side_effect=archive):
            records, statuses = prices.collect_price_records(self.frame,self.day)
        self.assertAlmostEqual(records['price_momentum_monthly']['A']['value'],-20.)
        self.assertAlmostEqual(records['price_momentum_yearly']['A']['value'],20.)
        self.assertNotIn('B',records['price_momentum_yearly'])
        self.assertEqual(statuses[1]['observations'],1)
        series=records['historical_price_series']['A']
        self.assertEqual(len(json.loads(series['value'])['sessions']),6)
        self.assertIn('Recent trading sessions only',json.loads(series['value'])['scope'])
        self.assertEqual(len(series['evidence']),6)
        self.assertIn('Unadjusted',records['price_momentum_yearly']['A']['basis'])

    def test_calendar_holiday_falls_back_but_transport_failure_does_not_hunt_indefinitely(self):
        def archive(day,_):
            if day.day == 28:
                return None
            return {('ISA','A','EQ'):(100.,0.)}
        with patch.object(prices,'archived_session',side_effect=archive):
            records,_=prices.collect_price_records(self.frame,self.day)
        self.assertEqual(records['price_momentum_monthly']['A']['baselineDate'],'2026-10-27')
        with patch.object(prices,'archived_session',side_effect=OSError()) as fetch:
            records,statuses=prices.collect_price_records(self.frame,self.day)
        self.assertEqual(fetch.call_count,2)
        self.assertFalse(records['price_momentum_yearly'])
        self.assertEqual(statuses[0]['observations'],0)
        self.assertIn('unavailable',statuses[0]['status'])

    def test_price_return_contract_accepts_negative_returns_and_rejects_nonfinite(self):
        role=catalogue.RoleType.SCORE
        self.assertTrue(catalogue.valid_value('price_momentum_monthly',role,-20.))
        self.assertTrue(catalogue.valid_value('price_momentum_yearly',role,150.))
        for value in (-101.,float('nan'),float('inf'),True):
            self.assertFalse(catalogue.valid_value('price_momentum_yearly',role,value))

    def test_48_tasks_distinguish_partial_from_missing_parser_and_feed_failures(self):
        rows=[dict(key=key,ready=False,available=0,expected=100,invalid=0,conflicts=0)
              for key in catalogue.PARAMETERS]
        next(row for row in rows if row['key']=='promoter_holding_pct')['available']=49
        tasks={row['key']:row for row in gap_plan({'parameters':rows})}
        self.assertEqual(len(tasks),48)
        self.assertEqual(tasks['promoter_holding_pct']['stage'],'Partial coverage')
        self.assertEqual(tasks['price_momentum_monthly']['stage'],'Connected source unavailable')
        self.assertEqual(tasks['f_score']['stage'],'Connector / extraction required')
        self.assertIn('nine F-score tests',tasks['f_score']['nextAction'])
        self.assertIn('missing cases are not a clean check',tasks['legal_cases_directors']['nextAction'])

    def test_pe_archive_fallback_parses_real_report_schema_and_keeps_peer_requirement(self):
        buffer=io.BytesIO()
        with ZipFile(buffer,'w') as bundle:
            bundle.writestr('PE271126.csv','SYMBOL,SYMBOL P/E\nA,10\nB,20\nC,30\nD,40\n')
        members={s:SimpleNamespace(industry='Tech' if s!='D' else 'Other') for s in 'ABCD'}
        with patch.object(evidence,'download',side_effect=[HTTPError('https://fixture',404,'Missing',{},None),buffer.getvalue()]) as fetch:
            result=evidence.pe_data(members,self.day,self.cutoff)['pe_ratio_vs_sector']
        self.assertEqual(len(result),3)
        self.assertEqual(result[0]['value']['relative_pe'],.5)
        self.assertIn('/PR271126.zip',fetch.call_args.args[0])

    def test_native_invalid_values_are_rejected_without_zero_filling_unknown_checks(self):
        self.frame.loc[0,'daily_turnover_crore']=-1.
        with patch.object(catalogue,'collect_price_records',return_value=({},[])), \
             patch.object(catalogue,'pe_data',return_value={}), \
             patch.object(catalogue,'ownership_data',return_value={}), \
             patch.object(catalogue,'collect_public_records',return_value=({},[])):
            coverage,records=catalogue.readiness(self.frame,{'asOf':str(self.day),'universeSize':100},provider_path='',now=self.cutoff)
        self.assertNotIn('A',records['liquidity_floor'])
        self.assertEqual(next(row for row in coverage['parameters'] if row['key']=='liquidity_floor')['invalid'],1)
        self.assertFalse(records['legal_cases_directors'])
        self.assertFalse(coverage['ready'])
