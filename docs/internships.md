# Benchmark A: judging internship postings

The model reads one real posting and says whether the student can apply, by when, and
whether it is worth it. Your labels are the answer key.

## Steps

```
python -m lab internships collect      # about 150 postings; safe to re-run, only adds
python -m lab internships simplify     # 50 more, for roles in the Summer 2027 list
python -m lab internships label        # you label; quit any time with q
python -m lab internships split        # once, after at least 150 labels
python -m lab internships label --relabel   # a few days later, blind second pass
python -m lab internships agreement
```

Prefix with `uv run`. Set `student.description` in `lab.toml` **before** labeling: the
profile is shown in the help screen and is part of what the model is asked, so changing it
later changes every task.

## Postings

Sources are the public job-board feeds of
[Greenhouse](https://docs.greenhouse.io/job-board.html),
[Lever](https://github.com/lever/postings-api) and
[Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api). The collector sends
at most one request per second per host, with a generic User-Agent, and honors 429.

Each posting is one file, `data/internships/postings/<id>.txt`, written once and never
changed. `manifest.jsonl` records its source and SHA-256; loading a changed file fails.
Ids are hashes, so they reveal nothing. Postings longer than 24,000 characters are left out
at collection, so **nothing is truncated** for you or the model. Non-English postings are
left out too.

Keyword heuristics only spread the selection over kinds (other graduation years, PhD-only,
vague requirements, non-intern jobs that mention interns, technical and other internships),
with at most 8 per company. They are not stored, not shown while labeling and not labels.
`internships stats` prints the totals.

`internships simplify [--add 50] [--per-company 2]` adds postings for roles listed in
[SimplifyJobs/Summer2027-Internships](https://github.com/SimplifyJobs/Summer2027-Internships)
(`.github/scripts/listings.json`, `dev` branch). The list is used only to find roles: ones
that are active, visible, for a 2027 term and whose URL names a Greenhouse, Lever or Ashby
board and job id. The text comes from the feeds above, with the same limits, cleaning and
duplicate checks; roles no longer in their feed are skipped. About 90% of what it adds are
software, data or AI/ML roles, judged by title. The file is untrusted: its category, degree
and sponsorship fields could hint at labels, so they are never read, stored or shown.
Europe-hosted boards and company career pages are skipped.

The text is untrusted. Terminal control sequences and invisible characters are removed
before it is stored and again before it is displayed.

## Labeling

Per posting: eligible (`y`/`n`/`u`), deadline (type a date, or Enter for "not stated"),
fit (`s`/`m`/`n`), one-line reason. Each label is saved as soon as the reason is entered.

| Key | Does |
| --- | --- |
| arrows, PgUp/PgDn, Home/End (also `j` `k` space) | scroll |
| Tab | jump to the next highlighted line, then round to the first |
| Esc | back one question |
| `b` | back to the previous posting; Enter keeps its saved label |
| `s` | skip; it returns next time |
| `z` | delete the most recently saved label and redo it |
| `?` | rubric and your profile |
| `q` | quit |

Lines that mention graduation dates, degree level, class year, deadlines, location, work
authorization or years of experience are highlighted, all in one color. A highlight marks a
topic, not an answer, and the matching is by keyword, so **read the whole posting**: it is
always all there, and a requirement worded unusually will not be marked.

Postings appear in a fixed shuffled order. The rubric in the help screen is word for word
what the model gets (`lab/tasks/internships/rubric.py`).

`label --relabel` shows a fixed random sample (`--count`, default 30) of postings you have
labeled, without the earlier answers, and stores the new ones separately. `agreement`
reports the share of identical answers and Cohen's kappa for eligible, deadline and fit.
Low agreement means the labels, not the model, limit what the benchmark can tell you.

## Split

60 tune, 20 check, 70 locked, stratified on fit and eligible, the same every time for the
same labels. It needs 150 labels; with more, 150 are sampled evenly across the strata and the
rest belong to no split. You can split as soon as 150 are labeled, however many are still
unlabeled.

The split is made once. Tune and check labels are then frozen: `label` no longer offers
those postings. Locked ids, labels and posting texts move to `locked/internships/`, which
is not in git, so **back it up**. `split --force --allow-locked` redoes the split;
results from before and after cannot be compared.

`--allow-locked` on `label --relabel` and `agreement` includes locked postings, and each
use is logged.

## Grading

The model must reply with `{"eligible","deadline","fit","reason"}`. Code fences,
surrounding prose and thinking are tolerated. A missing key, an invalid value or several
different answers is `format_error`, not `wrong_answer`. So is output over 2,000,000 characters
(100,000 once thinking is removed) or with more than 1,000 stray `{`.

A run **passes** only if eligible, deadline and fit are all correct. The score is
`1 - cost`:

| Mistake | Cost |
| --- | --- |
| eligible: gold yes, said no / gold no, said yes / involving unclear | 0.30 / 0.20 / 0.10 |
| deadline wrong | 0.10 |
| fit: gold strong, said maybe / no | 0.50 / 0.60 |
| fit: gold maybe, said strong / no | 0.15 / 0.30 |
| fit: gold no, said maybe / strong | 0.15 / 0.25 |

Missing a strong match (gold strong, and said maybe or no, or said eligible "no" when you
did not) costs at least 0.50. Passing along a weak one costs at most 0.25 for fit, so with
everything else equal a miss always costs more. `reason` is not graded.

Dates are compared after normalizing (`2027-01-15`, `1/15/2027`, `January 15th, 2027`,
`15 Jan 2027`). Without a year, the date falls between September 2026 and August 2027.
"Not stated", "none", "rolling" and `null` all mean not stated.
