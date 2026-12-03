"""Upstream model failures must not masquerade as invalid user input."""
from unittest import TestCase
from unittest.mock import patch
from nifty100_weekly.nifty100_adapter import ai_strategy as ai
from nifty100_weekly.nifty100_adapter.llm_connections import ProviderUnavailable


class OllamaErrors(TestCase):
    def test_memory_failure_is_actionable_upstream_error_without_raw_diagnostics(self):
        with patch.object(ai.http.client,'HTTPConnection') as client:
            response=client.return_value.getresponse.return_value
            response.status=500
            response.read.return_value=b'{"error":"failed to allocate buffer; private diagnostic"}'
            with self.assertRaises(ProviderUnavailable) as failure:
                ai.ollama('/api/chat',{'model':'large-model'})
        self.assertEqual(failure.exception.status,502)
        self.assertIn('memory allocation failed',str(failure.exception))
        self.assertNotIn('private diagnostic',str(failure.exception))
        client.return_value.close.assert_called_once()

    def test_missing_model_remains_invalid_selection_and_busy_server_is_upstream(self):
        with patch.object(ai.http.client,'HTTPConnection') as client:
            response=client.return_value.getresponse.return_value
            for status in (429,500,503):
                response.status=status;response.read.return_value=b'busy'
                with self.subTest(status=status),self.assertRaises(ProviderUnavailable):
                    ai.ollama('/api/chat',{'model':'fixture'})
            response.status=404
            with self.assertRaises(ValueError) as failure:
                ai.ollama('/api/chat',{'model':'missing'})
            self.assertNotIsInstance(failure.exception,ProviderUnavailable)
