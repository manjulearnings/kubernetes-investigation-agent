import os
from pathlib import Path
from typing import Union, Optional, TextIO
from .models import InvestigationReport
from .parser import KubernetesLogParser
from .engine import InvestigationEngine
from .gemini import GeminiInvestigator
from .tools import read_pod_logs, TOOL_REGISTRY
from .reporters import TerminalReporter, MarkdownReporter, JSONReporter


class KubernetesInvestigationAgent:
    """Smart Hybrid Kubernetes Investigation Agent.

    Combines the `read_pod_logs` tool for live pod log retrieval, an instant
    deterministic rule engine, and optional Google Gemini AI to diagnose any
    failure—from standard infrastructure incidents to custom, unclassified
    application errors and stack traces.
    """

    def __init__(
        self,
        gemini_api_key: Optional[str] = None,
        gemini_model: Optional[str] = None,
        force_gemini: bool = False,
    ):
        self.parser = KubernetesLogParser()
        self.engine = InvestigationEngine()
        self.gemini = GeminiInvestigator(api_key=gemini_api_key, model=gemini_model)
        self.force_gemini = force_gemini
        self.tools = dict(TOOL_REGISTRY)
        self.terminal_reporter = TerminalReporter()
        self.markdown_reporter = MarkdownReporter()
        self.json_reporter = JSONReporter()

    def investigate(
        self,
        pod_name: Optional[Union[str, Path, TextIO]] = None,
        namespace: Optional[str] = None,
        container: Optional[str] = None,
        tail_lines: Optional[int] = None,
        previous: bool = False,
        since: Optional[str] = None,
        timestamps: bool = False,
        context: Optional[str] = None,
        timeout: int = 30,
        source_name: Optional[str] = None,
        log_file: Optional[Union[str, Path]] = None,
        log_input: Optional[Union[str, Path, TextIO]] = None,
    ) -> InvestigationReport:
        """Investigates Kubernetes logs from a live pod (via `read_pod_logs`) or a log file/stream.

        Args:
            pod_name: Name of the Kubernetes pod to investigate via `read_pod_logs`,
                or a `Path`/file-like stream when investigating local log inputs.
            namespace: Optional Kubernetes namespace (`-n`).
            container: Optional container name (`-c`) for multi-container pods.
            tail_lines: Optional number of recent log lines to fetch (`--tail`).
            previous: If True, fetch logs from the previous terminated container (`--previous`).
            since: Optional relative duration (e.g., '5m', '1h') to filter logs.
            timestamps: If True, include RFC3339 timestamps on fetched lines.
            context: Optional kubectl context name.
            timeout: Subprocess timeout in seconds when invoking `read_pod_logs`.
            source_name: Optional friendly name for the log source.
            log_file: Optional path to a log file on disk to investigate instead of querying a pod.
            log_input: Optional `Path`, file-like stream, file path, or raw log text to investigate.

        Returns:
            InvestigationReport containing root cause, timeline, and exact supporting evidence.
        """
        if log_file is not None:
            report = self.investigate_file(log_file)
            if source_name:
                report.source_name = source_name
            return report

        if log_input is not None:
            raw_text, detected_source = self._load_log_content(log_input)
            return self.investigate_logs(raw_text, source_name=source_name or detected_source)

        if isinstance(pod_name, Path) or hasattr(pod_name, "read"):
            raw_text, detected_source = self._load_log_content(pod_name)
            return self.investigate_logs(raw_text, source_name=source_name or detected_source)

        if pod_name is None:
            raise ValueError("Provide a pod_name, log_file, or log_input to investigate.")

        raw_text = read_pod_logs(
            pod_name=pod_name,
            namespace=namespace,
            container=container,
            tail_lines=tail_lines,
            previous=previous,
            since=since,
            timestamps=timestamps,
            context=context,
            timeout=timeout,
        )
        clean_pod = pod_name.strip()
        default_source = clean_pod if clean_pod.startswith("pod/") else f"pod/{clean_pod}"
        if namespace:
            default_source = f"{namespace.strip()}/{default_source}"
        effective_source = source_name or default_source

        return self.investigate_logs(raw_text, source_name=effective_source)

    def investigate_pod(
        self,
        pod_name: str,
        namespace: Optional[str] = None,
        container: Optional[str] = None,
        tail_lines: Optional[int] = None,
        previous: bool = False,
        since: Optional[str] = None,
        timestamps: bool = False,
        context: Optional[str] = None,
        timeout: int = 30,
        source_name: Optional[str] = None,
    ) -> InvestigationReport:
        """Alias for `investigate()` to explicitly investigate a Kubernetes pod via `read_pod_logs`."""
        return self.investigate(
            pod_name=pod_name,
            namespace=namespace,
            container=container,
            tail_lines=tail_lines,
            previous=previous,
            since=since,
            timestamps=timestamps,
            context=context,
            timeout=timeout,
            source_name=source_name,
        )

    def investigate_logs(
        self,
        raw_text: str,
        source_name: str = "raw_log_input",
    ) -> InvestigationReport:
        """Performs end-to-end investigation on already-fetched raw log text."""
        # 1. Parse into structured entries
        entries = self.parser.parse_text(raw_text)

        # 2. Perform Root Cause Analysis & Signal Extraction
        report = self.engine.analyze(entries, source_name=source_name)

        # 3. Smart Gemini AI Fallback / Enhancement:
        # If this is an unclassified application error or runtime panic, invoke Gemini:
        if self.gemini.is_available():
            if report.root_cause_category in ("APPLICATION_ERROR", "APPLICATION_PANIC") or self.force_gemini:
                report = self.gemini.diagnose_unknown_failure(report)
        elif report.root_cause_category in ("APPLICATION_ERROR", "APPLICATION_PANIC"):
            # Inform user how to unlock AI analysis for unclassified errors
            report.detailed_findings.append(
                "💡 **AI Tip**: This application exception was detected from the stack trace. "
                "Set GEMINI_API_KEY to let Google Gemini AI analyze the code failure and generate tailored code/kubectl fixes."
            )

        return report

    def investigate_file(self, filepath: Union[str, Path]) -> InvestigationReport:
        """Investigates a specific Kubernetes log file on disk."""
        path_obj = Path(filepath)
        if not path_obj.exists():
            raise FileNotFoundError(f"Log file not found: {filepath}")
        raw_text = path_obj.read_text(encoding="utf-8", errors="replace")
        return self.investigate_logs(raw_text, source_name=path_obj.name)

    def _load_log_content(self, log_input: Union[str, Path, TextIO]) -> tuple[str, str]:
        """Resolves log content and its source identifier from a Path, file, or raw text."""
        if isinstance(log_input, Path):
            if not log_input.exists():
                raise FileNotFoundError(f"Log file not found: {log_input}")
            return log_input.read_text(encoding="utf-8", errors="replace"), log_input.name

        if isinstance(log_input, str):
            if len(log_input) < 1024 and ("\n" not in log_input) and os.path.exists(log_input):
                p = Path(log_input)
                return p.read_text(encoding="utf-8", errors="replace"), p.name
            return log_input, "raw_log_input"

        if hasattr(log_input, "read"):
            name = getattr(log_input, "name", "stream_input")
            return log_input.read(), str(name)

        raise ValueError(f"Unsupported log input type: {type(log_input)}")

    def print_terminal_report(self, report: InvestigationReport):
        """Prints a styled Rich terminal report."""
        self.terminal_reporter.render(report)

    def to_markdown(self, report: InvestigationReport) -> str:
        """Returns the report formatted as Markdown."""
        return self.markdown_reporter.render(report)

    def to_json(self, report: InvestigationReport) -> str:
        """Returns the report serialized as JSON."""
        return self.json_reporter.render(report)


# Root Agent instance for Google ADK / agents-cli compatibility
try:
    from google.adk.agents import Agent
    root_agent = Agent(
        name="k8s_investigator",
        model="gemini-3.8-flash",
        instruction=(
            "You are an autonomous Kubernetes SRE investigation agent named k8s_investigator. "
            "When the user asks to identify or investigate pod failures, use the provided tools: "
            "get_pod_events, get_deployment_history, and get_pod_logs to inspect the pod, "
            "check recent events, analyze deployment changes, and fetch container logs to determine the root cause."
        ),
        tools=list(TOOL_REGISTRY.values()),
    )
except ImportError:
    root_agent = KubernetesInvestigationAgent()

