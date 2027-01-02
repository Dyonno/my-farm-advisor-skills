# Local Instructions

## Purpose

This folder owns the soil-sampling site-selection workflow: fusing Sentinel-2 NDVI, barest-earth
blue reflectance, SLGA/SoilGrids soil grids, and optional yield into 1-5 representative sampling
sites.

## Safe edit scope

Edits should stay in this folder and its children unless the user explicitly asks for a broader
skill change. Do not change parent `SKILL.md`, sibling soil workflows, or root policy from a
subskill task unless explicitly requested.

## Read nearby docs first

Read `GUIDE.md` first. For routing context read `../INDEX.md`, `../soil-routing.md`, and
`../../SKILL.md`.

## Local validation

- Offline algorithm check: `python src/soil_sampling_sites.py selftest` (no network; synthetic
  fixture must return k=3 and three interior sites).
- Repo checks: run the skill `selftest`; in a destination repo also run its tests (`python tests/test_skills.py` for metadata/links and `pytest -q tests/test_soil_sampling.py` for the workflow, for `agent-skills`).
- Live smoke: run `select` into a directory **outside** the repo (runtime outputs are not
  committed). Keep caches under the output directory.

## Local-delta-only reminder

This nested AGENTS.md only records instructions that differ from the parent or root files. Do not
duplicate root-wide asset, vendor, or validation policy here except this pointer to
`../../../AGENTS.md`.
