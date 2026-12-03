"""Transport contracts for every adapter; this is not live provider verification."""
import json
from unittest import TestCase
from unittest.mock import patch
from nifty100_weekly.nifty100_adapter import llm_connections as llm


class ProviderMatrix(TestCase):
    def test_every_provider_serializes_auth_schema_and_parses_supported_response(self):
        for provider,(_,endpoint,protocol) in llm.PROVIDERS.items():
            with self.subTest(provider=provider),patch.object(llm,'connection') as db,\
                    patch.object(llm,'protect',return_value=b'fixture-secret'),\
                    patch.object(llm,'build_opener') as opener:
                endpoint=endpoint or 'https://provider.invalid/v1'
                db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value={
                    'provider':provider,'endpoint':endpoint,'secret':b'encrypted-fixture','model':'fixture-model'}
                response=({'content':[{'type':'text','text':'{"ok":true}'}]} if protocol=='anthropic'
                    else {'choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}]})
                opener.return_value.open.return_value.__enter__.return_value.read.return_value=json.dumps(response).encode()
                result=llm.chat('fixture',{'messages':[{'role':'system','content':'Fixture instructions'},
                    {'role':'user','content':'Synthetic test only'}],'format':{'type':'object'},
                    'options':{'num_predict':256}})
                self.assertEqual(json.loads(result['message']['content']),{'ok':True})
                request=opener.return_value.open.call_args.args[0];body=json.loads(request.data)
                self.assertEqual(body['model'],'fixture-model')
                self.assertNotIn('encrypted-fixture',request.data.decode())
                if protocol=='anthropic':
                    self.assertEqual(request.full_url,endpoint+'/messages')
                    self.assertEqual(request.get_header('X-api-key'),'fixture-secret')
                    self.assertIn('JSON',body['system'])
                else:
                    self.assertEqual(request.full_url,endpoint+'/chat/completions')
                    self.assertEqual(request.get_header('Authorization'),'Bearer fixture-secret')
                    self.assertIn('JSON',body['messages'][0]['content'])
                if provider=='openai':
                    self.assertEqual(body['max_completion_tokens'],256)
                    self.assertNotIn('max_tokens',body)
