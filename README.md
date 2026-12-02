# Self-Maintaining APIs

Third-party APIs change and quietly break integrations. This tool compares two versions of an
OpenAPI spec, finds the code in your repository that the change breaks, writes the fix as a
unified diff, and can open it as a pull request.

Built for **Kiroween 2026**, category **Frankenstein**: an OpenAPI differ, a static code scanner,
a rule-based code rewriter, an optional LLM pass and GitHub PR automation, stitched into one tool.

**No API key is needed.** The default mode is deterministic: the same input gives byte-identical
output.

**Live demo:** <https://self-maintaining-apis-99jg.onrender.com> (no sign-in). It runs on a free
host that sleeps when idle, so the first load can take a minute. Press **Analyze**, then
**Open PR**.

**Video (1:30):** <https://youtu.be/OvK7Cs_4tz0>

## 60-second demo

```bash
git clone https://github.com/kdhanesh/self-maintaining-apis
cd self-maintaining-apis
python3 -m venv .venv && source .venv/bin/activate      # Python 3.11+
pip install -r requirements-dev.txt                     # also installs the package
uvicorn selfmaintaining.web.app:app --port 8000
```

Open <http://localhost:8000>. The form is pre-filled with a fictional PaymentsAPI v1 to v2 change
and a small Python + JavaScript app written against v1.

1. Press **Analyze**: 10 distinct breaking changes, 2 impacted files.
2. Read the diff: the base URL moved to `/v2`, renamed response fields, an integer that became a string, a newly required query
   parameter, and an API-key header that became a bearer token.
3. Check **Needs a human**: the removed refund endpoint and the deleted `legacy_flag` are reported,
   not guessed.
4. Press **Open PR**: without a token you see the exact PR body that would be sent.
5. Optional: tick **LLM-assisted mode** and analyze again to see suggestions for the manual items.
   Without a key these are *recorded* suggestions, labelled as such, and no API call is made.

## Command line

```bash
python -m selfmaintaining \
  --spec-v1 demo/paymentsapi_v1.yaml --spec-v2 demo/paymentsapi_v2.yaml \
  --repo demo/sample_app --out-dir out
```

This writes `out/patch.diff`, `out/report.md` and `out/pr-body-*.md`. The target repository is not
modified. Apply the patch yourself with `git apply`.

Specs can be file paths or `http(s)` URLs, in JSON or YAML, OpenAPI 3.0 or later.

### Opening a real pull request

```bash
export GITHUB_TOKEN=...     # needs permission to push branches and open pull requests
python -m selfmaintaining --spec-v1 OLD --spec-v2 NEW --repo /path/to/your/clone --open-pr
```

The target must be a git checkout with a GitHub `origin` and no uncommitted changes. The tool
creates a branch, commits only the patched files, pushes, opens the PR and returns you to your
branch. If anything fails it restores your checkout and writes the PR body to a file instead.

A real pull request opened by the tool:
<https://github.com/kdhanesh/selfmaintaining-demo-shop/pull/1>

## How it works

```mermaid
flowchart LR
  A[spec v1 + v2] --> D[Spec differ<br/>breaking changes + severity]
  R[(target repo)] --> S[Impact scanner<br/>.py .js .jsx .ts .tsx]
  D --> S
  S --> F[Deterministic fixer<br/>rename, type adapt,<br/>param insert, auth swap, base URL]
  F -. optional .-> L[LLM alternatives<br/>validated, never required]
  F --> V{parses?}
  V -- no --> M[needs a human]
  V -- yes --> P[unified diff + report]
  P --> PR{GITHUB_TOKEN?}
  PR -- yes --> G[pull request]
  PR -- no --> FILE[PR body file]
  P --> W[web UI]
```

| Breaking change | Severity | Automatic fix |
|---|---|---|
| Endpoint removed | critical | No. Reported, with a likely replacement when there is one |
| Auth scheme changed | critical | API-key header to bearer token only |
| Server base URL changed | critical | Replaces the old URL; unclear version segments are flagged |
| Field renamed | major | Yes: reads for response fields, keys and kwargs for request fields |
| Type changed (widening is ignored) | major | Wraps between string, number and array |
| Parameter became required | major | Inserts a typed placeholder, marked for review |
| Field removed | major | No. Reported with file and line |

Every edit is re-validated (`ast.parse` for Python, bracket and quote balance for JS/TS). An edit
that fails is reverted and listed under "needs a human".

## Limits

This is a hackathon MVP. Review every patch before merging.

- Only OpenAPI specs are compared. Prose changelogs are not parsed.
- Only top-level request and response properties are compared, not nested objects.
- Rename detection is a heuristic: a removed field and an added field of the same type.
- Matching and rewriting are text patterns, not full data-flow analysis. A field name that is also
  used for something unrelated in an impacted file can be rewritten.
- A required parameter is inserted only where the call has a `params` dictionary on the same line.
- Server URL changes are rewritten only for literal `http(s)` URLs, using the first `servers` entry.
  A lone version segment such as `/v1` is flagged for review unless the same line names the old host.

## Web app settings

The web app is locked down by default because the demo is public: it only reads specs and
repositories inside `demo/`, refuses spec URLs, and never opens real PRs. See
[`.env.example`](.env.example) to loosen this on a machine you control.

## Deploy

[`render.yaml`](render.yaml) is a Render Blueprint (free plan, no secrets): in Render choose
**New > Blueprint** and select this repository.

## Development

```bash
pytest                 # no network and no credentials needed
ruff check src tests && ruff format --check src tests && mypy src
```

## Built with Kiro

The spec, steering files and agent hook in [`.kiro/`](.kiro) were generated in Kiro.
[`USAGE.md`](USAGE.md) says exactly who did what.

## License

MIT, see [LICENSE](LICENSE). All code was written for Kiroween 2026; there is no pre-existing code.
PaymentsAPI is fictional.
