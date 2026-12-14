"""GERT Observatory: a prospective, append-only forecast ledger.

The observatory turns preregistration from a promise into a property of the
system.  Every forecast is written to a hash-chained ledger *before* its
target hour, every raw upstream response is stored by content hash, and every
score is recomputed from those two stores alone.

Modules
-------
snapshot      content-addressed store for raw upstream bytes
ledger        hash-chained, append-only forecast and observation records
scoring       pinball loss, coverage, exceedance clusters, energy score
sequential    anytime-valid confidence sequences and the sequential gate
aci           online quantile tracking (adaptive conformal calibration)
uncertainty   quantile layer on top of the operator's official forecast
evt           peaks-over-threshold tail extrapolation
scenarios     temporally correlated trajectories from marginal quantiles
adequacy      net-margin Monte Carlo: LOLP, EUE, emergency-threshold odds
arena         open submissions, validation and leaderboards
hindcast      "what would GERT have said" replays with archived forecasts
bulletin      daily tail-risk bulletin and RSS feed
run           command-line entry point used by the scheduled workflow
"""

LEDGER_SCHEMA_VERSION = "1.0"
