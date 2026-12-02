"""Regression checks for the development feature merge; paper adapters only."""
from unittest import TestCase
from tests import test_weekly_api as weekly
from nifty100_weekly.nifty100_adapter.broker import OrderRequest, Position, OrderSide, Exchange, AssetClass
from nifty100_weekly.nifty100_adapter.technical import indicators


class MergedFeatureAPI(TestCase):
    setUp=weekly.WeeklyAPI.setUp
    close_server=weekly.WeeklyAPI.close_server
    request=weekly.WeeklyAPI.request

    def test_pipeline_shares_paper_broker_and_both_halt_controls(self):
        self.assertEqual(self.request('/api/execution/status',{})[1]['trading_mode'],'PAPER')
        self.assertEqual(self.request('/api/execution/place-order',{'symbol':'TEST','entry_price':100})[0],400)
        self.request('/api/broker/connect',{'platform':'paper'})
        order={'symbol':'TEST','entry_price':100,'stop_loss':95,'target':110}
        status,result=self.request('/api/execution/place-order',order)
        self.assertEqual(status,200,result)
        self.assertTrue(result['order_placed'],result)
        self.assertEqual(len(self.request('/api/broker/orders',{})[1]['orders']),1)
        self.assertEqual(self.request('/api/execution/kill-switch/trigger',{})[0],200)
        self.assertTrue(self.request('/api/workspace',{'action':'status'})[1]['ledger']['halted'])
        self.assertEqual(self.request('/api/broker/place-order',{'symbol':'TEST','quantity':1,'price':100})[0],400)
        self.assertEqual(self.request('/api/execution/place-order',order)[0],400)
        self.request('/api/workspace',{'action':'resume'})
        self.assertFalse(self.request('/api/execution/status',{})[1]['kill_switch_active'])
        self.request('/api/workspace',{'action':'halt'})
        self.assertTrue(self.request('/api/execution/status',{})[1]['kill_switch_active'])
        self.request('/api/execution/kill-switch/reset',{})
        self.assertFalse(self.request('/api/workspace',{'action':'status'})[1]['ledger']['halted'])

    def test_live_switches_and_invalid_pipeline_inputs_cannot_bypass_main(self):
        self.assertEqual(self.request('/api/execution/set-mode',{'mode':'REAL_MONEY'})[0],400)
        self.assertEqual(self.request('/api/execution/approve-live-order',{})[0],400)
        self.assertEqual(self.request('/api/execution/compliance-gates/verify',{'gate':'backtest','passed':'false'})[0],400)
        self.request('/api/broker/connect',{'platform':'paper'})
        for value in ({'entry_price':float('nan')},{'stop_loss':'bad'},{'target':float('inf')},{'action':'SELL'}):
            with self.subTest(value=value):
                self.assertEqual(self.request('/api/execution/place-order',{'symbol':'TEST','entry_price':100,**value})[0],400)
        self.assertEqual(self.request('/api/execution/status',{})[1]['trading_mode'],'PAPER')

    def test_tax_pdf_route_produces_a_pdf_response(self):
        import http.client,json
        client=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            client.request('POST','/api/tax/pdf',json.dumps({'fy':'FY2025-26','trades':[]}),
                {'Content-Type':'application/json','Origin':f'http://127.0.0.1:{self.server.server_port}'})
            response=client.getresponse();data=response.read()
            self.assertEqual(response.status,200,data)
            self.assertEqual(response.getheader('Content-Type'),'application/pdf')
            self.assertTrue(data.startswith(b'%PDF-1.4'))
            self.assertIn(b'startxref',data)
            offset=int(data.split(b'startxref\n')[-1].splitlines()[0])
            self.assertTrue(data[offset:].startswith(b'xref\n'))
            rows=data[offset:].splitlines()
            count=int(rows[1].split()[1])
            for index in range(1,count):
                object_offset=int(rows[2+index].split()[0])
                self.assertTrue(data[object_offset:].startswith(f'{index} 0 obj\n'.encode()))
            self.assertIn(b'/Type /Page /Parent',data)
            self.assertIn(b'/BaseFont /Helvetica',data)
        finally: client.close()


class MergedFeatureTypes(TestCase):
    def test_existing_positional_constructors_and_new_metadata_coexist(self):
        request=OrderRequest('TEST',OrderSide.BUY,2,100)
        position=Position('TEST',2,100,110)
        self.assertEqual(request.quantity,2);self.assertEqual(position.current_price,110)
        self.assertEqual(request.exchange,Exchange.NSE)
        self.assertEqual(request.asset_class,AssetClass.EQUITY)

    def test_chart_indicators_remain_aligned_to_input_bars(self):
        bars=[{'close':100+i,'high':101+i,'low':99+i} for i in range(80)]
        result=indicators(bars)
        self.assertEqual(len(result['sma20']),80)
        self.assertEqual(result['sma20'][-1],169.5)
        self.assertAlmostEqual(result['latest']['rsi14'],100.)

    def test_pdf_keeps_lots_beyond_the_first_page(self):
        from datetime import date
        from nifty100_weekly.nifty100_adapter.tax import Trade,capital_gains_for_trades
        from nifty100_weekly.nifty100_adapter.tax_pdf import build_statement_pdf
        trades=[Trade(date(2025,5,1),f'S{i}','BUY',1,100) for i in range(80)]
        trades += [Trade(date(2025,6,1),f'S{i}','SELL',1,110) for i in range(80)]
        pdf=build_statement_pdf(capital_gains_for_trades(trades,'FY2025-26'))
        self.assertIn(b'(S79)',pdf)
        self.assertIn(b'/Count 2',pdf)
