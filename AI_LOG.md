# AI log

Which AI tools were used to build this project, what for, and the places where the AI was wrong or
its output had to be changed. Every phase was planned, reviewed and approved by me before the next
one started; nothing was merged without my review.

## AI tools used

| Tool | Used for |
|---|---|
| Claude Code (Anthropic), in VS Code | Reading the brief and data dictionary, profiling the data, drafting the project plan, writing code and tests phase by phase, running the tests, git/PR workflow. Every phase was reviewed and approved by me before the next one started. |
| Language models *inside the product* (not used to write code) | Drafting reviewer notes: `qwen/qwen3.8-27b` on Groq for the committed `output/`; `gemini-2.5-flash` and `gemini-3.5-flash` (Google AI Studio free tier) and `qwen2.5:3b-instruct` / `qwen3:1.7b` through Ollama for evaluation and testing. Their measured quality is in `output/eval.md`. |

## Places where the AI was wrong, or where its output was changed

### 1. Missed that the broken JSON line is a copy of a valid line (Phase 0 → found in Phase 4)
- **What happened:** the initial data profiling reported line 156 (`APP-40318`) simply as "malformed JSON". The profiling script skipped lines it couldn't parse before counting duplicate IDs, so it never saw that line 132 has the same `application_id`.
- **How it was noticed:** in Phase 4 an end-to-end test asserted that no rejected ID appears in `rule_checks.csv`; it failed for `APP-40318`. A character diff then showed line 156 is line 132 cut off after 350 of 701 characters.
- **What changed:** the rejection stays, but its reason now says the readable line 132 is kept, so `rejected.csv` doesn't suggest an application was lost. The data notes in the project plan were corrected.

### 2. Same area requested twice in different case produced duplicate rows (Phase 4)
- **What happened:** area IDs are matched case-insensitively (`wood` → `WOOD`), but the first version de-duplicated requested areas by their raw text, so `["wood", "WOOD"]` would have produced the Woodshop's four rule rows twice.
- **How it was noticed:** while writing the test for case-insensitive matching, the AI wrote a vague assertion that accepted either 4 or 8 rows instead of deciding what was correct. Pinning the assertion to exactly 4 rows exposed the bug.
- **What changed:** rule checks now de-duplicate by the resolved area ID; the test asserts exactly one set of rows.

### 3. Wrong time-zone arithmetic in a test (Phase 4)
- **What happened:** a test claimed Sun 19:00–21:00 in London overlaps a Mon 00:00–03:00 Kolkata slot by 90 minutes. London is UTC+0 in December and Kolkata UTC+5:30, so the window is Mon 00:30–02:30 Kolkata — fully inside the slot, 120 minutes. The code was right; the AI's expected value was wrong.
- **How it was noticed:** the test failed; working the conversion by hand showed the code's 120 was correct. All 240 availability results were also cross-checked against a separate, deliberately simple minute-by-minute implementation (0 mismatches).
- **What changed:** the expectation was corrected and a genuinely partial case (Sun 18:00–20:00 London → 90 min) was added.

### 4. Review reason for an unreadable timestamp landed on the wrong application (Phase 3)
- **What happened:** the plan said an unreadable `submitted_at` should be treated as the oldest submission *and* get a review reason. The implementation recorded the reason only on the broken submission itself — which, being treated as oldest, is the one superseded and never shown to a reviewer.
- **How it was noticed:** I spotted the gap when checking the Phase 3 code against the project plan.
- **What changed:** the person's *current* application now gets a data issue naming the submission that made the order uncertain (PR #4).

### 5. Guardrails that were too strict and too loose for a real model (Phase 6)
- **What happened:** the first version of the model guardrails was written and unit-tested against
  a fake server only. With a real local model (Ollama `qwen3:1.7b`) on 12 applications, the model
  answered tags like `electronics:soldering` (copying the tag guide), which the guardrail threw away
  entirely, and it invented "wants to engage in metalwork" for an emoji-only application.
- **How it was noticed:** reading `run_log.json` (guardrail changes) and the drafts of the
  smoke-test run side by side with the applications.
- **What changed:** tags are recovered from the part before `:` / `.`; when code finds no readable
  words, the model's tags, summary and evidence are discarded; the prompt now discourages filler
  questions. A re-run on the same problem applications confirmed each fix.

### 6. Test suite could reach the real model API once a `.env` existed (Phase 6)
- **What happened:** the CLI called `load_dotenv()` with no path. python-dotenv then searches
  upwards from the *code's* folder, not the current folder, so it always found the project `.env`.
  As soon as I added my Gemini key, the tests that call the CLI inherited my real settings: a
  fake-server test was paced by my `LLM_REQUESTS_PER_MINUTE=8` (205 requests ≈ 25 minutes), and the
  next test, meant to check the "missing settings" error, would have sent 205 real requests to
  Gemini and used my free-tier quota. The AI's tests had only ever run on a machine without `.env`.
- **How it was noticed:** the test run that normally takes ~12 s hung after merging PR #8. The run
  was stopped; tracing it led to the dotenv search behaviour. It was stopped before the
  real-API test.
- **What changed:** `.env` is loaded only from the current folder (`brasswork/envfile.py`), and an
  autouse fixture in `tests/conftest.py` removes all `LLM_*` variables and disables `.env` loading
  for every test. The suite now passes in ~11 s with a real `.env` present.

### 7. The test isolation from entry 6 had a hole (Phase 7)
- **What happened:** the fix for entry 6 switched off `.env` loading by patching the name
  `brasswork.cli.load_env_file`, i.e. only where the CLI had imported it. The new evaluation script
  imports the same function under its own name, so a test of its "missing settings" error would
  have read my real `.env` and started 90 real Gemini requests.
- **How it was noticed:** while writing the evaluation script's tests, checking which code paths
  the isolation fixture actually covered, before the test was run.
- **What changed:** the fixture now also replaces `dotenv.load_dotenv` itself, which covers every
  caller; the one test that checks real `.env` loading opts back in with a `real_dotenv` fixture
  and uses only a temporary folder.

### 8. Script markup in the name and email went unflagged (Phase 9)
- **What happened:** the plan listed the HTML/JS injection trap as handled. In fact only the free
  text (`experience`, `project_idea`, availability notes) was checked for markup. In APP-43224 the
  *name* is `Hema <script>alert('name')</script>` and the email contains the same script; the email
  check (one `@`, no spaces, a dot in the domain) accepted it. The web app's escaping made it
  harmless, but no data issue or review reason told staff that the record had been tampered with.
- **How it was noticed:** checking the full Gemini run's drafts for the two applications with
  markup: one had a review reason, the other had none, and tracing why showed where the markup was.
- **What changed:** markup in the name, email, guardian and emergency-contact fields is a data
  issue (and therefore a review reason), the email check rejects `< > ( ) [ ] , ; : " \`, and
  tests cover both. The Gemini run was repeated so `output/` matches the fixed code.

### 9. Free-tier limits and model names quoted from memory were wrong (Phase 9)
- **What happened:** to get a full model run done in one day, the AI suggested options based on
  what it remembered about free tiers. Several were out of date: `gemini-2.5-flash-lite` had been
  retired (HTTP 404), `meta-llama/llama-4-scout-17b-16e-instruct` was no longer offered by Groq,
  `gemini-3.5-flash` allows only 20 requests a day (not enough even for a batched run), and Groq
  limits *output* tokens to 1,000 per minute for `qwen/qwen3.8-27b`, which its public page did not
  show. The first batched Groq evaluation (10 per request) was refused as "request too large", and
  the time estimates had to be doubled.
- **How it was noticed:** each claim was checked against the real API before relying on it
  (`/models` listing, one tiny request per model, the rate-limit headers, the full 429 message),
  and the runs went to a scratch folder first, so no partial run reached `output/`.
- **What changed:** the model and batch size were chosen from measured limits (batches of 5 stay
  under the output limit), the README states the limits as observed on this account, and the
  pipeline sends a plain `User-Agent` because Groq refused Python's default one.

### 10. The README told reviewers to overwrite the committed model output (Phase 10)
- **What happened:** the README's offline example, written in Phase 5 when `output/` was empty,
  was `python -m brasswork --input data --output output --offline`. Once `output/` held the
  committed model run, anyone following the README on a fresh clone would have replaced all 205
  model drafts with offline ones. The expected summary also still said 26 flagged after the
  Phase 9 fix made it 27.
- **How it was noticed:** the clean-machine check (fresh clone, new virtual environment, README
  followed step by step) before running the command.
- **What changed:** the README's own-run examples use `my_output/` (git-ignored) and say why;
  only the exact reproduction command and the review app point at `output/`.

### 11. The redesigned review pages hid content on some screens (Phase 10b)
- **What happened:** in the UI redesign the AI wrote the "requests per work area" bars as inline
  `<span>` elements, which ignore width and height, so every bar stayed empty. Its single-column
  layout for narrow screens used `1fr` columns, which can't shrink below their content, so the
  detail page ran off the side of a phone-sized screen. The "How it works" cards also had their
  bottom margin removed, so the next card touched them.
- **How it was noticed:** the empty bars and the overflow showed up in screenshots of every page,
  taken in a headless browser at desktop and phone widths before the change was submitted (the
  rendered page confirmed the bar widths *were* set, which pointed to the CSS). I noticed the
  touching cards myself when trying the app.
- **What changed:** the bars are block elements, responsive columns use `minmax(0, 1fr)`, the cards
  have spacing, and a fallback makes sure no animated content can stay hidden if the browser's
  animation hooks don't run.

### 12. The AI's plan for the quota problem was to wait or send one application at a time; batching was my idea (Phase 9)
- **What happened:** the free-tier daily request limits ran out before a full model run could
  finish (205 applications needed 205 requests). The AI's suggestions were to wait for the quota
  to reset, run a small local model, or switch provider and still send one application per
  request. When I asked it to send 10 applications per request instead, it argued against it: one
  applicant's text (for example a prompt injection) could then influence the drafts of the others
  in the same request. It treated that risk as a reason not to batch, instead of designing around it.
- **How it was noticed:** the numbers didn't work. One request per application could not fit the
  daily limits in the time left before the deadline, and each provider switch ran into another
  limit. I insisted on batching and asked to see how it would be made safe before any code was
  written.
- **What changed:** the AI built batching around the risk it had raised: `--batch-size N`;
  applications whose text the code flags (instructions, markup, other languages, sensitive topics)
  are always sent alone; batched answers are matched back by short refs, not IDs; every answer is
  checked against that applicant's own text; missing or failed items are retried alone. The final
  run needed 53 requests instead of 205 (38 batches of five plus 15 alone), all 205 drafts came
  from the model, and the evaluation of the same setup (97.7% tag F1, every flagged case caught)
  showed no loss in quality.
