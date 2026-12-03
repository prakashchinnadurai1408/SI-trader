"""Supported listed STT-paid equity base estimates, not personal tax liability."""
from datetime import date
from unittest import TestCase
from nifty100_weekly.nifty100_adapter.tax import Trade,CapitalGainsEngine,capital_gains_for_trades
from tests import test_weekly_api as weekly


class TaxAccuracy(TestCase):
    def test_current_and_legacy_rates_exemptions_and_pdf_metadata(self):
        for year,stcg,ltcg,exemption in ((2025,.20,.125,125000.),(2023,.15,.10,100000.)):
            with self.subTest(year=year):
                trades=[Trade(date(year,4,1),'SHORT','BUY',100,100),Trade(date(year,5,1),'SHORT','SELL',100,110),
                    Trade(date(year-2,1,1),'LONG','BUY',1000,100),Trade(date(year,6,1),'LONG','SELL',1000,300)]
                statement=capital_gains_for_trades(trades,f'FY{year}-{(year+1)%100:02}')
                self.assertEqual(statement.stcg_tax,1000*stcg)
                self.assertEqual(statement.ltcg_tax,(200000-exemption)*ltcg)
                self.assertEqual(statement.to_dict()['tax_scope']['ltcg_exemption'],exemption)
                self.assertAlmostEqual(sum(g.tax for g in statement.gains),statement.total_tax)

    def test_partial_sales_allocate_original_buy_brokerage_only_once(self):
        engine=CapitalGainsEngine()
        engine.add_trade(Trade(date(2025,4,1),'A','BUY',100,10,100))
        first=engine.add_trade(Trade(date(2025,4,2),'A','SELL',50,20))[0]
        second=engine.add_trade(Trade(date(2025,4,3),'A','SELL',50,20))[0]
        self.assertEqual(first.buy_brokerage,50);self.assertEqual(second.buy_brokerage,50)
        self.assertEqual(first.net_gain+second.net_gain,900)

    def test_fifo_sorts_input_and_oversell_does_not_mutate_inventory(self):
        buy=Trade(date(2025,4,1),'A','BUY',10,100)
        sell=Trade(date(2025,5,1),'A','SELL',10,110)
        self.assertEqual(capital_gains_for_trades([sell,buy],'FY2025-26').total_gain,100)
        engine=CapitalGainsEngine();engine.add_trade(buy)
        with self.assertRaises(ValueError):engine.add_trade(Trade(date(2025,5,1),'A','SELL',11,110))
        self.assertEqual(engine._lots_for('A')[0].remaining,10);self.assertFalse(engine.gains)

    def test_calendar_month_boundary_handles_leap_year(self):
        for sell,expected in ((date(2024,3,1),'STCG'),(date(2024,3,2),'LTCG')):
            engine=CapitalGainsEngine();engine.add_trade(Trade(date(2023,3,1),'A','BUY',1,100))
            self.assertEqual(engine.add_trade(Trade(sell,'A','SELL',1,110))[0].term,expected)

    def test_current_year_losses_are_netted_before_base_tax(self):
        trades=[Trade(date(2025,4,1),'A','BUY',1,1000),Trade(date(2025,4,2),'A','SELL',1,2000),
            Trade(date(2025,4,1),'B','BUY',1,1000),Trade(date(2025,4,2),'B','SELL',1,500)]
        statement=capital_gains_for_trades(trades,'FY2025-26')
        self.assertEqual(statement.stcg_tax,100)
        trades[1].price=500
        trades.extend([Trade(date(2020,1,1),'C','BUY',1,1000),Trade(date(2025,5,1),'C','SELL',1,201000)])
        statement=capital_gains_for_trades(trades,'FY2025-26')
        self.assertEqual(statement.ltcg_tax,(199000-125000)*.125)

    def test_invalid_inputs_years_and_unsupported_transition_are_explicit(self):
        for year in ('FY2025-99','FY2025-26\r\nInjected: yes','2025','FY2024-25'):
            with self.subTest(year=year),self.assertRaises(ValueError):capital_gains_for_trades([],year)
        for quantity,price,brokerage in ((0,100,0),(True,100,0),(1,float('nan'),0),(1,100,-1)):
            with self.subTest(quantity=quantity,price=price),self.assertRaises(ValueError):
                CapitalGainsEngine().add_trade(Trade(date(2025,4,1),'A','BUY',quantity,price,brokerage))


class TaxAPIAccuracy(TestCase):
    setUp=weekly.WeeklyAPI.setUp
    close_server=weekly.WeeklyAPI.close_server
    request=weekly.WeeklyAPI.request

    def test_invalid_trade_objects_and_fractional_quantities_return_400(self):
        for path in ('/api/tax/statement','/api/tax/pdf'):
            for trade in (None,{'trade_date':'2025-04-01','symbol':'A','quantity':1.5,'price':100},
                {'trade_date':'2025-04-01','symbol':'A','quantity':1,'side':False,'price':100},
                {'trade_date':'2025-04-01','symbol':'A','quantity':1,'price':None}):
                with self.subTest(path=path,trade=trade):
                    status,result=self.request(path,{'fy':'FY2025-26','trades':[trade]})
                    self.assertEqual(status,400,result)
