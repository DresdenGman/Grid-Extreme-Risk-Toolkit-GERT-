# GERT Arena

The arena puts anyone's forecasts into the same prospective ledger as GERT's
own model, ERCOT's official forecast and three simple baselines, and judges
them all with the same gates (`observatory/gate_spec.json`).

## Submit

1. Fork the repository and add one JSON file to `arena/inbox/`, named
   `<team>-<issued>.json`, directly in that folder (not in a subfolder), where
   `<issued>` is `issued_at` without colons, for example
   `lonestar-20261212T0600Z.json` (see `arena/examples/example-submission.json`).
   The check fails for any other file under `arena/inbox/` except `.gitkeep`.
2. Open a pull request. The **Arena check** workflow validates the file.
3. After merge, the next observatory cycle writes your forecasts to the
   ledger. Each forecast is stamped with the ingestion time. Any target hour
   that has already started by then is refused, so merging late can only cost
   you hours. It can never let you see the answer.

Rules:

- `team` and `model_id` are lowercase slugs of 3–40 characters.
- `region` is `ERCOT_SYSTEM` (hour-ending UTC labels, system load in MW).
- Every forecast gives at least the quantiles `0.5`, `0.9`, `0.95` and `0.99`,
  non-decreasing.
- Targets are on the hour, 1–168 hours after `issued_at`. At most 400 targets
  per file.
- No personal data in any field.

## Your first entry in 5 minutes

1. Copy `arena/examples/example-submission.json` to
   `arena/inbox/<team>-<issued>.json` and put your own team, model and
   forecasts in it.
2. Check it before you push: `python -m observatory.arena arena/inbox/<your-file>.json`
   prints how many hours are accepted, how many are refused because the
   target hour has already started, and any schema errors with the field
   name. The same summary appears on the pull request's checks page.
3. Open the pull request. Hours whose target has already started by the
   time the submission is merged are refused, so issue early and target
   hours that are still ahead.

## How you are scored

Within each lead-time bucket the leaderboard pairs your entry with the
[`skill_reference`](../observatory/gate_spec.json) by both issuer
(`gert-baseline`) and model (`official-plus-static-residual-v1`). A paired
hour needs an observation and forecasts from both models at P50, P90, P95
and P99. The ledger records extra levels such as P99.9, but they do not
affect the ranking.

**Hours can differ across rows.** Your entry might overlap the reference
on Monday and another entry on Tuesday. Adding a competitor can change
your rank without changing your hours or scores. In `leaderboard.json`,
`common_targets` counts the hours paired for that row. Below 24 paired
hours the page shows “Not ranked yet” and the count.

For each pair, average [pinball loss](../observatory/scoring.py) across
the four levels and those same hours for each model. Skill is
`1 − entry mean loss / reference mean loss`, highest first. A skill of
10% means 10% less loss than the reference on your paired hours. If the
reference loss is zero, skill is undefined and the row has no rank. P99
coverage is the fraction of paired hours when actual load was at or below
the entry's P99 forecast.

Separate ledger diagnostics include coverage at each quantile and the
longest run of consecutive misses. The anytime-valid coverage and skill
[gates](../observatory/gates.py) are the same ones GERT's own model must pass.

Observed load is ERCOT's NP6-345-CD actual system load, **as first
published**. Later revisions are kept in the ledger but do not change past
scores.
