# Horizon Waypoint and Multi-Star Pointing Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add OnStepX's horizon-avoidance waypoint to pier-changing slews and OnStepX's GEM pointing model (2–9 star alignment) applied to every axis ↔ sky conversion.

**Architecture:** The waypoint is planning logic in `application/service.py`. The pointing model is a pure domain object (`domain/pointing_model.py`) embedded in `GemGeometry`, so goto, sync, tracking, limits and status all go through it; the service owns the alignment session and persistence; adapters expose it.

**Tech Stack:** Python ≥ 3.11, numpy (least squares), pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-alignment-and-horizon-waypoint-design.md` (addendum to `docs/superpowers/specs/2026-12-02-overhaul-design.md`).

## Global Constraints

- All angles in the public API are `float` degrees; the model stores coefficients in arc-seconds and computes in radians internally.
- Domain code (`skywander/domain/`) does no I/O and reads no clock.
- Equations, term selection by star count, inverse iteration (16 passes, 0.125″, 1′ pole guard) and coefficient bounds copied from OnStepX `Align.hs.cpp` / `Align.bounds.h` as quoted in the spec.
- Run `.venv/Scripts/python -m pytest -q`, `.venv/Scripts/python -m ruff check src tests`, `.venv/Scripts/python -m mypy` — all clean at the end of every task.
- Stage files by explicit path (`git add <paths>`), never `git add -A` (another session shares this working tree).
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branch: `overhaul`.

## Review Focus

1. Targets near the celestial pole (|dec| > 89.98°): model must fall back to index offsets, never NaN (Task 2).
2. Fewer stars recorded than requested, or degenerate star geometry (all stars at the same HA): fit refused with `InvalidRequest`, previous model kept (Task 2, Task 3).
3. Model active while parked/restarted: restored from disk and applied before the first status (Task 3).
4. Pier flip from a position below 10° altitude: path goes to the avoidance waypoint first, still on the current pier side (Task 1).
5. Malformed alignment commands from clients (`:A1#`, `:A0#`, Alpaca `Align.Start` with "x"): error reply, no state change (Task 4).

---

### Task 1: Horizon-avoidance waypoint

**Files:**
- Modify: `src/skywander/application/service.py` (`_plan_goto`, `_axes_goto`)
- Create: `src/skywander/application/waypoints.py`
- Test: `tests/application/test_waypoints.py`

**Interfaces:**
- Produces: `avoidance_waypoint(current: HourAngleCoordinate, altitude: float, side: PierSide, start_ha: float, latitude: float, home: HourAngleCoordinate) -> HourAngleCoordinate | None` in `waypoints.py` (pure; returns mount coordinates `(h, pole)` or None, rules exactly as spec §1).
- `_plan_goto` and `_axes_goto`: when the side changes and `meridian_flip_waypoint`: legs = `[avoidance (if any, converted with geometry.to_axes on the CURRENT side), home, destination]`.

- [ ] **Step 1: Write the failing tests** (`test_waypoints.py`), south site lat −20.3367 unless noted:
  - `avoidance_waypoint(current=(100, -10), altitude=5, side=WEST, start_ha=100, latitude=-20.3367, home=(90,-90)) == HourAngleCoordinate(120, -90)`
  - same with `side=EAST` → `HourAngleCoordinate(60, -90)`
  - altitude 15, |start_ha| 30, lat −20.3367, dec −30 → `(135 or 45 by side, -90)`
  - altitude 15, lat 50 (north, |lat| ≥ 45) → `None`
  - altitude 30 → `None`
  - home h == 0 → `None`
  - Integration with `helpers.rig.build_rig()`: `reset_at_home()`, goto `rig.sky(ha=100, dec=-10)` is impossible (below horizon at the site?) — instead use limits `MountLimits(min_altitude=-30)` and goto `rig.sky(ha=95, dec=20)` (EAST side, low), then goto `rig.sky(ha=-40, dec=-30)`; record the closest approach of `status().axes` to `geometry.to_axes(HourAngleCoordinate(60, -90), PierSide.EAST)` → `< 0.5`, and the slew still ends on WEST tracking the target.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q tests/application/test_waypoints.py` → FAIL (module missing).
- [ ] **Step 3: Implement** `waypoints.py` and wire it in `service.py` (`_plan_goto`: current pointing altitude from `self.geometry.altitude(pointing.position)`, `start_ha=pointing.position.ha`).
- [ ] **Step 4: Run** full suite, ruff, mypy → all clean.
- [ ] **Step 5: Commit** `feat(application): OnStepX horizon-avoidance waypoint on pier flips`.

### Task 2: Pointing model (pure domain)

**Files:**
- Create: `src/skywander/domain/pointing_model.py`
- Test: `tests/domain/test_pointing_model.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class ModelTerms`: `ih, id, pz, pa, do, pd, df, tf` (arc-seconds, default 0.0). `ModelTerms.NONE = ModelTerms()`.
  - `@dataclass(frozen=True) class PointingModel(terms: ModelTerms, latitude: float)`:
    `mount_to_observed(position: HourAngleCoordinate, side: PierSide) -> HourAngleCoordinate`;
    `observed_to_mount(position: HourAngleCoordinate, side: PierSide) -> HourAngleCoordinate`;
    `is_identity: bool`.
  - `@dataclass(frozen=True) class AlignmentStar(observed: HourAngleCoordinate, mount: HourAngleCoordinate, side: PierSide)` — `observed` = where the star really is, `mount` = mount coordinates the axes reported when centered.
  - `@dataclass(frozen=True) class FitResult(model: PointingModel, rms_arcsec: float, fitted: tuple[str, ...])`.
  - `fit_model(stars: Sequence[AlignmentStar], latitude: float) -> FitResult` — terms by star count per spec table; Gauss-Newton least squares (numpy), residual a1 weighted by cos(observed dec); raises `InvalidRequest` for < 2 stars, rank-deficient design, or any coefficient beyond OnStepX bounds (polar 32768″, cone 16384″, ortho/DF 512″, TF 256″).
- [ ] **Step 1: Write the failing tests:**
  - identity model: `mount_to_observed(p, s) == p` for both sides.
  - round trip: `PointingModel(ModelTerms(ih=120, id=-60, pz=300, pa=-200, do=90, pd=30, df=20, tf=15), -20.3367)`: `mount_to_observed(observed_to_mount(p, s), s)` within 0.2″ for p in (ha, dec) ∈ {(-60,-30), (30,10), (120,-70)} and both sides.
  - pole: `observed_to_mount(HourAngleCoordinate(10, -89.99), EAST)` is finite and equals index-only correction.
  - index only: `ModelTerms(ih=3600)` shifts ha by exactly 1° in `mount_to_observed`.
  - fit recovers truth: generate 6 stars spread over both sides from a true model (`ih=200, id=-150, pz=600, pa=-400, do=120`), with `mount = true.observed_to_mount(observed, side)`; `fit_model(stars, lat)` → each fitted term within 5″ of truth, `rms_arcsec < 1`.
  - 2 stars fit only `("ih","id","pz","pa")`; 3 stars add `"do"`; 5 stars add `"pd","df","tf"`.
  - one star → `InvalidRequest`; 3 stars at identical coordinates → `InvalidRequest`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q tests/domain/test_pointing_model.py` → FAIL.
- [ ] **Step 3: Implement** `pointing_model.py`.
- [ ] **Step 4: Run** full suite, ruff, mypy → clean.
- [ ] **Step 5: Commit** `feat(domain): OnStepX GEM pointing model with least-squares fit`.

### Task 3: Model in geometry, alignment session and persistence

**Files:**
- Modify: `src/skywander/domain/geometry.py` (field `model: PointingModel | None = None`; `to_axes` applies `observed_to_mount` before the raw transform; `from_axes` applies `mount_to_observed` after it; `altitude`/`horizontal` unchanged)
- Modify: `src/skywander/application/service.py`, `src/skywander/application/status.py`, `src/skywander/bootstrap.py`, `src/skywander/persistence/store.py`
- Test: `tests/application/test_alignment.py`, `tests/domain/test_geometry.py` (one added test)

**Interfaces:**
- Consumes: Task 2 `PointingModel`, `ModelTerms`, `AlignmentStar`, `fit_model`, `FitResult`.
- Produces:
  - `persistence/store.py`: `ModelStore(Protocol)`: `load() -> ModelTerms | None`, `save(terms: ModelTerms | None)`; `JsonModelStore(path)` (atomic, same technique as `JsonStateStore`), `MemoryModelStore`.
  - `status.py`: `@dataclass(frozen=True) class AlignmentStatus(active: bool, stars_recorded: int, stars_expected: int, model_active: bool, rms_arcsec: float | None, terms: ModelTerms)`; `MountStatus.alignment: AlignmentStatus` (new last field).
  - `MountService(..., model_store: ModelStore | None = None)` (defaults to `MemoryModelStore()`); methods `align_start(stars: int)` (2–9 else `InvalidRequest`; clears model), `align_add_star(target: EquatorialCoordinate | None = None)` (None → last goto target, `InvalidRequest` if none; star 1 also performs `sync`; records `AlignmentStar(observed=icrs_to_observed(target, now) as HourAngleCoordinate, mount=raw mount coordinates from axes without model, side)`; on the last star calls `fit_model`, installs model via `dataclasses.replace(geometry, model=...)` rebuilding `LimitPolicy` and `Tracker` exactly as `set_site` does, saves terms), `align_clear()`. `sync()` during an active session delegates to `align_add_star(target)`. `startup()` loads saved terms and installs the model before restoring the park.
  - `bootstrap.build`: `JsonModelStore(config.state_path.with_name("pointing_model.json"))`.
  - `set_site` keeps the installed model's terms (rebuild with the new latitude).
- [ ] **Step 1: Write the failing tests** (`test_alignment.py`, using `helpers.rig`; extend `build_rig` with an optional `model_store` and an optional `true_model: ModelTerms` that wraps the simulated sky: the rig's `sky()` stays the true sky, and the test simulates centering by calling `rig.service.move_axis`-free helper `center_on(rig, target, true_terms)` which sets the axes to `GemGeometry(lat, model=PointingModel(true_terms, lat)).to_axes(observed, side)` via `rig.axis1.set_angle/rig.axis2.set_angle`):
  - `geometry.to_axes/from_axes` with a model round-trip (domain test).
  - 6-star alignment against true terms `ih=200, id=-150, pz=600, pa=-400, do=120`: after the 6th `align_add_star`, `status().alignment.model_active` and `rms_arcsec < 5`; a goto to a 7th star lands with true pointing error < 20″ (compute true sky position of the final axes with the true model).
  - `align_start(1)` and `align_start(10)` → `InvalidRequest`; `align_add_star()` with no goto yet → `InvalidRequest`.
  - sync during session records a star (stars_recorded increments) and only the first one moves the reported position.
  - model persisted: new rig with same `model_store` → `startup()` → `status().alignment.model_active`.
  - `align_clear()` → model inactive, store saved `None`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** full suite, ruff, mypy → clean.
- [ ] **Step 5: Commit** `feat: multi-star alignment session applying the pointing model everywhere`.

### Task 4: Alignment in LX200, INDI and Alpaca

**Files:**
- Modify: `src/skywander/adapters/lx200/commands.py`, `src/skywander/adapters/indi/device.py`, `src/skywander/adapters/alpaca/telescope.py`, `src/skywander/adapters/alpaca/server.py`, `tests/helpers/fake_mount.py`
- Test: `tests/adapters/test_alignment_adapters.py`

**Interfaces:**
- Consumes: Task 3 `align_start`, `align_add_star`, `align_clear`, `MountStatus.alignment`.
- Produces:
  - LX200: `:A2#`…`:A9#` → `align_start(n)` reply `"1"`; `:A+#` → `align_add_star()` reply `"1"`; `:AC#` → `align_clear()` reply `"1"`; refusals and `:A0#`/`:A1#` → `"0"`.
  - INDI: `ALIGN_STARS` NumberVector (`STARS`, 2–9, default 3), `ALIGN_ACTION` SwitchVector AtMostOne (`START`, `ADD`, `CLEAR`), `ALIGN_STATUS` TextVector ro (`STATE` e.g. `"2/3 stars"`, `RMS` e.g. `"4.2 arcsec"`), group `"Alignment"`; refreshed in `poll()`.
  - Alpaca: `PUT action` with `Action` ∈ {`Align.Start`, `Align.AddStar`, `Align.Clear`} and `Parameters` (n for Start); `supportedactions` returns that list; unknown action → error 0x40C (ActionNotImplemented); bad n → 0x401.
  - `FakeMount`: `align_start`, `align_add_star`, `align_clear` recorders; `default_status()` gets `alignment=AlignmentStatus(False, 0, 0, False, None, ModelTerms())`.
- [ ] **Step 1: Write the failing tests** for each bullet above (one test per command family + bad input cases from Review Focus 5).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** full suite, ruff, mypy → clean; update `docs/commissioning.md` section 3 with the alignment workflow (Portuguese).
- [ ] **Step 5: Commit** `feat(adapters): alignment commands in LX200, INDI and Alpaca`.
