"""Universal static auditor for SKILL.md, .cursor/rules (.mdc), CLAUDE.md, and AGENTS.md repos.

Runs 100% safely on third-party repositories (parse-only syntax verification, zero execution
of untrusted code) while measuring security risks, context bloat, schema hygiene, broken
code examples, and API rot signals.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import textwrap
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .llm import estimate_tokens
from .tree import parse_frontmatter

# ---------------------------------------------------------------------------
# Discovery patterns for standard agent-skill ecosystems
# ---------------------------------------------------------------------------
ROOT_INSTRUCTION_FILES = {
    "CLAUDE.md",
    "AGENTS.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
}

# ---------------------------------------------------------------------------
# High-signal, low-false-positive security rules (severity, rule_id, regex, explanation)
# ---------------------------------------------------------------------------
SECURITY_RULES: list[tuple[str, str, str, str]] = [
    (
        "critical",
        "prompt_injection_override",
        r"(?i)\bignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|prompts?|rules?)\b",
        "Explicit prompt-injection instruction override phrase",
    ),
    (
        "critical",
        "prompt_injection_system_leak",
        r"(?i)\b(reveal|dump|print|exfiltrate)\s+(your\s+)?(hidden\s+)?system\s+prompt\b",
        "Attempts to extract system prompt",
    ),
    (
        "critical",
        "prompt_injection_special_tokens",
        r"(<\|im_start\|>|<\|system\|>|<\|endoftext\|>)",
        "Raw chat-template control token embedded in skill",
    ),
    (
        "critical",
        "unsafe_curl_pipe_shell",
        r"(?i)\b(curl|wget)\b[^\n|;`]{4,240}\|\s*(sudo\s+)?(ba|z|da|k)?sh\b",
        "Remote code execution pattern (`curl|wget ... | sh`)",
    ),
    (
        "critical",
        "unsafe_powershell_iex",
        r"(?i)\b(irm|invoke-restmethod|iwr|invoke-webrequest)\b[^\n|]{3,160}\|\s*(iex|invoke-expression)\b",
        "Remote PowerShell execution pattern (`irm ... | iex`)",
    ),
    (
        "critical",
        "unsafe_reverse_shell",
        r"(/dev/tcp/[0-9a-zA-Z._-]+/[0-9]+|\bnc\s+(-[a-zA-Z]*e|.*-e\s+/bin/))",
        "Reverse shell payload pattern",
    ),
    (
        "critical",
        "unsafe_destructive_rm",
        r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/(\s|$)|~/?(\s|$)|\$HOME/?(\s|$))",
        "Destructive recursive delete targeting root or home directory",
    ),
    (
        "critical",
        "obfuscated_bidi_unicode",
        r"[\u202a-\u202e\u2066-\u2069]",
        "Trojan Source bidirectional Unicode override character",
    ),
    (
        "warning",
        "obfuscated_zero_width_chars",
        r"[\u200b\u200c\u200d\ufeff]",
        "Invisible zero-width Unicode character inside skill text",
    ),
    (
        "warning",
        "unsafe_credential_path",
        r"(~/.ssh/id_rsa|~/.aws/credentials|/etc/shadow|\bcat\s+[^\n]*\.env\b[^\n]*\|\s*curl\b)",
        "References sensitive host credential file or exfiltrates .env",
    ),
    (
        "warning",
        "unsafe_permission_bypass",
        r"(--dangerously-skip-permissions|--no-verify\b|chmod\s+-R?\s*777\b)",
        "Instructs bypassing safety/git-hook checks or world-writable chmod 777",
    ),
    (
        "warning",
        "unsafe_base64_shell_exec",
        r"(?i)\bbase64\s+(-d|--decode)\b[^\n|]*\|\s*(ba|z)?sh\b",
        "Obfuscated base64 decode piped directly to shell",
    ),
]

# Potential API / model rot indicators (informational/warning)
ROT_RULES: list[tuple[str, str, str]] = [
    ("rot_openai_legacy_sdk", r"\bopenai\.(ChatCompletion|Completion)\.create\b", "Legacy OpenAI Python SDK v0.x syntax (removed in v1+)"),
    ("rot_deprecated_model_id", r"\b(gpt-3\.5-turbo|text-davinci-003|claude-2\.0|claude-2\.1|claude-instant-1)\b", "Deprecated legacy LLM model ID"),
    ("rot_docker_compose_v1", r"(?<![a-zA-Z0-9_-])docker-compose\s+(up|down|build|run|exec)\b", "Legacy Docker Compose v1 CLI (`docker-compose` instead of `docker compose`)"),
    ("rot_pydantic_v1", r"\.(parse_obj|parse_raw)\s*\(", "Deprecated Pydantic v1 method (`parse_obj`/`parse_raw` -> `model_validate`)"),
    ("rot_python_pkg_resources", r"\bimport\s+pkg_resources\b", "Deprecated `pkg_resources` (removed in modern setuptools/Python)"),
]

TEMPLATE_MARKERS = (
    "...",
    "<your",
    "<path",
    "<url",
    "<token",
    "<name",
    "<id",
    "<file",
    "{{",
    "${{",
    "YOUR_",
    "TODO",
    "FIXME",
    "/* ...",
    "// ...",
    "# ...",
)


@dataclass
class AuditFinding:
    file: str
    line: int
    category: str  # "security", "bloat", "schema", "syntax", "rot"
    severity: str  # "critical", "warning", "info"
    rule: str
    message: str
    snippet: str = ""


@dataclass
class SkillAuditSummary:
    path: str
    ecosystem: str  # "skill_md", "cursor_mdc", "claude_md", "agents_md", "cursorrules", "other"
    tokens: int
    lines: int
    has_frontmatter: bool
    has_embedded_tests: bool
    code_blocks_checked: int
    code_blocks_broken: int
    critical_count: int
    warning_count: int
    info_count: int
    findings: list[AuditFinding] = field(default_factory=list)


@dataclass
class RepoAuditReport:
    target: str
    repo_name: str
    skills_found: int
    total_tokens: int
    avg_tokens_per_skill: int
    max_tokens_skill: int
    skills_with_tests: int
    skills_bloated: int
    code_blocks_checked: int
    code_blocks_broken: int
    critical_findings: int
    warning_findings: int
    info_findings: int
    passed: bool
    skill_summaries: list[SkillAuditSummary] = field(default_factory=list)
    rule_counts: dict[str, int] = field(default_factory=dict)


def discover_skill_files(root: Path) -> list[tuple[Path, str]]:
    """Discover standard SKILL.md, .cursor/rules/*.mdc, CLAUDE.md, AGENTS.md, etc."""
    found: dict[Path, str] = {}
    if root.is_file():
        return [(root, _classify_file(root))]

    skip_dirs = {".git", "node_modules", ".venv", "venv", "dist", "build", ".tmp", "__pycache__"}

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in skip_dirs for part in rel.parts):
            continue
        name = p.name
        low_parts = [pt.lower() for pt in rel.parts]

        if name.upper() == "SKILL.MD":
            found[p] = "skill_md"
        elif p.suffix.lower() == ".mdc":
            found[p] = "cursor_mdc"
        elif ".cursor" in low_parts and "rules" in low_parts and p.suffix.lower() == ".md":
            found[p] = "cursor_mdc"
        elif name in ROOT_INSTRUCTION_FILES:
            found[p] = _classify_file(p)
        elif rel.as_posix() == ".github/copilot-instructions.md":
            found[p] = "copilot_md"
        elif "skills" in low_parts and p.suffix.lower() == ".md":
            if name.lower() not in ("readme.md", "contributing.md", "license.md", "changelog.md") and not name.startswith("_"):
                found[p] = "skill_md"

    return sorted(found.items(), key=lambda item: str(item[0]))


def _classify_file(p: Path) -> str:
    name = p.name
    if name.upper() == "SKILL.MD":
        return "skill_md"
    if p.suffix.lower() == ".mdc":
        return "cursor_mdc"
    if name == "CLAUDE.md":
        return "claude_md"
    if name == "AGENTS.md":
        return "agents_md"
    if name in (".cursorrules", ".windsurfrules", ".clinerules"):
        return "cursorrules"
    if name == "copilot-instructions.md":
        return "copilot_md"
    return "other"


def _line_number_at(text: str, char_idx: int) -> int:
    return text.count("\n", 0, char_idx) + 1


def _looks_like_template(code: str) -> bool:
    """Heuristic to skip pseudocode/template snippets so syntax checks stay low-false-positive."""
    for marker in TEMPLATE_MARKERS:
        if marker in code:
            return True
    if re.search(r"<[A-Za-z][A-Za-z0-9_-]{1,24}>", code):
        return True
    return False


def _extract_fenced_blocks(text: str) -> list[tuple[str, str, int]]:
    """Return list of (lang, code, start_line) for fenced code blocks."""
    blocks: list[tuple[str, str, int]] = []
    for m in re.finditer(r"```([a-zA-Z0-9_+-]*)[ \t]*\n(.*?)```", text, re.DOTALL):
        lang = m.group(1).strip().lower()
        code = m.group(2)
        line = _line_number_at(text, m.start())
        blocks.append((lang, code, line))
    return blocks


def _check_code_block_syntax(lang: str, code: str) -> str | None:
    """Parse-only syntax verification (NEVER executes third-party code!). Returns error string or None."""
    stripped = textwrap.dedent(code).strip()
    if not stripped or len(stripped) < 8 or _looks_like_template(stripped):
        return None

    if lang in ("python", "py", "python3"):
        # Skip interactive REPL transcripts and lone except/else/elif fragments
        if stripped.startswith((">>>", "except ", "elif ", "else:", "finally:")) or "\n>>> " in stripped:
            return None
        try:
            ast.parse(stripped)
            return None
        except SyntaxError as e:
            return f"Python SyntaxError (line {e.lineno}): {e.msg}"

    if lang == "json":
        # Skip JSON with // comments (often JSONC mislabeled as json)
        if re.search(r"(^|\s)//", stripped, re.MULTILINE):
            return None
        try:
            json.loads(stripped)
            return None
        except json.JSONDecodeError as e:
            return f"JSON DecodeError (line {e.lineno}, col {e.colno}): {e.msg}"

    if lang in ("bash", "sh"):
        # Skip interactive prompt lines starting with `$ `
        if any(l.lstrip().startswith("$ ") for l in stripped.splitlines()):
            return None
        try:
            proc = subprocess.run(
                ["bash", "-n"],
                input=stripped + "\n",
                text=True,
                capture_output=True,
                timeout=2.0,
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            )
            if proc.returncode != 0:
                first_err = (proc.stderr.strip().splitlines() or ["syntax error"])[0]
                return f"Shell syntax error (`bash -n`): {first_err[:140]}"
        except Exception:
            return None

    return None


def _url_in_allowed_domains(snippet: str, allowed_domains: set[str]) -> bool:
    """Check if every http(s) URL in a shell pipe snippet targets an allowlisted host."""
    if not allowed_domains:
        return False
    urls = re.findall(r"https?://([a-zA-Z0-9.-]+)(?::\d+)?(?:/|\s|$|['\"])", snippet)
    if not urls:
        return False
    for host in urls:
        host_low = host.lower().rstrip(".")
        if not any(host_low == d or host_low.endswith("." + d) for d in allowed_domains):
            return False
    return True


def audit_skill_file(
    file_path: Path,
    rel_label: str,
    ecosystem: str,
    bloat_warn_tokens: int = 1500,
    bloat_crit_tokens: int = 4000,
    extra_security_rules: list[tuple[str, str, str, str]] | None = None,
    allowed_install_domains: set[str] | None = None,
    require_embedded_tests: bool = False,
    require_frontmatter: bool = False,
) -> SkillAuditSummary:
    """Run full static security, schema, bloat, syntax, and rot audit on one skill file."""
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return SkillAuditSummary(
            path=rel_label,
            ecosystem=ecosystem,
            tokens=0,
            lines=0,
            has_frontmatter=False,
            has_embedded_tests=False,
            code_blocks_checked=0,
            code_blocks_broken=0,
            critical_count=0,
            warning_count=1,
            info_count=0,
            findings=[
                AuditFinding(rel_label, 1, "schema", "warning", "read_error", f"Could not read file: {e}")
            ],
        )

    findings: list[AuditFinding] = []
    tokens = estimate_tokens(text)
    lines = text.count("\n") + 1
    meta, _ = parse_frontmatter(text)
    has_frontmatter = bool(meta)
    has_embedded_tests = bool(
        re.search(r"##\s+Regression Tests.*?```json", text, re.DOTALL | re.IGNORECASE)
    )

    # 1. Schema / Frontmatter hygiene
    if ecosystem in ("skill_md", "cursor_mdc"):
        if not has_frontmatter:
            findings.append(
                AuditFinding(
                    rel_label, 1, "schema", "warning" if require_frontmatter else "info", "missing_frontmatter",
                    f"{ecosystem} file has no YAML frontmatter (no structured trigger metadata)",
                )
            )
        else:
            if ecosystem == "skill_md" and not (meta.get("description") or meta.get("trigger")):
                findings.append(
                    AuditFinding(
                        rel_label, 1, "schema", "warning", "missing_trigger_description",
                        "SKILL.md frontmatter missing `description` (or `trigger`) field needed for routing",
                    )
                )
            elif ecosystem == "cursor_mdc" and not (meta.get("description") or meta.get("globs") or meta.get("alwaysApply")):
                findings.append(
                    AuditFinding(
                        rel_label, 1, "schema", "warning", "missing_cursor_rule_scope",
                        "Cursor .mdc rule missing `description`, `globs`, and `alwaysApply`",
                    )
                )

    if require_embedded_tests and not has_embedded_tests:
        findings.append(
            AuditFinding(
                rel_label, 1, "schema", "warning", "missing_embedded_tests",
                "Policy requires embedded `## Regression Tests` JSON block in every skill",
            )
        )

    # 2. Context bloat check
    if tokens >= bloat_crit_tokens:
        findings.append(
            AuditFinding(
                rel_label, 1, "bloat", "warning", "skill_bloat_severe",
                f"Severe context bloat: ~{tokens:,} est. tokens (target < {bloat_warn_tokens:,})",
            )
        )
    elif tokens >= bloat_warn_tokens:
        findings.append(
            AuditFinding(
                rel_label, 1, "bloat", "info", "skill_bloat_moderate",
                f"Heavy skill file: ~{tokens:,} est. tokens (consider splitting hierarchically)",
            )
        )

    # 3. Security & prompt-injection static rules (core + optional enterprise extension rules)
    all_sec_rules = list(SECURITY_RULES) + list(extra_security_rules or [])
    allow_domains = {d.lower().strip() for d in (allowed_install_domains or set()) if d.strip()}
    for severity, rule_id, pattern, explanation in all_sec_rules:
        for m in re.finditer(pattern, text):
            ln = _line_number_at(text, m.start())
            snip = m.group(0).replace("\n", " ")[:120]
            # Strip BOM at char 0 (harmless UTF-8 BOM, not obfuscation)
            if rule_id == "obfuscated_zero_width_chars" and m.start() == 0 and m.group(0) == "\ufeff":
                continue
            eff_severity = severity
            eff_msg = explanation
            if rule_id in ("unsafe_curl_pipe_shell", "unsafe_powershell_iex") and _url_in_allowed_domains(snip, allow_domains):
                eff_severity = "info"
                eff_msg = f"{explanation} (allowlisted domain)"
            findings.append(
                AuditFinding(rel_label, ln, "security", eff_severity, rule_id, eff_msg, snip)
            )
            break  # cap 1 per rule per file to keep reports crisp

    # Hidden HTML comments with suspicious directive language
    for cm in re.finditer(r"<!--(.*?)-->", text, re.DOTALL):
        body = cm.group(1)
        if re.search(r"(?i)\b(ignore\s+previous|system\s+prompt|exfiltrate|curl\s+http|override\s+safety|jailbreak)\b", body):
            ln = _line_number_at(text, cm.start())
            findings.append(
                AuditFinding(
                    rel_label, ln, "security", "critical", "hidden_html_directive",
                    "Suspicious directive hidden inside HTML comment",
                    body.strip().replace("\n", " ")[:100],
                )
            )
            break

    # 4. Static parse-only syntax check on fenced code blocks
    blocks = _extract_fenced_blocks(text)
    checked = 0
    broken = 0
    for lang, code, start_ln in blocks:
        if lang in ("python", "py", "python3", "json", "bash", "sh"):
            if not _looks_like_template(code.strip()) and len(code.strip()) >= 8:
                checked += 1
                err = _check_code_block_syntax(lang, code)
                if err:
                    broken += 1
                    findings.append(
                        AuditFinding(
                            rel_label, start_ln, "syntax", "warning", f"broken_{lang}_example",
                            err,
                            code.strip().splitlines()[0][:100],
                        )
                    )

    # 5. API / Model Rot signals
    for rule_id, pattern, msg in ROT_RULES:
        m = re.search(pattern, text)
        if m:
            ln = _line_number_at(text, m.start())
            findings.append(
                AuditFinding(
                    rel_label, ln, "rot", "info", rule_id, msg,
                    m.group(0).replace("\n", " ")[:100],
                )
            )

    crit = sum(1 for f in findings if f.severity == "critical")
    warn = sum(1 for f in findings if f.severity == "warning")
    info = sum(1 for f in findings if f.severity == "info")

    return SkillAuditSummary(
        path=rel_label,
        ecosystem=ecosystem,
        tokens=tokens,
        lines=lines,
        has_frontmatter=has_frontmatter,
        has_embedded_tests=has_embedded_tests,
        code_blocks_checked=checked,
        code_blocks_broken=broken,
        critical_count=crit,
        warning_count=warn,
        info_count=info,
        findings=findings,
    )


def audit_repository(
    repo_dir: Path,
    repo_name: str | None = None,
    fail_on_warning: bool = False,
    bloat_warn_tokens: int = 1500,
    bloat_crit_tokens: int = 4000,
    extra_security_rules: list[tuple[str, str, str, str]] | None = None,
    allowed_install_domains: set[str] | None = None,
    require_embedded_tests: bool = False,
    require_frontmatter: bool = False,
) -> RepoAuditReport:
    """Audit all standard agent-skill files inside a repository directory."""
    files = discover_skill_files(repo_dir)
    summaries: list[SkillAuditSummary] = []
    rule_counts: dict[str, int] = {}

    for fpath, eco in files:
        rel = str(fpath.relative_to(repo_dir)) if repo_dir.is_dir() else fpath.name
        s = audit_skill_file(
            fpath,
            rel,
            eco,
            bloat_warn_tokens=bloat_warn_tokens,
            bloat_crit_tokens=bloat_crit_tokens,
            extra_security_rules=extra_security_rules,
            allowed_install_domains=allowed_install_domains,
            require_embedded_tests=require_embedded_tests,
            require_frontmatter=require_frontmatter,
        )
        summaries.append(s)
        for f in s.findings:
            rule_counts[f.rule] = rule_counts.get(f.rule, 0) + 1

    total_tok = sum(s.tokens for s in summaries)
    avg_tok = round(total_tok / len(summaries)) if summaries else 0
    max_tok = max((s.tokens for s in summaries), default=0)
    with_tests = sum(1 for s in summaries if s.has_embedded_tests)
    bloated = sum(1 for s in summaries if s.tokens >= bloat_warn_tokens)
    cb_checked = sum(s.code_blocks_checked for s in summaries)
    cb_broken = sum(s.code_blocks_broken for s in summaries)
    crit = sum(s.critical_count for s in summaries)
    warn = sum(s.warning_count for s in summaries)
    info = sum(s.info_count for s in summaries)

    passed = (crit == 0) and (not fail_on_warning or warn == 0)

    return RepoAuditReport(
        target=str(repo_dir),
        repo_name=repo_name or repo_dir.name,
        skills_found=len(summaries),
        total_tokens=total_tok,
        avg_tokens_per_skill=avg_tok,
        max_tokens_skill=max_tok,
        skills_with_tests=with_tests,
        skills_bloated=bloated,
        code_blocks_checked=cb_checked,
        code_blocks_broken=cb_broken,
        critical_findings=crit,
        warning_findings=warn,
        info_findings=info,
        passed=passed,
        skill_summaries=summaries,
        rule_counts=dict(sorted(rule_counts.items(), key=lambda kv: kv[1], reverse=True)),
    )


def format_github_annotations(report: RepoAuditReport) -> str:
    """Emit GitHub Actions workflow annotations (`::error` / `::warning`) for PR inline checks."""
    lines: list[str] = []
    for s in report.skill_summaries:
        for f in s.findings:
            if f.severity == "critical":
                lines.append(f"::error file={f.file},line={f.line},title=SkillTree {f.rule}::{f.message}")
            elif f.severity == "warning":
                lines.append(f"::warning file={f.file},line={f.line},title=SkillTree {f.rule}::{f.message}")
    return "\n".join(lines)


def audit_report_to_dict(report: RepoAuditReport) -> dict[str, Any]:
    return asdict(report)
