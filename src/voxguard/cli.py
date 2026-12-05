"""Command-line interface for VoxGuard.

Invariants upheld:
- Deterministic exit codes: 0 success, 1 internal error, 2 invalid input,
  3 policy lint failure, 4 invariant failure.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from voxguard import __version__
from voxguard.policy.lint import DEFAULT_PACK_REL, lint_policy_file

EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_INVALID_INPUT = 2
EXIT_POLICY_LINT = 3
EXIT_INVARIANT = 4


def _run_policy_lint(args: argparse.Namespace) -> int:
    pack_path = Path(args.pack)
    repo_root = Path(args.repo_root) if args.repo_root else Path.cwd()
    result = lint_policy_file(pack_path, repo_root=repo_root)
    if result.ok and result.pack is not None:
        print(
            f"policy-lint OK: {result.pack.pack_id} v{result.pack.version} "
            f"({len(result.pack.rules)} rules, sha256={result.pack.pack_hash[:12]})"
        )
        return EXIT_OK
    for issue in result.issues:
        print(f"policy-lint ERROR [{issue.rule_id}] {issue.code}: {issue.message}")
    return EXIT_POLICY_LINT


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    """Add common arguments to a subparser."""
    parser.add_argument(
        "--pack",
        default=str(DEFAULT_PACK_REL),
        help="Path to the YAML policy pack.",
    )
    parser.add_argument(
        "--repo-root",
        default=None,
        help="Repository root used to resolve relative fixture paths.",
    )


def _add_lint_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add policy-lint subparser."""
    lint_p = subparsers.add_parser("policy-lint", help="Lint a YAML policy pack.")
    lint_p.add_argument(
        "--pack",
        default=str(DEFAULT_PACK_REL),
        help="Path to the YAML policy pack.",
    )
    lint_p.add_argument(
        "--repo-root",
        default=None,
        help="Repository root used to resolve relative fixture paths.",
    )


def _add_audit_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add audit subparser."""
    audit_p = subparsers.add_parser("audit", help="Audit canonical JSONL files for compliance.")
    audit_p.add_argument(
        "input",
        help="Path to a canonical JSONL file or directory containing JSONL/JSON files.",
    )
    _add_common_args(audit_p)
    audit_p.add_argument(
        "--output",
        "-o",
        default=None,
        help="Output file path for JSON results (default: stdout).",
    )


def _add_subcommand_parsers(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add subcommand parsers."""
    from voxguard.cli_demo import add_demo_parser as _add_demo_parser
    from voxguard.cli_eval import add_eval_parser as _add_eval_parser
    from voxguard.cli_gen import add_gen_parser as _add_gen_parser

    _add_demo_parser(subparsers)
    _add_gen_parser(subparsers)
    _add_eval_parser(subparsers)

    # check-invariants subcommand
    subparsers.add_parser(
        "check-invariants",
        help="Run invariant checks and print status table.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level VoxGuard CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="voxguard",
        description="Deterministic, fail-closed streaming compliance auditor for AI voice agents.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"voxguard {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    _add_lint_parser(subparsers)
    _add_audit_parser(subparsers)

    from voxguard.cli_demo import add_demo_parser as _add_demo_parser
    from voxguard.cli_eval import add_eval_parser as _add_eval_parser
    from voxguard.cli_gen import add_gen_parser as _add_gen_parser

    _add_demo_parser(subparsers)
    _add_gen_parser(subparsers)
    _add_eval_parser(subparsers)

    # check-invariants subcommand
    subparsers.add_parser(
        "check-invariants",
        help="Run invariant checks and print status table.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the VoxGuard CLI and return a deterministic exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "policy-lint":
        return _run_policy_lint(args)
    if args.command == "audit":
        from voxguard.cli_audit import run_audit

        return run_audit(args)
    if args.command == "demo":
        from voxguard.cli_demo import run_demo

        return run_demo(args)
    if args.command == "gen":
        from voxguard.cli_gen import run_gen

        return run_gen(args)
    if args.command == "eval":
        from voxguard.cli_eval import run_eval

        return run_eval(args)
    if args.command == "check-invariants":
        from voxguard.cli_check_invariants import check_invariants

        return check_invariants()
    if args.command is None:
        parser.print_help()
    return EXIT_OK
