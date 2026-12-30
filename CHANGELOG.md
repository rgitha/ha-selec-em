# Changelog

All notable changes to this integration. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html); see
[RELEASING.md](RELEASING.md) for what counts as a major, minor or patch change.

## [Unreleased]

## [0.2.2] - 2026-12-30

### Changed

- The README's installation steps lead with the Marketplace, where the
  integration is now listed.
- The README shows what each supported meter looks like.

## [0.2.1] - 2026-12-30

### Fixed

- The `selec_em.read_sequence` action checks a sequence's size before
  expanding it: every read, wait and pass of a repeated group counts toward a
  limit of 1,000 steps, and empty groups are refused. A crafted sequence could
  otherwise freeze Home Assistant and run it out of memory.
- Its waits are capped at 60 s each, repeat counts at 1,000, and a run at 10
  minutes, its waits plus 2 s for each read in case it times out, since
  polling on the port stays paused while it runs.

### Changed

- The action can only be run by admin users; scripts and automations can
  still call it unless a user who is not an admin started them.

## [0.2.0] - 2026-12-16

### Added

- README sections on use cases, examples, known limitations,
  troubleshooting and removal, and a `quality_scale.yaml` recording where the
  integration stands on Home Assistant's quality scale.

### Changed

- The `selec_em.test_pattern` action is now `selec_em.read_sequence`, and its
  `pattern` field is `sequence`: it is meant for custom reads as well as for
  timing the line. Scripts that call it need the new names.
- Each step in its response is now a record: a read gives its unit, table,
  address, count, register `values` (or its `error`) and the log `line`; a
  wait gives its length. Log lines start with `SEQUENCE` in place of
  `PATTERN`.

## [0.1.0] - 2026-12-13

### Added

- Selec EM4M-3P-C-100A (three-phase, grid and DG) and EM2M-1P-C-100A
  (single-phase) meters over a serial adapter, an RTU-over-TCP gateway or a
  Modbus TCP converter, on Home Assistant's shared Modbus connections.
- Many meters on many buses; a new meter can join a bus already in use.
- Live and energy readings polled on their own intervals, set at setup and
  under Configure.
- Net energy counters with state class `total`; a meter reset or a wrap past
  99999.99 is told from export by its size, sets `last_reset` and is logged as
  a warning.
- DG running binary sensor and Grid power and DG power sensors, created on
  every EM4M whatever its dual source setting.
- Configuration entities, read with each energy poll and read back after a
  write: Wiring, Input terminals and Dual source on the EM4M, Backlight off on
  both models.
- New line settings for a port apply to every Selec meter on it, after a
  confirmation step, so a baud rate change is one Reconfigure. A baud rate an
  EM2M does not take (it takes 9600 or 19200) is refused.
- Reactive, apparent and average readings hidden by default.
- Optional meter reading day with this-cycle and last-cycle sensors for grid
  energy, taken from recorder statistics and kept right across meter resets.
- Reconfigure flow for the connection and unit ID.
- A port a YAML modbus hub uses is refused when adding or reconfiguring a
  meter, and a repair issue flags a hub that takes a meter's port later.
- A quiet gap on the line around each meter's requests, like a YAML hub's
  `message_wait_milliseconds`: 200 ms for an EM2M, 100 ms for the EM4M, so a
  meter does not miss a request that follows a reply too closely.
- A 2 s reply timeout in place of the 10 s default.
- A `selec_em.test_pattern` action for timing the line by hand.
- Meters load without waiting for their first polls, which run in the
  background; every configuration entity is created for its model.
- Diagnostics.
- With debug logging on, one line per request on a serial line: what was sent,
  what came back and when, and whether the reply was whole, in place of
  tmodbus's line per received byte.
