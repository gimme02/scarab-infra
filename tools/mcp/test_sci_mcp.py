#!/usr/bin/env python3
"""Focused tests for the dependency-free sci MCP wrapper."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).with_name("sci_mcp.py")
SPEC = importlib.util.spec_from_file_location("sci_mcp", MODULE_PATH)
sci_mcp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sci_mcp)


class SciMcpTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tempdir.name)
        (self.repo / "json").mkdir()
        (self.repo / "json" / "experiment.json").write_text("{}\n", encoding="utf-8")
        (self.repo / "sci").write_text("#!/bin/sh\n", encoding="utf-8")
        self.old_repo = sci_mcp.REPO
        self.old_sci = sci_mcp.SCI
        sci_mcp.REPO = self.repo
        sci_mcp.SCI = self.repo / "sci"

    def tearDown(self):
        sci_mcp.REPO = self.old_repo
        sci_mcp.SCI = self.old_sci
        self.tempdir.cleanup()

    def test_launch_tools_use_detached_schema(self):
        tools = {tool["name"]: tool for tool in sci_mcp.tool_defs()}
        for name in ("sci_sim", "sci_build_scarab", "sci_trace", "sci_prepare_workload"):
            self.assertIn(name, tools)
            self.assertIn("detach", tools[name]["inputSchema"]["properties"])

    def test_sim_detaches_by_default_and_returns_pid_and_log(self):
        process = mock.Mock(pid=4321)
        with mock.patch.object(sci_mcp.subprocess, "Popen", return_value=process) as popen:
            is_error, output = sci_mcp.run_tool(
                "sci_sim", {"descriptor": "experiment"}
            )

        self.assertFalse(is_error)
        self.assertIn("pid: 4321", output)
        self.assertIn(str(self.repo / "logs"), output)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [str(self.repo / "sci"), "--sim", "experiment"])
        self.assertEqual(kwargs["cwd"], str(self.repo))
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.STDOUT)
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(len(list((self.repo / "logs").glob("*.log"))), 1)

    def test_detach_false_uses_synchronous_execution(self):
        completed = subprocess.CompletedProcess([], 0, stdout="finished\n", stderr="")
        with mock.patch.object(sci_mcp.subprocess, "run", return_value=completed) as run:
            is_error, output = sci_mcp.run_tool(
                "sci_build_scarab",
                {"descriptor": "experiment", "detach": False},
            )

        self.assertFalse(is_error)
        self.assertEqual(output, "finished\n")
        args, kwargs = run.call_args
        self.assertEqual(
            args[0],
            [str(self.repo / "sci"), "--build-scarab", "experiment"],
        )
        self.assertEqual(kwargs["cwd"], str(self.repo))

    def test_result_and_history_forward_arguments(self):
        completed = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr="")
        with mock.patch.object(sci_mcp.subprocess, "run", return_value=completed) as run:
            error, _ = sci_mcp.run_tool("sci_result", {
                "target": "2", "all": True, "top": 3,
                "ipc_type": "cumulative", "baseline": "candidate",
            })
            self.assertFalse(error)
            self.assertEqual(run.call_args.args[0], [
                str(self.repo / "sci"), "--result", "2", "--all", "--top", "3",
                "--ipc-type", "cumulative", "--baseline", "candidate",
            ])
            error, _ = sci_mcp.run_tool("sci_history", {"limit": 5})
            self.assertFalse(error)
            self.assertEqual(run.call_args.args[0][-2:], ["--history", "5"])

    def test_upstream_tools_and_force_flag_are_preserved(self):
        definitions = {tool["name"]: tool for tool in sci_mcp.tool_defs()}
        self.assertIn("sci_list_traces", definitions)
        self.assertIn("sci_fetch_traces", definitions)
        self.assertIn("force", definitions["sci_kill"]["inputSchema"]["properties"])
        completed = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr="")
        with mock.patch.object(sci_mcp.subprocess, "run", return_value=completed) as run:
            error, _ = sci_mcp.run_tool("sci_kill", {"descriptor": "experiment", "force": True})
            self.assertFalse(error)
            self.assertEqual(run.call_args.args[0][-1], "--force")

    def test_invalid_limits_never_launch(self):
        with mock.patch.object(sci_mcp.subprocess, "run") as run:
            for tool, arguments in [
                ("sci_history", {"limit": 0}),
                ("sci_history", {"limit": True}),
                ("sci_result", {"target": "0", "top": -1}),
            ]:
                error, _ = sci_mcp.run_tool(tool, arguments)
                self.assertTrue(error)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
