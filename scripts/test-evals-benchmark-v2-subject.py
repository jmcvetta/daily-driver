"""Exercise v2 subject limits with synthetic RPC frames, never a model."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from coder_eval.errors import TurnTimeoutError
from coder_eval_omp.agent import OmpAgent, OmpAgentConfig


class SubjectLimitsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.env = patch.dict(os.environ, {"CODER_EVAL_BENCHMARK_V2": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.agent = OmpAgent(OmpAgentConfig(type="omp"), task_id="fixture")
        self.agent.working_directory = self.directory.name
        self.agent._send = AsyncMock()
        self.agent._abort_and_settle = AsyncMock()

    def stream(self, *frames):
        reader = asyncio.StreamReader()
        for frame in frames:
            reader.feed_data((json.dumps(frame) + "\n").encode())
        self.agent._process = SimpleNamespace(stdout=reader)

    def evidence(self):
        return json.loads((Path(self.directory.name) / "omp-protocol-observations.json").read_text())["omp_settlement_evidence"]["attempts"]

    async def test_turn_limit_stops_a_nonending_subject(self):
        self.stream({"type": "turn_start", "turnId": "1"}, {"type": "turn_start", "turnId": "2"})
        result = await self.agent.communicate("fixture", timeout=2, max_turns=2)
        self.assertTrue(result.max_turns_exhausted)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "max_turns")
        self.assertEqual(self.agent._v2_turn_starts, 2)

    async def test_elapsed_limit_has_distinct_timeout_evidence(self):
        self.stream({"type": "turn_start", "turnId": "1"})
        with self.assertRaises(TurnTimeoutError):
            await self.agent.communicate("fixture", timeout=0.05, max_turns=100)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "timeout")

    async def test_normal_multiple_turns_remain_gradable(self):
        self.stream({"type": "turn_start", "turnId": "1"}, {"type": "turn_end", "turnId": "1"},
                    {"type": "turn_start", "turnId": "2"}, {"type": "turn_end", "turnId": "2"},
                    {"type": "message_end", "message": {"role": "assistant",
                     "usage": {"input": 2, "output": 1, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 3}}},
                    {"type": "agent_end", "isTerminal": True})
        result = await self.agent.communicate("fixture", timeout=2, max_turns=3)
        self.assertFalse(result.max_turns_exhausted)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "completed")

    async def test_turn_budget_does_not_reset_on_next_communication(self):
        self.stream({"type": "turn_start", "turnId": "1"}, {"type": "turn_end", "turnId": "1"},
                    {"type": "agent_end", "isTerminal": True, "messages": [
                        {"role": "assistant", "usage": {"input": 2, "output": 1,
                         "cacheRead": 0, "cacheWrite": 0, "totalTokens": 3}}]})
        first = await self.agent.communicate("first", timeout=2, max_turns=2)
        self.assertFalse(first.max_turns_exhausted)
        self.stream({"type": "turn_start", "turnId": "2"})
        second = await self.agent.communicate("second", timeout=2, max_turns=2)
        self.assertTrue(second.max_turns_exhausted)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "max_turns")

    async def test_time_budget_does_not_reset_on_next_communication(self):
        self.agent._v2_subject_started_at = time.monotonic() - 1
        self.stream({"type": "turn_start", "turnId": "1"})
        with self.assertRaises(TurnTimeoutError):
            await self.agent.communicate("fixture", timeout=0.05, max_turns=100)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "timeout")


if __name__ == "__main__":
    unittest.main()
