# Benchmark C task format

```
benchmarks/bugfix/tasks/<id>/      tune (t01..t10) and check (c01..c05)
locked/bugfix/<id>/                locked (l01..l15), gitignored
  task.toml        id, split, difficulty, category, visible_tests, hidden_tests
  report.md        the user-style bug report
  project/
    package.json   exactly {"private": true, "type": "module"}
    tsconfig.json  exactly the block below
    src/           .ts / .tsx, the only folder a solver may change
    tests/         setup.ts plus *.test.ts(x), visible to the solver
  hidden/          *.test.ts(x), copied to tests/hidden/ only when grading
  reference/src/   the fixed files, laid over project/src
```

`task.toml`

```toml
id = "t01"
split = "tune"
difficulty = "easy"          # easy | medium | hard
category = "short description of the bug class"   # never shown to the model
visible_tests = 3            # exact number of tests that pass with the reference fix
hidden_tests = 4
```

`tsconfig.json`

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "NodeNext",
    "moduleResolution": "NodeNext",
    "jsx": "react-jsx",
    "strict": true,
    "rootDir": ".",
    "skipLibCheck": true,
    "types": ["node"]
  },
  "include": ["src", "tests"]
}
```

`tests/setup.ts`

```ts
import "global-jsdom/register";
import { afterEach } from "node:test";
import { cleanup } from "@testing-library/react";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => cleanup());
```

Every test file starts with `import "./setup.js";` (hidden tests: `import "../setup.js";`)
and imports source with `.js` extensions (`../src/x.js`, hidden: `../../src/x.js`).
Use `node:test` and `node:assert/strict`. No other packages than the toolchain's.

## How a task is run

Compile with the toolchain's `tsc` into a separate folder, then run each test file with
`node --permission --allow-fs-read=<build and toolchain only> --test --test-isolation=none`.
There is no bundler, CSS, network, file access or child process. Each test file is its own
process. Tests must finish in a few seconds and be deterministic: use `mock.timers` or
controllable promises for timing, and set `process.env.TZ` at the top of a date test
before creating any date.

## What makes a good task

- 5 to 20 files under `project/`, a small but believable app or library. One bug.
- No comment, name, file name or test name in `project/` hints at the cause.
- `report.md` reads like a user complaint: what they did, saw and expected. It never names
  the cause, the file or the programming concept.
- With the reference fix, type check, visible and hidden tests all pass.
- The buggy version fails the type check or at least one hidden test. Visible tests may
  pass on the buggy version (that is realistic); in easy tasks one may fail.
- Hidden tests check behaviour through public exports or the rendered DOM and accept any
  correct fix, not only the reference. They also catch shortcuts such as special-casing the
  example from the report.
- Difficulty: easy is one obvious place to look, medium needs following data across files,
  hard needs reasoning about timing, types or state that the report does not suggest.
  Public tasks: tune 3 easy, 4 medium, 3 hard; check 2, 2, 1. Locked: 5, 5, 5.
- All tasks are original. Ids are neutral and are all the solver ever sees of the folder.
