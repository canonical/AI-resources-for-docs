# RTD → canonical.com/ubuntu.com migration — failure catalogue

Symptom → cause → fix, for every recurring issue seen during the migration effort.

This is **reference material** for understanding why a check failed. When `rtd-review.py` cites a
catalogue entry (`#n`), look it up here for the cause, the fix, and how to detect it. You don't need
to read it end to end.

Entries record real incidents by commit hash, not by who wrote or reviewed the change. Several mistakes here were made by careful, experienced reviewers, so they're written up as things anyone can miss.

Replace `<path>` (e.g. `data/spark/docs`), `<host>` (staging or prod domain),
`<rtd-host>` (the `*.readthedocs-hosted.com` project host).

---

## 1. Canonical URL points at the RTD host

**Symptom**
```html
<link rel="canonical" href="https://<rtd-host>/..." />
```
instead of `https://<prod-domain>/<path>/…/`.

**Check**
```bash
curl -s https://<host>/<path>/ | grep -i 'rel="canonical"'
```

**Cause** — `conf.py` uses `html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "/")`.
RTD fills that variable with the **RTD host** (no custom domain is set, because we serve via
the proxy). So the canonical is whatever RTD thinks its domain is → the RTD host.

**Fix** — hardcode the production URL in `conf.py`:
```python
slug = "<path>"
html_baseurl = f"https://<prod-domain>/{slug}/{os.environ.get('READTHEDOCS_VERSION', 'local')}/"
```
Then **rebuild every active version** (the tag is baked per-build).

---

## 2. Fused URL — version glued to the page path

**Symptom** — URLs like `https://canonical.com/data/spark/docs/3.5explanation/monitoring/`
(the version `3.5` and page `explanation/...` are concatenated). Seen in the sitemap and/or canonical.

**Check**
```bash
curl -s https://<host>/<path>/doc-sitemap.xml | grep -o 'https://[^<]*' | head
```

**Cause** — `html_baseurl` is **missing its trailing slash**, so `html_baseurl + sitemap_url_scheme`
joins with no separator.

**Fix** — add the trailing `/`:
```python
html_baseurl = f"https://<prod-domain>/{slug}/{os.environ.get('READTHEDOCS_VERSION', 'local')}/"
#                                                                                              ↑
```
Rebuild all versions. (Under RFC 3986 URL-join, a base without a trailing slash treats the last
segment as a *file*, so it's replaced or fused — never appended.)

---

## 3. Soft 404 — invalid page returns 200

**Symptom** — a nonexistent page renders "not found" content but with `HTTP/2 200`.

**Check**
```bash
curl -sI https://<host>/<path>/invalid/page/ | head -1   # want 404, not 200
```

**Cause** — `slug` in `conf.py` is wrong/empty, so the soft-404 guard
(`{ var(txn.orig_path) -m sub /docs/404 }`) doesn't line up with what RTD serves.

**Fix** — set `slug` to the **exact URL path** after the domain, root of the docs only,
**no language/version** segment. Must equal the HAProxy frontend path:
```python
slug = "<path>"        # e.g. "mir/docs", "juju/docs/ops", "data/spark/docs"
```

---

## 4. PDF / flyout link contains a scaffold version slug

**Symptom** — the flyout PDF link is e.g.
`https://ubuntu.com/kernel/docs/_/downloads/en/ha-proxy-ubuntu-com/pdf/`
(domain/path correct, but the **version segment** is a scaffold name).

**Check** — open the flyout on `https://<host>/<path>/`, inspect the version links + PDF link.

**Cause** — the RTD project's **active/default version is a migration-scaffold version**
(`ha-proxy-*`, `*-migration`, `*-proxy`, `migrate-*`). Its slug leaks into all generated links.

**Fix** — in the RTD dashboard: deactivate/hide scaffold versions, ensure `latest`/`stable`
are active, set **default version** to `latest` or `stable`, rebuild.

---

## 5. "No change after we fixed it" — stale/other-branch build

**Symptom** — a fix (analytics tag, conf change, content) is merged and the **PR preview build
looks correct**, but the served page (even in incognito) shows the old content.

**Cause** — the **served version** (`latest`/default) builds from a **specific branch**
(usually `main`). A **PR/preview build is a separate external build with its own URL** — it is
**not** the served version. If the fix isn't on the served branch, or that version wasn't rebuilt,
nothing changes. (Same branch-vs-version mismatch as the Multipass `latest`←`main` case.)

**Check** — RTD dashboard → Versions (which branch does the served version track?) → Builds
(did the served version build *after* the commit landed?).

**Fix** — merge the fix into the branch the served version tracks; rebuild that version.
Only suspect the **content cache** if the change is in a **`.js`/CSS asset** (see #8) — HTML `<head>`
is not page-cached by the proxy.

---

## 6. Docs show the generic docs-404 page

**Symptom** — the whole doc set renders the shared "page not found" docs page.

**Cause** — wrong host gate in HAProxy: the `use_backend … { hdr_sub(host) -i <domain> }` gates on
the wrong domain, so the path never routes to the backend.

**Fix** — match the gate to where the docs live:
marketing page on `canonical.com` → `host_canonical`; on `ubuntu.com` → `ubuntu.com`;
no marketing page → `/docs/<name>` + `ubuntu.com`; Canonical-owned charm → `/juju/docs/<charm>` +
`host_canonical` (docs *of a charm* — not "Charmed <Product>" product docs).

---

## 7. Docs look like the main website

**Symptom** — the path renders the marketing site, not the docs theme.

**Cause** — a content-cache exception for that path hasn't been removed.

**Fix** — contact the SRE / content-cache owner (Michael Park / Nicolas Bello) to clear the
exception. Not fixable in HAProxy or `conf.py`.

---

## 8. Sitemap missing or a version's sitemap 404s

**Symptom** — `/<path>/doc-sitemap.xml` (or `/sitemap.xml`) 404s, or one version's sitemap 404s
while others work.

**Cause(s)**
- `sitemap_filename` not set in `conf.py` → only `sitemap.xml` (RTD's own) exists, `doc-sitemap.xml` 404s.
- Or that **version didn't build / isn't active** → no sitemap generated for it.

**Fix**
- Add `sitemap_filename = "doc-sitemap.xml"` to `conf.py`; rebuild.
- For a single-version 404: activate + rebuild that version in the RTD dashboard; confirm the
  build succeeded.

---

## 9. Two sitemaps (`sitemap.xml` = RTD URLs, `doc-sitemap.xml` = correct)

**Symptom** — `sitemap.xml` shows `*.readthedocs-hosted.com` URLs; `doc-sitemap.xml` shows correct ones.

**Cause** — `sitemap.xml` is **RTD's own auto-generated** sitemap; `doc-sitemap.xml` is your Sphinx
(`sphinx-sitemap`) output. Both are served through the proxy.

**Fix** — submit/reference **`doc-sitemap.xml`** everywhere (Search Console, canonical sitemap-index).
Optionally 404 the RTD `sitemap.xml` at HAProxy. Don't rely on a per-version Sphinx `robots.txt` —
crawlers read `robots.txt` at the **domain root**, not the version path.

---

## 10. Flyout link has doubled `https://` or a stray leading `/`

**Symptom** — flyout/version links are malformed (`https://https://…` or `//path`).

**Cause** — the `overwrite_links.js` constants include the protocol or a leading/trailing `/`,
or **multiple** overwrite scripts run (static file **and** the RTD Custom Script addon).

**Fix** — in `overwrite_links.js`, `new_address` should be host+path only, **no protocol, no
trailing slash** (e.g. `ubuntu.com/robotics/docs`). Use **one** method: static `html_js_files`
**or** the RTD Custom Script addon, not both.

---

## 11. Old RTD URL still live after migration (duplicate content)

**Symptom** — the new URL (`https://<prod-domain>/<path>/`) serves correctly, **but the old
`https://<rtd-host>/` still loads the docs directly**. Two live copies → user confusion +
duplicate-content/SEO problems + the RTD URL stays indexed in Google.

**Check** (in a **logged-out incognito** window, or curl)
```bash
curl -sSIL -A "Mozilla/5.0" "https://<old-rtd-host>/" | grep -iE '^(HTTP|location)'
```
If it returns `200` and serves docs → the old URL is leaking.

**Cause** — after a proxy migration you often end up with **two RTD projects**: the new
`canonical-<product>-proxy` (private, behind the proxy — correct) and the **original**
`canonical-<product>` which is **still Public**. The original's `readthedocs-hosted.com` URL is
publicly reachable and **bypasses HAProxy entirely** (it hits RTD directly).

**Fix** — this is an **RTD dashboard change on the OLD original project, NOT HAProxy** (the proxy
never sees `readthedocs-hosted.com` traffic):
1. On the **old** project (`canonical-<product>`, **not** the `-proxy` one) → **Redirects** →
   **Add redirect**:
   - **Type:** `Exact redirect` (supports `/*` wildcard + `:splat`; *not* "Page redirect", which is
     single-page/same-path-across-versions only).
   - **From:** `/*`
   - **To:** `https://<prod-domain>/<path>/:splat` — keep the **separating slash** before `:splat`
     (`.../docs/:splat`, never `.../docs:splat`).
   - **HTTP status:** **301 Permanent** (migration is permanent; 301 de-dupes and transfers SEO;
     302 keeps the old URL indexed).
   - **✅ Force redirect ON** — without it, existing pages return `200` (served) instead of
     redirecting. #1 gotcha.
2. **Versions:** `:splat` carries the version segment automatically → **one `/*` rule covers ALL
   versions.** Do **not** add a per-version rule. Only add a second rule if the old/new version-path
   **shapes differ** (e.g. old `/en/latest/…`, new has no `/en/` → add `/en/*` → `.../:splat` to
   strip, plus the `/*` catch-all). Compare one deep link old-vs-new to decide (Anbox Cloud gotcha:
   don't let `en/latest/` produce a 404 on the new site).
3. **Optional, after redirect verified:** set the old project **Private** for full SEO cleanup.

**Verify — MUST be logged out / incognito** (a logged-in RTD session shows the redirect even if a
public visitor would hit an auth wall — false positive):
```bash
curl -sSIL -A "Mozilla/5.0" "https://<old-rtd-host>/"                    # want 301 → new root
curl -sSIL -A "Mozilla/5.0" "https://<old-rtd-host>/en/latest/some/page/" # want 301 → real page (200), not 404
```

**Private + Force-redirect interaction** — if you set the old project Private, re-verify logged-out
that visitors still get the **301**, not an RTD **login/403 wall**. Force redirect normally fires
before the auth wall, but confirm — otherwise external visitors from old Google links hit a login
page instead of the docs.

**Verified case:** `canonical-charmed-spark` → `canonical.com/data/spark/docs/` (2026-08). Case A
(version paths matched) → single `/*` rule; set Private; confirmed all versions 301 correctly
logged-out.

---

## 12. Per-tag custom 404 never fires — language segment in the served path

**Symptom** — a bad page under a **specific tagged version** renders RTD's **broken/unstyled 404**
instead of the styled custom 404, e.g. `https://<host>/<path>/en/v36/does-not-exist/` looks broken.
The custom `http-response return status 404 …` block for that version exists in HAProxy but seems
to do nothing.

**Cause** — the per-tag guard uses a **prefix match that omits the language segment**:
```haproxy
{ var(txn.orig_path) -m beg /<path>/v36 }        # BUG
```
but the **served** path is `/<path>/en/v36/…` (multi-language projects insert `/<lang>/` *before*
the version). `-m beg` (prefix) never matches → the custom 404 block is skipped → the generic
`/docs/404` guard also misses (path has no `404` token) → RTD's own broken 404 is served through.
Single-language projects (e.g. microceph, `/ceph/docs/v19.2.0-squid/…`, no `/en/`) don't hit this —
which is why copying their pattern by analogy breaks a multi-language project.

**Check** — curl one real versioned URL and look at the served path shape:
```bash
curl -sSIL "https://<host>/<path>/en/v36/does-not-exist/" | grep -iE '^(HTTP|content-type)'
```

**Fix** — make the match include the language segment, or (better) be language-agnostic:
```haproxy
# language-agnostic, robust (recommended; bracket the token so /v3/ ≠ /v32/):
{ var(txn.orig_path) -m sub /v36/ }
# or explicit (English-only, accepted if team confirms no other languages):
{ var(txn.orig_path) -m beg /<path>/en/v36 }
```
Apply to **every** version. Keep each `http-response return … lf-string …` on a **single physical
line** (HAProxy 2.4 chokes on `\`-continued multi-line `lf-string` → "unmatched quote").

**Review rule** — verify each per-tag guard string against **one real served versioned URL**
(curl it). Never trust "the version slug exists" alone; confirm the **full prefix including the
language segment**. Valid syntax that matches a path which never occurs is invisible to
`haproxy -c`.

---

## 13. Placeholder host-gate — backend correct but docs 404 at the new URL

**Symptom** — a newly added doc set 404s at its new URL even though the backend block looks correct.

**Check** — read the frontend `use_backend` line for a literal placeholder:
```haproxy
use_backend <b> if docs_<b> { hdr_sub(host) -i new-domain }   # BUG: "new-domain" placeholder
```

**Cause** — the host gate was left as an unfilled placeholder (`new-domain`, `example.com`, `<host>`,
`TODO`). The path ACL matches, but the host gate is **always false**, so `use_backend` never fires
and the request falls to `default_backend 404`.

**Why it merges** — `new-domain` is a **syntactically valid** string to match a Host header against,
so `haproxy -c` does **not** flag it. Semantic placeholder bug, not syntax.

**Fix** — replace with the correct gate per the host-gating rule (e.g. `/juju/docs/*` charms →
`host_canonical`):
```haproxy
use_backend <b> if docs_<b> host_canonical
use_backend <b> if rtd_assets referer_<b>
```

**Review rule** — before merge, grep the new block for placeholder tokens:
`new-domain`, `example.com`, `<...>`, `TODO`, `FIXME`, `changeme`, `xxx`. Verified case:
`mediawiki-k8s-charm` (2026-08).

---

## 14. Botched merge — duplicate backend / leftover conflict markers

**Symptom** — after a hand-resolved merge, HAProxy **fails to start** (`backend '<name>' has the
same name as …`) or `haproxy -c` errors on `<<<<<<<` / `=======` / `>>>>>>>`.

**Cause** — a merge either (a) left **git conflict markers** in the file, or (b) **duplicated a whole
backend/frontend block** (e.g. one copy wedged mid-file, one at the correct spot above the
`!!! ADD NEW … ABOVE THIS LINE !!!` marker). HAProxy rejects duplicate backend names outright;
duplicate ACLs warn.

**Danger** — a careless conflict resolution can **delete a live backend** (e.g. dropping
`ubuntu-pro-docs` while keeping `ubuntu-pro-client`). Always keep **both** the pre-existing and the
new backend/frontend.

**Fix / verify**
```bash
grep -nE '^(<<<<<<<|=======|>>>>>>>)' prod/haproxy.cfg     # must return nothing
grep -c 'backend <name>' prod/haproxy.cfg                  # must be exactly 1 per backend
haproxy -c -f prod/haproxy.cfg                             # catches duplicate-name errors
```
Keep the copy sitting just above the `!!! ADD NEW BACKENDS/ACLS ABOVE THIS LINE !!!` marker
(the repo convention); delete the mis-placed duplicate. Attribution tip: `git blame` the surviving
lines to confirm the intended author's commit is the one retained (blame follows surviving lines).

---

## 15. App-level `redirects.yaml` shadows the proxy (redirect fires before HAProxy)

**Symptom** — a `/<path>/docs` URL redirects to the **old RTD host** (or elsewhere) even though the
HAProxy backend is correct and points at the new project. HAProxy/RTD work is masked.

**Check** — fetch the site repo's redirect map and grep for the path:
```bash
# canonical/ubuntu.com repo:
grep -nE '<path>/docs|<path>/\(\?P<path>' redirects.yaml
```

**Cause** — the marketing site app (`canonical/ubuntu.com`) has an **app-level redirect** in
`redirects.yaml` that matches the docs path and fires **before** the request ever reaches HAProxy.
(Root cause of the long robotics saga: a `robotics/docs/(?!sitemap\.xml)(?P<path>.*)` rule →
old RTD host.)

**Fix** — remove/repoint the offending `redirects.yaml` entries so `/<path>/docs` reaches the proxy.
This is an **IS/website PR** (owned by the web team), **not** an `rtd-proxy-config` change.

**Pre-merge collision check** — before promoting a new doc set, confirm `redirects.yaml` has **no
rule capturing its path** (an exact rule like `pro/beta` does *not* shadow `/pro/docs`; a broad
`pro/(?P<path>.*)` catch-all *would*). No catch-all over your path = clear. Verified: `/pro/docs`
had no `pro/*` catch-all (2026-08), so no collision.

---

## 16. Domain baked into the URL path (`/canonical.com/<path>` instead of `/<path>`)

**Symptom** — a newly added doc set 404s for all visitors; the diff looks structurally complete.

**Check** — read the `replace-path`, both `Location` rewrites, and the two ACLs for the domain
appearing as a **path segment**:
```haproxy
http-request replace-path ^/canonical.com/openstack/docs/(/)?(.*) /\2   # BUG: canonical.com in path
acl docs_openstack path_beg -i /canonical.com/openstack/docs             # BUG
```

**Cause** — the author confused the **domain** (the *host*, e.g. `canonical.com`) with the **URL
path**. The domain belongs **only** in the host gate (`{ hdr_sub(host) -i canonical.com }`), never in
the path. As written, only `canonical.com/canonical.com/openstack/docs/…` would match — real requests
to `canonical.com/openstack/docs/` match nothing → `default_backend 404`.

**Fix** — remove the domain from **every** path reference (all 4 rewrites + 2 ACLs); keep it only in
the host gate:
```haproxy
http-request replace-path ^/openstack/docs(/)?(.*) /\2
acl docs_openstack path_beg -i /openstack/docs
use_backend openstack if docs_openstack { hdr_sub(host) -i canonical.com }   # domain lives HERE
```

**Review rule** — grep the new block for the domain-as-path-segment: `grep -nE '/(canonical|ubuntu)\.com/' <file>.cfg`. Parses clean, so `haproxy -c` won't catch it. Verified case: **openstack** (2026-08),
fixed on the second iteration.

---

## 17. `ogp_site_url` (or any URL setting) has a wrong path segment while `html_baseurl` is right

**Symptom** — OpenGraph/social-preview URLs point to a non-existent path (e.g.
`canonical.com/canonical/docs/…`) even though the canonical link (`html_baseurl`) is correct.

**Check** — read `conf.py`; compare `ogp_site_url` against `html_baseurl` line-by-line:
```python
html_baseurl  = f"https://canonical.com/openstack/docs/{...}/"   # correct
ogp_site_url  = f"https://canonical.com/canonical/docs/{...}/"    # BUG: /canonical/ not /openstack/
```

**Cause** — copy-paste slip: one URL setting was edited, the other not (or edited wrong). Lower
severity than an `html_baseurl` bug (it's OG metadata, not the SEO canonical), but still wrong.

**Fix** — make `ogp_site_url` match `html_baseurl`'s path:
```python
ogp_site_url = f"https://canonical.com/openstack/docs/{os.environ.get('READTHEDOCS_VERSION','local')}/"
```

**Review rule** — when checking `conf.py`, don't assume the URL settings agree just because one is
right — read each independently. Verified case: **openstack** `domain-migration` branch (2026-08);
`html_baseurl` correct, `ogp_site_url` said `/canonical/docs/`.

---

## 18. Parent-library redirect doesn't fire for deep/version paths (only the root redirects)

**Symptom** — on a `documentation.ubuntu.com` (parent library) migration, `/<product>/` redirects to
the new URL, **but `/<product>/en/latest/…` (deep/versioned paths) do not.**

**Cause** — a **parent-library** redirect only fires for a path that **no longer resolves to a live
subproject/version build.** If the old versions are still **Active/built**, the library serves them
directly and the redirect is skipped for those paths. (Same rule that made Multipass not redirect
while its subproject was live, vs Anbox Cloud which did once unlinked.)

**Fix** — two parts:
1. Ensure the redirect's **From is a deep wildcard** (`/<product>/*`, not just `/<product>/` or an
   exact root) with **Force redirect ON**.
2. Make the old paths **stop resolving**: **deactivate** (set Inactive) the old versions so the
   library has nothing to serve → the redirect then fires for those deep paths. (This ties directly
   to the privacy/activation model: see #23.)

**⚠️ Check in the RTD dashboard** (no script can see it): *where* the redirect is placed (parent
library vs the project itself), the exact From pattern, and whether old versions are still Active.
Provide the redirect's Type / From / To / Force and one `curl -sSIL` of a deep path to confirm which
case it is.

**One-off note (pro-client, 2026-08):** `documentation.ubuntu.com/pro-client/` redirected but
`/pro-client/en/latest/` did not — traced to old versions still resolving. This corner case is
specific to **parent-library** placement; a redirect placed **on the project itself** behaves
differently (see catalogue #11). Do not assume every project uses parent-library placement.

---

## 19. Home page works, every deep page 404s (`.html` build vs trailing-slash normalization)

**Symptom** — `https://<host>/<path>/` returns `200`, but **every** deep page 404s, e.g.
`/<path>/installation-and-usage.html`.

**Check** — isolate the **first hop** (no `-L`):
```bash
curl -sSI  "https://<host>/<path>/page.html" | grep -iE '^(HTTP|location|x-rtd)'
curl -sSIL "https://<host>/<path>/page.html" | grep -iE '^(HTTP|location)'
curl -sSIL "https://<host>/<path>/page/"     | grep -iE '^(HTTP|location)'
```
Failing signature:
```
GET /<path>/page.html → 301  location: /<path>/page.html/     ← slash appended AFTER .html
                      → 404  (x-rtd-resolver-filename: /page.html/)
GET /<path>/page/     → 404  (directory form doesn't exist either)
```

**Cause** — the shared frontend trailing-slash normalization. Current form (refactored by 2026-11,
`upstream/main` staging; the second line is the same with `/?%[query]` and `unless !has_query || …`):
```haproxy
http-request redirect code 301 location https://%[var(txn.host)]%[path,regsub(/index\.html,)]/ unless end_slash || asset_ext || health_check || has_query || download_dir || rtd_assets || rtd_static_assets
```
The refactor added `download_dir`, `rtd_assets` and `rtd_static_assets` exemptions but **still no
`.html` exemption**, so this failure is **still live and unfixed** as of 2026-11-19. (Older form:
`if !end_slash !asset_ext !health_check !has_query`.)

It fires on `.html` because **`.html` is not in the `asset_ext` ACL** → appends `/` → `page.html/` → 404.
Compounding: the project was built with the plain **`html`** builder (pages are `page.html`), not
**`dirhtml`** (`page/index.html`), so the directory form 404s too.

**How to prove HAProxy (not RTD) appended the slash** — the `301` hop carries **no `x-rtd-*`
headers**. Every response that actually reaches RTD does. That one detail settles it.

**Fix B (preferred — scoped to the project)** — build with `dirhtml`:
- `.readthedocs.yaml` → `sphinx: builder: dirhtml`, or change the Makefile / `build.commands`
  target from `html` to `dirhtml`; then **rebuild all active versions**.
- Matches every other doc set, and matches `rediraffe_dir_only = True` which such `conf.py` files
  already set (a hint it was *meant* to be dirhtml).
- ⚠️ There is **no RTD dashboard toggle** for the builder — it is build-config only. The only
  dashboard-adjacent option is an environment variable, and only if the repo's Makefile reads one
  (e.g. `BUILDER ?= html`).

**Fix A (proxy — shared config, use with care)** — exempt `.html` from the slash-append:
```haproxy
acl is_html path_end -i .html .htm
# add `|| is_html` to the `unless` list of BOTH trailing-slash redirect lines
```
⚠️ Do **not** simply add `.html` to `asset_ext` — `asset_ext` also drives the **cache** rule
(`http-request cache-use rtd_static_cache if is_get asset_ext !rtd_assets`; `!rtd_assets` was added
in the 2026-11 refactor), so HTML pages would start being proxy-cached. And this edits a rule shared
by all doc sets.

**Review rule** — always curl a **deep page**, not just the root. Verified case:
`sphinx-structured-toc` (2026-09).

---

## 20. `conf.py` `slug` has a leading slash

**Symptom** — non-standard slug; most likely a **doubled slash** in theme-emitted URLs
(`canonical.com//juju/docs/...`) in canonical / sitemap / flyout links.

**Check**
```python
slug = '/juju/docs/certificate-management'   # BUG: leading slash
slug = 'juju/docs/certificate-management'    # correct
```
```bash
curl -s "https://<host>/<path>/" | grep -oE 'https://(canonical|ubuntu)\.com//[^"]*' | head   # want nothing
```

**Cause** — this `slug` is the **Canonical-Sphinx theme** slug (not the RTD platform slug). It is
concatenated into theme-generated URLs, so a leading slash doubles the separator.

**Fix** — remove the leading slash. There is no scenario where it helps.

**Related, same PR** — `html_baseurl` was **flat** (no `{version}`). Acceptable for a
**single-version** project; a **blocker for multi-version** (every version emits the same canonical
→ duplicate content). Verified case: `certificate-management` (2026-09).

---

## 21. Non-standard `replace-path` (bare path relies on a shared redirect) — NON-BLOCKING

**Symptom** — none user-visible. Flagged in review only.

**Check**
```haproxy
http-request replace-path  ^/<path>/(.*) /\1       # non-standard
http-request replace-path  ^/<path>(/)?(.*) /\2   # standard
```

**Cause / impact** — the non-standard form requires a **literal** trailing slash, so bare
`/<path>` (no slash) does not match the pattern. It still works because the frontend's
trailing-slash `301` normalises the bare path *before* routing. Cost is therefore **not** breakage
but: (a) correctness depends on an unrelated **shared** frontend rule staying as-is, and
(b) inconsistency with ~60 other backends.

**Severity** — **non-blocking nit.** Ask for it when the author is already revising. Push harder
only if that shared rule's exemptions are in flux (e.g. if an `!is_html` exemption is added per #19).

**Back-reference rule** — count the parentheses: `^/path/(.*)` → use `\1`; `^/path(/)?(.*)` → use
`\2` (group 1 absorbs/discards the optional slash; the literal `/` in the replacement supplies the
separator). Using `\1` with the two-group form would emit the **slash** instead of the path.
Seen in: `charmed-openshell`, `airgapped`, `ubuntu-os`, `zephyr` (rev 1).

---

## 22. Missing `slug_*` query ACL — incomplete doc set / asset mis-routing

**Symptom** — subtle. Pages load, but RTD **assets** (`/_/static/...`, `/assets/...`) may route to
the wrong backend (or fail) whenever the `Referer` header is absent, stripped, or wrong — e.g.
direct asset hits, some privacy modes, or cross-origin fetches.

**Check** — a complete doc set has **three** sections. Confirm §3 exists:
```bash
grep -nE "acl slug_<name> query" <file>.cfg
# counts should be roughly equal across the file:
grep -cE '^\s*acl docs_[a-z0-9_-]+ path_beg' <file>.cfg
grep -cE '^\s*acl slug_[a-z0-9_-]+ query'    <file>.cfg
```

**Cause** — the author added only the backend + frontend ACLs (the historical two-section pattern)
and omitted the newer slug-based asset routing:
```haproxy
acl slug_<name> query -m reg -i project-slug=<rtd-slug>(&|$)
use_backend <name> if rtd_assets slug_<name>
```
RTD asset requests carry a `project-slug=` query parameter; routing on it is far more reliable than
the `Referer` header. These rules are evaluated **after** the Referer rules, so they're a fallback
and don't disturb existing behaviour.

**Fix** — add the pair in the slug section near the end of the file, alphabetically among its
neighbours, using the **exact** RTD project slug from the backend's `Host`/token.

### ⚠️ The `(&|$)` anchor is a security control, not cosmetics

Without the anchor, a **shorter slug prefix-matches a longer one**:
- `canonical-snap` would also match `canonical-snapcraft-proxy`
- `canonical-real-time-ubuntu-docs` would also match `canonical-real-time-ubuntu-docs-migration`

Because each backend carries its **own Authorization token**, a mis-match can serve **one project's
private assets through another project's backend and credentials**. Always verify the anchor is
present and the slug is exact.

**Review rule** — the new doc set's RTD slug should appear **5 times**: `Host`, `Authorization`,
`Location` rewrite, `server`, **and** the slug ACL. Verified good example: `hyrum` (2026-11).

---

## 23. Public RTD version leaking despite a Private project

**Symptom** — the docs are reachable at `<slug>.readthedocs-hosted.com/<version>/` by an
anonymous visitor, even though the RTD **project** is set Private. A duplicate, indexable URL.

**Cause** — **project-level and version-level privacy are separate settings.** Project privacy sets
the *default inherited by newly activated versions*; it does **not** retroactively change versions
that are already Public. Version-level privacy is what actually gates the public URL.

**Fix** — in the RTD dashboard: **Versions** → set each **active** version's Privacy Level to
**Private**; then **Settings** → default privacy level → **Private** so future activations inherit
correctly. Optionally add a Force 301 (catalogue #11).

⚠️ This does **not** break proxy serving — HAProxy's token grants access to Private versions, so
Private + Active still serves via the public domain. Only **Inactive** stops a version serving.

### ⚠️⚠️ Methodology trap — how to test this WITHOUT a false positive

The **CAS login page is itself a `200` HTML page with a `<title>`.** So these signals are all
**useless** for deciding Public vs Private:
- the HTTP status code after following redirects (`200` either way)
- the presence of `<html>` / `<title>` markers
- whether the root `302`s to a URL containing `readthedocs-hosted` (Private projects redirect to a
  version path **first**, then to login)

**The only reliable discriminator is the FINAL EFFECTIVE URL:**

```bash
curl -sSL -o /tmp/b.html -w '%{url_effective}\n' "https://<slug>.readthedocs-hosted.com/"
```
| Final URL | Meaning |
|---|---|
| `app.readthedocs.com/accounts/login/...` | ✅ Private |
| stays on `<slug>.readthedocs-hosted.com/<version>/` + real docs `<title>` | ❌ Public leak |
| `documentation.ubuntu.com/...` | ↪️ redirected off-host (different issue) |

Always probe **logged out** (a logged-in RTD session returns `200` on genuinely-Private versions),
and **spot-check the result against a project whose state is already known** — a first pass of the
estate audit over-reported leaks **70 vs the true 20** until a user-known-good project
(`charmed-spark-proxy`) exposed the flaw.

**Estate audit (2026-12-01):** of 105 production projects, 85 were Private, 18 leaked docs publicly,
and 3 redirected off-host. Three staging slugs referred to projects that didn't exist.

### 🔴 A project that REDIRECTS to the new URL is not a leak (added 2026-12-11)

If the old project carries a working **Force 301**, an anonymous visitor is sent to the product's own
canonical URL with the path preserved. Nothing is served at the RTD URL. **That is the correct
retired state — leave it alone.**

```
canonical-charmcraft.readthedocs-hosted.com/4.3/reference/
   -> 301 -> canonical.com/juju/docs/charmcraft/4.3/reference/
```

This has been misreported as a public duplicate, with a recommendation to set privacy. **Both are
wrong.** And ⚠️ **don't add privacy on top of a Force 301**: the redirect is strictly better for this purpose
(it de-indexes the old URL and consolidates ranking, which privacy does not), and for an anonymous
visitor a Private project returns the auth wall, so the redirect may never fire.

**Privacy and Force-301 solve different problems:**

| The project is… | Remedy |
|---|---|
| the **current** proxied project with a Public version | **version-level privacy** |
| the **old, superseded** home of now-migrated docs | **Force 301 only** |

Three separate privacy misclassifications in this effort shared one root error: treating *"the
final URL is not a login page"* as *"it is serving a duplicate"*. **Classify on where the final URL
points.**

---

## 24. Backend points at an RTD project that does not exist

**Symptom.** Nothing serves at all — and at deploy time,
`RTD token resolution failed … HTTP 404`. The config parses perfectly.

**Cause.** The `Host` / `server` / token slug names a project that isn't there: a typo, a project
renamed or deleted in RTD, or — most often — a **repoint PR that guessed the new slug**. Real cases
found 2026-12-01: `canonical-jaas` (the real project is `canonical-jaas-documentation`),
`canonical-kernel-docs-proxy`, `canonical-real-time-ubuntu-docs`,
`canonical-zephyr-lts-proxy-staging`.

**The existence test.** A project that exists returns an **`x-rtd-project`** response header **even
when it is Private**. One that doesn't returns `404` with **no such header**.

```bash
s=<slug>
curl -sS -m 12 -o /dev/null -D - "https://$s.readthedocs-hosted.com/" | grep -i '^x-rtd-project:'
# no output => project does not exist

# ALWAYS run a bogus control, so "no output" is meaningful:
curl -sS -m 12 -o /dev/null -D - \
  "https://definitely-not-a-real-slug-control.readthedocs-hosted.com/" | grep -ci '^x-rtd-project:'
# expect 0
```

⚠️ **This also breaks the privacy audit** if you forget the status code — a nonexistent project
stays on the RTD host (RTD serves its own 404 from there), so a final-URL-only check calls it a
public leak. Always pair the final URL with `%{http_code}`. See #23.

**Fix.** Confirm the real slug with the owner, then swap **all five** references (remember the
`server` line holds it twice — hostname *and* `sni str(...)`), and ask an operator to confirm the
`{{<slug>}}` **token exists** under the new name.

---

## 25. HAProxy version assumptions — "it parses here" proves little

**Symptom.** A config validated locally still fails on the deploy host, or an author is told their
syntax is fine when it isn't.

**Cause.** Three different HAProxy versions are in play and they are easy to conflate:

| Where | Version | Status |
|---|---|---|
| A deploy host, from real error output (2026-09) | **2.4.30** | 🟢 observed — *staging* host |
| `rtd-proxy-config/README.md` §Local validation | 2.8.16 | 🟡 **only an example of expected local errors** — not a statement of the deploy version |
| The official guide `RTD-Proxy/docs/` | *none* | 🟢 verified: states no version anywhere |
| A reviewer's workstation | **3.2.25** | 🟢 observed — newer than both. Yours may differ |

**Fix / rule.** Validate against **2.4**, the strictest version actually observed in a deployment.
Report a local `haproxy -c` pass as **indicative only** — a newer local HAProxy accepts syntax 2.4
rejects (notably multi-line `lf-string`, #28). Do **not** assert "2.8 is production": nothing
supports it. 🟡 What the **production** hosts run is genuinely undocumented — ask.

---

## 26. Every doc set 404s on one whole domain (the domain isn't routed to the proxy)

**Symptom.** On a given host, **all** `/<product>/docs` paths 404 — not one doc set, the whole
estate. Some paths instead redirect to the old `documentation.ubuntu.com` or out to the **prod**
site. The HAProxy config is perfectly correct.

**Real case, 2026-12-02 — `staging.ubuntu.com`.** `staging.canonical.com` worked fine at the same
moment, which is what made the domain the variable.

**Cause.** The request **never reaches HAProxy.** It is answered by the **ubuntu.com marketing
application**, which has no docs routes. Any `/<product>/docs` path then:

- **404s**, since the app has no such route; and/or
- gets its **trailing slash stripped and scheme downgraded** — measured: `/server/docs/`,
  `/pro/docs/`, `/docs/notary/`, `/ceph/docs/`, `/core/docs/` **all** `302` →
  `http://staging.ubuntu.com/<path>` (note **`http`**, slash removed); and/or
- hits a **legacy app-level redirect** — `/server/docs` → `documentation.ubuntu.com/server/` →
  **prod** `ubuntu.com/server/docs/`. A pre-migration redirect still living in the app, firing
  before the proxy would ever see the path. (Same mechanism as **#15**.)

**Diagnosis — the `server:` header is the discriminator:**

```bash
curl -sSI "https://<host>/<path>/" | grep -iE '^(HTTP/|server:|location:|x-rtd)'
```

| `server:` | `x-rtd-*` | Meaning |
|---|---|---|
| `nginx/1.14.0 (Ubuntu)` | **present** | \u2705 Reached the proxy and RTD |
| **`gunicorn`** | **absent** | \u274c **The marketing app answered.** Domain/path not routed to the proxy |

Verified contrast: `staging.canonical.com/juju/docs/concierge/` → `200`, `server: nginx`,
`x-rtd-project: canonical-juju-concierge`. `staging.ubuntu.com/docs/notary` → `404`,
`server: gunicorn`, no `x-rtd-*`.

**Fix — not in this repo.** Which domains and paths reach the proxy is configured in
**`canonical-mojo-specs`** (content-cache), per `rtd-proxy-config/README.md`. Changes need IS
review, approval, merge **and deploy** — more than a standard review. Contacts: **Michael Park** or
**Nicolas Bello**; fallback SREs **Haw Loeung**, **Christos Betzelos**.

⚠️ **Do not report this as a doc-set or config bug**, and don't try to fix it in `haproxy.cfg`.
Check one *other* doc set on the same host first: if they all fail, it's the domain, not the set.

---

## 27. 🔴 One unsubstituted `{{token}}` blocks the ENTIRE estate

**The highest-impact failure in this catalogue.** One person's typo stops *everyone else's* merges
from deploying, silently, for days.

**Symptom.** Doc sets merged after some date simply never appear — they fall through to the shared
404 backend — while everything merged *before* that date keeps serving perfectly. The proxy is
healthy (`server: nginx`, `x-rtd-*` present). The committed config is correct. `haproxy -c` passes.
Nothing visibly wrong anywhere.

**Cause.** The `haproxy-config-sync` charm resolves `{{placeholder}}` tokens **whole-file and
fail-closed**. From `src/charm.py`:

```python
token, error = self._fetch_rtd_token(slug, api_key)
if error:
    self._send_webhook("blocked", f"RTD token resolution failed for '{slug}': {error}", force=True)
    return (source, ...)          # ENTIRE config abandoned
```

It then calls `_activate_fallback()` and the proxy keeps serving the **last-known-good** config. So
a single bad token freezes the whole estate at the commit before the bad one landed.

**Real occurrences — the same placeholder, twice:**

| Doc set | Broke | Fixed in | Estate frozen |
|---|---|---|---|
| `nvidia-workstation` | `e320e82` (2026-10-14) | `782d392` | ~13 hours |
| `qualcomm-dragonwing` | `e98e5bb` (2026-12-04) | `e6a354a` | **4 days** |

Both were `http-request set-header Authorization "Token {{rtd-slug}}"` — the **template's own
placeholder**, left unsubstituted. The author filled in `Host` and `server` correctly and missed the
token line.

### 🔴 It WAS reviewed — which is the real lesson

The December commit landed through **merge proposal
#515887**, **which was reviewed and approved**. An earlier draft of this entry wrongly called it an "unreviewed
direct push" — inferred from git metadata (author == committer, single parent, no trailers), which
is **exactly what a fast-forward landing of an approved MP also looks like**. Git cannot distinguish
the two; only Launchpad can.

⚠️ **Never infer "unreviewed" from git alone.** Check the MP.

So this is **not** a process-compliance failure. A competent reviewer looked at a 27-line diff and
the placeholder still got through — because `{{rtd-slug}}` is *plausible*: it is lowercase,
hyphenated, brace-wrapped, sits in the right position, and `haproxy -c` passes. The reviewer of the
next three merge proposals (mlflow, kubeflow and feast) also ran full checklists against this same file
and missed it, because reviewers read **the diff**, and by then the bad token lived in an
already-merged neighbouring backend.

**Conclusion: human review is not a sufficient control for this failure mode.** It needs an
automated check — see Detection below — run over the **whole file**, ideally in CI so it fires
regardless of how a change lands.

Collateral from the December one: **mlflow, kubeflow and feast** — three doc sets from two other
authors — appeared broken for days. Their configs were flawless.

### Detection

```bash
# every {{token}} must name a real RTD project slug (they all start "canonical-")
grep -nE '\{\{[^}]+\}\}' <file>.cfg | grep -vE '\{\{canonical-'      # want EMPTY

# and the token slug must equal the Host slug in the same backend
awk '/^[[:space:]]*backend[[:space:]]/{b=$2;h="";t=""}
     /set-header[[:space:]]+Host[[:space:]]/{h=$NF;sub(/\.readthedocs-hosted\.com.*/,"",h)}
     /Authorization[[:space:]]+"Token[[:space:]]/{t=$0;sub(/.*\{\{/,"",t);sub(/\}\}.*/,"",t);
       if(b&&h&&t&&t!=h) printf "MISMATCH %-28s token={{%s}} host=%s\n",b,t,h}' <file>.cfg
```

🟢 Both validated 2026-12-08 against real history: each flags `e98e5bb` and reports clean on the
fixed `upstream/main`, with no false positives across ~110 backends.

### How to recognise it live (before you have host access)

Probe which doc sets exist in the **deployed** config using the `slug_*` query ACL — the response's
`x-rtd-domain` names the backend actually reached:

```bash
curl -sSI "https://staging.canonical.com/_/addons/?project-slug=<rtd-slug>" | grep -i x-rtd-domain
# names the doc set's own RTD host  => that doc set IS live
# names canonical-documentation-404 => NOT in the live config
```

Run it across doc sets with known merge dates. **If the live/absent boundary falls on a date rather
than on a doc set, the pipeline is stuck — not any one config.** That is the signature.

### Fix

Substitute the real slug (`{{canonical-<project>}}`), then on the unit:
`juju run haproxy-config-sync/0 refresh-tokens`. Recovery is automatic on the next apply.

### Why review alone didn't catch it

- `haproxy -c` **passes** — it's syntactically valid
- The existing placeholder grep looked for `new-domain|example.com|<...>|TODO` — **not** `{{rtd-slug}}`
- `{{rtd-slug}}` **looks like a real slug**: lowercase, hyphenated, brace-wrapped, right position
- Reviewers check **the diff**, and this sat in an *already-merged* neighbouring backend
- The failure is **non-local**: the symptom appears in *other people's* doc sets, days later
- The deployment tooling's `blocked` alert goes to the `docs` Mattermost channel, but its log
  collection had stopped, so the usual signal wasn't visible

⚠️ **Standing habit:** run the two token checks on the **whole file** at every review, not just on
the diff. And if they fail outside the PR, say plainly that the author's change is fine but cannot
deploy until the other token is fixed.

---

## 28. Per-version 404 block split across lines — config fails to parse

**The most common author mistake in this migration.** Per-version 404 blocks are long, so authors
split them over several lines with backslashes. HAProxy 2.4 rejects that.

**Symptom.** The config fails `haproxy -c`. On the deploy host, the sync charm keeps serving the
previous config, so **nothing in that merge deploys**, and every later merge is blocked behind it
too, as in #27. The errors seen on the deploy host (HAProxy 2.4.30) included:

```
unknown keyword '<p><a' in 'backend' section
unknown keyword '<h1>Page not found…' in 'backend' section
```

plus an "unmatched quote" error and a stray `if`. The HTML text and the condition end up parsed as
lines on their own.

**Cause.** An `http-response return … lf-string "…"` rule written like this:

```haproxy
http-response return status 404 content-type "text/html" lf-string \
    "<h1>Page not found</h1>…" \
    if !{ status eq 200 } { var(txn.orig_path) -m beg /<path>/<version> }
```

The official guide's `validate-configuration.rst` shows this multi-line form, so authors copy it in
good faith. **Tell them it isn't their mistake.**

**Fix.** Put each block on **one physical line**. The working form is in `backend microceph`:

```haproxy
http-response return status 404 content-type "text/html" lf-string "<h1>Page not found</h1>…" if !{ status eq 200 } { var(txn.orig_path) -m beg /<path>/<version> }
```

⚠️ **Don't just delete the backslashes.** You must also join the lines. Deleting the backslashes
alone leaves the text and the condition on separate lines, which still doesn't parse: HAProxy 3.2
reports `'lf-string' expects <fmt> as argument`. 🟡 This half-fix was tested on HAProxy 3.2 only;
how 2.4 handles it hasn't been confirmed.

**Detection.**

```bash
grep -n '\\$' <file>.cfg                                    # want EMPTY: no line ends in a backslash
grep -n 'http-response return status 404' <file>.cfg \
  | grep -v 'if !{ status eq 200 }'                          # want EMPTY: every block has its condition
```

Both are in `rtd-review.py`, as checks A11 and A12.

**Why local testing misses it.** HAProxy 3.2 accepts the backslash form that 2.4 rejects, so the
config can pass on your machine and fail on the deploy host (see #25). Put each block on one line
whatever your local parser accepts.

**Related:** each block must also match the served path, including any language segment (#12), and
use the version **slug** as it appears in the URL, not the branch name.

---

## Cross-cutting signal: the `x-rtd-*` headers (corrected 2026-12-02)

### 🔴 Retracted: `x-rtd-project-method` does **not** indicate privacy or completeness

This catalogue previously stated that `x-rtd-project-method: public_domain` means the project is
probably still Public and the migration incomplete. **That was wrong.** Measured 2026-12-02:

| Request | Project privacy | Value |
|---|---|---|
| `staging.canonical.com/juju/docs/concierge/` (proxied) | ✅ Private | `public_domain` |
| `staging.canonical.com/juju/docs/charmlibs/` (proxied) | ✅ Private | `public_domain` |
| `staging.canonical.com/openstack/docs/` (proxied) | ✅ Private | `public_domain` |
| `canonical-notary.readthedocs-hosted.com/en/latest/` (direct) | ❌ Public | `public_domain` |

Identical in both cases → **zero discriminating power.** HAProxy sets `Host` to
`<slug>.readthedocs-hosted.com`, so RTD reports resolution "by public domain" regardless of privacy.
Using it as a completeness check produces **false positives on correctly migrated doc sets.**

For privacy, probe the RTD URL directly — see **#23** (three-signal method).

### ✅ What these headers are actually good for

1. **Proving a response reached RTD.** Any `x-rtd-*` header = it did. **Absence** on a redirect hop
   proves the redirect came from **HAProxy or the edge**, not RTD. This is the single most useful
   debugging discriminator in this whole effort (see #19).
2. **Proving which project served it** — `x-rtd-project`, `x-rtd-path`, `x-rtd-domain`. Also the
   basis of the **existence test** (#24).
3. **Identifying the serving layer.** Compare with the `server:` header: `nginx` = reached the proxy
   path; **`gunicorn` = the marketing app answered instead** (see #26).

```bash
curl -sSI "https://<host>/<path>/" | grep -iE '^(HTTP/|server:|x-rtd)'
```

⚠️ Related insight: **a doc set can route and serve correctly through HAProxy even when the repo's
migration `conf.py` is not merged.** Serving requires only (1) HAProxy routing and (2) a built
`index.html`. The `conf.py` spec governs **content correctness** (canonical, sitemap, flyout, PDF) —
not reachability. So "the page loads" is **not** evidence the migration is complete.

Note prod strips these headers (`http-after-response del-header x-rtd ... if !staging`), so the
header is most reliably observed on staging.

---

## Cross-cutting rule: always rebuild ALL active versions

Canonical tag, sitemap, and flyout links are **baked per build**. After any `conf.py` or
`overwrite_links.js` change, rebuild **every active version** — not just `latest`. A version that
isn't rebuilt keeps its old (wrong) tags. This is the single most common reason a "fixed" doc set
still shows the old behavior.

## Cross-cutting rule: "parses clean" ≠ "correct"

Several of the nastiest bugs (per-tag `/en/` mismatch #12, placeholder host-gate #13) are
**syntactically valid** and pass `haproxy -c`. They match a value/path that **never occurs at
runtime**. Static review alone can't catch them — always verify against a **real served URL**
(curl the actual path shape, including any `/en/` language segment) and grep for **placeholder
tokens** before merge.
