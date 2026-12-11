#!/usr/bin/env python3
"""
rtd-review.py - reviewer aid for RTD -> canonical.com/ubuntu.com migration configs.

Checks what a machine can check in rtd-proxy-config's haproxy.cfg, and then tells
you exactly what it CANNOT check so you can do those parts yourself.

Audience: anyone who reviews HAProxy configuration for documentation hosted on
ubuntu.com or canonical.com URLs.
Not an official or supported Canonical tool. Owner: Keirthana T S.

Read rtd-review-INSTRUCTIONS.md before using this script. It covers setup, how
to use it, how to read the output, its limits, and how to check it still works
after you change it.

Quick start, from inside your rtd-proxy-config checkout:

    python3 <path-to>/rtd-review.py --config staging --estate
    python3 <path-to>/rtd-review.py --config staging --backend <name> --online

Exit codes: 0 no machine-detectable blockers, 2 blockers found, 1 usage error.

WHAT IT CAN AND CAN'T CHANGE
----------------------------
The script itself changes nothing. Last audited 2026-12-14:

  * No file is ever opened for writing. Every `open()` is read mode.
  * It runs only these exact commands, and _run() refuses any other:
        git -C <repo> show <ref>:<path>      (read a file from a git ref)
        git -C <repo> log -1 --format=...    (read the current commit)
        haproxy -v  /  haproxy -c -f <file>  (print version / validate syntax)
    No commit, no push, no checkout, no fetch, no merge, no add, no rm.
  * No `shell=True`, no `eval`, no `exec`, no `os.system`.
  * Network requests are GET only, and only with `--online`. Nothing is POSTed.
    They go only to readthedocs-hosted.com, canonical.com and ubuntu.com, and
    only for a well-formed RTD slug.
  * It never touches the RTD dashboard, the secret store, or any credential.
  * Text from the config, commit messages and web pages is printed with
    control characters escaped, so it can't rewrite the script's output.

WARNING - `haproxy -c` (check A1) is HAProxy, not this script. Checking a
config can make HAProxy run code the config loads, read your environment
variables, and look up hostnames on the network. That is true whether you run
`haproxy -c` yourself or this script runs it for you, and this script does not
protect you from it. Check A1a catches a few obvious code-loading lines; it is
not a protection. Review unmerged branches in a contained environment, as the
instructions describe.

IMPORTANT - this tool does not approve anything. Every run ends with a list of
MANUAL checks. A clean machine run plus unanswered manual checks is NOT an
approval.

Findings cite a catalogue entry (#n). Look it up in
rtd-review-failure-catalogue.md, which ships with this script.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

# ---------------------------------------------------------------- presentation

BLOCKER, WARN, PASS, INFO, SKIP = "BLOCKER", "WARN", "PASS", "INFO", "SKIP"

_GLYPH = {
    PASS: "PASS   ",
    WARN: "WARN   ",
    BLOCKER: "BLOCKER",
    INFO: "INFO   ",
    SKIP: "SKIP   ",
}


def _supports_colour() -> bool:
    return sys.stdout.isatty() and os.environ.get("TERM") not in (None, "dumb")


_COLOUR = {
    PASS: "\033[32m",
    WARN: "\033[33m",
    BLOCKER: "\033[31m",
    INFO: "\033[36m",
    SKIP: "\033[90m",
}
_RESET = "\033[0m"


def _clean(text: str) -> str:
    """Make text from a config, a commit message or a web page safe to print.

    Escapes every non-printable character, such as terminal control sequences
    and bidirectional overrides, so the reviewed content can't rewrite or hide
    the script's own output. Call it on each line, after splitting on newlines.
    """
    return "".join(
        c if c.isprintable() else (f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}")
        for c in text
    )


class Report:
    """Collects results so the summary can be printed in a stable order."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str]] = []  # id, status, title, detail
        self.manual: list[tuple[str, str]] = []  # title, why/how

    def add(self, cid: str, status: str, title: str, detail: str = "") -> None:
        self.rows.append((cid, status, title, detail))

    def manual_check(self, title: str, how: str) -> None:
        self.manual.append((title, how))

    def count(self, status: str) -> int:
        return sum(1 for _, s, _, _ in self.rows if s == status)

    # -- output ------------------------------------------------------------

    def print_results(self) -> None:
        colour = _supports_colour()
        print()
        _rule("CHECKS PERFORMED BY THIS SCRIPT")
        print()
        for cid, status, title, detail in self.rows:
            tag = _GLYPH[status]
            if colour:
                tag = f"{_COLOUR[status]}{tag}{_RESET}"
            print(f"  [{tag}] {cid:<5} {_clean(title)}")
            if detail:
                for line in detail.splitlines():
                    print(f"                  {_clean(line)}")
        print()

    def print_manual(self) -> None:
        _rule("CHECKS *YOU* MUST DO - THIS SCRIPT CANNOT")
        print()
        if not self.manual:
            print("  (none recorded - that is a bug in this script, not good news)")
            print()
            return
        for i, (title, how) in enumerate(self.manual, 1):
            print(f"  [ ] {i}. {_clean(title)}")
            for line in how.splitlines():
                print(f"         {_clean(line)}")
            print()

    def print_verdict(self) -> int:
        b, w = self.count(BLOCKER), self.count(WARN)
        _rule("VERDICT")
        print()
        print(
            f"  machine checks : {self.count(PASS)} pass | {w} warn | "
            f"{b} blocker | {self.count(SKIP)} skipped"
        )
        print(f"  manual checks  : {len(self.manual)} outstanding")
        print()
        if b:
            print(f"  >>> NOT APPROVABLE - {b} blocker(s) above must be fixed first.")
            rc = 2
        else:
            print("  >>> No machine-detectable blockers.")
            rc = 0
        print()
        print("  This is NOT an approval. The manual checks above are where most real")
        print("  blockers have come from (wrong RTD project, wrong URL family, missing")
        print("  token). Answer them before you approve.")
        print()
        return rc


def _rule(title: str) -> None:
    print("=" * 78)
    print(f" {title}")
    print("=" * 78)


# ---------------------------------------------------------------- config model

HOSTED = ".readthedocs-hosted.com"

# An RTD project slug. It decides which host --online contacts, so nothing
# else may reach a network request.
_SLUG_OK = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


class Cfg:
    """A parsed haproxy.cfg - just enough structure for the checks."""

    def __init__(self, path: str, text: str) -> None:
        self.path = path
        self.text = text
        self.lines = text.splitlines()

    # -- generic helpers ---------------------------------------------------

    def find(self, pattern: str, flags: int = 0) -> list[tuple[int, str]]:
        rx = re.compile(pattern, flags)
        return [(i + 1, ln) for i, ln in enumerate(self.lines) if rx.search(ln)]

    def backend_block(self, name: str) -> tuple[int, int] | None:
        """Line range (1-based, inclusive) of `backend <name>`."""
        start = None
        for i, ln in enumerate(self.lines):
            if re.match(rf"^\s*backend\s+{re.escape(name)}\s*(#.*)?$", ln):
                start = i
                break
        if start is None:
            return None
        for j in range(start + 1, len(self.lines)):
            if re.match(r"^\s*(backend|frontend|listen|defaults|global)\s", self.lines[j]):
                return (start + 1, j)
        return (start + 1, len(self.lines))

    def backend_names(self) -> list[str]:
        out = []
        for ln in self.lines:
            m = re.match(r"^\s*backend\s+(\S+)", ln)
            if m:
                out.append(m.group(1))
        return out

    # -- doc-set accessors -------------------------------------------------

    def slug_of(self, backend: str) -> str | None:
        rng = self.backend_block(backend)
        if not rng:
            return None
        lo, hi = rng
        for ln in self.lines[lo - 1 : hi]:
            m = re.search(r"set-header\s+Host\s+(\S+?)" + re.escape(HOSTED), ln)
            if m:
                return m.group(1)
        return None

    def docs_acl_paths(self) -> dict[str, str]:
        out = {}
        for _, ln in self.find(r"^\s*acl\s+docs_\S+\s+path_beg"):
            m = re.match(r"^\s*acl\s+docs_(\S+)\s+path_beg\s+-i\s+(\S+)", ln)
            if m:
                out[m.group(1)] = m.group(2)
        return out

    def slug_acls(self) -> dict[str, str]:
        out = {}
        for _, ln in self.find(r"^\s*acl\s+slug_\S+\s+query"):
            m = re.search(r"acl\s+slug_(\S+)\s+query.*project-slug=([A-Za-z0-9._-]+)", ln)
            if m:
                out[m.group(1)] = m.group(2)
        return out

    def all_slugs(self) -> set[str]:
        return {
            m.group(1)
            for m in (
                re.search(r"set-header\s+Host\s+(\S+?)" + re.escape(HOSTED), ln)
                for ln in self.lines
            )
            if m
        }


def _is_checkout(path: str) -> bool:
    """True if `path` looks like an rtd-proxy-config checkout."""
    return all(
        os.path.isfile(os.path.join(path, which, "haproxy.cfg"))
        for which in ("staging", "prod")
    )


def find_repo(explicit: str | None) -> str | None:
    """Locate the rtd-proxy-config checkout without assuming anyone's directory layout.

    Order: --repo, then $RTD_PROXY_CONFIG, then the current directory and its
    parents (so running the script from anywhere inside the checkout works).
    Returns an absolute path, or None if nothing matched.
    """
    candidates = []
    if explicit:
        candidates.append(explicit)
    elif os.environ.get("RTD_PROXY_CONFIG"):
        candidates.append(os.environ["RTD_PROXY_CONFIG"])
    else:
        here = os.getcwd()
        while True:
            candidates.append(here)
            parent = os.path.dirname(here)
            if parent == here:
                break
            here = parent
    for cand in candidates:
        cand = os.path.abspath(os.path.expanduser(cand))
        if _is_checkout(cand):
            return cand
    return None


def load(cfg_dir: str, which: str) -> Cfg:
    path = os.path.join(cfg_dir, which, "haproxy.cfg")
    if not os.path.isfile(path):
        sys.exit(f"error: no such config: {path}")
    with open(path, encoding="utf-8", errors="replace") as fh:
        return Cfg(path, fh.read())


# --- enforced read-only guarantee -------------------------------------------
# _run() executes ONLY these exact command shapes and refuses everything else,
# so a later edit cannot quietly introduce a write action. Each shape is
# matched in full: executable name, every flag, and the number of arguments.
#     git -C <repo> show <ref>:<path>     (ref must not start with "-")
#     git -C <repo> log -1 --format=<fmt>
#     haproxy -v
#     haproxy -c -f <file>


def _allowed(argv: list[str]) -> bool:
    exe = os.path.basename(argv[0]) if argv else ""
    rest = argv[1:]
    if exe == "git":
        if len(rest) == 4 and rest[0] == "-C" and rest[2] == "show":
            return not rest[3].startswith("-")
        return (
            len(rest) == 5 and rest[0] == "-C" and rest[2] == "log"
            and rest[3] == "-1" and rest[4].startswith("--format=")
        )
    if exe == "haproxy":
        return rest == ["-v"] or (len(rest) == 3 and rest[:2] == ["-c", "-f"])
    return False


def _run(argv: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    """Execute a vetted read-only command. Raises on anything not allow-listed."""
    if not _allowed(argv):
        raise PermissionError(f"refusing to execute: {' '.join(argv)[:80]}")
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def git_show(repo: str, ref: str, rel: str) -> str | None:
    try:
        out = _run(["git", "-C", repo, "show", f"{ref}:{rel}"], timeout=60)
        return out.stdout if out.returncode == 0 else None
    except Exception:
        return None


# ------------------------------------------------------------- TIER 1 (offline)

# A few directives that make haproxy load or run code while it checks a config,
# or set environment variables a later line could expand into one. This only
# catches obvious cases. It is NOT a protection, and deliberately isn't extended
# to cover HAProxy's whole design: `haproxy -c` can still expand ${VAR} and look
# up hostnames. The instructions tell reviewers to use a contained environment.
_CODE_KEYWORDS = re.compile(
    r"^(lua-[\w.-]*|program|command|external-check|ssl-engine|ssl-provider[\w-]*|"
    r"insecure-fork-wanted|insecure-setuid-wanted|setenv|presetenv|resetenv|unsetenv)$",
    re.I,
)


def _code_loading_lines(cfg: Cfg) -> list[tuple[int, str]]:
    """Lines whose directive could make haproxy run code, or can't be checked.

    Joins backslash continuations first, so a keyword split across lines is
    still seen. A keyword written with quotes, escapes or variables is
    reported too, because its real value can't be known without haproxy.
    """
    hits: list[tuple[int, str]] = []
    lines = cfg.lines
    i = 0
    while i < len(lines):
        start = i
        logical = lines[i]
        while logical.endswith("\\") and i + 1 < len(lines):
            i += 1
            logical = logical[:-1] + lines[i]
        i += 1
        words = logical.split()
        if not words or words[0].startswith("#"):
            continue
        first = words[0]
        if re.search(r"[$\"'\\]", first):
            hits.append((start + 1, f"{first}  (keyword uses quotes, escapes or variables)"))
        elif _CODE_KEYWORDS.match(first):
            hits.append((start + 1, first))
        elif first.lower() == "option" and len(words) > 1 and words[1].lower() == "external-check":
            hits.append((start + 1, "option external-check"))
    return hits


def check_parse(rep: Report, cfg: Cfg) -> None:
    """A1a + A1 - code-loading guard, then haproxy -c (indicative only)."""
    risky = _code_loading_lines(cfg)
    if risky:
        rep.add(
            "A1a", BLOCKER, "No code-loading directives (haproxy -c NOT run)",
            "\n".join(f"line {n}: {what}" for n, what in risky[:10])
            + "\nThese can make haproxy load or run code while it checks the config,"
            "\nso the script refused to run haproxy -c. Configs in this repo don't"
            "\nnormally use them. Don't run haproxy on this config outside a"
            "\ncontained environment.",
        )
        rep.manual_check(
            "Find out why the config loads code",
            "Ask the author and an admin why these lines are there before going further.\n"
            "If they are legitimate, validate the config by hand in a contained\n"
            "environment with HAProxy 2.4.",
        )
        return
    rep.add("A1a", PASS, "No obvious code-loading directives",
            "a quick scan only, not a protection: haproxy -c can still read your\n"
            "environment and use the network (see the instructions)")

    exe = shutil.which("haproxy")
    if not exe:
        rep.add("A1", SKIP, "Config parses (haproxy -c)", "haproxy not installed locally")
        rep.manual_check(
            "Validate the config with HAProxy 2.4",
            "The strictest version ever OBSERVED on a deploy host is 2.4.30.\n"
            "A local pass on a newer HAProxy is NOT a deploy gate (catalogue #25).",
        )
        return

    ver = ""
    try:
        v = _run([exe, "-v"], timeout=20)
        m = re.search(r"(\d+\.\d+\.\d+)", v.stdout or v.stderr or "")
        ver = m.group(1) if m else "unknown"
    except Exception:
        ver = "unknown"

    try:
        r = _run([exe, "-c", "-f", cfg.path], timeout=120)
    except Exception as exc:  # pragma: no cover
        rep.add("A1", WARN, "Config parses (haproxy -c)", f"could not run: {exc}")
        return

    blob = (r.stdout or "") + (r.stderr or "")
    alerts = [
        ln for ln in blob.splitlines() if ln.startswith("[ALERT]") or ln.startswith("[WARNING]")
    ]
    known = re.compile(
        r"unable to stat SSL certificate|failed to open pattern file|"
        r"unknown option 'http-use-htx'|Fatal errors found|Error\(s\) found",
        re.I,
    )
    real = [a for a in alerts if not known.search(a)]

    if real:
        rep.add(
            "A1", BLOCKER, "Config parses (haproxy -c)",
            f"local haproxy {ver} reported unexpected alerts:\n" + "\n".join(real[:6]),
        )
    else:
        rep.add(
            "A1", PASS, "Config parses (haproxy -c)",
            f"local haproxy {ver}; only the known-OK errors "
            "(missing certs / *.map / http-use-htx)",
        )

    major = ".".join(ver.split(".")[:2])
    if major and major != "2.4":
        rep.add(
            "A1b", INFO, "HAProxy version caveat",
            f"you validated on {ver}; the only deploy host ever observed ran 2.4.30.\n"
            "Treat this parse as INDICATIVE, not a gate (catalogue #25).",
        )


def check_three_sections(rep: Report, cfg: Cfg, be: str) -> None:
    """A2 - a complete doc set is backend + frontend ACLs + slug query ACL."""
    rng = cfg.backend_block(be)
    has_docs = bool(cfg.find(rf"^\s*acl\s+docs_{re.escape(be)}\s+path_beg"))
    has_ref = bool(cfg.find(rf"^\s*acl\s+referer_{re.escape(be)}\s"))
    has_use = len(cfg.find(rf"^\s*use_backend\s+{re.escape(be)}\s"))
    has_slug = bool(cfg.find(rf"^\s*acl\s+slug_{re.escape(be)}\s+query"))

    missing = []
    if not rng:
        missing.append("1) backend block")
    if not (has_docs and has_ref):
        missing.append("2) frontend path/referer ACLs")
    if not has_slug:
        missing.append("3) slug_* query ACL")

    if missing:
        rep.add(
            "A2", BLOCKER, "All THREE sections present",
            "missing: " + "; ".join(missing) + "\n"
            "Section 3 is the one most often forgotten (catalogue #22).",
        )
    else:
        rep.add(
            "A2", PASS, "All THREE sections present",
            f"backend + frontend ACLs + slug ACL; {has_use} use_backend line(s)",
        )

    if has_use and has_use < 2:
        rep.add(
            "A2b", WARN, "use_backend pair",
            f"only {has_use} use_backend line(s); expected a path-gated one "
            "AND an rtd_assets/referer one",
        )


def check_slug_refs(rep: Report, cfg: Cfg, be: str, slug: str) -> None:
    """A3 - the slug must appear 5x: Host, token, Location, server, slug ACL."""
    n = sum(1 for ln in cfg.lines if slug in ln)
    detail = (
        "expected 5 lines: set-header Host, Authorization token, Location rewrite,\n"
        "server line, and the slug_* query ACL"
    )
    if n == 5:
        rep.add("A3", PASS, "RTD slug referenced exactly 5x", f"{slug} -> {n}")
    elif n < 5:
        rep.add("A3", BLOCKER, "RTD slug referenced exactly 5x", f"{slug} -> {n}\n{detail}")
    else:
        rep.add(
            "A3", WARN, "RTD slug referenced exactly 5x",
            f"{slug} -> {n} (more than expected; check for a duplicate or a "
            "second backend sharing the slug)",
        )


def check_token_health(rep: Report, cfg: Cfg) -> None:
    """A7b/A7c - catalogue #27. WHOLE FILE, not just the diff."""
    bad = []
    for lineno, ln in cfg.find(r"\{\{[^}]+\}\}"):
        for tok in re.findall(r"\{\{([^}]+)\}\}", ln):
            if not tok.startswith("canonical-"):
                bad.append((lineno, tok, ln.strip()[:100]))

    if bad:
        rep.add(
            "A7b", BLOCKER, "Every {{token}} names a real project slug (WHOLE FILE)",
            "\n".join(f"line {n}: {{{{{t}}}}}  <- not a canonical-* slug" for n, t, _ in bad)
            + "\n\nONE bad token makes the sync charm discard the ENTIRE config and keep\n"
              "serving the last-known-good one. Every other doc set silently stops\n"
              "deploying. This froze the estate for 4 days in Dec 2026 (catalogue #27).",
        )
    else:
        rep.add(
            "A7b", PASS, "Every {{token}} names a real project slug (WHOLE FILE)",
            "no placeholder-looking tokens anywhere in the file",
        )

    # token slug must equal the Host slug inside the same backend
    mismatches = []
    cur = host = None
    for ln in cfg.lines:
        m = re.match(r"^\s*backend\s+(\S+)", ln)
        if m:
            cur, host = m.group(1), None
            continue
        m = re.search(r"set-header\s+Host\s+(\S+?)" + re.escape(HOSTED), ln)
        if m:
            host = m.group(1)
            continue
        m = re.search(r'Authorization\s+"Token\s+\{\{([^}]+)\}\}"', ln)
        if m and cur and host and m.group(1) != host:
            mismatches.append((cur, m.group(1), host))

    if mismatches:
        rep.add(
            "A7c", BLOCKER, "Token slug == Host slug, per backend",
            "\n".join(f"{b}: token={{{{{t}}}}} but Host={h}" for b, t, h in mismatches),
        )
    else:
        rep.add("A7c", PASS, "Token slug == Host slug, per backend", "all backends agree")

    lits = cfg.find(r'Authorization\s+"Token\s+(?!\{\{)[A-Za-z0-9]{12,}')
    if lits:
        rep.add(
            "A7", BLOCKER, "Token is a {{placeholder}}, not a literal secret",
            f"line {lits[0][0]} looks like a real token - STOP and report privately",
        )
    else:
        rep.add("A7", PASS, "Token is a {{placeholder}}, not a literal secret", "")


def check_anchors(rep: Report, cfg: Cfg) -> None:
    """A2c - the (&|$) anchor on slug ACLs is a security control."""
    unanchored = [
        (n, ln.strip()[:100])
        for n, ln in cfg.find(r"^\s*acl\s+slug_\S+\s+query")
        if "(&|$)" not in ln
    ]
    if unanchored:
        rep.add(
            "A2c", BLOCKER, "Every slug_* ACL carries the (&|$) anchor",
            "\n".join(f"line {n}: {t}" for n, t in unanchored)
            + "\n\nWithout the anchor a short slug PREFIX-MATCHES a longer one. Each backend\n"
              "carries its own Authorization token, so a mis-match can serve one project's\n"
              "private assets through another project's credentials (catalogue #22).",
        )
    else:
        total = len(cfg.find(r"^\s*acl\s+slug_\S+\s+query"))
        rep.add("A2c", PASS, "Every slug_* ACL carries the (&|$) anchor", f"{total}/{total}")


def check_path_consistency(rep: Report, cfg: Cfg, be: str) -> None:
    """A4/A4b - one path everywhere, and correct back-reference arity."""
    rng = cfg.backend_block(be)
    if not rng:
        return
    lo, hi = rng
    block = cfg.lines[lo - 1 : hi]

    rp = next((ln for ln in block if "replace-path" in ln), None)
    if not rp:
        rep.add("A4", BLOCKER, "replace-path present", "no replace-path line in the backend")
        return

    m = re.search(r"replace-path\s+(\S+)\s+(\S+)", rp)
    if not m:
        rep.add("A4", WARN, "replace-path parsed", f"could not parse: {rp.strip()[:90]}")
        return
    pattern, repl = m.group(1), m.group(2)

    groups = len(re.findall(r"\((?!\?)", pattern))
    ref = re.search(r"\\(\d)", repl)
    refn = int(ref.group(1)) if ref else 0
    if groups and refn and refn != groups:
        rep.add(
            "A4b", BLOCKER, "replace-path back-reference arity",
            f"pattern has {groups} capture group(s) but the replacement uses \\{refn}.\n"
            f"  {pattern}  ->  {repl}\n"
            "With the two-group form ^/<path>(/)?(.*) the replacement must be /\\2.",
        )
    else:
        rep.add(
            "A4b", PASS, "replace-path back-reference arity",
            f"{groups} group(s), replacement uses \\{refn or '-'}",
        )

    pm = re.match(r"\^/([A-Za-z0-9][A-Za-z0-9/._-]*?)(?:\(|/\(|$)", pattern)
    path = pm.group(1).rstrip("/") if pm else None
    if not path:
        rep.add("A4", WARN, "URL path extracted from replace-path", f"could not infer from {pattern}")
        return

    acl = cfg.docs_acl_paths().get(be)
    loc = [ln for ln in block if "replace-header Location" in ln and f"/{path}/" in ln]
    problems = []
    if acl and not acl.lstrip("/").startswith(path.split("/")[0]):
        problems.append(f"docs_ ACL path is {acl}, replace-path implies /{path}")
    if not loc:
        problems.append(f"no Location rewrite mentions /{path}/")

    for ln in block:
        if "replace-header Location" in ln and re.search(rf"/{re.escape(path)}\\[12]", ln):
            problems.append(
                "Location rewrite is missing the separating slash before the "
                f"back-reference: /{path}\\N should be /{path}/\\N"
            )

    if problems:
        rep.add("A4", BLOCKER, "URL path consistent across rewrites + ACLs", "\n".join(problems))
    else:
        rep.add(
            "A4", PASS, "URL path consistent across rewrites + ACLs",
            f"/{path} in replace-path, Location rewrite(s)" + (f", docs ACL ({acl})" if acl else ""),
        )
    return path


def check_host_gate(rep: Report, cfg: Cfg, be: str, path: str | None) -> None:
    """A5 - gate must be a real host ACL / bare domain, never a placeholder."""
    rows = cfg.find(rf"^\s*use_backend\s+{re.escape(be)}\s+if\s+docs_{re.escape(be)}")
    if not rows:
        rep.add("A5", WARN, "Host gate present", "no path-gated use_backend line found")
        return

    gate_line = rows[0][1]
    gate = gate_line.split(f"docs_{be}", 1)[1].strip()
    bad_ph = re.search(r"new-domain|example\.com|url-path|<[a-z-]+>|changeme", gate, re.I)
    if bad_ph:
        rep.add(
            "A5", BLOCKER, "Host gate is a real domain, not a placeholder",
            f"gate: {gate}\nA placeholder gate is ALWAYS FALSE - parses clean, serves "
            "nothing (catalogue #13).",
        )
    elif not gate:
        rep.add("A5", WARN, "Host gate present", "no host condition on the path-gated line")
    else:
        known = ("host_canonical", "host_ubuntu", "host_snapcraft", "canonical.com",
                 "ubuntu.com", "snapcraft.io")
        if any(k in gate for k in known):
            rep.add("A5", PASS, "Host gate is a real domain", f"gate: {gate}")
        else:
            rep.add("A5", WARN, "Host gate recognised", f"unusual gate - eyeball it: {gate}")

        if "hdr_sub(host)" in gate:
            rep.add(
                "A5b", WARN, "Host gate uses hdr_sub",
                "hdr_sub matches a substring, so it would also match "
                "e.g. canonical.com.evil.net.\nPrefer the host_canonical / host_ubuntu "
                "ACLs, which use hdr_end.",
            )

    if path:
        fam = path.split("/")[0]
        rep.manual_check(
            f"Is /{path} the right URL family for this doc set?",
            "Rules: marketing page on canonical.com -> /<product>/docs + host_canonical;\n"
            "on ubuntu.com -> /<product>/docs + ubuntu.com; no marketing page ->\n"
            "/docs/<name> + ubuntu.com; a Canonical-owned CHARM -> /juju/docs/<charm>\n"
            "+ host_canonical.\n"
            f"Docs OF a charm go under /juju/docs/. Docs of a 'Charmed <Product>'\n"
            f"go under the product path. The name alone does not decide it.\n"
            f"(current first segment: /{fam})",
        )


def check_collisions(rep: Report, cfg: Cfg, be: str, slug: str, path: str | None) -> None:
    """A6 - slug prefix collisions and path shadowing against every other set."""
    others = {s for s in cfg.all_slugs() if s != slug}
    hits = [o for o in others if slug.startswith(o) or o.startswith(slug)]
    if hits:
        rep.add(
            "A6", BLOCKER, "No slug prefix collision",
            "collides with: " + ", ".join(sorted(hits))
            + "\nThe (&|$) anchor is what normally prevents this - verify it is present "
              "on BOTH slug ACLs.",
        )
    else:
        rep.add("A6", PASS, "No slug prefix collision", f"checked against {len(others)} slugs")

    if path:
        mine = "/" + path
        shadow = []
        for other, opath in cfg.docs_acl_paths().items():
            if other == be:
                continue
            a, b = mine.rstrip("/"), opath.rstrip("/")
            if a == b:
                shadow.append(f"{other} has the SAME path {opath}")
            elif a.startswith(b + "/"):
                shadow.append(f"{other} ({opath}) is a PREFIX of {mine} - it may win first")
            elif b.startswith(a + "/"):
                shadow.append(f"{mine} is a PREFIX of {other} ({opath}) - you may shadow it")
        if shadow:
            rep.add("A6b", WARN, "No path shadowing", "\n".join(shadow))
        else:
            rep.add("A6b", PASS, "No path shadowing", f"{mine} is disjoint from all other paths")


def check_hygiene(rep: Report, cfg: Cfg, which: str) -> None:
    """A8-A11 - placeholders, merge damage, domain-in-path, lf-string, leaks."""
    ph = [
        (n, ln.strip()[:100])
        for n, ln in cfg.find(r"new-domain|example\.com|url-path|changeme|FIXME|<[a-z-]{3,}>", re.I)
        if not ln.lstrip().startswith("#")
    ]
    if ph:
        rep.add("A8", BLOCKER, "No placeholder values", "\n".join(f"line {n}: {t}" for n, t in ph[:8]))
    else:
        rep.add("A8", PASS, "No placeholder values", "")

    cm = cfg.find(r"^(<<<<<<<|=======|>>>>>>>)")
    dup = [b for b in cfg.backend_names() if cfg.backend_names().count(b) > 1]
    if cm or dup:
        rep.add(
            "A9", BLOCKER, "No merge damage",
            ("conflict markers at lines " + ", ".join(str(n) for n, _ in cm) if cm else "")
            + ("\nduplicate backend(s): " + ", ".join(sorted(set(dup))) if dup else ""),
        )
    else:
        rep.add("A9", PASS, "No merge damage", "no conflict markers, no duplicate backends")

    dip = [
        (n, ln.strip()[:100])
        for n, ln in cfg.find(r"path_beg\s+-i\s+/?(canonical|ubuntu)\.com")
    ]
    if dip:
        rep.add(
            "A10", BLOCKER, "No domain baked into a URL path",
            "\n".join(f"line {n}: {t}" for n, t in dip)
            + "\nA domain inside the path 404s for everyone (catalogue #16).",
        )
    else:
        rep.add("A10", PASS, "No domain baked into a URL path", "")

    cont = cfg.find(r"\\$")
    if cont:
        rep.add(
            "A11", BLOCKER, "No backslash line continuations",
            "lines: " + ", ".join(str(n) for n, _ in cont[:10])
            + "\nMulti-line lf-string fails to parse on HAProxy 2.4 (catalogue #28).\n"
              "Each http-response return block must be ONE physical line.",
        )
    else:
        rep.add("A11", PASS, "No backslash line continuations", "lf-string blocks are single-line")

    guards = [
        (n, ln) for n, ln in cfg.find(r"http-response\s+return\s+status\s+404")
        if "if !{ status eq 200 }" not in ln
    ]
    if guards:
        rep.add(
            "A12", BLOCKER, "Per-version 404 guards are conditional",
            "lines: " + ", ".join(str(n) for n, _ in guards)
            + "\nAn unconditional `return 404` 404s EVERY page from that backend.",
        )
    else:
        rep.add("A12", PASS, "Per-version 404 guards are conditional", "")

    if which == "prod":
        leak = cfg.find(r"set-header\s+Host\s+[a-z0-9-]+-staging" + re.escape(HOSTED))
        if leak:
            slugs = sorted(
                {
                    m.group(1)
                    for _, ln in leak
                    if (m := re.search(r"Host\s+(\S+?)" + re.escape(HOSTED), ln))
                }
            )
            rep.add(
                "A13", WARN, "Staging-suffixed slug used in prod",
                "slug(s): " + ", ".join(slugs)
                + "\nUsually a mistake (zephyr shipped a `-staging` slug to prod and the deploy\n"
                  "failed with 'RTD token resolution failed ... HTTP 404').\n"
                  "BUT some projects are genuinely NAMED '...-staging' and are correct in prod -\n"
                  "canonical-charmcraft-staging is one. Verify with the existence test before\n"
                  "treating this as a blocker:\n"
                  "  curl -sS -o /dev/null -D - https://<slug>.readthedocs-hosted.com/ \\\n"
                  "    | grep -i x-rtd-project",
            )
        else:
            rep.add("A13", PASS, "No staging-suffixed slug in prod", "")


def check_prod_markers(rep: Report, cfg: Cfg, be: str) -> None:
    """Prod only - new blocks must sit above both ADD NEW markers."""
    marks = cfg.find(r"!!!\s*ADD NEW")
    if not marks:
        rep.add("A14", SKIP, "Block sits above the ADD-NEW markers", "markers not found")
        return
    rng = cfg.backend_block(be)
    # The ADD-NEW ACLS marker governs the FRONTEND acl/use_backend pairs only.
    # The project-slug routing section lives AFTER it by design - verified
    # 2026-12-11: all 107 slug_* ACLs in prod sit below that marker. Checking
    # the slug ACL against it is wrong and produced a false positive.
    docs_acl = cfg.find(rf"^\s*acl\s+docs_{re.escape(be)}\s+path_beg")
    msgs = []
    be_mark = next((n for n, ln in marks if "BACKEND" in ln.upper()), None)
    acl_mark = next((n for n, ln in marks if "ACL" in ln.upper()), None)
    if rng and be_mark and rng[0] > be_mark:
        msgs.append(f"backend starts at line {rng[0]}, below the BACKENDS marker ({be_mark})")
    if docs_acl and acl_mark and docs_acl[0][0] > acl_mark:
        msgs.append(
            f"frontend docs_ ACL at line {docs_acl[0][0]}, below the ACLS marker ({acl_mark})"
        )
    if msgs:
        rep.add("A14", BLOCKER, "Block sits above the ADD-NEW markers", "\n".join(msgs))
    else:
        detail = []
        if rng and be_mark:
            detail.append(f"backend line {rng[0]} < marker {be_mark}")
        if docs_acl and acl_mark:
            detail.append(f"frontend ACL line {docs_acl[0][0]} < marker {acl_mark}")
        rep.add(
            "A14", PASS, "Block sits above the ADD-NEW markers",
            "; ".join(detail) + "\n(the slug_* ACL section correctly sits AFTER the ACLS marker)",
        )


def check_baseline(rep: Report, repo: str, which: str, baseline: str) -> None:
    """A15 - nothing deleted relative to a baseline ref (merge-damage guard)."""
    base = git_show(repo, baseline, f"{which}/haproxy.cfg")
    if base is None:
        rep.add("A15", SKIP, f"No deletions vs {baseline}", "baseline not readable")
        return
    cur_path = os.path.join(repo, which, "haproxy.cfg")
    with open(cur_path, encoding="utf-8", errors="replace") as fh:
        cur = fh.read()

    base_be = set(re.findall(r"^\s*backend\s+(\S+)", base, re.M))
    cur_be = set(re.findall(r"^\s*backend\s+(\S+)", cur, re.M))
    gone = base_be - cur_be
    if gone:
        rep.add(
            "A15", BLOCKER, f"No backends removed vs {baseline}",
            "removed: " + ", ".join(sorted(gone))
            + "\nThe sync charm REFUSES to deploy a config that drops a backend unless\n"
              "the new config carries a matching `# backend <name> removed` comment.",
        )
    else:
        rep.add(
            "A15", PASS, f"No backends removed vs {baseline}",
            f"{len(cur_be)} backends ({len(cur_be) - len(base_be):+d} vs baseline)",
        )


def check_parity(rep: Report, repo: str, be: str) -> None:
    """A16 - staging/prod parity for the same doc set."""
    stg = os.path.join(repo, "staging", "haproxy.cfg")
    prd = os.path.join(repo, "prod", "haproxy.cfg")
    if not (os.path.isfile(stg) and os.path.isfile(prd)):
        return
    with open(stg, encoding="utf-8", errors="replace") as fh:
        s = Cfg(stg, fh.read())
    with open(prd, encoding="utf-8", errors="replace") as fh:
        p = Cfg(prd, fh.read())
    in_s, in_p = s.backend_block(be) is not None, p.backend_block(be) is not None
    if in_s and not in_p:
        rep.add("A16", INFO, "Staging/prod parity", f"{be} is in staging only (expected pre-prod)")
    elif in_p and not in_s:
        rep.add(
            "A16", WARN, "Staging/prod parity",
            f"{be} is in PROD but not staging - it was never validated on staging",
        )
    elif in_s and in_p:
        ss, ps = s.slug_of(be), p.slug_of(be)
        if ss != ps:
            rep.add("A16", BLOCKER, "Staging/prod parity", f"slug differs: staging={ss} prod={ps}")
        else:
            rep.add("A16", PASS, "Staging/prod parity", f"same slug in both ({ss})")


# -------------------------------------------------------------- TIER 2 (online)


def _head(url: str, timeout: int = 20) -> tuple[int, dict, str]:
    """GET following redirects. Returns (status, headers_of_FINAL_hop, final_url+body)."""
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(40000).decode("utf-8", "replace")
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.geturl() + "\n" + body
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.geturl() or url
    except Exception as exc:
        return 0, {}, str(exc)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: D102
        return None


def _head_first_hop(url: str, timeout: int = 20) -> tuple[int, dict]:
    """GET WITHOUT following redirects - returns the FIRST hop's status + headers.

    This matters for the existence test: a Private project 302s towards the CAS
    login page, and the login page carries no x-rtd-* headers. Reading the final
    hop therefore makes every Private project look nonexistent. Only the first
    hop tells you whether RTD recognised the project.
    """
    op = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with op.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}
    except Exception:
        return 0, {}


def check_rtd_project(rep: Report, slug: str) -> None:
    """B1/B2 - existence test + 3-signal privacy test."""
    host = f"https://{slug}{HOSTED}/"

    # Existence: FIRST hop only. A Private project redirects to a login page that
    # carries no x-rtd-* headers, so following redirects here reports every
    # Private project as nonexistent.
    fstatus, fhdrs = _head_first_hop(host)
    exists = "x-rtd-project" in fhdrs

    _, chdrs = _head_first_hop("https://definitely-not-a-real-slug-control" + HOSTED + "/")
    control_clean = "x-rtd-project" not in chdrs

    status, hdrs, body = _head(host)  # final hop, for the privacy verdict

    if not control_clean:
        rep.add("B1", WARN, "RTD existence test",
                "control slug returned x-rtd-project; test unreliable")
    elif exists:
        rep.add("B1", PASS, "RTD project exists",
                f"{slug} returns x-rtd-project on the first hop "
                f"(HTTP {fstatus}); bogus control does not")
    else:
        rep.add(
            "B1", BLOCKER, "RTD project exists",
            f"{slug} returned HTTP {fstatus} with NO x-rtd-project header - identical to a\n"
            "deliberately bogus control slug. The project does not exist (catalogue #24).\n"
            "Nothing will serve, and the {{token}} placeholder will fail to resolve.",
        )

    eff = body.splitlines()[0] if body else ""
    on_rtd_host = f"{slug}{HOSTED}" in eff
    # A product URL means the project carries a working Force 301 - that is the
    # CORRECT retired state, not a leak. Classifying on "not a login page"
    # alone reported canonical-charmcraft as a public duplicate (catalogue #23).
    retired = re.match(r"https://(canonical\.com|ubuntu\.com)/", eff) is not None

    if "accounts/login" in eff or "cas/login" in eff:
        rep.add("B2", PASS, "RTD project is Private", "anonymous request lands on the login wall")
    elif retired:
        rep.add(
            "B2", PASS, "RTD project is retired (Force 301)",
            f"anonymous request is redirected to {eff[:90]}\n"
            "Nothing is served at the RTD URL - this is the correct retired state.\n"
            "Do NOT also set privacy: the redirect de-indexes the old URL, and an auth\n"
            "wall can stop it firing for anonymous visitors (catalogue #23).",
        )
    elif "documentation.ubuntu.com" in eff:
        rep.add(
            "B2", WARN, "RTD project redirects off-host",
            f"redirected to {eff[:90]}\nNot a leak, but it points at the OLD "
            "documentation.ubuntu.com location rather than the new proxied URL.",
        )
    elif exists and status == 200 and on_rtd_host:
        title = re.search(r"<title>([^<]{0,80})", body, re.I)
        rep.add(
            "B2", WARN, "RTD project is Private",
            f"PUBLIC: anonymous visitors get HTTP 200 at {eff[:90]}\n"
            + (f"title: {title.group(1).strip()}\n" if title else "")
            + "A public version is an indexable DUPLICATE of the migrated docs.\n"
              "Fix VERSION-level privacy, not just project-level (catalogue #23).",
        )
    elif status == 404 and not exists:
        pass  # already reported as B1 blocker
    else:
        rep.add("B2", INFO, "RTD project privacy", f"inconclusive: HTTP {status} -> {eff[:70]}")


def check_marketing(rep: Report, path: str | None, gate_line: str) -> None:
    """B3 - the marketing page the path is supposed to live beside."""
    if not path:
        return
    product = "/" + path.split("/docs")[0].strip("/")
    host = "canonical.com" if "canonical" in gate_line else "ubuntu.com"
    status, _, _ = _head(f"https://{host}{product}")
    if status == 200:
        rep.add("B3", PASS, "Marketing page exists on the gated host", f"{host}{product} -> 200")
    elif status == 404:
        rep.add(
            "B3", WARN, "Marketing page exists on the gated host",
            f"{host}{product} -> 404. If there is no marketing page the convention is\n"
            f"/docs/<name> on ubuntu.com, not {product}/docs.",
        )
    else:
        rep.add("B3", INFO, "Marketing page check", f"{host}{product} -> HTTP {status}")


def check_live_vintage(rep: Report, cfg: Cfg, slug: str, which: str) -> None:
    """B4 - is this doc set actually in the DEPLOYED config? (catalogue #27)"""
    host = "staging.canonical.com" if which == "staging" else "canonical.com"
    url = f"https://{host}/_/addons/?client-version=0.50.0&api-version=1&project-slug={slug}"
    status, hdrs, _ = _head(url)
    dom = hdrs.get("x-rtd-domain", "")
    if status == 0:
        rep.add("B4", SKIP, "Doc set present in the DEPLOYED config", "host unreachable (VPN?)")
        return
    if not dom:
        rep.add(
            "B4", INFO, "Doc set present in the DEPLOYED config",
            "no x-rtd-domain header (prod strips x-rtd-*; this probe works on staging)",
        )
        return
    if dom.startswith(slug):
        rep.add("B4", PASS, "Doc set present in the DEPLOYED config", f"x-rtd-domain={dom}")
    elif "documentation-404" in dom:
        rep.add(
            "B4", WARN, "Doc set present in the DEPLOYED config",
            f"routed to the shared 404 backend (x-rtd-domain={dom}).\n"
            "Either not merged/pulled yet, OR the sync charm is holding a FALLBACK\n"
            "config because some token elsewhere in the file fails to resolve.\n"
            "Re-run with --estate to check token health across the whole file (#27).",
        )
    else:
        rep.add("B4", WARN, "Doc set present in the DEPLOYED config", f"unexpected x-rtd-domain={dom}")


# ------------------------------------------------------------- manual checklist


def add_manual_checks(rep: Report, be: str, slug: str, path: str | None, which: str) -> None:
    rep.manual_check(
        f"Is '{slug}' really the RTD project for this doc set?",
        "A script can only prove the project EXISTS, not that it is the right one.\n"
        "Real case: a repoint PR targeted canonical-jaas (nonexistent); the real\n"
        "project was canonical-jaas-documentation. Ask the author to confirm, and\n"
        "check which project serves the CURRENT docs:\n"
        "  curl -sSIL <current-docs-url> | grep -i x-rtd-project",
    )
    rep.manual_check(
        f"Does the token {{{{{slug}}}}} exist in the secret store?",
        "Only an operator can confirm. If it is missing, the deploy fails with\n"
        "'RTD token resolution failed ... HTTP 404' AND discards the whole config,\n"
        "blocking every other doc set (catalogue #27).",
    )
    rep.manual_check(
        "Does the repo-side conf.py meet the 6-point spec?",
        'slug = "<path>" (no leading slash) | html_baseurl hardcoded, versioned,\n'
        "TRAILING SLASH, never READTHEDOCS_CANONICAL_URL | ogp_site_url identical\n"
        '(verify independently) | sitemap_url_scheme = "{link}" |\n'
        'sitemap_filename = "doc-sitemap.xml" | overwrite_links.js in html_js_files.\n'
        "Also: builder must be dirhtml (else deep pages 404 - catalogue #19), and\n"
        "rtd_address must match the HAProxy Host exactly.",
    )
    rep.manual_check(
        "Does the served URL have a language segment?",
        "If RTD serves /<path>/en/<version>/ then html_baseurl must include /en/,\n"
        "and any per-version 404 guard must match that shape. '-m beg /<path>/<ver>'\n"
        "never matches a multi-language project (catalogue #12).",
    )
    rep.manual_check(
        "Test a DEEP page, not just the root",
        f"curl -sSIL 'https://{'staging.canonical.com' if which == 'staging' else 'canonical.com'}"
        f"/{path or '<path>'}/<deep-page>/' | grep -iE '^(HTTP|location)'\n"
        "Root-only testing misses the .html-vs-dirhtml deep-page 404 class (#19).",
    )
    rep.manual_check(
        "Rebuild EVERY active version on RTD after any conf.py change",
        "Canonical tags, sitemaps and flyout links are baked per build. A version\n"
        "that is not rebuilt keeps emitting the old URLs. A PR preview build is NOT\n"
        "the served version.",
    )
    if which == "prod":
        rep.manual_check(
            "Was the matching staging PR validated, not just merged?",
            "Served-docs checks must have passed on staging first. Ask explicitly.",
        )
        rep.manual_check(
            "Retire the old RTD URL",
            "On the OLD project: Exact redirect, /* -> https://<domain>/<path>/:splat,\n"
            "301, Force ON. Verify LOGGED OUT - a logged-in session gives a false pass.\n"
            "Also check the marketing page links point at the new URL.",
        )
    rep.manual_check(
        "Confirm the deploy actually happened",
        "Config merged != config live. The sync charm validates and can silently keep\n"
        "the last-known-good config. After merge, re-run this script with --online and\n"
        "check B4, or ask an operator for `juju status` on the sync unit.",
    )


# ----------------------------------------------------------------------- main


class _Parser(argparse.ArgumentParser):
    """argparse exits 2 on bad arguments; this script reserves 2 for 'blockers found'."""

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        print(f"error: {message}", file=sys.stderr)
        sys.exit(1)


def main() -> int:
    ap = _Parser(
        description="Reviewer aid for rtd-proxy-config migration PRs (read-only).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("--repo",
                    help="path to your rtd-proxy-config checkout. Optional if you run the "
                         "script from inside the checkout, or set RTD_PROXY_CONFIG.")
    ap.add_argument("--config", choices=("staging", "prod"), default="staging")
    ap.add_argument("--backend", help="backend name as it appears in `backend <name>`")
    ap.add_argument("--estate", action="store_true",
                    help="whole-file health only (token + anchor + hygiene); no doc set needed")
    ap.add_argument("--online", action="store_true",
                    help="also run network checks (RTD existence/privacy, marketing page, live config)")
    ap.add_argument("--baseline", help="git ref to diff against for deletions, e.g. upstream/main")
    args = ap.parse_args()

    if not args.estate and not args.backend:
        # _Parser.error() exits 1, never 2: this script reserves 2 for
        # "blockers found", so a usage error must never look like a review result.
        ap.error("give --backend <name>, or --estate for whole-file checks")

    args.repo = find_repo(args.repo)
    if not args.repo:
        print(
            "error: could not find your rtd-proxy-config checkout.\n"
            "Do one of:\n"
            "  * run this script from inside the checkout (any subdirectory works)\n"
            "  * pass --repo /path/to/rtd-proxy-config\n"
            "  * export RTD_PROXY_CONFIG=/path/to/rtd-proxy-config",
            file=sys.stderr,
        )
        return 1

    cfg = load(args.repo, args.config)
    rep = Report()

    print()
    _rule("rtd-review.py")
    print(f" repo    : {_clean(args.repo)}")
    print(f" config  : {args.config}/haproxy.cfg")
    print(f" backend : {_clean(args.backend or '(estate-wide only)')}")
    print(f" mode    : {'offline + online' if args.online else 'offline only'}")
    try:
        head = _run(["git", "-C", args.repo, "log", "-1", "--format=%h %s"], timeout=30)
        if head.returncode == 0:
            print(f" HEAD    : {_clean(head.stdout.strip()[:70])}")
            print("           ^ QUOTE THIS COMMIT IN YOUR REVIEW - the config changes daily")
    except Exception:
        pass

    # --- whole-file checks (always) ---
    check_parse(rep, cfg)
    check_token_health(rep, cfg)
    check_anchors(rep, cfg)
    check_hygiene(rep, cfg, args.config)

    path = None
    if args.backend:
        be = args.backend
        if cfg.backend_block(be) is None:
            rep.add("A0", BLOCKER, f"Backend '{be}' found in {args.config}",
                    "no `backend " + be + "` line. Check the name, or the diff is not applied.")
            rep.print_results()
            rep.print_manual()
            return rep.print_verdict()

        slug = cfg.slug_of(be)
        slug_ok = bool(slug) and _SLUG_OK.match(slug) is not None
        if not slug:
            rep.add("A0", BLOCKER, "RTD slug extracted from the backend",
                    "no `set-header Host <slug>.readthedocs-hosted.com` line")
            slug = ""
        elif not slug_ok:
            rep.add("A0", BLOCKER, "RTD slug is well formed",
                    f"{be} -> {slug!r}\n"
                    "An RTD slug is lowercase letters, digits and hyphens only. Check the\n"
                    "`set-header Host` line for a stray scheme, slash, dot or space.\n"
                    "Network checks are not run on a malformed slug, because it would\n"
                    "decide which host the script contacts.")
        else:
            rep.add("A0", PASS, "Backend and RTD slug located", f"{be} -> {slug}")

        check_three_sections(rep, cfg, be)
        if slug:
            check_slug_refs(rep, cfg, be, slug)
        path = check_path_consistency(rep, cfg, be)
        gate_rows = cfg.find(rf"^\s*use_backend\s+{re.escape(be)}\s+if\s+docs_")
        check_host_gate(rep, cfg, be, path)
        if slug:
            check_collisions(rep, cfg, be, slug, path)
        if args.config == "prod":
            check_prod_markers(rep, cfg, be)
        check_parity(rep, args.repo, be)
        if args.baseline:
            check_baseline(rep, args.repo, args.config, args.baseline)

        if args.online and slug_ok:
            check_rtd_project(rep, slug)
            check_marketing(rep, path, gate_rows[0][1] if gate_rows else "")
            check_live_vintage(rep, cfg, slug, args.config)
        elif args.online:
            rep.add("B*", SKIP, "Network checks (RTD existence/privacy, marketing, live config)",
                    "not run: no well-formed RTD slug (see A0)")
        elif slug:
            rep.add("B*", SKIP, "Network checks (RTD existence/privacy, marketing, live config)",
                    "re-run with --online to enable")

        add_manual_checks(rep, be, slug or "<slug>", path, args.config)
    else:
        rep.manual_check(
            "Estate mode only checked whole-file health",
            "Re-run with --backend <name> to review a specific doc set.",
        )

    rep.print_results()
    rep.print_manual()
    return rep.print_verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
