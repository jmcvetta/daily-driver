import assert from 'node:assert/strict';
import test from 'node:test';
import { reviewerStep } from '../evals/fixtures/reviewer-quality/shared/routes/deterministic-dispatch.mjs';

const fixture = file => `fixture for ${file}`;
const assistant = call => ({ role: 'assistant', content: [call] });
const result = (call, text, isError = false) => ({ role: 'toolResult', toolCallId: call.id,
  content: [{ type: 'text', text }], isError });
const delivery = (output, status = 'completed') => `<task-result id="BoundaryReviewer" agent="reviewer" status="${status}"><output>${output}</output></task-result>`;

function launchHistory() {
  const task = reviewerStep([], fixture);
  return [assistant(task), result(task, 'Spawned agent `BoundaryReviewer`.')];
}

test('one reviewer receives all three fixture inputs and its output is relayed unchanged', () => {
  const history = launchHistory();
  const [task] = history[0].content;
  assert.equal(task.name, 'task');
  assert.deepEqual(task.arguments.tasks.map(entry => entry.agent), ['reviewer']);
  for (const file of ['.review-brief', '.review-diff', '.review-current-diff']) {
    assert.ok(task.arguments.tasks[0].task.includes(fixture(file)));
  }
  const wait = reviewerStep(history);
  assert.equal(wait.name, 'wait');
  history.push(assistant(wait), result(wait, '## Still Running (1)'));
  const next = reviewerStep(history);
  assert.equal(next.name, 'wait');
  const output = '{ "verdict": "defects", "findings": [] }';
  history.push(assistant(next), result(next, delivery(output)));
  assert.deepEqual(reviewerStep(history), { type: 'text', text: output });
});

test('dispatch failure and missing or ambiguous delivery never produce a verdict', () => {
  const history = launchHistory();
  const [task] = history[0].content;
  assert.throws(() => reviewerStep([history[0], result(task, 'dispatch denied', true)]), /dispatch denied/);
  const wait = reviewerStep(history);
  for (const text of ['No jobs', delivery('provider declined', 'failed'), delivery('{}') + delivery('{}')]) {
    assert.throws(() => reviewerStep([...history, assistant(wait), result(wait, text)]), /delivery unavailable|did not complete/);
  }
});
