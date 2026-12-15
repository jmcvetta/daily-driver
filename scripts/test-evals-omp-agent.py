"""Exercise ordinary Omp subject completion and timeout behavior with synthetic RPC frames."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals/coder-eval-omp/src"))

from coder_eval.errors import TurnTimeoutError
from coder_eval_omp.agent import OmpAgent, OmpAgentConfig


class SubjectLimitsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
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
        self.stream({"type": "turn_start", "turnId": "1"}, {"type": "turn_start", "turnId": "2"},
                    {"type": "message_end", "message": {"role": "assistant",
                     "usage": {"input": 2, "output": 1, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 3}}},
                    {"type": "turn_start", "turnId": "3"})
        result = await self.agent.communicate("fixture", timeout=2, max_turns=2)
        self.assertTrue(result.max_turns_exhausted)
        self.assertEqual(self.evidence()[-1]["exit_reason"], "max_turns")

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


if __name__ == "__main__":
    unittest.main()
