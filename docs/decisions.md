# Decisions

Newest last. "Check this" marks ones the owner may want to overrule.

1. **No earlier slice was found.** The brief said a first slice existed, but the folder, the
   remote and stashes held one commit with only `.gitignore`. Built from scratch on
   `lab-build`. No schema to migrate, no runs to rerun. *Check this.*
2. **Stdlib-only Python runtime** (plus pure-Python `pypdf`), Python pinned to 3.12 with `uv`. Windows Smart
   App Control is on and blocks unreputable binaries, including a local Python 3.14.
3. **Tasks use `tsc` + `node --test` + jsdom**, not Vite or Vitest, for the same reason. It
   also lets test runs use Node's `--permission` sandbox.
4. **Student profile lives in gitignored `lab.toml`**, not in the public repo. *Check this.*
5. **Public layout:** tune and check tasks are committed, hidden tests included. "Hidden"
   means hidden from the model during a run.
6. **Locked tasks were written by Claude** from the owner's one-line list. That list is not
   committed anywhere. Claude Code transcripts of the build session, outside the repo,
   contain it. *Check this.*
7. **Claude Code deny rules were added last**, after the locked tasks were built and reviewed.
8. **No AI attribution** in commits or pull requests (owner's instruction), enforced by
   `.claude/settings.json` and the `commit-msg` and `pre-push` hooks.

## Benchmarks

9. **Internships:** a run passes only if eligible, deadline and fit are all exact. A missed
   strong match costs at least 0.50; passing a weak one costs at most 0.25 on fit. Dates
   without a year fall between September 2026 and August 2027. *Check this.*
10. **Internships:** `data/internships/manifest.jsonl` lists every posting, locked ones
    included (titles and URLs, not text or labels).
11. **Study:** answer and page are graded separately and a pass needs both. Every task
    searches all imported documents, so adding a document changes every task's fingerprint.
    *Check this.*
12. **Bug fixing:** seven tools, no shell; writes only to `.ts`/`.tsx` under `src/`. A fix
    that newly uses `process`, `eval`, `.constructor`, `@ts-ignore` or a non-React package
    is `tampered`. Check any tune failure with that error.

## Runner and comparison

13. A limit or harness crash is a finished failed run. A server error that a healthy server
    repeats three times becomes `server_error`, a failed run.
14. `GAIN` or `LOSS` needs at least 8 tasks, a difference above the A/A gap, a bootstrap
    interval excluding zero and a sign test. Otherwise `INCONCLUSIVE`. At temperature 0 a
    rerun repeats itself, so there is no gap: the interval and the sign test decide, also
    when no A/A pair was run. *Check this.*
15. Context recommendation: 32,768 (see `running.md`).

## Baselines

16. **Pi over OpenCode:** Pi is pure JavaScript; OpenCode ships native binaries (inferred
    risk under Smart App Control; OpenCode was not installed). Pi uses the lab's tools, so
    this measures its loop and prompt, not its editor.
17. `plain` and `careful` differ only in their system prompts. Read `harnesses/careful/`,
    since that wording is the comparison. *Check this.*
18. `agent` and `pi` grade the files as they stand at the step limit.

## Anthropic client

19. Needs `--use-anthropic`, `ANTHROPIC_API_KEY` and `--max-cost-usd`. Never called.

## Open points after review

20. **LM Studio had the Vulkan runtime selected**, not the CPU engine in the brief. The lab
    records whatever is selected and did not change it. *Check this.*
21. **The bug-fixing sandbox is not a security boundary.** Model code runs in the test
    process. Known escapes and forgeries from review are closed; the network is blocked only
    in JavaScript and read confinement rests on Node's `--permission`. A surprising pass is
    worth reading the diff of. *Check this.*
22. **The leak check has limits:** paraphrase, encodings, short quotes and images get through.
23. **Deny rules are best effort.** Claude Code has no shell sandbox on native Windows, so a
    script can still reach `locked/`. The build session's own transcripts, under
    `%USERPROFILE%\.claude\projects`, contain the locked tasks.

