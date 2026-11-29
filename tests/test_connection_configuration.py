"""Reject mismatched connection metadata without transmitting stored keys."""
from contextlib import ExitStack
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError, HTTPError
from cryptography.fernet import Fernet
from nifty100_weekly.nifty100_adapter import llm_connections as llm
from nifty100_weekly.nifty100_adapter.ai_strategy import installed_models


class ConnectionConfiguration(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        folder=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ,{'SI_TRADER_LLM_HOME':folder,'SI_TRADER_ENCRYPTION_KEY':Fernet.generate_key().decode()}))
        self.payload={'provider':'nvidia','label':'Fixture','model':'z-ai/glm-5.3-flash','endpoint':llm.PROVIDERS['nvidia'][1],'apiKey':'fixture-key'}

    def test_provider_mismatch_and_generic_model_name_are_rejected(self):
        for update in ({'provider':'openai'},{'model':'nvidia'}):
            with self.subTest(update=update),self.assertRaises(ValueError):
                llm.save_profile({**self.payload,**update})
        self.assertEqual(llm.profiles(),[])

    def test_existing_bad_profiles_are_visible_but_not_tested_or_selected(self):
        identifier='a'*32
        with llm.connection() as conn:
            conn.execute('INSERT INTO profiles VALUES (?,?,?,?,?,?)',(identifier,'openai','Legacy','nvidia',self.payload['endpoint'],llm.protect(b'fixture-key')))
        metadata=llm.profiles()[0]
        self.assertTrue(metadata['hasKey']);self.assertTrue(metadata['configurationError'])
        self.assertNotIn('fixture-key',json.dumps(metadata))
        with patch('nifty100_weekly.nifty100_adapter.ai_strategy.ollama',return_value={'models':[]}):
            self.assertEqual(installed_models(),[])
        with patch.object(llm,'build_opener') as network,self.assertRaisesRegex(ValueError,'Edit this saved connection'):
            llm.chat(identifier,{'messages':[]})
        network.assert_not_called()

    def test_saved_encrypted_key_is_used_only_for_the_same_provider_and_endpoint(self):
        identifier=llm.save_profile(self.payload)['id']
        with patch.object(llm,'build_opener') as network:
            network.return_value.open.return_value.__enter__.return_value.read.return_value=b'{"data":[{"id":"z-ai/glm-5.3-flash"}]}'
            self.assertEqual(llm.provider_models({'provider':'nvidia','id':identifier})['models'],['z-ai/glm-5.3-flash'])
            self.assertEqual(network.return_value.open.call_args.args[0].get_header('Authorization'),'Bearer fixture-key')
            network.reset_mock()
            with self.assertRaises(ValueError):
                llm.provider_models({'provider':'openai','id':identifier})
            network.assert_not_called()

    def test_missing_key_and_model_list_outages_are_distinguished(self):
        with patch.object(llm,'build_opener') as network:
            with self.assertRaisesRegex(ValueError,'API key'):
                llm.provider_models({'provider':'nvidia'})
            network.assert_not_called()
        for error,status in ((TimeoutError(),504),(URLError(TimeoutError()),504),(HTTPError('https://fixture',503,'Busy',{},None),502)):
            with self.subTest(status=status),patch.object(llm,'build_opener') as network:
                network.return_value.open.side_effect=error
                with self.assertRaises(llm.ProviderUnavailable) as caught:
                    llm.provider_models({'provider':'nvidia','apiKey':'fixture-key'})
                self.assertEqual(caught.exception.status,status)
