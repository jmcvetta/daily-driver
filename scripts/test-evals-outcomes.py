#!/usr/bin/env python3
"""Exercise recording, validation and selected-judge semantics without inference."""
import importlib.util
import json
import subprocess
import sys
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
            attempt = record.run_attempts(root, {'task_results': [row]})[0]
            self.assertEqual(attempt['measured_score'], 1)
            self.assertEqual(attempt['final_status'], 'SUCCESS')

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
            script = str(Path(__file__).with_name('evals-record.py'))
            output = root / 'output'
            result = subprocess.run([sys.executable, script, str(run), '--experiment', str(experiment),
                                     '--output', str(output)], capture_output=True, text=True, check=True)
            path = Path(result.stdout.strip())
            saved = json.loads(path.read_text())
            self.assertEqual(saved['attempts'][0]['coder_eval_status'], 'SUCCESS')
            self.assertEqual(saved['attempts'][0]['final_status'], 'ERROR')
            self.assertIsNone(saved['attempts'][0]['measured_score'])
            self.assertEqual(saved['attempts'][0]['raw_weighted_score'], 1)
            self.assertEqual(saved['cases'][0]['outcome'], 'error')
            self.assertEqual(saved['variants'][0]['per_replicate_scores'], {'case': [None]})
            subprocess.run([sys.executable, script, str(path), '--experiment', str(experiment), '--validate'],
                           check=True, capture_output=True, text=True)


if __name__ == '__main__':
    unittest.main()
