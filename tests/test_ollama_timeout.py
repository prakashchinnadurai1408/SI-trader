"""Local inference headroom must not alter configured cloud limits."""
import os
from unittest import TestCase
from unittest.mock import patch

from nifty100_weekly.nifty100_adapter import ai_strategy as ai
from nifty100_weekly.nifty100_adapter.llm_connections import provider_timeout


class OllamaTimeout(TestCase):
    def test_defaults_are_separate(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ai.ollama_timeout(), 900)
            self.assertEqual(provider_timeout(), 600)

    def test_shared_setting_is_preserved_unless_local_override_is_set(self):
        with patch.dict(os.environ, {'SI_TRADER_LLM_TIMEOUT_SECONDS': '240'}, clear=True):
            self.assertEqual(ai.ollama_timeout(), 240)
            with patch.dict(os.environ, {'SI_TRADER_OLLAMA_TIMEOUT_SECONDS': '1200'}):
                self.assertEqual(ai.ollama_timeout(), 1200)
                self.assertEqual(provider_timeout(), 240)

    def test_invalid_local_values_are_rejected_with_setting_name(self):
        for value in ('', 'slow', '29', '1801', '2.5'):
            with self.subTest(value=value), patch.dict(os.environ, {'SI_TRADER_OLLAMA_TIMEOUT_SECONDS': value}, clear=True):
                with self.assertRaisesRegex(ValueError, 'SI_TRADER_OLLAMA_TIMEOUT_SECONDS'):
                    ai.ollama_timeout()

    def test_actual_transport_uses_local_limit_and_discovery_stays_short(self):
        with patch.dict(os.environ, {'SI_TRADER_OLLAMA_TIMEOUT_SECONDS': '900'}, clear=True), patch.object(ai.http.client, 'HTTPConnection') as client:
            client.return_value.getresponse.return_value.status = 200
            client.return_value.getresponse.return_value.read.return_value = b'{"models":[]}'
            ai.ollama('/api/chat', {'model': 'fixture'})
            client.assert_called_with('127.0.0.1', 11434, timeout=900)
            ai.ollama('/api/tags')
            client.assert_called_with('127.0.0.1', 11434, timeout=10)

    def test_cloud_dispatch_does_not_use_local_override(self):
        with patch.dict(os.environ, {'SI_TRADER_OLLAMA_TIMEOUT_SECONDS': 'invalid'}, clear=True), patch.object(ai, 'chat', return_value={'message': {'content': 'OK'}}) as cloud:
            payload = {'model': 'profile:fixture'}
            self.assertEqual(ai.ollama('/api/chat', payload)['message']['content'], 'OK')
            cloud.assert_called_once_with('fixture', payload)
