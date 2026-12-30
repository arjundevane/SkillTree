#!/usr/bin/env python3
"""SkillTree CLI: inspect tree, route queries, verify skills, audit SKILL.md/.cursor/rules repos, heal rot, and bundle .skillpack archives."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skilltree.audit import (
    audit_report_to_dict,
    audit_repository,
    format_github_annotations,
)
from skilltree.engine import SkillTreeEngine
from skilltree.pack import (
    create_skillpack,
    lint_skill_text,
    report_to_dict,
    verify_skill_tree,
    verify_skillpack,
)

WORKSPACE = Path(__file__).resolve().parent


def _print_audit_text(rep) -> None:
    status = "PASS" if rep.passed else "FAIL"
    print(f"=== SkillTree Audit [{status}]: {rep.repo_name} ===")
    print(
        f"  Skills discovered:   {rep.skills_found} "
        f"(with executable tests: {rep.skills_with_tests}/{rep.skills_found})"
    )
    print(
        f"  Context budget:      ~{rep.total_tokens:,} total tok "
        f"(avg {rep.avg_tokens_per_skill:,}/skill, max {rep.max_tokens_skill:,}, bloated>=1500: {rep.skills_bloated})"
    )
    print(
        f"  Code blocks checked: {rep.code_blocks_checked} "
        f"(broken syntax: {rep.code_blocks_broken})"
    )
    print(
        f"  Findings:            {rep.critical_findings} critical | "
        f"{rep.warning_findings} warning | {rep.info_findings} info"
    )
    if rep.rule_counts:
        top = ", ".join(f"{k}={v}" for k, v in list(rep.rule_counts.items())[:8])
        print(f"  Top rules:           {top}")
    # Print critical and warning findings (capped for readability)
    shown = 0
    for s in rep.skill_summaries:
        for f in s.findings:
            if f.severity in ("critical", "warning"):
                tag = "CRIT" if f.severity == "critical" else "WARN"
                snip = f" | {f.snippet!r}" if f.snippet else ""
                print(f"  [{tag}] {f.file}:{f.line} ({f.rule}) — {f.message}{snip}")
                shown += 1
                if shown >= 25:
                    print("  ... (more findings omitted; use --json for full list)")
                    return


def main() -> int:
    parser = argparse.ArgumentParser(prog="skilltree", description="Local SkillTree & .skillpack CLI")
    parser.add_argument("--model", default="gemma4:e4b-8k", help="Local Ollama model (default: gemma4:e4b-8k)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("tree", help="Print the hierarchical skill tree")

    p_route = sub.add_parser("route", help="Test O(log N) top-down hierarchical routing for a prompt")
    p_route.add_argument("prompt", help="Task prompt to route")

    p_verify = sub.add_parser("verify", help="Run CI security lint + regression tests on skills/, a .skillpack, or any SKILL.md/.cursor/rules repo")
    p_verify.add_argument("target", nargs="?", default=None, help="Optional .skillpack archive or directory path (default: live skills/)")
    p_verify.add_argument("--standard", action="store_true", help="Audit standard SKILL.md / .cursor/rules / CLAUDE.md files in target directory")
    p_verify.add_argument("--fail-on-warning", action="store_true", help="Exit 1 on warnings as well as critical findings")
    p_verify.add_argument("--github-annotations", action="store_true", help="Emit GitHub Actions ::error / ::warning annotations")
    p_verify.add_argument("--json", dest="as_json", action="store_true", help="Output machine-readable JSON")

    p_audit = sub.add_parser("audit", help="Static security, bloat, schema, syntax, and rot audit for any SKILL.md / .cursor/rules / CLAUDE.md repo")
    p_audit.add_argument("path", nargs="?", default=".", help="Path to repo or skill file (default: current directory)")
    p_audit.add_argument("--name", default=None, help="Optional display name for the repo")
    p_audit.add_argument("--fail-on-warning", action="store_true", help="Exit 1 on warnings as well as critical findings")
    p_audit.add_argument("--github-annotations", action="store_true", help="Emit GitHub Actions ::error / ::warning annotations")
    p_audit.add_argument("--json", dest="as_json", action="store_true", help="Output machine-readable JSON")

    p_pack = sub.add_parser("pack", help="Bundle skills/ (or a branch) into a versioned .skillpack archive")
    p_pack.add_argument("--name", default="unix-dsl-pack", help="SkillPack name")
    p_pack.add_argument("--version", default="1.0.0", help="Semantic version")
    p_pack.add_argument("--subtree", default=None, help="Optional branch subtree (e.g. math, cli, data)")

    p_heal = sub.add_parser("heal", help="Scan skills/ for rotted skills and auto-heal them from local docs")
    p_heal.add_argument("--skill", default=None, help="Specific relative skill path to heal (default: all rotted)")

    p_lint = sub.add_parser("lint", help="Run prompt-injection & security linter on a file")
    p_lint.add_argument("file", help="Path to markdown skill file")

    args = parser.parse_args()

    # Pure static audit requires zero Ollama connection
    if args.cmd == "audit" or (args.cmd == "verify" and args.standard):
        target_path = Path(args.path if args.cmd == "audit" else (args.target or ".")).resolve()
        rep = audit_repository(
            target_path,
            repo_name=getattr(args, "name", None),
            fail_on_warning=args.fail_on_warning,
        )
        if args.github_annotations:
            ann = format_github_annotations(rep)
            if ann:
                print(ann)
        if args.as_json:
            print(json.dumps(audit_report_to_dict(rep), indent=2))
        else:
            _print_audit_text(rep)
        return 0 if rep.passed else 1

    engine = SkillTreeEngine(WORKSPACE, model=args.model, think=False)

    if args.cmd == "tree":
        print(engine.store.render_ascii_tree())
        return 0

    if args.cmd == "route":
        res = engine.router.route(args.prompt)
        print(f"Cache hit: {res.cache_hit} | Hops: {len(res.steps)} | Inspected: {res.nodes_inspected} nodes (of {res.total_leaves_in_tree} leaves)")
        for idx, s in enumerate(res.steps, 1):
            print(f"  Hop {idx} [{s.directory}]: shown={s.candidates_shown} -> selected={s.selected} ({s.elapsed_s}s, {s.prompt_tokens+s.completion_tokens} tok)")
        print("Matched skills:", [s.rel_path for s in res.skills])
        return 0

    if args.cmd == "verify":
        if args.target and args.target.endswith(".skillpack"):
            rep = verify_skillpack(Path(args.target), WORKSPACE, engine.verifier)
        elif args.target and Path(args.target).is_dir() and not (Path(args.target) / "_index.md").exists():
            # Automatically run standard SKILL.md / .cursor/rules audit on non-SkillTree directories
            aud = audit_repository(Path(args.target).resolve(), fail_on_warning=args.fail_on_warning)
            if args.github_annotations:
                ann = format_github_annotations(aud)
                if ann:
                    print(ann)
            if args.as_json:
                print(json.dumps(audit_report_to_dict(aud), indent=2))
            else:
                _print_audit_text(aud)
            return 0 if aud.passed else 1
        else:
            rep = verify_skill_tree(engine.store, engine.verifier)
        print(json.dumps(report_to_dict(rep), indent=2))
        return 0 if rep.passed else 1

    if args.cmd == "pack":
        archive, manifest = create_skillpack(
            engine.store,
            engine.verifier,
            pack_name=args.name,
            version=args.version,
            output_dir=WORKSPACE / "packs",
            subtree=args.subtree,
        )
        print(f"Created SkillPack: {archive}")
        print(json.dumps(manifest, indent=2))
        return 0

    if args.cmd == "heal":
        rep = verify_skill_tree(engine.store, engine.verifier)
        targets = [args.skill] if args.skill else rep.rotted_skills
        if not targets:
            print("All skills healthy — nothing to heal.")
            return 0
        for rel in targets:
            doc = engine.store.parse_skill(engine.skills_dir / rel)
            tr = engine.verifier.verify_skill_document(doc)
            out = engine.distiller.heal_skill(doc, failure_reason="; ".join(tr.failures) or "Manual heal requested")
            print(f"[{rel}] healed={out.success} | {out.reason}")
            if not out.success:
                return 1
        return 0

    if args.cmd == "lint":
        p = Path(args.file)
        lr = lint_skill_text(p.read_text(encoding="utf-8"), path_label=str(p))
        print(f"Lint passed: {lr.passed}")
        for f in lr.findings:
            print(f"  [{f.severity.upper()}] {f.rule}: {f.message}")
        return 0 if lr.passed else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
