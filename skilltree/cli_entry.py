"""Installable CLI entrypoint wrapper (`skilltree` console script)."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def main() -> int:
    # Delegate to root cli.py when running from repo checkout, or run minimal standalone audit/verify
    repo_cli = Path(__file__).resolve().parent.parent / "cli.py"
    if repo_cli.exists():
        spec = importlib.util.spec_from_file_location("skilltree_root_cli", repo_cli)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return int(mod.main())
    # Fallback when installed as wheel without root cli.py
    import argparse
    import json
    from .audit import audit_report_to_dict, audit_repository, format_github_annotations

    parser = argparse.ArgumentParser(prog="skilltree")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("audit")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--fail-on-warning", action="store_true")
    p.add_argument("--github-annotations", action="store_true")
    p.add_argument("--json", dest="as_json", action="store_true")
    args = parser.parse_args()
    rep = audit_repository(Path(args.path).resolve(), fail_on_warning=args.fail_on_warning)
    if args.github_annotations:
        ann = format_github_annotations(rep)
        if ann:
            print(ann)
    print(json.dumps(audit_report_to_dict(rep), indent=2))
    return 0 if rep.passed else 1
