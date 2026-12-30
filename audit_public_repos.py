#!/usr/bin/env python3
"""
Audit 20 popular public GitHub agent-skill & Cursor-rules repositories using SkillTree's
100% static (parse-only, zero untrusted code execution) auditor.

Shallow-clones each repo into .tmp/public_audit/, audits all discovered SKILL.md, .mdc,
CLAUDE.md, AGENTS.md, and skills/*.md files, immediately removes the clone to conserve disk,
and saves the full structured findings to audit_results/public_20_repos_audit.json.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from skilltree.audit import audit_report_to_dict, audit_repository

WORKSPACE = Path(__file__).resolve().parent
GH_BIN = "/Users/arjundevane/.gemini/config/plugins/github/skills/github/scripts/gh"

TARGET_REPOS: list[tuple[str, int]] = [
    ("obra/superpowers", 345647),
    ("anthropics/skills", 213556),
    ("Leonxlnx/taste-skill", 135085),
    ("addyosmani/agent-skills", 127458),
    ("cloudflare/security-audit-skill", 91182),
    ("mvanhorn/last30days-skill", 88800),
    ("blader/humanizer", 85786),
    ("ComposioHQ/awesome-claude-skills", 82479),
    ("K-Dense-AI/scientific-agent-skills", 62170),
    ("vercel-labs/skills", 45711),
    ("wshobson/agents", 44266),
    ("github/awesome-copilot", 42556),
    ("heydamir/unslop", 35290),
    ("alirezarezvani/claude-skills", 31763),
    ("nidhinjs/prompt-master", 17574),
    ("Jakeschincariol/day-trader-skill", 13809),
    ("SnailSploit/Claude-Red", 13714),
    ("Jeffallan/claude-skills", 12844),
    ("SawyerHood/dev-browser", 6798),
    ("sanjeed5/awesome-cursor-rules-mdc", 3586),
]


def shallow_clone(repo: str, dest: Path) -> tuple[bool, str]:
    if dest.exists():
        shutil.rmtree(dest)
    try:
        proc = subprocess.run(
            [GH_BIN, "repo", "clone", repo, str(dest), "--", "--depth=1", "--single-branch"],
            text=True,
            capture_output=True,
            timeout=90,
        )
        if proc.returncode == 0:
            return True, "OK"
        return False, proc.stderr.strip()[:200]
    except Exception as e:
        return False, str(e)


def main() -> int:
    tmp_root = WORKSPACE / ".tmp" / "public_audit"
    tmp_root.mkdir(parents=True, exist_ok=True)
    out_dir = WORKSPACE / "audit_results"
    out_dir.mkdir(exist_ok=True)

    results = []
    agg_skills = 0
    agg_tokens = 0
    agg_with_tests = 0
    agg_bloated = 0
    agg_cb_checked = 0
    agg_cb_broken = 0
    agg_crit = 0
    agg_warn = 0
    agg_info = 0
    agg_rules: dict[str, int] = {}

    print(f"=== Auditing {len(TARGET_REPOS)} Popular Public Agent-Skill Repos (Static Parse-Only) ===", flush=True)
    t_start = time.perf_counter()

    for idx, (repo, stars) in enumerate(TARGET_REPOS, 1):
        safe_name = repo.replace("/", "__")
        dest = tmp_root / safe_name
        print(f"\n[{idx:02d}/{len(TARGET_REPOS)}] {repo} ({stars:,} stars)...", flush=True)
        ok, err = shallow_clone(repo, dest)
        if not ok:
            print(f"  -> CLONE FAILED: {err}", flush=True)
            results.append({"repo": repo, "stars": stars, "clone_ok": False, "error": err})
            continue

        try:
            rep = audit_repository(dest, repo_name=repo)
            d = audit_report_to_dict(rep)
            d["stars"] = stars
            d["clone_ok"] = True
            # Keep detailed findings for critical/warning + sample info to keep JSON crisp
            compact_findings = []
            for s in rep.skill_summaries:
                for f in s.findings:
                    if f.severity in ("critical", "warning") or f.category == "rot":
                        compact_findings.append({
                            "file": f.file,
                            "line": f.line,
                            "category": f.category,
                            "severity": f.severity,
                            "rule": f.rule,
                            "message": f.message,
                            "snippet": f.snippet,
                        })
            # Save top bloated files too
            top_bloated = sorted(
                [{"path": s.path, "tokens": s.tokens, "ecosystem": s.ecosystem} for s in rep.skill_summaries],
                key=lambda x: x["tokens"],
                reverse=True,
            )[:5]
            results.append({
                "repo": repo,
                "stars": stars,
                "clone_ok": True,
                "skills_found": rep.skills_found,
                "total_tokens": rep.total_tokens,
                "avg_tokens_per_skill": rep.avg_tokens_per_skill,
                "max_tokens_skill": rep.max_tokens_skill,
                "skills_with_tests": rep.skills_with_tests,
                "skills_bloated": rep.skills_bloated,
                "code_blocks_checked": rep.code_blocks_checked,
                "code_blocks_broken": rep.code_blocks_broken,
                "critical_findings": rep.critical_findings,
                "warning_findings": rep.warning_findings,
                "info_findings": rep.info_findings,
                "passed": rep.passed,
                "rule_counts": rep.rule_counts,
                "top_bloated": top_bloated,
                "findings_sample": compact_findings[:40],
            })

            agg_skills += rep.skills_found
            agg_tokens += rep.total_tokens
            agg_with_tests += rep.skills_with_tests
            agg_bloated += rep.skills_bloated
            agg_cb_checked += rep.code_blocks_checked
            agg_cb_broken += rep.code_blocks_broken
            agg_crit += rep.critical_findings
            agg_warn += rep.warning_findings
            agg_info += rep.info_findings
            for k, v in rep.rule_counts.items():
                agg_rules[k] = agg_rules.get(k, 0) + v

            status = "PASS" if rep.passed else "FAIL"
            print(
                f"  -> [{status}] skills={rep.skills_found} | tests={rep.skills_with_tests} | "
                f"tok={rep.total_tokens:,} (max={rep.max_tokens_skill:,}, bloated={rep.skills_bloated}) | "
                f"code={rep.code_blocks_broken}/{rep.code_blocks_checked} broken | "
                f"crit={rep.critical_findings} warn={rep.warning_findings}",
                flush=True,
            )
            if rep.rule_counts:
                top_r = ", ".join(f"{k}={v}" for k, v in list(rep.rule_counts.items())[:5])
                print(f"     rules: {top_r}", flush=True)
        finally:
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)

    # Clean up tmp_root
    if tmp_root.exists():
        shutil.rmtree(tmp_root, ignore_errors=True)

    elapsed = round(time.perf_counter() - t_start, 1)
    summary = {
        "audited_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": elapsed,
        "repos_targeted": len(TARGET_REPOS),
        "repos_cloned": sum(1 for r in results if r.get("clone_ok")),
        "repos_with_critical": sum(1 for r in results if r.get("critical_findings", 0) > 0),
        "repos_with_broken_code": sum(1 for r in results if r.get("code_blocks_broken", 0) > 0),
        "repos_with_bloat": sum(1 for r in results if r.get("skills_bloated", 0) > 0),
        "total_skills_audited": agg_skills,
        "total_tokens_across_skills": agg_tokens,
        "total_skills_with_embedded_tests": agg_with_tests,
        "total_skills_bloated_ge_1500": agg_bloated,
        "total_code_blocks_checked": agg_cb_checked,
        "total_code_blocks_broken": agg_cb_broken,
        "total_critical_findings": agg_crit,
        "total_warning_findings": agg_warn,
        "total_info_findings": agg_info,
        "rule_counts": dict(sorted(agg_rules.items(), key=lambda kv: kv[1], reverse=True)),
        "repos": results,
    }

    out_path = out_dir / "public_20_repos_audit.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n" + "=" * 78)
    print(f"AGGREGATE SUMMARY ({summary['repos_cloned']}/{len(TARGET_REPOS)} repos, {elapsed}s)")
    print("=" * 78)
    print(f"  Total skills audited:       {agg_skills:,} (with embedded tests: {agg_with_tests}/{agg_skills})")
    print(f"  Total skill context tokens: ~{agg_tokens:,} (bloated >=1500 tok: {agg_bloated})")
    print(f"  Code blocks checked:        {agg_cb_checked:,} (broken syntax: {agg_cb_broken})")
    print(f"  Critical security findings: {agg_crit} across {summary['repos_with_critical']} repos")
    print(f"  Warning findings:           {agg_warn}")
    print(f"  Top rules:                  {list(summary['rule_counts'].items())[:10]}")
    print(f"\nSaved full JSON to: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
