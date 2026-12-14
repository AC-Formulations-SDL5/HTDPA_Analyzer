# OT-2 Calibration Test Bank

These standalone protocols verify HTDA movements. They do not calibrate the robot,
measure accuracy automatically, or mark an experiment as calibrated. Use water,
stay beside the robot, and keep its physical stop accessible. Website Stop is not
an emergency stop. Do not start these tests remotely without an operator present.

## Deck and Instruments

Every test loads the same base HTDA deck. Keep unused deck positions clear.

| Slot | Labware |
|------|---------|
| 1 | HTDA 2x3 resin block (front) |
| 2 | Opentrons 300 uL tip rack (default; more racks can be placed on open candidate slots) |
| 3 | Greiner 96-well 382 uL collection plate (lid starts here) |
| 4 | HTDA 2x3 resin block (back) |
| 6 | Greiner plate used as the lid holder |
| 7 | CALAB eight-position media reservoir (vials A1–B2 → channels 1–6) |

Left mount: `p300_single`. Right mount: `p1000_single` for lid handling.
The lid only travels between the microplate (slot 3 by default) and the lid
holder (slot 6). Plate/holder wells are marked as a tip rack in-protocol so the
right pipette can grip and release in place; there is no pseudo tip rack in
slot 11. Sampling uses the six left-column wells: slot 4 A1/B1/C1, then slot 1
A1/B1/C1 (channels 1-6 map to microplate rows A-F). The resin blocks, reservoir,
and Greiner plate definitions are embedded;
no repository imports or preinstalled custom labware are needed on the robot.
The [Greiner definition](../../LabWare/greiner_96_wellplate_382ul.json) is the
unmodified official `opentrons/greiner_96_wellplate_382ul/1` definition from
[Opentrons' pinned source](https://github.com/Opentrons/opentrons-ot2/blob/73a10e88b4dd719eece8d39cde59d0cbd65d0c91/shared-data/labware/definitions/2/greiner_96_wellplate_382ul/1.json).
Its SHA-256 is `a8e0e0614f804a223d7604ef2fa8335d37a2a35facc95960dd3ae74ad1e90381`.
It lists Greiner catalogue numbers 655101, 655161, and 655191; verify the actual
plate matches before use. Do not substitute different geometry. Tests, experiments,
and setup protocols all embed this same definition, including on older robot
software that does not bundle it as standard labware.

A test begins with an inspection pause after labware and instrument loading,
before its explicit movement commands. Robot initialization may still home axes.

## Tests

| Protocol | Required Starting State | Expected Result |
|----------|-------------------------|-----------------|
| [test_tip.py](test_tip.py) | Left mount empty; fresh tip at first tip-rack A1 | Picks up tip, pauses, returns tip |
| [test_lid.py](test_lid.py) | Lid on slot 3 plate; slot 6 holder empty; right mount empty | Parks lid on holder, pauses, replaces lid on plate |
| [test_resin.py](test_resin.py) | Resin blocks in slots 4 and 1; fresh tip at first tip-rack A1; left mount empty | Visits all six left wells with pauses; returns tip |
| [test_sample.py](test_sample.py) | Water in slot 4 A1; slot 3 A1 empty and uncovered; fresh tip at first tip-rack A1; left mount empty | Transfers 100 uL to plate A1; returns tip; pauses |
| [test_media.py](test_media.py) | Water in slot 7 vial A1 (channel 1); space in slot 4 A1; fresh tip at first tip-rack A1; left mount empty | Refills slot 4 A1 with 100 uL from A1; returns tip; pauses |
| [test_cycle.py](test_cycle.py) | Both mounts empty; water in slot 4 A1 and media vial A1; fresh tips at first tip-rack A1 and B1; lid on empty plate; holder empty | Lid off, single-channel sample, lid on, single-channel refill; inspection pauses between stages |

Use enough source water to cover the aspiration height and leave room in the
destination. Inspect seating and alignment during pauses, then Resume. For liquid
accuracy, independently measure delivered water (for example gravimetrically);
successful execution alone is not evidence of an accurate volume.

After Stop, failure, or interrupted motion, do not replay blindly. Check actual
lid, tip, and liquid positions and restore the test's starting state. Lid tests
use travel→rim→grip→slow-lift pickup and `drop_tip(..., home_after=False)`
between slot 3 and slot 6 only; a dry tip test does not prove those depths safe
on a changed setup. From the dashboard, Disconnect releases the session claim so
you can reconnect after a finished or failed run; use Stop if the robot is still
moving.

## Launch From the Dashboard

Open Opentrons, connect, and select a calibration test. Verify the full deck and
starting state in the confirmation. Liquid tests use the separate water-transfer
field (30-300 uL); experiment schedule fields are unchanged. Use the Run panel's
Resume, Pause, and Stop controls. Tests are blocked while any robot run is
unfinished, including a paused or unstarted run in the Opentrons App. Stop or
finish that run there first.

Tests can run before the dashboard's Calibrated switch is accepted. Starting a
test clears that switch and experiment deck confirmation. After verification and
any calibration, explicitly accept calibration and confirm the experiment deck
again before Play. A stopped test may leave tips or liquid displaced.

## Manual Use and Recalibration

Upload a protocol above directly in the Opentrons App. Run its labware position
check for this protocol and accept the appropriate offsets before proceeding.
The dashboard currently does not copy Opentrons App per-run labware offsets into
its independently created runs; a position check in the App does not automatically
calibrate dashboard runs. Prefer manual App launches when per-run offsets are
required. Built-in deck, pipette, tip-length, and labware calibration belongs in
the Opentrons App, not these protocols.

For HTDA-specific lid offsets/depths (`LID_XY_OFFSET`, `LID_GRIP_MM`,
`LID_TIP_LENGTH_MM`, `LID_TRAVEL_MM`), flow rates, or aspiration/dispense
clearances, edit the named constants at the top of
[web_ui/ot_compile.py](../../web_ui/ot_compile.py). These values feed both tests
and experiments. Review custom labware definitions in [LabWare](../../LabWare)
when geometry changes; do not disguise wrong geometry with arbitrary depths.

Regenerate the committed bank from the repository root after changing the shared
compiler or labware:

```bash
python web_ui/ot_compile.py --write-test-bank
python -m unittest discover -s web_ui -p 'test_ot_calibration.py' -v
```

Restart the dashboard after compiler changes. Its Download links generate a fresh
self-contained protocol at the chosen water volume. Standalone files default to
100 uL; their top-level `SAMPLE_UL` and `MEDIA_UL` constants can be edited for a
manual check. A manual-only edit does not update the dashboard or experiment.

## Repeatable Simulator Check

The official OT-2 simulator is an optional developer dependency, not required by
the dashboard. A verified environment is Python 3.10 with `opentrons==8.5.1`;
the current Flex-only simulator is not a substitute for OT-2 simulation.
Create an isolated environment rather than installing it into the lab dashboard's
environment:

```bash
python3.10 -m venv .venv-ot2-sim
.venv-ot2-sim/bin/python -m pip install opentrons==8.5.1 "setuptools<81"
HTDA_SIMULATE_OT2=1 .venv-ot2-sim/bin/python -m unittest discover -s web_ui -p 'test_ot_calibration.py' -v
```

On Windows use `py -3.10 -m venv .venv-ot2-sim`, then
`.venv-ot2-sim\Scripts\python.exe -m pip install opentrons==8.5.1 "setuptools<81"`.
In PowerShell set `$env:HTDA_SIMULATE_OT2 = "1"` and run the same unittest
command using `.venv-ot2-sim\Scripts\python.exe`.

The simulator checks all standalone tests plus experiment and setup protocols
for one sample and 24 samples (two plates) with and without tip reuse. Unit tests
also pin the official plate asset, check protocol-bank parity, and verify launch
safeguards.
Simulation does not prove collision clearance, calibration offsets, attachment
grip strength, tip seating, or delivered-volume accuracy.

## Hardware Acceptance: Operator Required

No physical OT-2 acceptance checks have been completed by this software change.
Do not mark these complete based on simulator output. An operator must:

- [ ] Confirm actual plate catalogue number, deck layout, mounted pipettes, and attachment geometry.
- [ ] Complete applicable Opentrons App robot, pipette, tip-length, and labware checks.
- [ ] Run tip pickup/return and inspect seating, retention, and release.
- [ ] Run attachment pickup/return and inspect seating, retention, and release.
- [ ] Run lid removal/replacement and inspect clearance, grip, parking, and final seating.
- [ ] Run sample/dispense with water and measure delivered volume against the lab's approved tolerance.
- [ ] Run media refill with water and verify the destination and delivered volume.
- [ ] Run one complete single-channel cycle and inspect all resulting positions.
- [ ] Record date, operator, robot identity, labware identity, settings/offsets, measured results, and pass/fail decisions.
- [ ] Accept calibration and reconfirm the experiment deck only after the applicable checks pass.