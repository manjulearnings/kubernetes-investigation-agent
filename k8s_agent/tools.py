"""Tools for interacting with live Kubernetes clusters."""

import re
import subprocess
from typing import Any, Callable, Dict, List, Optional, Type


class KubectlToolError(RuntimeError):
    """Base exception raised when a kubectl tool invocation fails."""


class PodLogFetchError(KubectlToolError):
    """Raised when fetching Kubernetes pod logs fails."""


class PodEventFetchError(KubectlToolError):
    """Raised when fetching Kubernetes pod events fails."""


class DeploymentHistoryError(KubectlToolError):
    """Raised when fetching Kubernetes deployment rollout history fails."""


READ_POD_LOGS_TOOL_SCHEMA: Dict[str, Any] = {
    "name": "read_pod_logs",
    "description": "Fetch logs from a specific Kubernetes pod using kubectl.",
    "parameters": {
        "type": "object",
        "properties": {
            "pod_name": {
                "type": "string",
                "description": "Name of the Kubernetes pod (e.g., 'checkout-service-7bb8c57657-69vsd').",
            },
            "namespace": {
                "type": "string",
                "description": "Optional Kubernetes namespace containing the pod.",
            },
            "container": {
                "type": "string",
                "description": "Optional container name for multi-container pods.",
            },
            "tail_lines": {
                "type": "integer",
                "description": "Optional number of recent log lines to fetch.",
            },
            "previous": {
                "type": "boolean",
                "description": "Whether to fetch logs from the previous terminated container instance.",
            },
            "since": {
                "type": "string",
                "description": "Optional relative duration (e.g., '5m', '1h') to filter logs.",
            },
            "timestamps": {
                "type": "boolean",
                "description": "Whether to include RFC3339 timestamps on each log line.",
            },
            "context": {
                "type": "string",
                "description": "Optional kubectl context name.",
            },
        },
        "required": ["pod_name"],
    },
}

GET_POD_EVENTS_TOOL_SCHEMA: Dict[str, Any] = {
    "name": "get_pod_events",
    "description": "Fetch Kubernetes events for a specific pod using kubectl.",
    "parameters": {
        "type": "object",
        "properties": {
            "pod_name": {
                "type": "string",
                "description": "Name of the Kubernetes pod (e.g., 'checkout-service-7bb8c57657-69vsd').",
            },
            "namespace": {
                "type": "string",
                "description": "Optional Kubernetes namespace containing the pod.",
            },
            "context": {
                "type": "string",
                "description": "Optional kubectl context name.",
            },
            "event_types": {
                "type": "string",
                "description": "Optional event type filter (e.g., 'Warning' or 'Normal').",
            },
            "sort_by": {
                "type": "string",
                "description": "Optional JSONPath field to sort events by (default: '.metadata.creationTimestamp').",
            },
            "no_headers": {
                "type": "boolean",
                "description": "Whether to omit column headers from kubectl event output.",
            },
        },
        "required": ["pod_name"],
    },
}

GET_DEPLOYMENT_HISTORY_TOOL_SCHEMA: Dict[str, Any] = {
    "name": "get_deployment_history",
    "description": (
        "Fetch rollout revision history (and optionally a specific revision's pod template "
        "and container image details) for a Kubernetes deployment using kubectl to analyze "
        "recent pod version changes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "deployment_name": {
                "type": "string",
                "description": "Name of the Kubernetes deployment (e.g., 'checkout-service').",
            },
            "pod_name": {
                "type": "string",
                "description": "Optional pod name used to infer the deployment when deployment_name is omitted.",
            },
            "namespace": {
                "type": "string",
                "description": "Optional Kubernetes namespace containing the deployment.",
            },
            "revision": {
                "type": "integer",
                "description": "Optional revision number to inspect specific pod template and image version details.",
            },
            "context": {
                "type": "string",
                "description": "Optional kubectl context name.",
            },
        },
    },
}


def _validate_non_flag_arg(value: str, arg_name: str) -> str:
    """Validates and strips a string argument, rejecting empty values and leading hyphens."""
    if not isinstance(value, str):
        raise ValueError(f"{arg_name} must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{arg_name} must be a non-empty string.")
    if cleaned.startswith("-"):
        raise ValueError(f"Invalid {arg_name} '{value}': must not start with '-'.")
    return cleaned


def _validate_selector_value(value: str, arg_name: str) -> str:
    """Validates a value embedded in a kubectl --field-selector expression."""
    cleaned = _validate_non_flag_arg(value, arg_name)
    if any(ch in cleaned for ch in (",", "=", " ", "\n", "\r", "\t")):
        raise ValueError(f"Invalid {arg_name} '{value}': contains unsupported selector characters.")
    return cleaned


def _run_kubectl(
    cmd: List[str],
    action_desc: str,
    timeout: int,
    error_cls: Type[KubectlToolError],
) -> str:
    """Executes a kubectl command with uniform timeout, missing-binary, and error handling."""
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ValueError("timeout must be a positive integer.")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise error_cls(
            "kubectl CLI not found in PATH. Install kubectl and configure cluster access."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise error_cls(f"Timed out after {timeout}s while {action_desc}.") from exc

    if result.returncode != 0:
        error_detail = (result.stderr or result.stdout or "").strip()
        if not error_detail:
            error_detail = f"kubectl exited with status {result.returncode}"
        raise error_cls(f"Failed while {action_desc}: {error_detail}")

    return result.stdout


def read_pod_logs(
    pod_name: str,
    namespace: Optional[str] = None,
    container: Optional[str] = None,
    tail_lines: Optional[int] = None,
    previous: bool = False,
    since: Optional[str] = None,
    timestamps: bool = False,
    context: Optional[str] = None,
    timeout: int = 30,
) -> str:
    """Fetches logs for a specific Kubernetes pod via `kubectl logs`.

    Args:
        pod_name: Name of the target Kubernetes pod.
        namespace: Optional Kubernetes namespace (`-n`).
        container: Optional container name (`-c`) for multi-container pods.
        tail_lines: Optional number of trailing log lines (`--tail`).
        previous: If True, fetches logs from the previous terminated container (`--previous`).
        since: Optional relative duration such as '10m' or '1h' (`--since`).
        timestamps: If True, includes RFC3339 timestamps (`--timestamps`).
        context: Optional kubectl context (`--context`).
        timeout: Subprocess timeout in seconds (must be positive).

    Returns:
        Raw pod log text from stdout.

    Raises:
        ValueError: If arguments fail validation.
        PodLogFetchError: If kubectl is missing, times out, or returns a non-zero exit code.
    """
    clean_pod = _validate_non_flag_arg(pod_name, "pod_name")
    cmd = ["kubectl", "logs", clean_pod]

    if namespace is not None:
        cmd.extend(["-n", _validate_non_flag_arg(namespace, "namespace")])
    if container is not None:
        cmd.extend(["-c", _validate_non_flag_arg(container, "container")])
    if tail_lines is not None:
        if isinstance(tail_lines, bool) or not isinstance(tail_lines, int) or tail_lines < 0:
            raise ValueError("tail_lines must be a non-negative integer.")
        cmd.append(f"--tail={tail_lines}")
    if previous:
        cmd.append("--previous")
    if since is not None:
        cmd.extend(["--since", _validate_non_flag_arg(since, "since")])
    if timestamps:
        cmd.append("--timestamps")
    if context is not None:
        cmd.extend(["--context", _validate_non_flag_arg(context, "context")])

    return _run_kubectl(
        cmd=cmd,
        action_desc=f"fetching logs for pod '{clean_pod}'",
        timeout=timeout,
        error_cls=PodLogFetchError,
    )


def get_pod_events(
    pod_name: str,
    namespace: Optional[str] = None,
    context: Optional[str] = None,
    event_types: Optional[str] = None,
    sort_by: Optional[str] = ".metadata.creationTimestamp",
    no_headers: bool = False,
    timeout: int = 30,
) -> str:
    """Fetches Kubernetes events associated with a specific pod via `kubectl get events`.

    Args:
        pod_name: Name of the target Kubernetes pod (optional `pod/` prefix is stripped).
        namespace: Optional Kubernetes namespace (`-n`).
        context: Optional kubectl context (`--context`).
        event_types: Optional event type filter (e.g., 'Warning' or 'Normal').
        sort_by: Optional JSONPath field to sort events by (pass None to disable sorting).
        no_headers: If True, passes `--no-headers` to omit table headers.
        timeout: Subprocess timeout in seconds (must be positive).

    Returns:
        Raw Kubernetes events output from stdout.

    Raises:
        ValueError: If arguments fail validation.
        PodEventFetchError: If kubectl is missing, times out, or returns a non-zero exit code.
    """
    raw_pod = _validate_non_flag_arg(pod_name, "pod_name")
    if raw_pod.startswith("pod/"):
        raw_pod = raw_pod[len("pod/"):]
    elif raw_pod.startswith("pods/"):
        raw_pod = raw_pod[len("pods/"):]
    clean_pod = _validate_selector_value(raw_pod, "pod_name")

    field_selector = f"involvedObject.kind=Pod,involvedObject.name={clean_pod}"
    if event_types is not None:
        clean_type = _validate_selector_value(event_types, "event_types")
        field_selector = f"{field_selector},type={clean_type}"

    cmd = ["kubectl", "get", "events", "--field-selector", field_selector]

    if namespace is not None:
        cmd.extend(["-n", _validate_non_flag_arg(namespace, "namespace")])
    if context is not None:
        cmd.extend(["--context", _validate_non_flag_arg(context, "context")])
    if sort_by is not None:
        cmd.append(f"--sort-by={_validate_non_flag_arg(sort_by, 'sort_by')}")
    if no_headers:
        cmd.append("--no-headers")

    return _run_kubectl(
        cmd=cmd,
        action_desc=f"fetching events for pod '{clean_pod}'",
        timeout=timeout,
        error_cls=PodEventFetchError,
    )


def _infer_deployment_from_pod(pod_name: str) -> str:
    """Infers a Deployment name from a Kubernetes pod name."""
    clean_pod = _validate_non_flag_arg(pod_name, "pod_name")
    for prefix in ("pod/", "pods/"):
        if clean_pod.startswith(prefix):
            clean_pod = clean_pod[len(prefix):]
            break
    clean_pod = _validate_non_flag_arg(clean_pod, "pod_name")
    if re.search(r"-[a-f0-9]{6,10}-[a-z0-9]{4,6}$", clean_pod):
        return re.sub(r"-[a-f0-9]{6,10}-[a-z0-9]{4,6}$", "", clean_pod)
    if "-" in clean_pod:
        return clean_pod.rsplit("-", 1)[0]
    return clean_pod


def get_deployment_history(
    deployment_name: Optional[str] = None,
    namespace: Optional[str] = None,
    revision: Optional[int] = None,
    context: Optional[str] = None,
    pod_name: Optional[str] = None,
    timeout: int = 30,
) -> str:
    """Fetches rollout revision history for a Kubernetes deployment via `kubectl rollout history`.

    Use without `revision` to list revisions and change-causes, or pass `revision`
    to inspect the pod template and container image version for a specific revision.

    Args:
        deployment_name: Name of the target Kubernetes deployment (e.g., 'checkout-service').
        namespace: Optional Kubernetes namespace (`-n`).
        revision: Optional revision number (`--revision`) to inspect pod template details.
        context: Optional kubectl context (`--context`).
        pod_name: Optional pod name to infer the deployment name when `deployment_name` is omitted.
        timeout: Subprocess timeout in seconds (must be positive).

    Returns:
        Raw rollout history output from stdout.

    Raises:
        ValueError: If arguments fail validation.
        DeploymentHistoryError: If kubectl is missing, times out, or returns a non-zero exit code.
    """
    if deployment_name is not None:
        raw_deploy = _validate_non_flag_arg(deployment_name, "deployment_name")
        for prefix in ("deployment.apps/", "deployments/", "deployment/", "deploy/"):
            if raw_deploy.startswith(prefix):
                raw_deploy = raw_deploy[len(prefix):]
                break
        clean_deploy = _validate_non_flag_arg(raw_deploy, "deployment_name")
    elif pod_name is not None:
        clean_deploy = _infer_deployment_from_pod(pod_name)
    else:
        raise ValueError("Either deployment_name or pod_name must be provided.")

    cmd = ["kubectl", "rollout", "history", f"deployment/{clean_deploy}"]

    if namespace is not None:
        cmd.extend(["-n", _validate_non_flag_arg(namespace, "namespace")])
    if revision is not None:
        if isinstance(revision, bool) or not isinstance(revision, int) or revision <= 0:
            raise ValueError("revision must be a positive integer.")
        cmd.append(f"--revision={revision}")
    if context is not None:
        cmd.extend(["--context", _validate_non_flag_arg(context, "context")])

    return _run_kubectl(
        cmd=cmd,
        action_desc=f"fetching rollout history for deployment '{clean_deploy}'",
        timeout=timeout,
        error_cls=DeploymentHistoryError,
    )


# Alias for get_pod_logs to match ADK agent naming
get_pod_logs = read_pod_logs

TOOL_REGISTRY: Dict[str, Callable[..., str]] = {
    "read_pod_logs": read_pod_logs,
    "get_pod_logs": get_pod_logs,
    "get_pod_events": get_pod_events,
    "get_deployment_history": get_deployment_history,
}
