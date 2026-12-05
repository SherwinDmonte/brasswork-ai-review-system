# Design

**The model drafts. A person decides.** Code checks the rules and the data, a language model
writes a short note, and a staff member makes every decision. Nothing in the tool approves or
rejects an applicant.

## How it works

1. **Read and validate** (`loader.py`, `normalize.py`). Each line of `applications.jsonl` is
   parsed on its own, so one bad line never stops the run. Lines that can't be used (invalid JSON,
   no contact method, no requested areas, a repeated `application_id`) go to `rejected.csv` with a
   reason. Problems in optional fields (an unreadable date of birth, a bad email, a missing time
   zone) don't reject the line. They become *data issues* that the reviewer sees.
2. **Repeat applicants** (`dedupe.py`). The same person is the same normalised name plus date of
   birth, email or phone. The name is always part of the key, because two siblings in the data share
   a family email. The latest `submitted_at` wins (not the position in the file), and earlier
   submissions go to `superseded.csv`.
3. **Rule checks in code** (`rules.py`, `timeutil.py`). For each requested area the code writes
   `area_open`, `age`, `induction` and `availability` as `pass`, `fail` or `unclear`, with a
   detail. Everything is judged on `as_of` from `areas.json`, never on today's date.
   - Availability converts both sides with `zoneinfo` on real dates around `as_of`, so DST, midnight
     and day roll-over are handled. A window needs at least 60 minutes of overlap with an open slot.
   - Anything the code can't decide is `unclear` rather than guessed: a stated age that contradicts
     the date of birth, a missing time zone, an unreadable date.
   - A failed induction check only means "no valid induction yet", which is the normal route.
4. **Draft** (`drafting/`). A drafter writes tags, a summary, exact quotes as evidence, questions
   for staff and a `needs_review` flag.
   - **Online:** any OpenAI-compatible API (the committed run used `qwen/qwen3.8-27b` on Groq).
   - **Offline:** keyword rules with negation handling.
   - Suggested areas always come from code (requested areas plus rule results), not from the model.
5. **Review** (`webapp/`). A local Flask app shows the application, the rule results and the draft
   in a separate box labelled *AI DRAFT — not a decision*. Staff choose *Book an induction*,
   *Ask for more information* or *Decline* (a decline needs a reason).
   - Decisions are stored in a separate SQLite database whose triggers block UPDATE and DELETE, so
     every change is a new row and the history is complete.
   - `decisions.csv` exports the whole history with an `is_current` column.

## What is sent to the model, and why

Only what is needed to describe the applicant's interests:

- `experience` and `project_idea`, each cut to 1,200 characters;
- the requested area IDs and names;
- the pass/fail/unclear outcome of each rule check, so the summary and questions match what the
  code found.

The model **never** receives the name, email, phone, date of birth, guardian, emergency contact
or application ID. Those fields don't help with tagging, and keeping them out means a prompt
injection such as "include my phone number and my emergency contact's number" has nothing to leak.

The applicant's text is passed as JSON data and the prompt says to treat it as untrusted. The real
protection is in code, after the model answers (`guardrails.py`):

- tags outside the allowed list are dropped;
- evidence is kept only if it is an exact copy of the named field;
- decision words ("approved", "decline", "book an induction") are removed;
- the model can **add** review reasons but can never **remove** one found by code;
- if code found no readable words, the model's tags, summary and evidence are discarded, because a
  small model invented "wants to do metalwork" for emoji-only text.

Code flags text that needs a person (`triggers.py`):

- empty or emoji-only text;
- another language;
- instructions aimed at the model or the reviewer;
- HTML or script markup;
- sensitive topics such as health, criminal record or money;
- questions for staff;
- very long or repetitive text.

These applications are always drafted alone, never batched, so their text can't affect another
applicant's draft. Batched answers are matched back by short refs (`A1`…`An`), not IDs. If an
answer is missing or invalid, that application is retried alone. If a request still fails, that one
draft falls back to the offline drafter, and after five failures in a row the model isn't called
again in that run. Every application always gets a draft, labelled with who wrote it
(`llm`, `offline` or `offline_fallback`) and the model name.

## What is left to a person

- **Every decision.** `needs_review` means "read the original closely", not "reject".
- **Judging sensitive disclosures** (health, criminal record, money, a parent writing). The tool
  only points them out.
- **Anything the code marked `unclear`**: contradictory ages, missing time zones, free-text
  availability such as "weekday evenings", and unreadable dates.
- **Booking the induction itself**, answering applicants' questions, and contacting them.
- **Checking the draft.** It can be wrong. On the labelled sample the committed model's tag
  micro-F1 is 97.7% (exact tag match 93.3%), and its typical error is one plausible extra tag. It
  flagged every application that the staff member flagged.

## What it does not handle

- **Free-text availability.** `availability.notes` is shown to staff, not turned into time slots.
- **Capacity.** `capacity` in `areas.json` is read but not checked, since no rule uses it, and the
  tool doesn't track how many people are already booked.
- **Identity beyond simple keys.** Repeat applicants are matched on normalised name plus DOB, email
  or phone. A changed name together with new contact details won't be caught. Different people with
  the same name and DOB would be merged. Shared contacts between current applicants become a
  question for staff, not a merge.
- **Non-English text quality.** Non-English text is flagged for a person. Tags for it depend on the
  model and are less reliable, and the offline drafter's keywords are English only.
- **Identity or document checks.** Guardians, ages and inductions are taken from the application as
  written. A claimed induction is not checked against an inductions register.
- **Multi-user access.** The web app runs on one computer, without logins. Each decision records the
  name the reviewer types, and that name is not verified.
- **Evaluation bias.** The offline drafter's keywords were written with the labelled sample in view,
  so its 100% score there is optimistic. `eval.md` says so too.
