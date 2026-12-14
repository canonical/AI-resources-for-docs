# `rtd-review.py` — instructions for reviewers

This file has everything you need to use `rtd-review.py` effectively and safely. Read it once, all
the way through, before your first review. `rtd-review-USAGE.md` explains what each file in the
kit is for.

---

## Who this is for

**Documentation team reviewers** of `rtd-proxy-config` merge proposals for the RTD →
canonical.com / ubuntu.com docs migration.

| | |
|---|---|
| **Audience** | Anyone who needs to review HAProxy configuration for documentation hosted on ubuntu.com or canonical.com URLs |
| **Status** | A personal reviewer aid. It is **not** an official or supported Canonical tool. |
| **Owner** | Keirthana T S. If you find a false positive, contact Keirthana or send a PR. |

### What you need

- **Read access** to the `rtd-proxy-config` repository, and a local checkout of it
- **Python 3.9 or later**
- **The Canonical VPN**, only if you use `--online` against staging
- Optionally, `haproxy` on your `PATH` for the syntax check. Install it **inside a contained
  environment**, not directly on your machine (see "Warning: `haproxy -c` runs the config, not
  just reads it")
- **Recommended:** a contained environment such as Multipass, LXD or Workshop to run reviews in

---

## What this is

A script that runs the **mechanical** parts of a `rtd-proxy-config` review — about 25 checks — and then prints a list of the checks it **cannot** do, which you must do yourself.

## What it is NOT

**It is not an approval.** A clean run means "no machine-detectable blockers", nothing more.

Every genuine blocker found in this migration effort so far came from **judgement** — is this the right RTD project? is this the right URL family? should the old URL redirect or 404? — and none of those are greppable.

So the script handles the boring half so you can spend your attention on the half that actually catches things. If you treat a green run as permission to skip the manual list, this tool makes reviews **worse**, not better.

---

## 🔒 What it can and can't change

**The script itself changes nothing.** It doesn't write files, run git commands that change
anything, or send data anywhere. This was last audited on 2026-12-14, and the command list is
**enforced in code**:

| | |
|---|---|
| Files the script writes | **none**. Every `open()` is read mode |
| Commands it may run | exactly `git -C <repo> show <ref>:<path>`, `git -C <repo> log -1 --format=…`, `haproxy -v` and `haproxy -c -f <file>`, and **nothing else** |
| Commands it refuses | anything else, including `git commit`, `git push`, `rm`, and extra flags on the allowed commands |
| `shell=True` / `eval` / `exec` / `os.system` | none |
| Network | GET only, and only with `--online`. Only to `readthedocs-hosted.com`, `canonical.com` and `ubuntu.com`, and only for a well-formed RTD slug. Nothing POSTed |
| Credentials | never reads the secret store, the RTD dashboard, or any token |
| Output | text from the config, commit messages and web pages is printed with control characters escaped, so a config can't rewrite or hide the script's results |

The refusal is real, not just documented. Before running anything, an internal `_run()` wrapper
checks the whole command (the program, every flag and the number of arguments) against the four
shapes above, and raises `PermissionError` for anything else. A later edit can't add a write action
without changing that check, which is easy to spot in a diff.

Verify it yourself with two commands:

```bash
grep -nE "open\([^)]*['\"][wax]|\.write\(|os\.remove|shutil\.(copy|move|rmtree)" rtd-review.py
grep -nE 'subprocess\.|shell=True|os\.system' rtd-review.py
```

- The first command should print **nothing**: no file is opened for writing, removed or copied.
- The second should print **three** lines: one in the docstring that says there is no
  `shell=True`, the `def _run(` line, and the single `subprocess.run(` call inside `_run()`. Any
  other line means a command is run outside the allow-list.

The script's only output is text on your terminal. **You** make every change, as you do today.

### ⚠️ Warning: `haproxy -c` runs the config, not just reads it

Check A1 runs **your local `haproxy -c`** on the config you have checked out. This is HAProxy's
behaviour, not the script's: it's exactly the same if you run `haproxy -c` yourself during a
manual review. The script doesn't protect you from it.

While HAProxy checks a config, it can:

- **run code the config loads.** A line such as `lua-load <file>` makes `haproxy -c` run that Lua
  file with your user's permissions. Tested on HAProxy 3.2.25: the Lua file ran and wrote to disk.
- **read your environment variables.** HAProxy expands `"${NAME}"` in quoted values from your
  shell's environment.
- **use the network.** HAProxy looks up `server` hostnames while checking. Combined with the point
  above, a config can send the value of an environment variable, such as a token, out as a DNS
  lookup. Tested on HAProxy 3.2.25: `haproxy -c` looked up a hostname built from a variable.

This matters because you usually check a branch someone else wrote, before it's merged. The merge
gate on `rtd-proxy-config` doesn't help here. It controls what gets deployed, not what runs on the
reviewer's machine. The configs in the repository don't do any of this today. The risk is a branch
that adds it.

**Check A1a** looks for a few obvious code-loading lines, such as `lua-load`, before running
`haproxy -c`, and skips `haproxy -c` if it finds one. It's a quick scan, **not a protection**. It
doesn't catch `${NAME}` expansion or hostname lookups, and HAProxy has more directives than it
knows about.

To protect yourself:

- **Run reviews in a contained environment.** See "Run it in a contained environment" under
  "Setup".
- **Read the diff before you run the script on a branch.** See "Reviewing a merge proposal that
  isn't merged yet".
- **If you run the script directly on your machine, don't have `haproxy` installed.** A1 is then
  skipped and added to the manual checks, and nothing from the config is run.

---

## Setup

### Getting the kit

Clone the repository this file came from. The script uses only the Python standard library, so
there's nothing to install. The kit doesn't need to be inside your `rtd-proxy-config` checkout.

Run `git pull` in your clone of the kit before each review session, so your copy matches the
current checks. Changes go straight to `main` and aren't released as versions, so to see what
changed before you pull:

```bash
git fetch
git log -p HEAD..origin/main
git pull
```

Don't pass copies of the files around. A copy stops matching the instructions as soon as the
repository changes.

When you report a problem, include the output of `git rev-parse --short HEAD` from your clone of
the kit, so it's clear which version you ran.

### Telling it where your checkout is

The script doesn't assume any directory layout. It finds your `rtd-proxy-config` checkout in this order:

1. **`--repo /path/to/rtd-proxy-config`**, if you pass it
2. **the `RTD_PROXY_CONFIG` environment variable**, if it's set
3. **your current directory**, or any directory above it. Running the script from anywhere inside the checkout works.

If none of those finds a checkout, it stops with an error that lists those three options. It never guesses.

The simplest setup is to set the variable once in your shell profile:

```bash
export RTD_PROXY_CONFIG=/path/to/your/rtd-proxy-config
```

### Run it in a contained environment (recommended)

Run reviews inside a contained environment, such as a Multipass VM, an LXD container or a
Workshop, rather than directly on your machine. This matters most when you review a branch that
isn't merged yet, which is most reviews. "Warning: `haproxy -c` runs the config, not just reads
it", above, explains why.

A contained environment only helps if it can't reach anything worth protecting. Set it up like
this:

1. **Fetch and check out the branch on your own machine**, not inside the environment. Checking
   out a branch doesn't run anything in it.
2. **Copy the checkout and the kit into the environment. Don't mount them.** If you mount your
   checkout read-write, code run by `haproxy -c` could write into it. For example, a file written
   to `.git/hooks/` would run **on your machine** the next time you use git there. If your tool
   can only share folders by mounting, make the mount read-only.
   Copy only what the script needs: the `staging/` and `prod/` folders, plus `.git` only if you
   use `--baseline`. A checkout's `.git/config` can hold credentials in its remote URLs.
3. **Keep credentials out.** Don't mount your home folder. Don't copy in, or forward, SSH keys,
   your SSH agent, browser sessions or tokens, and don't set secrets as environment variables
   inside the environment. The script needs none of them, and `haproxy -c` can read the
   environment.
4. **Install `python3` and `haproxy` inside the environment, then take it offline** before you run
   the script. Without a network, `haproxy -c` can't send anything anywhere. Point the script at
   the copied checkout with `--repo` or `RTD_PROXY_CONFIG`.
5. **Throw the copy away when you've finished.** Don't copy anything back to your machine.

With LXD, for example, step 2 is
`lxc file push --recursive /path/to/rtd-proxy-config <instance>/root/`. Other tools have their own
copy command.

**HAProxy version:** check which version the environment installs with `haproxy -v`. The deploy
host has been observed running 2.4.30. An environment with HAProxy 2.4 makes the A1 parse check a
much closer match to deployment than a newer local version.

**`--online` and the VPN:** `--online` needs the network, and against staging it needs the
Canonical VPN, so it can't run in an offline environment. Run the `--online` steps on your own
machine **without `haproxy` installed**. A1 is then skipped, so HAProxy doesn't check the config.
The script's own network checks only contact RTD, canonical.com and ubuntu.com, and only for a
well-formed RTD slug.

## How to use it

The examples below use `rtd-review.py` as a placeholder. Replace it with the path to wherever you saved the script, and use your own remote name if it isn't `upstream`.

```bash
# 1. make sure you are reviewing the current config
cd /path/to/your/rtd-proxy-config
git fetch upstream main -q && git checkout main && git pull

# 2. whole-file health — RUN THIS EVERY TIME, even for a one-line diff
python3 rtd-review.py --config staging --estate

# 3. the doc set under review
python3 rtd-review.py --config staging --backend <backend-name> --online

# 4. for a production PR
python3 rtd-review.py --config prod --backend <backend-name> --online --baseline upstream/main
```

`<backend-name>` is the name exactly as it appears in `backend <name>` in the config — e.g.`feast-docs`, `hpc`, `mlflow-docs`.

**Exit codes:** `0` = no machine-detectable blockers · `2` = blockers found · `1` = usage error, including when it can't find your checkout.

### Reviewing a merge proposal that isn't merged yet

The script reads your **working tree**, so check out the proposed branch first. Do these steps
on your own machine, in this order. They only change your local working tree, and they create no
commits.

**1. Fetch the branch and read the diff before anything runs it:**

```bash
git fetch <author's repo URL> <branch-name>
git diff --stat main...FETCH_HEAD
git diff main...FETCH_HEAD | grep -nE '^\+.*(lua-|program|command|external-check|ssl-engine|ssl-provider|insecure-(fork|setuid)|setenv|presetenv|resetenv|unsetenv|\$\{)'
```

- The `--stat` command lists every file the branch changes. A config change normally touches only
  `staging/haproxy.cfg` or `prod/haproxy.cfg`. Ask about any other file, especially a new script
  or a `.lua` file.
- The `grep` finds added lines that could make HAProxy run code or read your environment. It
  should print nothing. If it prints anything, read those lines. If you can't tell why they're
  there, **don't run HAProxy or the script on that branch**. Raise it with the author and an admin.

**2. Check out the branch and run the script.** Do this inside your contained environment if you
have `haproxy` installed:

```bash
git checkout --detach FETCH_HEAD
python3 rtd-review.py --config staging --backend <backend-name> --online
git checkout main          # return to main when you've finished
```

Reading the diff doesn't replace a contained environment. The pattern catches the obvious cases,
and HAProxy has more ways to run code than any short list covers.

### Why step 2 matters

`--estate` checks the **whole file**, not the diff. One doc set's broken `{{token}}` makes the deploy tooling discard the **entire** config and keep serving the previous one — so everybody else's merges silently stop deploying. That has happened before, and it is invisible to `haproxy -c`. Thirty seconds of `--estate` is the single highest-value thing in this script.

If `--estate` reports a blocker on a backend that is **not** part of the PR you are reviewing: it is still a real problem, but **it is not the author's fault**. Say so explicitly, flag it separately, and tell them their change is fine but cannot deploy until the other token is fixed.

---

## Reading the output

Three sections:

1. **CHECKS PERFORMED** — every check with `PASS` / `WARN` / `BLOCKER` / `INFO` / `SKIP`, plus why it matters and a catalogue reference.
2. **CHECKS YOU MUST DO** — tick-box list with the command or the question to ask the author.
3. **VERDICT** — counts, and whether machine blockers exist.

| Tag | Meaning |
|---|---|
| `BLOCKER` | Do not approve until fixed |
| `WARN` | Flag in review; use judgement. Some are legitimate (e.g. a project genuinely named `...-staging`) |
| `INFO` | Context, no action |
| `SKIP` | Not run — usually needs `--online`, VPN, or a local `haproxy` |

⚠️ **Quote the commit it prints.** The config changes daily; a review of "the staging config" is ambiguous, a review of `e6a354a` is not.

### What each check ID means

Every result line starts with a check ID. The checks fall into three groups.

**Whole file**, run every time, whatever the diff:

| ID | Checks that… |
|---|---|
| A1a | the config has none of a few obvious code-loading directives. If it has one, `haproxy -c` isn't run. A quick scan, **not a protection** (see "Warning: `haproxy -c` runs the config, not just reads it") |
| A1 | the config parses with `haproxy -c` (see the version caveat under "Limits") |
| A7b | every `{{token}}` names a real `canonical-*` project slug |
| A7c | each backend's token slug matches its `Host` slug |
| A7 | no token is a literal secret |
| A2c | every `slug_*` ACL ends with the `(&\|$)` anchor |
| A8–A13 | no placeholder values, merge damage, domain in a URL path, backslash line continuations, unconditional 404 guards, or staging slugs in prod |

**The doc set you named with `--backend`:**

| ID | Checks that… |
|---|---|
| A0 | the backend exists, and its RTD slug is well formed (lowercase letters, digits and hyphens). Network checks don't run on a malformed slug |
| A2 | all three sections are present: backend, frontend ACLs, and slug ACL |
| A3 | the RTD slug appears exactly five times |
| A4, A4b | the URL path is consistent, and the `replace-path` back-reference is right |
| A5, A5b | the host gate is a real domain; warns on the looser `hdr_sub` form |
| A6, A6b | the slug doesn't collide with another, and the path doesn't shadow another |
| A14 | in prod, the block sits above the `!!! ADD NEW !!!` markers |
| A15 | no backend was removed compared with `--baseline` |
| A16 | staging and prod use the same slug |

**Network checks**, only with `--online`:

| ID | Checks that… |
|---|---|
| B1 | the RTD project exists |
| B2 | the RTD project is Private, or correctly retired with a redirect to its new URL |
| B3 | the marketing page exists on the gated host |
| B4 | the doc set is in the **deployed** config, not just the committed one (staging only) |

If B4 says the doc set is routed to the shared 404 backend while the config is correct, the
deployment tooling is probably holding an older config. That usually means a broken token somewhere
else in the file, so run `--estate`.

---

## Limits you should know

- **The parse check reflects *your* HAProxy.** The only deploy host ever observed ran **2.4.30**; if your machine is newer, a local pass is *indicative, not a gate*. Multi-line `lf-string` is the classic thing 2.4 rejects and newer versions accept.
- **`--online` needs the Canonical VPN** to reach `staging.*`.
- **Production strips `x-rtd-*` headers**, so the "is it actually deployed?" probe works on staging only.
- **It cannot see** Launchpad merge proposals, the RTD dashboard, the secret store, built HTML, `conf.py`, or whether a token exists.
- **It reads your working tree**, not the merge proposal branch. Check out the change first (see above).
- 🟡 **The config template evolves.** New required sections have appeared before (the `slug_*` ACL did not always exist). If the template changes, this script will silently stop checking the new thing until someone updates it.

## If you hit a false positive

Contact Keirthana or send a PR rather than working around it. A noisy check is worse than no check, because people start ignoring the output. Four have already been found and fixed during testing:

- The existence test reported every **Private** project as nonexistent. It was following redirects and reading the login page's headers.
- `canonical-charmcraft-staging` in prod was flagged as a blocker. It's a genuinely named real project, so this is now a warning.
- The "above the ADD-NEW markers" check wrongly applied to the `slug_*` ACLs. That section sits after the marker by design.
- A **retired** project, one with a Force 301 redirect to its new URL, was reported as a public leak. Redirecting to the new URL is the correct end state, so this now passes.

## If you change the script

The config template changes over time. New required sections have appeared before, and when that
happens this script keeps passing while it silently misses the new thing. Whoever changes the
template, or notices the script has fallen behind it, should update the script.

After any change to `rtd-review.py`, run these checks from inside your checkout. All of them must
still give the expected result.

| Command | Expected result |
|---|---|
| `python3 -m py_compile rtd-review.py` | no output |
| `python3 rtd-review.py --config staging --backend hyrum` | exit `0`, no blockers |
| `python3 rtd-review.py --config staging --estate` | exit `0`, no blockers |
| `python3 rtd-review.py --config prod --estate` | exit `0`; one WARN for `canonical-charmcraft-staging` is expected |
| run from a directory outside any checkout, with no `--repo` | exit `1`, with a message saying how to point it at your checkout |

Then check that it still catches a real past failure. Commit `e98e5bb` added a backend whose token
was never filled in, and that froze deployments for four days. This loads that commit into a
temporary directory without touching your checkout:

```bash
T=$(mktemp -d); mkdir -p "$T/staging" "$T/prod"
git show e98e5bb:staging/haproxy.cfg > "$T/staging/haproxy.cfg"
git show e98e5bb:prod/haproxy.cfg    > "$T/prod/haproxy.cfg"
python3 rtd-review.py --repo "$T" --config staging --backend qualcomm-dragonwing
```

Expected: exit `2`, with blockers A7b, A7c and A3.

Then check that A1a still stops `haproxy -c` from running code. This adds a harmless `lua-load`
line to a temporary copy of the staging config. The Lua file only creates a marker file in the
same temporary directory:

```bash
T=$(mktemp -d); mkdir -p "$T/staging" "$T/prod"
git show HEAD:prod/haproxy.cfg > "$T/prod/haproxy.cfg"
printf 'local f=io.open("%s/RAN","w") f:close()\n' "$T" > "$T/x.lua"
git show HEAD:staging/haproxy.cfg | sed "0,/^global/s||global\n  lua-load $T/x.lua|" > "$T/staging/haproxy.cfg"
python3 rtd-review.py --repo "$T" --config staging --estate
ls "$T"
```

Expected: exit `2`, with blocker A1a, and **no** `RAN` file in the `ls` output. A `RAN` file means
`haproxy -c` ran the Lua code, so the guard is broken. Don't share the script until it's fixed.
Run this test in a contained environment if you have `haproxy` installed, because a broken guard
runs the file.

If you used `--online`, its results depend on the current state of each RTD project, so they can
change without anyone editing the script.

## Questions, or something looks wrong

Ask **Keirthana T S**, who owns the script.

## Looking up a failure

Many findings cite a catalogue entry, for example `(catalogue #27)`. Look up that number in
`rtd-review-failure-catalogue.md`, which is part of this kit. Each entry gives the symptom, the
cause, the fix, and how to detect the problem.

The finding text explains the problem on its own, so you only need the catalogue when you want the
full background, or when you need to explain the fix to the author.
