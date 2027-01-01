# Recurring Workflows

Repeatable patterns for things that come up more than once, so each one doesn't get re-decided
from scratch. Add a new section here when a one-off decision turns out to recur.

## Evaluating whether to add a new package/dependency

**Do this in a session rooted in this repo** (open a new Claude Code session with `geode` as the
working directory, same as any other session) — not a disconnected session elsewhere. `CLAUDE.md`
and `knowledge/` only auto-load when the session is rooted here, and that context (pinned
dependency versions, overlapping existing modules, legacy gotchas) is exactly what prevents a
naive evaluation from missing something — e.g. proposing a new elastic-deformation library without
knowing `geode/elasticity/` already has four models of differing integration status (see
[architecture/campaign-clustering-elasticity.md](architecture/campaign-clustering-elasticity.md)).

1. **Scouting** (optional, no repo context needed): read the candidate's docs, license,
   maintenance status. This part genuinely doesn't need to happen "in" geode.
2. **Fit evaluation** — once you're testing it against real GeoDE code/data or considering what it
   would replace:
   - Isolate the spike: either a disposable branch (`git checkout -b spike/<package-name>`,
     delete if rejected) or an isolated worktree if you want the main working tree completely
     untouched.
   - Before writing spike code, check `knowledge/architecture/*.md` and `knowledge/known-issues.md`
     for overlap — don't re-propose something that already exists or re-hit a known dead end.
   - Check `pyproject.toml` and `environment.yml` for version conflicts with existing pins.
   - Write the minimal spike needed to answer "does this actually solve the problem," not a full
     integration.
3. **Record the decision as an ADR** under `knowledge/decisions/` (`TEMPLATE.md`) **regardless of
   outcome.** Accepted or rejected, the "why" is the valuable part — a rejected ADR saves a future
   session from re-evaluating the same thing without that context.
4. **If accepted:** update *both* `pyproject.toml` and `environment.yml` (they don't stay in sync
   automatically — see `known-issues.md`), update the relevant `architecture/*.md` if it changes
   how a subsystem works, write a checkpoint, then merge the branch.
5. **If rejected:** delete the spike branch/worktree, keep only the ADR.

## Publishing the ocean tide model

`OceanLoading.py -download` gives users the FES2014b model without an AVISO account. Version 1.0.0 is
https://doi.org/10.5281/zenodo.25869212, published 2027-01-01. The AVISO licence (Issue 20,
August 2026) allows sharing an adapted product with credit (2.1, 3.1, 3.2); it does not allow
mass distribution of the original files without authorisation (3.2), so never publish the `.nc` files.

1. Download the original files and build: `OceanLoading.py -build FES_DIR`.
2. Check all 11 constituents: `OceanLoading.py -stn all -compare` (see ADR-0028).
3. `OceanLoading.py -package geode_tides_FES2014b.zip`. It includes `NOTICE.txt`, with the credit, the licence and
   what was modified, and prints the SHA-256.
4. Publish that file somewhere permanent (Zenodo, for its DOI), under the AVISO licence, not another one.
5. Set `DOWNLOAD_URL` and `DOWNLOAD_SHA256` in `geode/otl/install.py`. The address must give the file itself: a
   Dropbox link needs `dl=1`.
6. Try `OceanLoading.py -model /tmp/tides -download`, then add the command to the user manual, before the
   installation steps.
