import io
import unittest
from pathlib import Path
from unittest.mock import patch
from k8s_agent.agent import KubernetesInvestigationAgent
from k8s_agent.models import Severity


class TestKubernetesInvestigationAgent(unittest.TestCase):
    def setUp(self):
        self.agent = KubernetesInvestigationAgent()
        self.sample_dir = Path(__file__).resolve().parent.parent / "sample_logs"

    def test_investigate_oom_file(self):
        oom_file = self.sample_dir / "01_crashloop_oom.log"
        report = self.agent.investigate_file(oom_file)

        self.assertEqual(report.source_name, "01_crashloop_oom.log")
        self.assertEqual(report.root_cause_category, "OOM_KILL")
        self.assertEqual(report.severity, Severity.CRITICAL)
        self.assertTrue(len(report.key_evidence) > 0)
        self.assertTrue(len(report.timeline) > 0)
        self.assertTrue(len(report.remediation_plan) > 0)

        # Verify markdown rendering
        md = self.agent.to_markdown(report)
        self.assertIn("# 🛡️ Kubernetes Incident Investigation Report", md)
        self.assertIn("Supporting Log Evidence", md)

        # Verify JSON export
        json_str = self.agent.to_json(report)
        self.assertIn('"root_cause_category": "OOM_KILL"', json_str)

    def test_investigate_db_outage_file(self):
        db_file = self.sample_dir / "02_db_connection_refused.log"
        report = self.agent.investigate_file(db_file)

        self.assertEqual(report.root_cause_category, "DATABASE_OUTAGE")
        self.assertEqual(report.severity, Severity.HIGH)

    def test_investigate_config_and_dns_file(self):
        cfg_file = self.sample_dir / "03_dns_and_config_missing.log"
        report = self.agent.investigate_file(cfg_file)

        self.assertEqual(report.root_cause_category, "CONFIG_ERROR")
        self.assertIn("Missing ConfigMap", report.primary_root_cause)

    def test_investigate_rbac_file(self):
        rbac_file = self.sample_dir / "04_rbac_permission_denied.log"
        report = self.agent.investigate_file(rbac_file)

        self.assertEqual(report.root_cause_category, "RBAC_PERMISSION")

    def test_investigate_tls_file(self):
        tls_file = self.sample_dir / "05_tls_cert_expired.log"
        report = self.agent.investigate_file(tls_file)

        self.assertEqual(report.root_cause_category, "TLS_ERROR")

    @patch("k8s_agent.agent.read_pod_logs")
    def test_investigate_uses_read_pod_logs_tool(self, mock_read_pod_logs):
        oom_log = (self.sample_dir / "01_crashloop_oom.log").read_text(encoding="utf-8")
        mock_read_pod_logs.return_value = oom_log

        report = self.agent.investigate(
            "checkout-service-7bb8c57657-69vsd",
            namespace="prod",
            container="checkout",
            tail_lines=500,
            previous=True,
        )

        mock_read_pod_logs.assert_called_once_with(
            pod_name="checkout-service-7bb8c57657-69vsd",
            namespace="prod",
            container="checkout",
            tail_lines=500,
            previous=True,
            since=None,
            timestamps=False,
            context=None,
            timeout=30,
        )
        self.assertEqual(report.source_name, "prod/pod/checkout-service-7bb8c57657-69vsd")
        self.assertEqual(report.root_cause_category, "OOM_KILL")
        self.assertEqual(report.severity, Severity.CRITICAL)

    @patch("k8s_agent.agent.read_pod_logs")
    def test_investigate_does_not_read_existing_file_as_pod_name(self, mock_read_pod_logs):
        # Even if a string matching an existing file path is passed to investigate(),
        # the agent uses read_pod_logs rather than reading the file from disk.
        sample_file_str = str(self.sample_dir / "02_db_connection_refused.log")
        mock_read_pod_logs.return_value = (self.sample_dir / "05_tls_cert_expired.log").read_text(
            encoding="utf-8"
        )

        report = self.agent.investigate(sample_file_str)

        mock_read_pod_logs.assert_called_once()
        self.assertEqual(report.root_cause_category, "TLS_ERROR")

    @patch("k8s_agent.agent.read_pod_logs")
    def test_investigate_pod_alias_and_tool_registry(self, mock_read_pod_logs):
        self.assertIn("read_pod_logs", self.agent.tools)
        self.assertIn("get_pod_events", self.agent.tools)
        self.assertIn("get_deployment_history", self.agent.tools)
        mock_read_pod_logs.return_value = (self.sample_dir / "04_rbac_permission_denied.log").read_text(
            encoding="utf-8"
        )

        report = self.agent.investigate_pod("operator-controller-0")

        mock_read_pod_logs.assert_called_once_with(
            pod_name="operator-controller-0",
            namespace=None,
            container=None,
            tail_lines=None,
            previous=False,
            since=None,
            timestamps=False,
            context=None,
            timeout=30,
        )
        self.assertEqual(report.source_name, "pod/operator-controller-0")
        self.assertEqual(report.root_cause_category, "RBAC_PERMISSION")

    def test_investigate_accepts_path_stream_and_log_file_keyword(self):
        oom_file = self.sample_dir / "01_crashloop_oom.log"

        # Passing Path directly to investigate()
        report_from_path = self.agent.investigate(oom_file)
        self.assertEqual(report_from_path.source_name, "01_crashloop_oom.log")
        self.assertEqual(report_from_path.root_cause_category, "OOM_KILL")

        # Passing log_file= keyword to investigate()
        report_from_kw = self.agent.investigate(log_file=str(oom_file))
        self.assertEqual(report_from_kw.source_name, "01_crashloop_oom.log")
        self.assertEqual(report_from_kw.root_cause_category, "OOM_KILL")

        # Passing a file-like stream to investigate()
        stream = io.StringIO(oom_file.read_text(encoding="utf-8"))
        report_from_stream = self.agent.investigate(stream, source_name="streamed.log")
        self.assertEqual(report_from_stream.source_name, "streamed.log")
        self.assertEqual(report_from_stream.root_cause_category, "OOM_KILL")


if __name__ == "__main__":
    unittest.main()
