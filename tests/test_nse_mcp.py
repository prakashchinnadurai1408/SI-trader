"""MCP transport and API integration without contacting a provider or trading."""
import http.client
import io
import json
import os
import tempfile
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from nifty100_weekly.nifty100_adapter.broker import BrokerConfig, NSEMCAdapter, OrderRequest, OrderStatus
from nifty100_weekly.nifty100_adapter.broker import nse_mcp_adapter as mcp
from nifty100_weekly.nifty100_adapter.deployment import Runtime
from nifty100_weekly.nifty100_adapter.web_app import create_server


class Reply(io.BytesIO):
    def __init__(self, data=b'', status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {'Content-Type': 'application/json'}


class Transport:
    def __init__(self):
        self.requests = []

    def __call__(self, request, **kwargs):
        payload = json.loads(request.data)
        self.requests.append((request, payload))
        method = payload['method']
        if method == 'notifications/initialized':
            return Reply(status=202)
        if method == 'initialize':
            result = {'protocolVersion': mcp.MCP_PROTOCOL_VERSION, 'capabilities': {'tools': {}}}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'quote'}, {'name': 'historical'}]}
            # A notification may precede the requested response on the stream.
            raw = ': heartbeat\n\ndata: {"jsonrpc":"2.0","method":"notifications/message"}\n\n'
            raw += 'event: message\ndata: ' + json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}) + '\n\n'
            return Reply(raw.encode(), headers={'Content-Type': 'text/event-stream; charset=utf-8'})
        else:
            value = {'close': 100} if payload['params']['name'] == 'quote' else [{'date': '2026-12-03', 'close': 100}]
            result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
        return Reply(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode(),
                     headers={'Content-Type': 'application/json', 'Mcp-Session-Id': 'fixture-session'})


class MCPTransportTests(TestCase):
    def test_handshake_empty_notification_sse_and_dated_data(self):
        transport = Transport()
        adapter = NSEMCAdapter(BrokerConfig())
        with patch.object(mcp.urllib.request, 'urlopen', side_effect=transport):
            self.assertTrue(adapter.connect())
            self.assertEqual(adapter.get_quote('TCS'), {'close': 100})
            self.assertEqual(adapter.get_historical_data('TCS')[0]['date'], '2026-12-03')
            self.assertTrue(adapter.connect())
        self.assertEqual(len(adapter.list_tools()), 2)
        notification = transport.requests[1]
        self.assertNotIn('id', notification[1])
        self.assertEqual(notification[0].get_header('Mcp-session-id'), 'fixture-session')
        with self.assertRaises(ValueError):
            adapter.call_tool('unknown', {})
        self.assertEqual(adapter.place_order(OrderRequest('TCS')).status, OrderStatus.REJECTED)

    def test_failed_handshake_clears_state_and_reports_error(self):
        adapter = NSEMCAdapter(BrokerConfig())
        adapter._connected = True
        adapter._tool_map = {'old': {'name': 'old'}}
        with patch.object(mcp.urllib.request, 'urlopen', return_value=Reply(b'{"id":"wrong","result":{}}')):
            self.assertFalse(adapter.connect())
        self.assertFalse(adapter.is_connected())
        self.assertEqual(adapter.list_tools(), [])
        self.assertIn('response ID', adapter.last_error)

    def test_live_nse_tool_names_and_unsupported_history_are_explicit(self):
        adapter = NSEMCAdapter(BrokerConfig())
        adapter._connected = True
        adapter._tool_map = {'cm_get_stock_quote': {'name': 'cm_get_stock_quote'}}
        with patch.object(adapter, '_mcp_request', return_value={'content': [{'text': '{"close":100}'}]}) as call:
            self.assertEqual(adapter.get_quote('TCS'), {'close': 100})
            self.assertEqual(call.call_args.args[1]['name'], 'cm_get_stock_quote')
            with self.assertRaisesRegex(ValueError, 'does not advertise a historical'):
                adapter.get_historical_data('TCS')
            self.assertEqual(call.call_count, 1)

    def test_only_official_endpoint_is_accepted(self):
        for url in ('http://127.0.0.1:8765/', 'https://example.com/mcp', 42):
            with self.subTest(url=url), self.assertRaises(ValueError):
                NSEMCAdapter(BrokerConfig(base_url=url))


class MCPAPI(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        environment = patch.dict(os.environ, {'SI_TRADER_RESEARCH_STORE': folder.name, 'SI_TRADER_LLM_HOME': folder.name})
        environment.start(); self.addCleanup(environment.stop)
        self.server = create_server(port=0, runtime=Runtime())
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()

    def request(self, path, body):
        client = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        client.request('POST', path, json.dumps(body), {'Content-Type': 'application/json',
                       'Origin': f'http://127.0.0.1:{self.server.server_port}'})
        response = client.getresponse()
        result = response.status, json.loads(response.read())
        client.close()
        return result

    def test_market_data_does_not_replace_paper_broker_or_change_cash(self):
        self.assertEqual(self.request('/api/broker/connect', {'platform': 'paper'})[0], 200)
        broker = self.server.broker_adapter
        before = self.server.workspace.dispatch({'action': 'status'})['ledger']
        with patch.object(mcp.urllib.request, 'urlopen', side_effect=Transport()):
            status, body = self.request('/api/broker/connect', {'platform': 'nse_mcp'})
            self.assertEqual(status, 200)
            self.assertEqual(body['mode'], 'READ_ONLY')
            self.assertFalse(body['liveEnabled'])
            self.assertEqual(self.request('/api/broker/nse-mcp/tools', {})[0], 200)
            self.assertEqual(self.request('/api/broker/nse-mcp-quote', {'symbol': 'TCS'})[1]['quote']['close'], 100)
            self.assertEqual(self.request('/api/broker/nse-mcp/historical', {'symbol': 'TCS'})[0], 200)
            self.assertEqual(self.request('/api/broker/nse-mcp-call', {'tool': 'quote', 'arguments': {'symbol': 'TCS'}})[0], 200)
            self.assertEqual(self.request('/api/broker/nse-mcp-call', {'tool': 'unknown'})[0], 400)
            self.assertEqual(self.request('/api/broker/nse-mcp-quote', {'symbol': []})[0], 400)
            self.assertEqual(self.request('/api/broker/disconnect', {'platform': 'nse_mcp'})[0], 200)
            self.assertEqual(self.request('/api/broker/nse-mcp/tools', {})[0], 400)
        self.assertIs(self.server.broker_adapter, broker)
        self.assertEqual(self.server.workspace.dispatch({'action': 'status'})['ledger'], before)
        self.assertEqual(self.request('/api/broker/connect', {'platform': 'zerodha_kite'})[0], 400)

    def test_failed_connection_is_actionable_502(self):
        error = HTTPError(mcp.NSE_MCP_URL, 503, 'Busy', {}, io.BytesIO(b'private upstream detail'))
        with patch.object(mcp.urllib.request, 'urlopen', side_effect=error):
            status, body = self.request('/api/broker/connect', {'platform': 'nse_mcp'})
        self.assertEqual(status, 502)
        self.assertEqual(body['code'], 'nse_mcp_unavailable')
        self.assertNotIn('private upstream detail', body['error'])
        self.assertIsNone(self.server.nse_mcp_adapter)
        self.assertIsNone(self.server.broker_adapter)
