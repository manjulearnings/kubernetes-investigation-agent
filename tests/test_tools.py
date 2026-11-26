import subprocess
import unittest
from unittest.mock import MagicMock, patch

from k8s_agent.tools import (
    GET_DEPLOYMENT_HISTORY_TOOL_SCHEMA,
    GET_POD_EVENTS_TOOL_SCHEMA,
    READ_POD_LOGS_TOOL_SCHEMA,
    TOOL_REGISTRY,
    DeploymentHistoryError,
    PodEventFetchError,
    PodLogFetchError,
    get_deployment_history,
    get_pod_events,
    read_pod_logs,
)


class TestReadPodLogsTool(unittest.TestCase):
    @patch("k8s_agent.tools.subprocess.run")
    def test_read_pod_logs_minimal(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="INFO pod started\n", stderr="")

        logs = read_pod_logs("checkout-service-123")

        self.assertEqual(logs, "INFO pod started\n")
        mock_run.assert_called_once_with(
            ["kubectl", "logs", "checkout-service-123"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    @patch("k8s_agent.tools.subprocess.run")
    def test_read_pod_logs_with_all_options(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="ERROR OOMKilled\n", stderr="")

        logs = read_pod_logs(
            pod_name="  payment-pod-abc  ",
            namespace="prod",
            container="worker",
            tail_lines=200,
            previous=True,
            since="15m",
            timestamps=True,
            context="prod-cluster",
            timeout=45,
        )

        self.assertEqual(logs, "ERROR OOMKilled\n")
        mock_run.assert_called_once_with(
            [
                "kubectl",
                "logs",
                "payment-pod-abc",
                "-n",
                "prod",
                "-c",
                "worker",
                "--tail=200",
                "--previous",
                "--since",
                "15m",
                "--timestamps",
                "--context",
                "prod-cluster",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            check=False,
        )

    def test_read_pod_logs_validation_errors(self):
        with self.assertRaises(ValueError):
            read_pod_logs("")
        with self.assertRaises(ValueError):
            read_pod_logs("   ")
        with self.assertRaises(ValueError):
            read_pod_logs("-bad-pod")
        with self.assertRaises(ValueError):
            read_pod_logs("valid-pod", namespace="-n")
        with self.assertRaises(ValueError):
            read_pod_logs("valid-pod", tail_lines=-1)
        with self.assertRaises(ValueError):
            read_pod_logs("valid-pod", tail_lines=True)
        with self.assertRaises(ValueError):
            read_pod_logs("valid-pod", timeout=0)

    @patch("k8s_agent.tools.subprocess.run", side_effect=FileNotFoundError("kubectl missing"))
    def test_read_pod_logs_kubectl_not_found(self, _mock_run):
        with self.assertRaises(PodLogFetchError) as ctx:
            read_pod_logs("api-pod")
        self.assertIn("kubectl CLI not found", str(ctx.exception))

    @patch(
        "k8s_agent.tools.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["kubectl", "logs", "api-pod"], timeout=10),
    )
    def test_read_pod_logs_timeout(self, _mock_run):
        with self.assertRaises(PodLogFetchError) as ctx:
            read_pod_logs("api-pod", timeout=10)
        self.assertIn("Timed out after 10s", str(ctx.exception))

    @patch("k8s_agent.tools.subprocess.run")
    def test_read_pod_logs_nonzero_exit(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr='Error from server (NotFound): pods "missing-pod" not found',
        )
        with self.assertRaises(PodLogFetchError) as ctx:
            read_pod_logs("missing-pod")
        self.assertIn("NotFound", str(ctx.exception))

    def test_tool_registry_and_schema(self):
        self.assertEqual(READ_POD_LOGS_TOOL_SCHEMA["name"], "read_pod_logs")
        self.assertIn("pod_name", READ_POD_LOGS_TOOL_SCHEMA["parameters"]["required"])
        self.assertIs(TOOL_REGISTRY["read_pod_logs"], read_pod_logs)
        self.assertEqual(GET_POD_EVENTS_TOOL_SCHEMA["name"], "get_pod_events")
        self.assertIn("pod_name", GET_POD_EVENTS_TOOL_SCHEMA["parameters"]["required"])
        self.assertIs(TOOL_REGISTRY["get_pod_events"], get_pod_events)
        self.assertEqual(GET_DEPLOYMENT_HISTORY_TOOL_SCHEMA["name"], "get_deployment_history")
        self.assertIn("deployment_name", GET_DEPLOYMENT_HISTORY_TOOL_SCHEMA["parameters"]["properties"])
        self.assertIs(TOOL_REGISTRY["get_deployment_history"], get_deployment_history)


class TestGetPodEventsTool(unittest.TestCase):
    @patch("k8s_agent.tools.subprocess.run")
    def test_get_pod_events_minimal(self, mock_run):
        sample_events = "2m  Warning  BackOff  pod/checkout-pod  Back-off restarting failed container\n"
        mock_run.return_value = MagicMock(returncode=0, stdout=sample_events, stderr="")

        events = get_pod_events("checkout-pod")

        self.assertEqual(events, sample_events)
        mock_run.assert_called_once_with(
            [
                "kubectl",
                "get",
                "events",
                "--field-selector",
                "involvedObject.kind=Pod,involvedObject.name=checkout-pod",
                "--sort-by=.metadata.creationTimestamp",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    @patch("k8s_agent.tools.subprocess.run")
    def test_get_pod_events_strips_pod_prefix_and_passes_options(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        events = get_pod_events(
            pod_name="pod/payment-pod-abc",
            namespace="prod",
            context="eks-prod",
            event_types="Warning",
            sort_by=".lastTimestamp",
            no_headers=True,
            timeout=20,
        )

        self.assertEqual(events, "")
        mock_run.assert_called_once_with(
            [
                "kubectl",
                "get",
                "events",
                "--field-selector",
                "involvedObject.kind=Pod,involvedObject.name=payment-pod-abc,type=Warning",
                "-n",
                "prod",
                "--context",
                "eks-prod",
                "--sort-by=.lastTimestamp",
                "--no-headers",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )

    def test_get_pod_events_validation_errors(self):
        with self.assertRaises(ValueError):
            get_pod_events("")
        with self.assertRaises(ValueError):
            get_pod_events("pod/")
        with self.assertRaises(ValueError):
            get_pod_events("-bad-pod")
        with self.assertRaises(ValueError):
            get_pod_events("my-pod,other=x")
        with self.assertRaises(ValueError):
            get_pod_events("my-pod", event_types="Warning,Normal")
        with self.assertRaises(ValueError):
            get_pod_events("my-pod", namespace="-n")
        with self.assertRaises(ValueError):
            get_pod_events("my-pod", timeout=0)

    @patch("k8s_agent.tools.subprocess.run", side_effect=FileNotFoundError("kubectl missing"))
    def test_get_pod_events_kubectl_not_found(self, _mock_run):
        with self.assertRaises(PodEventFetchError) as ctx:
            get_pod_events("api-pod")
        self.assertIn("kubectl CLI not found", str(ctx.exception))

    @patch(
        "k8s_agent.tools.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["kubectl", "get", "events"], timeout=15),
    )
    def test_get_pod_events_timeout(self, _mock_run):
        with self.assertRaises(PodEventFetchError) as ctx:
            get_pod_events("api-pod", timeout=15)
        self.assertIn("Timed out after 15s", str(ctx.exception))

    @patch("k8s_agent.tools.subprocess.run")
    def test_get_pod_events_nonzero_exit(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr="Error from server (Forbidden): events is forbidden",
        )
        with self.assertRaises(PodEventFetchError) as ctx:
            get_pod_events("api-pod")
        self.assertIn("Forbidden", str(ctx.exception))


class TestGetDeploymentHistoryTool(unittest.TestCase):
    @patch("k8s_agent.tools.subprocess.run")
    def test_get_deployment_history_minimal(self, mock_run):
        history_output = (
            "deployment.apps/checkout-service\n"
            "REVISION  CHANGE-CAUSE\n"
            "1         Initial release\n"
            "2         Upgrade image to checkout:v2.1.0\n"
        )
        mock_run.return_value = MagicMock(returncode=0, stdout=history_output, stderr="")

        result = get_deployment_history("checkout-service")

        self.assertEqual(result, history_output)
        mock_run.assert_called_once_with(
            ["kubectl", "rollout", "history", "deployment/checkout-service"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    @patch("k8s_agent.tools.subprocess.run")
    def test_get_deployment_history_with_revision_and_prefix(self, mock_run):
        revision_output = "Pod Template:\n  Containers:\n   app:\n    Image: checkout:v2.1.0\n"
        mock_run.return_value = MagicMock(returncode=0, stdout=revision_output, stderr="")

        result = get_deployment_history(
            deployment_name="deployment.apps/checkout-service",
            namespace="prod",
            revision=2,
            context="eks-prod",
            timeout=25,
        )

        self.assertEqual(result, revision_output)
        mock_run.assert_called_once_with(
            [
                "kubectl",
                "rollout",
                "history",
                "deployment/checkout-service",
                "-n",
                "prod",
                "--revision=2",
                "--context",
                "eks-prod",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )

    @patch("k8s_agent.tools.subprocess.run")
    def test_get_deployment_history_infers_from_pod_name(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="REVISION  CHANGE-CAUSE\n", stderr="")

        get_deployment_history(pod_name="pod/checkout-service-7bb8c57657-69vsd", namespace="prod")

        mock_run.assert_called_once_with(
            [
                "kubectl",
                "rollout",
                "history",
                "deployment/checkout-service",
                "-n",
                "prod",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    def test_get_deployment_history_validation_errors(self):
        with self.assertRaises(ValueError):
            get_deployment_history()
        with self.assertRaises(ValueError):
            get_deployment_history("")
        with self.assertRaises(ValueError):
            get_deployment_history("deployment/")
        with self.assertRaises(ValueError):
            get_deployment_history("-bad-deploy")
        with self.assertRaises(ValueError):
            get_deployment_history("checkout-service", revision=0)
        with self.assertRaises(ValueError):
            get_deployment_history("checkout-service", revision=True)
        with self.assertRaises(ValueError):
            get_deployment_history("checkout-service", namespace="-n")
        with self.assertRaises(ValueError):
            get_deployment_history("checkout-service", timeout=0)

    @patch("k8s_agent.tools.subprocess.run", side_effect=FileNotFoundError("kubectl missing"))
    def test_get_deployment_history_kubectl_not_found(self, _mock_run):
        with self.assertRaises(DeploymentHistoryError) as ctx:
            get_deployment_history("checkout-service")
        self.assertIn("kubectl CLI not found", str(ctx.exception))

    @patch(
        "k8s_agent.tools.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["kubectl", "rollout", "history"], timeout=12),
    )
    def test_get_deployment_history_timeout(self, _mock_run):
        with self.assertRaises(DeploymentHistoryError) as ctx:
            get_deployment_history("checkout-service", timeout=12)
        self.assertIn("Timed out after 12s", str(ctx.exception))

    @patch("k8s_agent.tools.subprocess.run")
    def test_get_deployment_history_nonzero_exit(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr='Error from server (NotFound): deployments.apps "missing-deploy" not found',
        )
        with self.assertRaises(DeploymentHistoryError) as ctx:
            get_deployment_history("missing-deploy")
        self.assertIn("NotFound", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
