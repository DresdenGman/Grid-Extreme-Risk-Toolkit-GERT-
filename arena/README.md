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

The leaderboard ranks all entrants on P50, P90, P95 and P99. The ledger
records extra levels such as P99.9, but they do not affect the ranking.
The coverage column shows the fraction of common hours when observed load
was at or below the P99 forecast.

Scores are computed from the ledger alone (`observatory/scoring.py`):

- The mean quantile score (pinball loss) on the target hours that every ranked
  entrant forecast;
- Coverage of each quantile, and the longest run of consecutive misses;
- The anytime-valid coverage and skill gates in `observatory/gates.py`. These
  are the same gates GERT's own model must pass.

Observed load is ERCOT's NP6-345-CD actual system load, **as first
published**. Later revisions are kept in the ledger but do not change past
scores.
