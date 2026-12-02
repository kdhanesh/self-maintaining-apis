# Devpost submission text (draft)

**Name:** Self-Maintaining APIs

**Tagline:** API upkeep on autopilot: reads the spec change, finds the code it breaks, writes the fix.

**Category:** Frankenstein

## Inspiration

A third-party API ships a new version, a field is renamed or a type changes, and your integration
breaks without anyone touching your code. The idea follows a Y Combinator Requests for Startups
theme about software that keeps its API integrations up to date.

## What it does

Give it two versions of an OpenAPI spec and a repository. It:

1. detects breaking changes and rates their severity,
2. finds the lines in Python and JavaScript code that use what changed,
3. writes fixes with fixed rules: renames, type conversion, new required parameters, an
   authentication header swap and the server base URL,
4. produces a unified diff and a readable report, and
5. opens a pull request when a GitHub token is set, or writes the PR text when it is not.

Anything it cannot fix safely is listed under **Needs a human**. No API key is needed, and the same
input gives byte-identical output.

## The Frankenstein part

Four things that are usually separate tools, stitched into one pipeline: OpenAPI diffing, static
code search, automated code rewriting (with optional LLM help) and GitHub pull request automation.

## How I built it

Python and FastAPI, a plain HTML/JavaScript page with no build step, `pytest` and Hypothesis for
tests, and Render for hosting.

## How I used Kiro

- **Spec:** Kiro generated the requirements, design and task plan from my prompt. The module layout,
  interfaces, error types and pull request fallback follow that design.
- **Steering:** three files cover the stack, folder layout and coding rules. The rule "the default
  mode never requires an API key or network" became a lazy SDK import and tests that run with all
  credentials removed. The determinism rule became byte-identical output tests.
- **Hook:** configured to run the tests when a Python file in `src/` or `tests/` is saved.
- **Spec update and task:** when the demo showed that patched code still called `/v1`, I used Kiro
  to add a requirement and tasks for server base URL changes, then ran the task with Kiro's agent.
  It drafted the detection and rewrite logic. It also began rewriting shared files, so I cancelled
  the run, and the pieces were then integrated into the pipeline with Claude Code.

I worked with two tools and want to be clear about the split: Kiro drove planning and project
rules and drafted part of the last feature, and Claude Code wrote the main implementation, tests,
UI, docs and deploy config. `USAGE.md` in the repository records this in detail.

The prompts for the spec, the steering files and the hook values were drafted with Claude Code's
help and entered into Kiro by me.

## Challenges

- Fixing code without guessing. Every edit is syntax-checked before it is accepted (a full parse for
  Python, bracket and quote balance for JavaScript), and uncertain cases are flagged for a person.
- Making the pull request step safe. A review found that an early version could have pushed
  untracked files from the target repository. It now requires a clean tree and commits only the
  files it patched.

## What I learned

A written spec and a few firm steering rules made it much easier to check the work: each acceptance
criterion could become a test.

## What's next

Reading prose changelogs, comparing nested fields, deeper data-flow analysis, and watching specs on
a schedule.

## Limits

An MVP: only OpenAPI specs, only top-level request and response fields, and text-pattern matching.
Review every patch before merging. The LLM suggestions in the demo were written ahead of time during
development and are labelled as recorded. The live LLM path has not been run against a real API.

## Built with

python, fastapi, javascript, openapi, github-api, pytest, hypothesis, kiro, claude-code, render

## Try it

- Video: https://youtu.be/OvK7Cs_4tz0
- Live demo: https://self-maintaining-apis-99jg.onrender.com
- Source: https://github.com/kdhanesh/self-maintaining-apis
- A pull request opened by the tool: https://github.com/kdhanesh/selfmaintaining-demo-shop/pull/1

**Testing instructions:** Open the live demo (no login). The first load can take about a minute
while the free server wakes. Press **Analyze**, review the changes and diff, then press **Open PR**
to see the pull request text. The hosted demo does not open real pull requests.
