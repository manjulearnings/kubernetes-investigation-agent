import argparse
import sys
from pathlib import Path

# Ensure UTF-8 output encoding on Windows terminals
if sys.stdout.encoding != "utf-8" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr.encoding != "utf-8" and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from rich.console import Console
from .agent import KubernetesInvestigationAgent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="k8s-agent",
        description=(
            "Kubernetes Investigation Agent: Fetches logs from a Kubernetes pod via "
            "read_pod_logs or reads a log file / stdin, determines root causes, and "
            "delivers evidence-backed diagnostic reports."
        ),
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="-",
        metavar="pod_or_log_file",
        help="Kubernetes pod name, path to a log file, or '-' to read from standard input (default: -).",
    )
    parser.add_argument(
        "--pod",
        type=str,
        default=None,
        help="Explicit Kubernetes pod name to fetch logs from using read_pod_logs.",
    )
    parser.add_argument(
        "--log-file",
        type=str,
        default=None,
        help="Explicit path to a Kubernetes log file on disk to analyze.",
    )
    parser.add_argument(
        "-n", "--namespace",
        type=str,
        default=None,
        help="Kubernetes namespace of the pod (defaults to current kubectl context namespace).",
    )
    parser.add_argument(
        "-c", "--container",
        type=str,
        default=None,
        help="Container name inside the pod (for multi-container pods).",
    )
    parser.add_argument(
        "--tail",
        type=int,
        default=None,
        help="Number of recent log lines to fetch from the pod.",
    )
    parser.add_argument(
        "-p", "--previous",
        action="store_true",
        help="Fetch logs from the previous terminated container instance.",
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Only fetch logs newer than a relative duration (e.g., '5m', '1h').",
    )
    parser.add_argument(
        "--timestamps",
        action="store_true",
        help="Include RFC3339 timestamps in fetched pod logs.",
    )
    parser.add_argument(
        "--context",
        type=str,
        default=None,
        help="Kubectl context name to use when fetching pod logs.",
    )
    parser.add_argument(
        "-f", "--format",
        choices=["terminal", "markdown", "json"],
        default="terminal",
        help="Output format: 'terminal' (rich interactive CLI), 'markdown' (for docs/issues), or 'json' (machine readable).",
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=None,
        help="Optional path to write the output report (e.g., incident_report.md or report.json).",
    )
    parser.add_argument(
        "--gemini-api-key",
        type=str,
        default=None,
        help="Google Gemini API key (or set environment variable GEMINI_API_KEY).",
    )
    parser.add_argument(
        "--gemini-model",
        type=str,
        default=None,
        help="Gemini model to use (default: gemini-3.8-flash, or pass 'latest' for auto-discovery).",
    )
    parser.add_argument(
        "--force-gemini",
        action="store_true",
        help="Force Gemini AI diagnosis even for standard known Kubernetes errors.",
    )
    return parser


def _has_pod_flags(args: argparse.Namespace) -> bool:
    return any(
        [
            args.namespace is not None,
            args.container is not None,
            args.tail is not None,
            bool(args.previous),
            args.since is not None,
            bool(args.timestamps),
            args.context is not None,
        ]
    )


def main():
    parser = build_parser()
    args = parser.parse_args()
    console = Console(stderr=True)

    if args.pod and args.log_file:
        console.print("[bold red]Error:[/bold red] Cannot specify both --pod and --log-file.")
        sys.exit(1)

    if (args.pod or args.log_file) and args.target != "-":
        console.print("[bold red]Error:[/bold red] Do not combine positional target with --pod or --log-file.")
        sys.exit(1)

    agent = KubernetesInvestigationAgent(
        gemini_api_key=args.gemini_api_key,
        gemini_model=args.gemini_model,
        force_gemini=args.force_gemini,
    )

    try:
        if args.pod:
            report = agent.investigate(
                pod_name=args.pod,
                namespace=args.namespace,
                container=args.container,
                tail_lines=args.tail,
                previous=args.previous,
                since=args.since,
                timestamps=args.timestamps,
                context=args.context,
            )
        elif args.log_file:
            if _has_pod_flags(args):
                console.print("[bold red]Error:[/bold red] Pod options (-n, -c, --tail, -p, --since, --timestamps, --context) cannot be used with --log-file.")
                sys.exit(1)
            log_path = Path(args.log_file)
            if not log_path.exists():
                console.print(f"[bold red]Error:[/bold red] Log file '{args.log_file}' does not exist.")
                sys.exit(1)
            report = agent.investigate_file(log_path)
        elif args.target == "-":
            if _has_pod_flags(args):
                console.print("[bold red]Error:[/bold red] Pod name is required when using Kubernetes pod flags.")
                sys.exit(1)
            if sys.stdin.isatty():
                console.print("[yellow]Reading logs from standard input. Paste logs and press Ctrl+Z (Windows) or Ctrl+D (Unix) to finish:[/yellow]")
            raw_stdin = sys.stdin.read()
            report = agent.investigate_logs(raw_stdin, source_name="stdin")
        elif not _has_pod_flags(args) and Path(args.target).is_file():
            report = agent.investigate_file(Path(args.target))
        else:
            report = agent.investigate(
                pod_name=args.target,
                namespace=args.namespace,
                container=args.container,
                tail_lines=args.tail,
                previous=args.previous,
                since=args.since,
                timestamps=args.timestamps,
                context=args.context,
            )

        # Output formatting
        if args.format == "terminal":
            if args.output:
                # If writing terminal format to file, write markdown instead
                content = agent.to_markdown(report)
                Path(args.output).write_text(content, encoding="utf-8")
                console.print(f"[bold green]Report saved to:[/bold green] {args.output}")
            else:
                agent.print_terminal_report(report)
        elif args.format == "markdown":
            md_output = agent.to_markdown(report)
            if args.output:
                Path(args.output).write_text(md_output, encoding="utf-8")
                console.print(f"[bold green]Markdown report saved to:[/bold green] {args.output}")
            else:
                sys.stdout.write(md_output + "\n")
        elif args.format == "json":
            json_output = agent.to_json(report)
            if args.output:
                Path(args.output).write_text(json_output, encoding="utf-8")
                console.print(f"[bold green]JSON report saved to:[/bold green] {args.output}")
            else:
                sys.stdout.write(json_output + "\n")

    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:
        console.print(f"[bold red]Investigation failed:[/bold red] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
