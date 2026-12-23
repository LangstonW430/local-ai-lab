# local-ai-lab

> **Experimental.** A personal research lab. Interfaces, tasks and results can change without notice.

A lab for benchmarking local LLMs and the harnesses around them, on one Windows machine.
The question it exists to answer: **does a specialized harness beat a good prompt or an
existing agent on the same model and hardware?**

| Benchmark | Task | Graded by |
| --- | --- | --- |
| `internships` | Judge internship postings for one student | code, against the owner's labels |
| `study` | Answer questions from notes and cite the page | code; ambiguous answers go to the owner |
| `bugfix` | Fix one bug in a small TypeScript/React project | type check, visible and hidden tests |

Baselines: `plain` prompt, `careful` prompt, a minimal tool `agent`, and `pi` (an existing
agent). Specialized harnesses are yours to write.

## Setup

Windows 11, [uv](https://docs.astral.sh/uv/), Node 24, and LM Studio or a llama.cpp server.

```powershell
uv sync
uv run python -m lab bugfix setup                        # bug-fixing toolchain
npm ci --ignore-scripts --prefix lab/harnesses/pi_node   # the Pi baseline
Copy-Item lab.example.toml lab.toml                      # then edit the student profile
git config core.hooksPath .githooks                      # leak and attribution guards
uv run python -m pytest                                  # no model needed; takes several minutes
```

## Docs

[Next steps](docs/next-steps.md) · [Running](docs/running.md) ·
[Writing a harness](docs/writing-a-harness.md) · [Comparing results](docs/comparing.md) ·
[Architecture](docs/architecture.md) · [Decisions](docs/decisions.md)

Benchmarks: [internships](docs/internships.md) · [study](docs/study.md) ·
[bugfix](docs/bugfix.md) · [bugfix task format](docs/bugfix-tasks.md)

## Safety

Running the `bugfix` benchmark **executes code written by a model**. It runs under a
layered sandbox that is not a security boundary against deliberately malicious code; read
[what it does and does not guarantee](docs/bugfix.md) first.

Posting text, notes, results, transcripts and locked tasks are never committed.

## License

MIT. See [LICENSE](LICENSE).
