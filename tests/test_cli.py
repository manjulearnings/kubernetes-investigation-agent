import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from k8s_agent.cli import build_parser, main
from k8s_agent.tools import PodLogFetchError


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.sample_dir = Path(__file__).resolve().parent.parent / "sample_logs"

    def test_parser_accepts_pod_name_and_kubectl_flags(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "checkout-pod-abc",
                "-n",
                "prod",
                "-c",
                "app",
                "--tail",
                "100",
                "--previous",
                "--since",
                "10m",
                "--timestamps",
                "--context",
                "eks-prod",
                "-f",
                "json",
            ]
        )
        self.assertEqual(args.target, "checkout-pod-abc")
        self.assertEqual(args.namespace, "prod")
        self.assertEqual(args.container, "app")
        self.assertEqual(args.tail, 100)
        self.assertTrue(args.previous)
        self.assertEqual(args.since, "10m")
        self.assertTrue(args.timestamps)
        self.assertEqual(args.context, "eks-prod")
        self.assertEqual(args.format, "json")

    @patch("k8s_agent.agent.read_pod_logs")
    def test_cli_main_uses_read_pod_logs_and_outputs_json(self, mock_read_pod_logs):
        mock_read_pod_logs.return_value = (
            "2026-11-01T08:14:22Z ERROR Kernel cgroup out of memory: Killed process 42 exit code 137\n"
            "2026-11-01T08:14:23Z WARN Back-off restarting failed container\n"
        )
        stdout_buf = io.StringIO()
        argv = [
            "k8s-agent",
            "worker-7b56f8f-x9kz",
            "-n",
            "billing",
            "--previous",
            "-f",
            "json",
        ]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", stdout_buf):
            main()

        mock_read_pod_logs.assert_called_once_with(
            pod_name="worker-7b56f8f-x9kz",
            namespace="billing",
            container=None,
            tail_lines=None,
            previous=True,
            since=None,
            timestamps=False,
            context=None,
            timeout=30,
        )
        payload = json.loads(stdout_buf.getvalue())
        self.assertEqual(payload["source_name"], "billing/pod/worker-7b56f8f-x9kz")
        self.assertEqual(payload["root_cause_category"], "OOM_KILL")

    @patch("k8s_agent.agent.read_pod_logs")
    def test_cli_main_supports_explicit_pod_flag(self, mock_read_pod_logs):
        mock_read_pod_logs.return_value = (
            "2026-11-01T08:14:22Z ERROR Kernel cgroup out of memory: Killed process 42 exit code 137\n"
        )
        stdout_buf = io.StringIO()
        argv = ["k8s-agent", "--pod", "checkout-pod", "-n", "prod", "-f", "json"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", stdout_buf):
            main()

        mock_read_pod_logs.assert_called_once()
        payload = json.loads(stdout_buf.getvalue())
        self.assertEqual(payload["source_name"], "prod/pod/checkout-pod")

    def test_cli_main_reads_positional_log_file(self):
        oom_file = self.sample_dir / "01_crashloop_oom.log"
        stdout_buf = io.StringIO()
        argv = ["k8s-agent", str(oom_file), "-f", "json"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", stdout_buf):
            main()

        payload = json.loads(stdout_buf.getvalue())
        self.assertEqual(payload["source_name"], "01_crashloop_oom.log")
        self.assertEqual(payload["root_cause_category"], "OOM_KILL")

    def test_cli_main_reads_explicit_log_file_flag(self):
        db_file = self.sample_dir / "02_db_connection_refused.log"
        stdout_buf = io.StringIO()
        argv = ["k8s-agent", "--log-file", str(db_file), "-f", "json"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", stdout_buf):
            main()

        payload = json.loads(stdout_buf.getvalue())
        self.assertEqual(payload["source_name"], "02_db_connection_refused.log")
        self.assertEqual(payload["root_cause_category"], "DATABASE_OUTAGE")

    def test_cli_main_reads_stdin(self):
        db_text = (self.sample_dir / "02_db_connection_refused.log").read_text(encoding="utf-8")
        stdin_buf = io.StringIO(db_text)
        stdout_buf = io.StringIO()
        argv = ["k8s-agent", "-", "-f", "json"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin", stdin_buf), patch.object(
            sys, "stdout", stdout_buf
        ):
            main()

        payload = json.loads(stdout_buf.getvalue())
        self.assertEqual(payload["source_name"], "stdin")
        self.assertEqual(payload["root_cause_category"], "DATABASE_OUTAGE")

    def test_cli_main_missing_explicit_log_file_exits_nonzero(self):
        argv = ["k8s-agent", "--log-file", "does_not_exist.log"]
        stderr_buf = io.StringIO()
        with patch.object(sys, "argv", argv), patch.object(sys, "stderr", stderr_buf):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("does not exist", stderr_buf.getvalue())

    @patch("k8s_agent.agent.read_pod_logs", side_effect=PodLogFetchError("pod not found"))
    def test_cli_main_exits_nonzero_when_pod_fetch_fails(self, _mock_read_pod_logs):
        argv = ["k8s-agent", "missing-pod"]
        stderr_buf = io.StringIO()
        with patch.object(sys, "argv", argv), patch.object(sys, "stderr", stderr_buf):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("pod not found", stderr_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
