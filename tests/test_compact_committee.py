"""Compact transport must preserve every observation and risk unknown."""
import copy
import json
from unittest import TestCase
from unittest.mock import patch

from tests.test_committee_evidence import fixture, fixture_agent
from nifty100_weekly.nifty100_adapter import research_committee as committee
from nifty100_weekly.nifty100_adapter import strategy_builder as builder


class CompactCommittee(TestCase):
    def inputs(self):
        frame, evidence, records = fixture()
        _, details, _, catalogue = committee.shortlist_context(frame, evidence, records, ['HELD'])
        return {'catalogue': catalogue, 'full_data_ready': False,
                'candidates': list(details.values()), 'stocks': list(details.values()),
                'source_evidence': committee.evidence_bundle(details, records, evidence['market'])}

    def test_roundtrip_all_evidence_missing_sets_and_48_parameters(self):
        original = self.inputs()
        before = copy.deepcopy(original)
        compact = builder.compact_committee_evidence(original)
        self.assertEqual(original, before)
        self.assertEqual(len(compact['catalogue']), 48)
        self.assertFalse(compact['full_data_ready'])
        self.assertEqual(set(compact['source_evidence']), set(original['source_evidence']))
        for ref, (value, provenance) in compact['source_evidence'].items():
            parts = ref.split(':', 2)
            restored = {'symbol': parts[1], 'parameter': parts[2] if parts[0] == 'E' else 'market_snapshot',
                        'value': value, **compact['source_provenance'][provenance]}
            self.assertEqual(restored, original['source_evidence'][ref])
        for field in ('candidates', 'stocks'):
            for row, expected in zip(compact[field], original[field]):
                restored = dict(row)
                for key in ('missing_parameter_keys', 'missing_risk_keys'):
                    restored[key] = compact['missing_sets'][row[key]]
                self.assertEqual(restored, expected)
        self.assertLess(len(json.dumps(compact)), len(json.dumps(original)) * .8)

    def test_transport_keeps_schema_ids_and_uses_smaller_context(self):
        inputs = self.inputs()
        schema = {'type': 'object', 'properties': {'evidence_refs': {'enum': list(inputs['source_evidence'])}}}
        with patch.object(builder, 'ollama', return_value={'message': {'content': '{"candidates":[]}'}}) as transport:
            result = builder.agent('fixture', 'Research only.', inputs, schema,
                                   context_window=32768, max_output=1200, compact_evidence=True)
        self.assertEqual(result, {'candidates': []})
        payload = transport.call_args.args[1]
        self.assertEqual(payload['format'], schema)
        self.assertLess(payload['options']['num_ctx'], 32768)
        self.assertEqual(payload['options']['num_predict'], 1200)
        self.assertEqual(len(json.loads(payload['messages'][1]['content'])['catalogue']), 48)
        self.assertIn('never P/M IDs', payload['messages'][0]['content'])

    def test_large_bundle_is_not_silently_truncated_to_small_context(self):
        inputs = self.inputs()
        inputs['objective'] = 'x' * 80000
        with patch.object(builder, 'ollama', return_value={'message': {'content': '{}'}}) as transport:
            builder.agent('fixture', 'Research only.', inputs, {}, context_window=32768,
                          compact_evidence=True)
        payload = transport.call_args.args[1]
        self.assertEqual(payload['options']['num_ctx'], 32768)
        self.assertEqual(json.loads(payload['messages'][1]['content'])['objective'], inputs['objective'])

    def test_three_roles_validate_original_citations_after_compact_transport(self):
        def respond(path, payload):
            inputs = json.loads(payload['messages'][1]['content'])
            self.assertEqual(len(inputs['catalogue']), 48)
            self.assertIn('source_provenance', inputs)
            result = fixture_agent(payload['model'], payload['messages'][0]['content'], inputs, payload['format'])
            return {'message': {'content': json.dumps(result)}}
        with patch.object(builder, 'ollama', side_effect=respond) as transport:
            result = committee.review_agents(*fixture(), 'fixture', 'Research', ['HELD'])
        self.assertEqual(transport.call_count, 3)
        self.assertEqual(result['agentRunStatus'], 'completed')
        self.assertEqual(result['evidenceAudit']['parametersEvaluated'], 48)
        self.assertEqual(len(result['evidenceAudit']['agents']), 3)
        self.assertEqual([row['symbol'] for row in result['researchPriorities']], ['AAA'])
        self.assertFalse(result['tradeEligible'])
