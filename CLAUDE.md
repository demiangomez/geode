# GeoDE

Python/PostgreSQL framework for parallel GNSS data processing (GAMIT/GLOBK, PPP, trajectory
modeling). CLI scripts in `com/`, library in `geode/`.

**Start here:** [knowledge/INDEX.md](knowledge/INDEX.md) — the project knowledge base. Read it
before diving into a subsystem; it links to the right `knowledge/architecture/*.md` file instead
of making you rediscover the codebase from scratch.

## Hard rules

- **Answer GeoDE questions from the code, with citations.** Any question about how GeoDE works,
  what it does, or why it behaves a certain way must be answered by reading the relevant source
  and citing it as `file_path:line` or `file_path:start-end` for a range. Do not answer from
  guesses, from conclusions carried over from earlier work (including the knowledge base,
  checkpoints, or memory), or from interpretation of what the code "probably" does — open the
  file and verify. Only when the answer is not in the code may you reason toward one, and then
  say explicitly that the code does not settle it and that what follows is reasoning.
- **Follow the whole path, and read the ADRs, before claiming what the code does.** Reading one
  function, one branch, or one SQL `WHERE` clause is not reading the code. Trace the call chain to
  where the decision is actually made, and check `knowledge/decisions/` for the ADR that governs
  it — the design intent and the alternatives already rejected live there, not in the code. Do
  this before stating that the code does, or does not do, something; above all before calling
  something a defect, an oversight or a missing feature. A filter is usually a prefilter: the
  s-score SQL relation (`a*mag - log10(distance) + b`, `geode/etm/core/s_score.py:114`) only
  narrows the candidate set — "Obtain level-1 s-score to make the process faster". The admission
  test is the level-2 score at `geode/etm/core/s_score.py:141-152`, `pyOkada.Score.score()`, which
  is built from the event's depth (`geode/pyOkada.py:407`), magnitude and nodal planes. Claiming
  from the SQL alone that the s-score ignores depth was wrong.
- **Never modify `geode/pyETM.py`.** Legacy, superseded by `geode/etm/`. All ETM work goes there.
- **`geode/pyStack.py` is legacy but still load-bearing** — don't assume it's dead just because
  `pyETM.py` is. See [knowledge/architecture/etm-stacker.md](knowledge/architecture/etm-stacker.md).
- **Schema changes go through `run_db_migrations()`** in `geode/dbConnection.py` (idempotent,
  existence-checked DDL — no version table, no framework). Never hand-edit
  `database/gnss_data_dump.sql`; it's a `pg_dump` snapshot, not a migration source.
- **Check `git branch` before trusting "current" architecture claims.** Work on the ETM Stacker in
  particular has previously existed only on feature branches and been reverted on `master` — see
  [knowledge/STATUS.md](knowledge/STATUS.md).
- **Keep the repo root clean.** Run `com/` scripts and anything that opens a `dbConnection.Cnn`
  from `/home/demian/pg_osu` (it holds the real `gnss_data.cfg`), never from the repo root —
  `Cnn(..., write_cfg_file=True)` drops an empty template `gnss_data.cfg` in the cwd. Scratch
  scripts, plots and dumps go in the session scratchpad / `$TMPDIR`, not the working tree. The
  0-byte read-only dotfiles (`.bashrc`, `.mcp.json`, `.claude/commands`, …) are sandbox mount
  placeholders, hidden via `.git/info/exclude`; never stage, delete or ask about them.
- **No REST API or frontend lives in this repo.** The web UI ("GeoDE Studio"/"GeoDE Desktop") is a
  separate Django app in another repository, sharing this project's Postgres database. See
  [knowledge/architecture/external-django-app.md](knowledge/architecture/external-django-app.md).

## Maintaining the knowledge base

- Evaluating whether to add a new dependency? See
  [knowledge/workflows.md](knowledge/workflows.md) first — there's a consistent pattern for this.
- End of a significant task: write a checkpoint (`knowledge/checkpoints/YYYY-MM-DD-slug.md`) — see
  `/geode-checkpoint`.
- Found a bug, doc drift, or dead code while working on something else: add it to
  `knowledge/known-issues.md` rather than fixing it as a side quest, unless asked.
- A real architectural decision (not a one-off debugging observation): add an ADR under
  `knowledge/decisions/` using `knowledge/decisions/TEMPLATE.md`.
- Periodically run `/geode-audit` (or `python knowledge/scripts/audit.py`) to check the knowledge
  base against the actual repo.
