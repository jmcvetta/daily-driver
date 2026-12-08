#!/usr/bin/env python3
"""Exercise v2 recording and selected-judge semantics without inference."""
import importlib.util
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


record = load('evals_record', 'evals-record.py')
judge = load('evals_judge_v2', 'evals-judge.py')
render = load('evals_render_results', 'evals-render-results.py')


class OutcomesTest(unittest.TestCase):
    def test_diagnostic_error_does_not_erase_completion(self):
        task = {'success_criteria': [{'type': 'agent_judge', 'weight': 1}, {'type': 'agent_judge', 'weight': 0}]}
        judged = {'criteria': [
            {'section': 'success_criteria', 'index': 0, 'status': 'judged', 'score': 1},
            {'section': 'success_criteria', 'index': 1, 'status': 'error'},
        ]}
        result = judge.recompute_weighted(task, {}, judged)
        self.assertIsNone(result['weighted_score'])
        self.assertEqual(result['completion_weighted_score'], 1)
        self.assertEqual(result['completion_evaluation_status'], 'evaluated')
        judged['criteria'][0]['status'] = 'error'
        self.assertIsNone(judge.recompute_weighted(task, {}, judged)['completion_weighted_score'])

    def test_selected_judge_scores_zero_weight_handoff(self):
        selected = judge.Judge('judge', 'omp', 'provider/model', 'validated', {}, None)
        task = {'success_criteria': [
            {'type': 'agent_judge', 'description': 'Completion', 'weight': 1},
            {'type': 'agent_judge', 'description': 'Handoff: report', 'weight': 0},
        ]}
        def runner(*args):
            return judge.RouteResult('{"score":0.2,"rationale":"incomplete report"}', 'model', 'provider')
        judged = judge.judge_replicate(selected, task, {'turns': [{'agent_output': 'answer'}]}, runner)
        self.assertEqual([criterion['score'] for criterion in judged['criteria']], [0.2, 0.2])
        self.assertEqual(judged['criteria'][1]['description'], 'Handoff: report')

    def test_handoff_uses_reserved_prefix_and_preserves_diagnostic_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'task.yaml').write_text('task_id: task\nsuccess_criteria:\n- type: agent_judge\n  weight: 1\n')
            identity = {'variant_id': 'bare', 'task_id': 'task', 'replicate_index': 0}
            path = root / 'metadata.json'
            path.write_text(json.dumps({'attempts': [{**identity, 'limit_cause': None}]}))
            sidecar = {'completion_evaluation_status': 'evaluated', 'completion_weighted_score': 1,
                       'criteria': [
                           {'section': 'success_criteria', 'weight': 0, 'description': 'Other: handoff mentioned',
                            'status': 'judged', 'score': 1},
                           {'section': 'success_criteria', 'weight': 0, 'description': 'Handoff: report',
                            'status': 'error', 'error': {'kind': 'transport'}},
                       ]}
            attempt = {**identity, 'artifact_present': True, 'max_turns_exhausted': False,
                       'raw_weighted_score': 1}
            result = {'attempts': [attempt], 'cases': [dict(identity)],
                      'variants': [{'variant_id': 'bare', 'per_replicate_scores': {'task': [1]}}]}
            record.apply_v2(result, {'task_results': [{**identity, 'status': 'SUCCESS'}]},
                            {('bare', 'task', 0): sidecar}, path, root)
            self.assertEqual(attempt['completion'], 'succeeded')
            self.assertEqual(attempt['measured_score'], 1)
            self.assertEqual(attempt['handoff']['status'], 'unavailable')
            self.assertEqual(attempt['handoff']['criterion'], 'Handoff: report')
            sidecar['criteria'][1].update({'status': 'judged', 'score': 0.1})
            record.apply_v2(result, {'task_results': [{**identity, 'status': 'SUCCESS'}]},
                            {('bare', 'task', 0): sidecar}, path, root)
            self.assertEqual((attempt['completion'], attempt['measured_score']), ('succeeded', 1))
            self.assertEqual((result['cases'][0]['handoff']['status'], result['cases'][0]['handoff']['score']), ('fail', 0.1))
            sidecar['completion_evaluation_status'] = 'error'
            sidecar['completion_weighted_score'] = None
            record.apply_v2(result, {'task_results': [{**identity, 'status': 'SUCCESS'}]},
                            {('bare', 'task', 0): sidecar}, path, root)
            self.assertEqual((result['cases'][0]['outcome'], result['cases'][0]['incomplete_reason']), ('incomplete', 'judge_error'))
            self.assertIsNone(attempt['measured_score'])

    def test_many_turns_without_exhaustion_remain_completed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / 'bare' / 'case' / '00'
            artifact.mkdir(parents=True)
            (artifact / 'task.json').write_text(json.dumps({
                'weighted_score': 1, 'success_criteria_results': [{'score': 1}],
                'max_turns_exhausted': False, 'num_turns': 99,
            }))
            row = {'variant_id': 'bare', 'task_id': 'case', 'replicate_index': 0,
                   'status': 'SUCCESS', 'weighted_score': 1}
            attempt = record.run_attempts(root, {'task_results': [row]}, root, v2=True)[0]
            self.assertEqual(attempt['measured_score'], 1)
            self.assertEqual(attempt['final_status'], 'SUCCESS')
            self.assertEqual(attempt['subject_evidence']['num_turns'], 99)

    def test_record_and_validate_synthetic_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / 'run'
            artifact = run / 'bare' / 'case' / '00'
            artifact.mkdir(parents=True)
            (artifact / 'task.json').write_text(json.dumps({
                'weighted_score': 1, 'success_criteria_results': [{'score': 1}],
                'max_turns_exhausted': True, 'num_turns': 100,
            }))
            row = {'variant_id': 'bare', 'task_id': 'case', 'replicate_index': 0,
                   'status': 'SUCCESS', 'weighted_score': 1, 'duration': 2,
                   'agent_config': {'type': 'omp', 'model': 'openai-codex/gpt-6.1-sol'}}
            (run / 'run.json').write_text(json.dumps({
                'run_id': 'synthetic', 'start_time': '2026-01-01T00:00:00Z',
                'end_time': '2026-01-01T00:00:02Z', 'task_results': [row],
            }))
            (run / 'experiment.json').write_text(json.dumps({
                'experiment_id': 'synthetic', 'variant_ids': ['bare'],
                'per_replicate_scores': {'bare': {'case': [1]}},
            }))
            experiment = root / 'experiment.yaml'
            experiment.write_text('experiment_id: synthetic\nvariants:\n- variant_id: bare\n  agent:\n    model: openai-codex/gpt-6.1-sol\n')
            tasks = root / 'tasks'
            tasks.mkdir()
            (tasks / 'case.yaml').write_text('task_id: case\nsuccess_criteria: []\n')
            metadata = root / 'metadata.json'
            metadata.write_text(json.dumps({'attempts': [{'variant_id': 'bare', 'task_id': 'case',
                                                          'replicate_index': 0, 'limit_cause': None}]}))
            script = str(Path(__file__).with_name('evals-record.py'))
            output = root / 'output'
            result = subprocess.run([sys.executable, script, str(run), '--experiment', str(experiment),
                                     '--attempt-metadata', str(metadata), '--tasks-dir', str(tasks),
                                     '--output', str(output)], capture_output=True, text=True, check=True)
            path = Path(result.stdout.strip())
            saved = json.loads(path.read_text())
            self.assertEqual(saved['cases'][0]['incomplete_reason'], 'turn_limit')
            self.assertIsNone(saved['attempts'][0]['measured_score'])
            self.assertEqual(saved['attempts'][0]['raw_weighted_score'], 1)
            self.assertEqual(saved['attempts'][0]['subject_evidence']['num_turns'], 100)
            subprocess.run([sys.executable, script, str(path), '--experiment', str(experiment), '--validate'],
                           check=True, capture_output=True, text=True)

    def test_outcomes_and_denominators(self):
        scenarios = [
            ('pass', 'SUCCESS', None, '', 1, 'succeeded', None),
            ('fail', 'FAILURE', None, '', 0, 'failed', None),
            ('contact', 'SUCCESS', None, '', 1, 'failed', None),
            ('contact_limit', 'SUCCESS', 'turn_limit', '', 1, 'incomplete', 'turn_limit'),
            ('turns', 'SUCCESS', 'turn_limit', '', 1, 'incomplete', 'turn_limit'),
            ('subject', 'TIMEOUT', 'subject_elapsed_limit', '', 1, 'incomplete', 'subject_elapsed_limit'),
            ('watchdog', 'TIMEOUT', 'whole_task_watchdog', '', 1, 'incomplete', 'whole_task_watchdog'),
            ('refusal', 'ERROR', None, 'provider refusal', None, 'incomplete', 'provider_refusal'),
            ('quota', 'ERROR', None, 'quota exceeded', None, 'incomplete', 'quota_interruption'),
            ('interrupt', 'ERROR', None, 'process interrupted', None, 'incomplete', 'harness_interruption'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempts, cases, raw, metadata, scores = [], [], [], [], {}
            for task_id, status, limit, error, score, outcome, reason in scenarios:
                (root / f'{task_id}.yaml').write_text(f'task_id: {task_id}\nsuccess_criteria: []\n')
                identity = {'variant_id': 'bare', 'task_id': task_id, 'replicate_index': 0}
                attempts.append({**identity, 'artifact_present': True, 'max_turns_exhausted': False, 'raw_weighted_score': score})
                if task_id.startswith('contact'):
                    attempts[-1]['answer_key_contact'] = ['reference accessed']
                cases.append(dict(identity))
                raw.append({**identity, 'status': status, 'error': error})
                metadata.append({**identity, 'limit_cause': limit})
                scores[task_id] = [score]
            path = root / 'metadata.json'
            path.write_text(json.dumps({'attempts': metadata}))
            result = {'attempts': attempts, 'cases': cases, 'variants': [{'variant_id': 'bare', 'per_replicate_scores': scores}]}
            record.apply_v2(result, {'task_results': raw}, {}, path, root)
            for attempt, case, scenario in zip(attempts, cases, scenarios):
                self.assertEqual((attempt['completion'], attempt['incomplete_reason']), scenario[-2:])
                self.assertEqual(case['outcome'], scenario[-2])
                if scenario[-2] == 'incomplete':
                    self.assertIsNone(attempt['measured_score'])
                    self.assertIsNone(scores[scenario[0]][0])
                elif scenario[0] == 'contact':
                    self.assertEqual(attempt['measured_score'], 0)
                    self.assertEqual(scores['contact'][0], 0)
            result.update({'client': {}, 'started_at': '', 'completed_at': ''})
            self.assertIn('1/3 (7 incomplete)', render.render_row(result))

    def test_comment_handles_missing_elapsed(self):
        case = {'source': 'owner/repo#1', 'model_requested': 'model', 'variant_id': 'bare',
                'outcome': 'succeeded', 'elapsed_seconds': None}
        result = {'cases': [case], 'run_id': 'run', 'started_at': '2026-01-01'}
        self.assertIn('| unreported |', record.render_comment(result, 'owner/repo#1', 'record.json'))
        result['cases'].append({**case, 'elapsed_seconds': 120})
        self.assertIn('| 2 min median |', record.render_comment(result, 'owner/repo#1', 'record.json'))


if __name__ == '__main__':
    unittest.main()
