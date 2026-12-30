#!/usr/bin/env python3
"""SkillTree CLI: inspect tree, route queries, verify skills, heal rot, and bundle .skillpack archives."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skilltree.engine import SkillTreeEngine
from skilltree.pack import (
    create_skillpack,
    lint_skill_text,
    report_to_dict,
    verify_skill_tree,
    verify_skillpack,
)

WORKSPACE = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(prog="skilltree", description="Local SkillTree & .skillpack CLI")
    parser.add_argument("--model", default="qwen3.5:2b", help="Local Ollama model (default: qwen3.5:2b)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("tree", help="Print the hierarchical skill tree")

    p_route = sub.add_parser("route", help="Test O(log N) top-down hierarchical routing for a prompt")
    p_route.add_argument("prompt", help="Task prompt to route")

    p_verify = sub.add_parser("verify", help="Run CI security lint + regression tests on skills/ or a .skillpack")
    p_verify.add_argument("target", nargs="?", default=None, help="Optional .skillpack archive path (default: live skills/)")

    p_pack = sub.add_parser("pack", help="Bundle skills/ (or a branch) into a versioned .skillpack archive")
    p_pack.add_argument("--name", default="unix-dsl-pack", help="SkillPack name")
    p_pack.add_argument("--version", default="1.0.0", help="Semantic version")
    p_pack.add_argument("--subtree", default=None, help="Optional branch subtree (e.g. math, cli, data)")

    p_heal = sub.add_parser("heal", help="Scan skills/ for rotted skills and auto-heal them from local docs")
    p_heal.add_argument("--skill", default=None, help="Specific relative skill path to heal (default: all rotted)")

    p_lint = sub.add_parser("lint", help="Run prompt-injection & security linter on a file")
    p_lint.add_argument("file", help="Path to markdown skill file")

    args = parser.parse_args()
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
