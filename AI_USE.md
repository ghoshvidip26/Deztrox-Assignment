# AI use

## Where AI assisted

Claude Code (Anthropic), an AI coding assistant, was used to:

* create the initial project scaffold;
* fix the CSV reader, the CN-0042 override and bank classification;
* write matching, ageing, supply risk, Nagpur invoice reading, the payment proposal, the pipeline, the
  dashboard and the tests;
* draft README.md, DECISIONS.md and this file.

The earlier normalization modules were written by the author with help from GPT,
before the final implementation session. Claude Code later fixed and extended
several of them (customer and duplicate-invoice handling, added vendor fields,
the Coastal balance check, and the fixes listed above).

The rule thresholds and several interpretations (listed in DECISIONS.md) were
proposed by the AI and **need sign-off from Finance**.

## What decides the numbers

No language model runs inside the application. There is no model API call or
key. Python code with `Decimal` arithmetic does:

* classification, matching and credit-note adjustment;
* outstanding, ageing and risk classification;
* approval filtering, payment priority, discount and reserve checks.

Fuzzy matching uses Python's `difflib` string similarity, not an LLM, and can
only suggest a candidate. The same inputs give the same outputs.

**One input was AI-read:** NGP-0091 is a scanned image. Claude Code transcribed
it visually into `data/nagpur_scan_transcriptions.csv`. A person must compare it
with the scan and fill in `Verified By`. Until then ageing marks it as pending.

## How human review is kept

* Uncertain receipts change no balance and sit in the review queue.
* Payment lines are proposals: `proposed_pending_signoff` or
  `blocked_bank_verification`.
* Overrides are listed with their source in `approval_overrides.csv`.
* The application cannot pay, post or edit source files.

## Why nothing AI-produced is silently approved

At run time nothing is AI-generated: every applied match records its rule and
reason. The AI-read scan above is flagged until a person verifies it. The code itself was AI-written, so it must be treated as unreviewed
until a person checks it. The tests cover the main rules and traps in this
data; they do not prove the business rules are the right ones.
