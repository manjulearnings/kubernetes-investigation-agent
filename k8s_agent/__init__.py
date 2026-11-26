"""Kubernetes Investigation Agent in Python.

Performs automated root cause analysis, timeline correlation, and evidence extraction from Kubernetes logs.
"""

from .agent import KubernetesInvestigationAgent, root_agent
from .tools import (
    read_pod_logs,
    get_pod_logs,
    get_pod_events,
    get_deployment_history,
    KubectlToolError,
    PodLogFetchError,
    PodEventFetchError,
    DeploymentHistoryError,
)
from .models import (
    LogEntry,
    LogLevel,
    Severity,
    Evidence,
    InvestigationSignal,
    TimelineEvent,
    RemediationStep,
    InvestigationReport,
)
from .parser import KubernetesLogParser
from .engine import InvestigationEngine

__all__ = [
    "KubernetesInvestigationAgent",
    "root_agent",
    "read_pod_logs",
    "get_pod_logs",
    "get_pod_events",
    "get_deployment_history",
    "KubectlToolError",
    "PodLogFetchError",
    "PodEventFetchError",
    "DeploymentHistoryError",
    "KubernetesLogParser",
    "InvestigationEngine",
    "InvestigationReport",
    "LogEntry",
    "LogLevel",
    "Severity",
    "Evidence",
    "InvestigationSignal",
    "TimelineEvent",
    "RemediationStep",
]
