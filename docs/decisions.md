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
