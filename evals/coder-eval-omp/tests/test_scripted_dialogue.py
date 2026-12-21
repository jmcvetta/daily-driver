"""Offline checks for the Omp adapter's scripted-user conversation."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError

from coder_eval.errors import AgentCrashError, TurnTimeoutError
from coder_eval_omp.agent import (
    OmpAgent,
    OmpAgentConfig,
    SCRIPTED_DIALOGUE_FILENAME,
    SCRIPTED_DIALOGUE_INPUT_FILENAME,
)


class FakeAgent(OmpAgent):
    def __init__(self, directory, followups, *, incomplete=False, multiple_messages=False):
        super().__init__(OmpAgentConfig(type="omp", scripted_user_followups=followups))
        self.working_directory = str(directory)
        self._process = SimpleNamespace(stdout=self)
        self.sent = []
        self.frames = asyncio.Queue()
        self.incomplete = incomplete
        self.multiple_messages = multiple_messages
        self.prior_evidence = []
        self.nonterminal_seen = False
        self.terminal_seen = False

    async def _send(self, command):
        if command["type"] != "prompt":
            return
        if self.sent:
            assert self.terminal_seen, "follow-up sent before terminal agent_end"
            evidence = json.loads((Path(self.working_directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())
            self.prior_evidence.append(evidence["attempts"][-1]["messages"][:])
        self.sent.append(command["message"])
        index = len(self.sent)
        text = f"response {index}\nexact text"
        message = {"role": "assistant", "content": [{"type": "text", "text": text}],
                   "responseId": f"response-{index}", "usage": {"input": 3, "output": 2, "cacheRead": 0, "cacheWrite": 0}}
        frames = [
            {"type": "turn_start", "turnId": str(index)},
            {"type": "message_end", "message": message},
            {"type": "turn_end", "turnId": str(index)},
            {"type": "agent_end", "isTerminal": False},
        ]
        if self.multiple_messages and index == 1:
            frames.extend([
                {"type": "turn_start", "turnId": "additional"},
                {"type": "message_end", "message": {
                    "role": "assistant", "content": "second message", "responseId": "additional",
                    "usage": {"input": 3, "output": 2, "cacheRead": 0, "cacheWrite": 0},
                }},
                {"type": "turn_end", "turnId": "additional"},
            ])
        if not self.incomplete:
            frames.append({"type": "agent_end", "isTerminal": True, "messages": [message]})
        for frame in frames:
            await self.frames.put((json.dumps(frame) + "\n").encode())
        if self.incomplete:
            await self.frames.put(b"")
        self.terminal_seen = False

    async def readline(self):
        line = await self.frames.get()
        if line:
            frame = json.loads(line)
            if frame["type"] == "agent_end":
                if frame["isTerminal"]:
                    self.terminal_seen = True
                else:
                    self.nonterminal_seen = True
                    assert len(self.sent) == 1 or self.prior_evidence
        return line


class ScriptedDialogueTests(unittest.IsolatedAsyncioTestCase):
    async def test_order_and_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval", "next"])
            events = []
            record = await agent.communicate("initial", stream_callback=SimpleNamespace(on_event=events.append), timeout=5)
            self.assertEqual(agent.sent, ["initial", "approval", "next"])
            expected = [
                {"role": "user", "content": "initial"},
                {"role": "assistant", "content": "response 1\nexact text"},
                {"role": "user", "content": "approval"},
                {"role": "assistant", "content": "response 2\nexact text"},
                {"role": "user", "content": "next"},
                {"role": "assistant", "content": "response 3\nexact text"},
            ]
            self.assertEqual(agent.prior_evidence, [expected[:2], expected[:4]])
            artifact = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())
            self.assertEqual(artifact["version"], 1)
            self.assertTrue(artifact["attempts"][0]["complete"])
            self.assertEqual(artifact["attempts"][0]["messages"], expected)
            self.assertTrue(agent.nonterminal_seen)
            self.assertIn("[RESULT - SUCCESS] response 3", record.agent_output)
            starts = [event for event in events if event.__class__.__name__ == "AgentStartEvent"]
            ends = [event for event in events if event.__class__.__name__ == "AgentEndEvent"]
            self.assertEqual(len(starts), 1)
            self.assertEqual(starts[0].prompt, "initial")
            self.assertEqual(len(ends), 1)
            self.assertIn("response 3", ends[0].agent_output)
            self.assertEqual(ends[0].usage.input_tokens, 9)
            self.assertEqual(ends[0].usage.output_tokens, 6)

    async def test_sandbox_input_file_sends_sequential_followup(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / SCRIPTED_DIALOGUE_INPUT_FILENAME
            input_path.write_text(json.dumps({"version": 1, "followups": ["approval"]}))
            agent = FakeAgent(directory, [])
            await agent.communicate("initial", timeout=5)
            self.assertEqual(agent.sent, ["initial", "approval"])
            dialogue = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())
            self.assertTrue(dialogue["attempts"][0]["complete"])
            self.assertEqual([message["role"] for message in dialogue["attempts"][0]["messages"]],
                             ["user", "assistant", "user", "assistant"])

    async def test_multiple_assistant_messages_remain_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval"], multiple_messages=True)
            await agent.communicate("initial", timeout=5)
            messages = agent.prior_evidence[0]
            self.assertEqual([item["content"] for item in messages],
                             ["initial", "response 1\nexact text", "second message"])

    async def test_incomplete_does_not_send_followup(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval"], incomplete=True)
            with self.assertRaises(AgentCrashError):
                await agent.communicate("initial", timeout=5)
            self.assertEqual(agent.sent, ["initial"])
            attempt = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())["attempts"][0]
            self.assertFalse(attempt["complete"])
            self.assertEqual(attempt["messages"][-1], {"role": "assistant", "content": "response 1\nexact text"})

    async def test_stop_at_terminal_does_not_send_followup(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval"])
            await agent.communicate("initial", timeout=5, should_stop=lambda: agent.terminal_seen)
            self.assertEqual(agent.sent, ["initial"])
            attempt = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())["attempts"][0]
            self.assertFalse(attempt["complete"])
            self.assertEqual(attempt["messages"][-1]["content"], "response 1\nexact text")

    async def test_max_turns_does_not_send_followup(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval"])
            record = await agent.communicate("initial", timeout=5, max_turns=0)
            self.assertEqual(agent.sent, ["initial"])
            self.assertTrue(record.max_turns_exhausted)
            attempt = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())["attempts"][0]
            self.assertFalse(attempt["complete"])

    async def test_timeout_does_not_send_followup(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, ["approval"])
            with self.assertRaises(TurnTimeoutError):
                await agent.communicate("initial", timeout=0)
            self.assertEqual(agent.sent, ["initial"])
            attempt = json.loads((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).read_text())["attempts"][0]
            self.assertFalse(attempt["complete"])

    async def test_no_followups_has_no_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FakeAgent(directory, [])
            await agent.communicate("initial", timeout=5)
            self.assertEqual(agent.sent, ["initial"])
            self.assertFalse((Path(directory) / SCRIPTED_DIALOGUE_FILENAME).exists())

    def test_followup_bounds(self):
        for followups in ([""], ["x" * 16001], ["x"] * 9):
            with self.subTest(followups=followups), self.assertRaises(ValidationError):
                OmpAgentConfig(type="omp", scripted_user_followups=followups)


if __name__ == "__main__":
    unittest.main()
