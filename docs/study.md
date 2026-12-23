# Benchmark B: study questions

Questions over your own notes and PDFs. The model must give the answer and cite the
document and page.

## Workflow

```
uv run python -m lab study import PATH...            # files or folders: .pdf .md .txt
uv run python -m lab study documents                 # what is imported
uv run python -m lab study questions add             # write questions while reading pages
uv run python -m lab study questions import FILE     # drafts from JSON
uv run python -m lab study questions review          # approve / edit / reject drafts
uv run python -m lab study questions list
uv run python -m lab study questions edit ID
uv run python -m lab study split --allow-locked      # once, when you have 60
uv run python -m lab study review --batch NAME       # rule on flagged answers
```

`list` and `edit` see only tune and check questions unless you add `--allow-locked`.

## Pages

- **PDF:** page N is the Nth page as the PDF viewer counts it (not the printed label).
  Pages with no extractable text (scans) are reported; there is no OCR.
- **Text and Markdown:** split on form feeds if the file has any; else on lines that are
  exactly `<!-- page -->`; else about 3000 characters per page, cut at line ends.

A document name is bound to one version of a file. Importing a changed file adds it as
`name (2).ext` and leaves existing questions on the old one. `study remove NAME` drops an
unused document, only before the split.

**Every task searches all imported documents.** Importing or removing one changes every
task's fingerprint, so finish importing before you start batches.

## Draft JSON

```json
[{"question": "...", "answer": "...", "variants": ["..."], "type": "text",
  "document": "lecture3.pdf", "page": 4, "tolerance": 0.01}]
```

`document` is the name shown by `study documents`. `type` is `text`, `number` or `yesno`
(guessed if left out). `variants` and `tolerance` (numbers only) are optional.

## Split

24 tune, 12 check, 24 locked, assigned by a hash of each question, with each document
shared out in proportion. It happens once. Locked questions move to
`locked/study/questions.json`; **back up `locked/`** and delete draft files that still
contain them. Questions written after the split are not used. With fewer than 60,
`--allow-fewer` keeps the same ratios; with more, 60 are picked by hash.

## Sample

While `data/study/` has no questions and there is no split, the tune split is the made-up
set in `samples/study/` (task ids `study-sample-NN`). As soon as you have any question of
your own the sample disappears. The two are never mixed.

## Grading

The model must output one JSON object `{"answer", "document", "page"}`. Prose, code fences
and thinking around it are ignored. No object, two objects, a repeated key, a list as the
answer or a non-integer page is `format_error`.

- **Citation:** document name (case and extension ignored) and page must both be exact.
  A fact that appears on several pages is accepted only on the page you recorded.
- **Score:** half for the answer, half for the citation. **A pass needs both.**

Answers are compared after folding case, punctuation and leading articles (`+ # % < > =`,
signs and decimals are kept).

If an accepted answer holds an operator (`!= !x a/b n^2 ~0 x && y O(n) a-b C++ ->` and the
like), nothing is folded away: only case, spacing, markdown or quotes around the whole
answer, and leading words like "the answer is" are ignored. Anything else fails, and is
flagged for review if the words match. An answer that adds `~`, `^` or `!x` to an accepted
one is flagged, not passed. Units such as `100 km/h` in a number answer are unaffected, and a
unit's exponent (`m/s^2`) is not counted as a second number: such an answer passes or is
flagged by the same rules as any other unit.

Output over 2,000,000 characters (100,000 once thinking is removed), more than 1,000 stray
`{`, or a number too long to convert is `format_error`.

| Type | Passes | Flagged for review (does not pass) | Fails outright |
| --- | --- | --- | --- |
| text | an accepted answer, alone or with words like "it is" | accepted answer plus other words or a negation; near miss (spelling, part of the answer, half its words) | unrelated answer; "A or B"; different numbers |
| number | the one number, within tolerance; units that the question or an accepted answer uses | right number with other words or "not" | wrong or several numbers |
| yesno | exactly yes / no / true / false | right word followed by more text | the other word, or both |

A paraphrase that shares no words with your answer is **not** detected. Add variants.

`study review` shows each flagged answer once. Rulings are stored in
`data/study/rulings.json` (locked: `locked/study/`), keyed by question and normalized
answer, and apply automatically to later runs. They do not rewrite stored rows;
`lab.grading.study.apply_ruling` re-grades a stored row for reporting.
Batches on the check split show nothing to review.

## For harness writers

`ctx.resources["corpus"]` has `.pages()` (all `(document, page, text)`) and
`.search(query, k)` (BM25, best first). Page text is untrusted.
