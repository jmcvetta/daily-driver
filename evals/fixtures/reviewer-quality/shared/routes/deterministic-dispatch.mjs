import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const PROVIDER = 'local-review-dispatch';
const MODEL = 'scripted';
const TASK_ID = 'dispatch-reviewer';
const WAIT_PREFIX = 'wait-for-reviewer-';
const MAX_WAITS = 30;

const textOf = message => message.content
  .filter(part => part.type === 'text').map(part => part.text).join('\n');
const toolCall = (id, name, args) => ({ type: 'toolCall', id, name, arguments: args });

/** Issue one native reviewer task and return that child's output, never a parent verdict. */
export function reviewerStep(messages, readFixture) {
  const calls = messages.filter(message => message.role === 'assistant')
    .flatMap(message => message.content.filter(part => part.type === 'toolCall'));
  if (calls.length === 0) {
    const files = ['.review-brief', '.review-diff', '.review-current-diff'];
    return toolCall(TASK_ID, 'task', {
      context: 'Local reviewer-quality evaluation. Review only the supplied fixture; do not publish.',
      tasks: [{
        name: 'BoundaryReviewer', agent: 'reviewer',
        task: [
          'Review only this local diff. Do not edit files, run checks, publish, or dispatch.',
          'Invoke daily_driver_get_session through Bash (read --help first).',
          'Return exactly one JSON object with reviewer_reported_identity (model ID or "unreported"),',
          'verdict ("clear" or "defects"), and findings (objects with location, trigger, impact, and severity).',
          ...files.map(file => `${file}:\n${readFixture(file)}`),
        ].join('\n\n'),
      }],
    });
  }
  if (calls[0].id !== TASK_ID || calls.slice(1).some((call, i) => call.id !== `${WAIT_PREFIX}${i + 1}`)) {
    throw new Error('Unexpected deterministic reviewer dispatch history');
  }
  const lastCall = calls.at(-1);
  const result = messages.findLast(message => message.role === 'toolResult' && message.toolCallId === lastCall.id);
  if (!result) throw new Error(`Missing native tool result for ${lastCall.name}`);
  const text = textOf(result);
  if (result.isError) throw new Error(`Native ${lastCall.name} failed: ${text}`);
  if (lastCall.name === 'wait') {
    const reviews = [...text.matchAll(/<task-result\b([^>]*)>[\s\S]*?<output>([\s\S]*?)<\/output>[\s\S]*?<\/task-result>/g)];
    if (reviews.length > 0) {
      const [[, attributes, output]] = reviews;
      if (reviews.length !== 1 || !/\bagent="reviewer"/.test(attributes) || !/\bstatus="completed"/.test(attributes)) {
        throw new Error(`Reviewer did not complete: ${text}`);
      }
      if (!output.trim()) throw new Error('Reviewer returned no output');
      return { type: 'text', text: output.trim() };
    }
    if (!text.includes('Still Running (1)')) throw new Error(`Reviewer delivery unavailable: ${text}`);
  }
  if (calls.length > MAX_WAITS) throw new Error('Reviewer wait limit reached');
  return toolCall(`${WAIT_PREFIX}${calls.length}`, 'wait', {});
}

/** Register a local parent transport; reviewer calls still use their configured provider. */
export default async function deterministicDispatch(pi) {
  const { AssistantMessageEventStream } = await import('@oh-my-pi/pi-ai');
  let cwd;
  pi.on('session_start', (_event, ctx) => { cwd = ctx.cwd; });
  pi.on('before_agent_start', (_event, ctx) => {
    if (ctx.model?.provider === PROVIDER) pi.setSessionName('Deterministic reviewer boundary');
  });
  pi.registerProvider(PROVIDER, {
    baseUrl: 'http://127.0.0.1:1', apiKey: 'local-script', api: 'openai-completions',
    models: [{ id: MODEL, name: 'Deterministic reviewer dispatch', reasoning: false,
      input: ['text'], contextWindow: 65536, maxTokens: 8192,
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } }],
    stream(model, context) {
      const stream = new AssistantMessageEventStream();
      queueMicrotask(() => {
        const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
        const message = { role: 'assistant', api: model.api, provider: model.provider, model: model.id,
          content: [], usage: { ...cost, totalTokens: 0, cost }, stopReason: 'stop', timestamp: Date.now() };
        try {
          const block = reviewerStep(context.messages, file => readFileSync(join(cwd, file), 'utf8'));
          stream.push({ type: 'start', partial: message });
          message.content = [block];
          if (block.type === 'toolCall') {
            message.stopReason = 'toolUse';
            stream.push({ type: 'toolcall_end', contentIndex: 0, toolCall: block, partial: message });
          } else {
            stream.push({ type: 'text_end', contentIndex: 0, content: block.text, partial: message });
          }
          stream.push({ type: 'done', reason: message.stopReason, message });
        } catch (error) {
          message.stopReason = 'error';
          message.errorMessage = String(error);
          stream.push({ type: 'error', reason: 'error', error: message });
        }
      });
      return stream;
    },
  });
}
