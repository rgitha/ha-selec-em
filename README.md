# Selec energy meters for Home Assistant

A custom integration for Selec Modbus energy meters, set up from the UI. It
uses Home Assistant's shared Modbus connections, so any number of meters on
any number of buses can be added, and meters on one bus share one connection.

| Model | Description |
|---|---|
| EM4M-3P-C-100A | Three-phase, dual source (grid and DG) |
| EM2M-1P-C-100A | Single-phase |

Requires Home Assistant 2026.12 or later.

## Use cases

- **Grid and generator (DG) energy, apart.** An EM4M on a dual source supply
  tells grid from DG by its DG sensing input, so the Energy dashboard can show
  grid use and generator use as separate sources, with DG power and a DG
  running sensor alongside.
- **Sub-metering.** EM2Ms on individual circuits, floors or tenants, each with
  its own energy and power, on one shared serial line.
- **Bills that match the utility's.** A meter reading day gives this-cycle and
  last-cycle energy that line up with the electricity bill.
- **Alerts.** Generator starting, power above a limit, voltage or frequency
  out of range, or a meter that stops answering.
- **Custom reads.** The read sequence action reads any register on the line
  from a script, for a value the integration has no entity for.

## Installation

### HACS

1. In HACS, open the menu and choose **Custom repositories**.
2. Add `https://github.com/rgitha/ha-selec-em` as an **Integration**.
3. Install **Selec energy meters** and restart Home Assistant.

### Manual

Copy `custom_components/selec_em` into your Home Assistant `config/custom_components`
folder and restart.

## Adding a meter

**Settings → Devices & services → Add integration → Selec energy meters.**

1. **Bus.** Pick a bus another Selec meter is already on, or set up a new one:
   - **Serial adapter (RS485):** port, baud rate, parity and stop bits. Prefer a
     `/dev/serial/by-id/...` path, which stays the same across reboots.
   - **Gateway forwarding RTU over TCP:** host and port of a serial-to-Ethernet
     gateway.
   - **Modbus TCP converter:** host and port of a converter that speaks Modbus TCP.
2. **Meter.** Model and unit ID (the meter's Modbus address). The meter is read
   once before it is added, which catches a wrong model or unit ID.
3. **Polling** (collapsed): how often the live and energy readings are read.
4. **Billing cycle** (collapsed, optional): the meter reading day.

A port carries one set of line settings. Adding a meter with other settings on
a port Selec meters already use changes them for those meters too, after a
confirmation step. The EM2M takes only 9600 or 19200 baud, so a serial port
with an EM2M on it is held to those.

### Sharing a port with other integrations

Home Assistant keeps one connection per port and queues requests on it, so
this integration shares a port with any other integration built on Home
Assistant's shared Modbus connections, as long as all use the same line
settings.

Each meter keeps the line quiet before and after its requests, like a YAML
hub's `message_wait_milliseconds`: 200 ms for an EM2M, 100 ms for the EM4M.
An EM2M misses a request that comes within about 30 ms of its own reply, and
right after an EM2M's reply other meters now and then miss one too; with
200 ms that dropped to about one request in 80 in testing. Other devices on
the port are not slowed by it, except right after an EM2M.

The meters also ask for a 2 s reply timeout in place of the 10 s default, so
a request that goes unanswered holds the port for 2 s. If another device on
the port asks for longer, the port keeps that. The 2 s applies from when the
link opens, normally at Home Assistant's start.

A modbus hub in `configuration.yaml` opens a link of its own instead. On a
serial port or an RTU-over-TCP gateway its requests and the meters' would cross
on the line, so adding a meter there is refused, and a meter whose port a YAML
hub takes later gets a repair issue. Remove the hub from YAML, move its devices
to another port, or use a gateway in Modbus TCP mode, which queues its clients
and can serve both.

## Polling

Each meter is read in two groups, each on its own interval:

| Group | What | Choices | Default |
|---|---|---|---|
| Live | Voltage, current, power, power factor, frequency, DG state | 2, 5, 10, 15, 30, 60 s | 10 s |
| Energy | Energy counters, maximum demand | 1, 2, 5, 15, 60 min | 1 min |

Change them under **Configure** on the meter's entry. The change applies at
once, without a restart.

Keeping energy at a minute or more keeps the recorder from storing a new energy
row every few seconds, and halves the bus time each meter takes.

> Home Assistant's guidelines ask integrations to fix their polling interval
> and leave changes to automations. This integration makes the intervals options
> on purpose: the right interval depends on how busy a bus is and how much
> history a user wants to keep.

### At startup

Each meter's entities are created as soon as Home Assistant loads it, without
waiting for the meter: its first live and energy polls then run in the
background, and its entities show unavailable until they land, usually within
a second or two. A meter that does not answer still loads; its entities stay
unavailable and come back on the first poll it answers. The EM4M's serial
number is put on its device page with its first answer.

> Home Assistant's guidelines ask an integration to check that its device
> answers before it finishes loading. This one does not, on purpose: many
> meters share one serial line, and a check of every meter at each start would
> hold Home Assistant's startup behind all of them.

## Billing cycle

Set **Meter reading day** (setup or **Configure**) to the day of the month the
utility reads the meter. Two sensors then show the grid energy for the billing
cycle; DG energy is left out.

| Sensor | Value |
|---|---|
| Grid energy this cycle (EM2M: Energy this cycle) | Energy used since the cycle started. Follows each energy poll. |
| Grid energy last cycle (EM2M: Energy last cycle) | Energy used in the cycle before. Fixed until the next reading day. |

- A cycle starts at midnight, local time, on the reading day. A day past the
  end of a short month (29, 30 or 31) falls on its last day.
- History comes from the recorder's long-term statistics of the energy sensor.
  Their running sum carries on across meter resets and wraps, so a cycle stays
  right when the meter's reading starts again from 0. It survives restarts and
  reaches back as far as that history does.
- Where history does not reach the cycle start, the sensor counts from the
  first reading it has and sets the attribute `partial` to `true`. Last cycle
  is unknown until history reaches its start or the next reading day passes;
  a cycle seen only in part is marked `partial`.
- Changing the reading day reloads the meter, since the sensors come or go.
- The this-cycle sensor has state class `total` with `last_reset` at the cycle
  start, so it can feed statistics.

## Changing the connection

**Reconfigure** in the meter entry's ⋮ menu changes the port, line settings,
gateway or unit ID. The meter's entities and their history stay.

### Changing the baud rate, parity or stop bits

The meters keep their line settings themselves, and Selec has them set on each
meter's front panel (setup menu, default password 1000). This integration does
not write them.

1. Change the setting on the front panel of every meter on the port.
2. **Reconfigure** any one Selec meter on that port with the new settings. A
   confirmation step lists the other Selec meters on the port; they change
   with it.

The meter being reconfigured is read at the new settings first. If it does not
answer, nothing changes. A meter that still uses the old settings is
unavailable until its front panel matches.

Another integration on the same port keeps its own copy of the line settings,
and Home Assistant refuses a port opened with two different sets. Change that
integration's settings through its own flow as well; while it still holds the
port with the old settings, the change here is refused with a message saying
so. Disabling it meanwhile frees the port.

## Entities

### EM4M

Shown by default:

- Voltage L1-N, L2-N, L3-N
- Current L1, L2, L3
- Power L1, L2, L3 and Power (total)
- Power factor average, Frequency
- Grid energy
- Maximum demand
- **DG running**, **Grid power**, **DG power**, DG energy

Hidden (disabled by default, enable as needed): voltage and current averages,
L-L voltages, reactive and apparent power, grid and DG reactive and apparent
energy, maximum demand reactive and apparent, per-phase power factor, import
and export energy.

The meter splits energy by its DG sensing input itself: **Grid energy** (the
sheet's "mains" registers) counts while the DG is off and **DG energy** while
it runs. Power comes as one set of readings, so **Grid power** and **DG power**
split the total power by the DG state: all of it is grid power while the DG is
off, and DG power while it runs. This replaces a template sensor doing the
same.

The DG entities are always created. With **Dual source** off the meter
ignores its DG sensing input, so DG running stays off and DG power and DG
energy stay at 0.

### EM2M

Shown by default: power, voltage, current, power factor, frequency, energy and
maximum demand. Hidden: reactive and apparent power, reactive and apparent
energy, maximum demand reactive and apparent, import and export energy.

### Configuration

Each meter's device page has a **Configuration** section with the settings
below. Every meter has them all; one the meter refuses shows unavailable. They
are read with every energy poll, so a change on the front panel
shows within one energy interval. A change made here is written to the meter
and read back; if the meter refuses it or keeps its old value, Home Assistant
shows an error and the entity keeps the meter's value.

| Entity | Values | EM4M | EM2M |
|---|---|---|---|
| Wiring | 3P4W, 3P3W, 1P2W-P1, 1P2W-P2, 1P2W-P3 (the sheet's "Network selection") | 40004 | |
| Input terminals | Bottom or top (the sheet's "Selection wiring") | 40046 | |
| Dual source | On: the meter tells grid from DG by its DG sensing input | 40011 | |
| Backlight off | Seconds after a key press, 0-7200; 0 keeps it on | 40015 | 40013 |

Demand interval, pulse output, byte order and factory reset are left to the
front panel.

### Energy readings, resets and wraps

Energy sensors show the registers as the meter's display does. Grid, DG and the
EM2M's total energy are net counters, which fall while energy is exported, so
they have state class `total`: a fall is counted as negative energy.

A counter also falls when the meter is reset (from its menu or over Modbus) or
wraps past 99999.99. Such a fall is faster than the meter can measure (85.5 kW
for the EM4M, 27.6 kW for the EM2M), so the integration tells it apart and sets
the sensor's `last_reset`. Statistics and the Energy dashboard then start a new
cycle instead of counting the fall. The last reading is kept across restarts,
so a reset while Home Assistant is down is caught as well.

Each one is logged as a warning, for example:

```text
sensor.selec_em4m_unit_10_grid_energy fell from 99999.12 to 0.42 kWh in 60 s, taken as a wrap past 99999.99; counting on from 0
```

It is taken as a wrap when the reading before was within what the meter can
measure in that time of 99999.99 and the new one is as close to 0; otherwise
as a reset.

The meters' rollover counters are not used: the datasheets leave unclear what
they count and whether a reset clears them.

## Byte order

The EM4M can store its readings ABCD or CDAB (holding register 40070). The
integration reads the setting, so either works. The EM2M is always CDAB.

## Diagnostics

**Download diagnostics** on the meter entry gives the settings and the last
readings, the word order and whether a DG source is wired. Attach it to an issue.

### Debug logging

**Enable debug logging** on the integration's page also logs the traffic on the
line, one line per request on each serial port, under
`custom_components.selec_em.bus`:

```text
/dev/ttyUSB0: unit 10 input 710+1 | quiet: 112 ms | sent: 0A 04 02 C6 00 01 D1 34 | received: 7 B, 0A 04 02 00 2A 9D 2E | reply begin: 19 ms, end: 25 ms | ok
/dev/ttyUSB0: unit 10 input 710+1 | quiet: 104 ms | sent: 0A 04 02 C6 00 01 D1 34 at 08:36:19.090 | received: nothing | timed out after 2.0 s
/dev/ttyUSB0: unit 13 input 0+34 | quiet: 101 ms | sent: 0D 04 00 00 00 22 70 DF at 08:37:19.120 | received: 41 B, 0D 04 44 [...] | reply begin: 18 ms, end: 60 ms | 41 of 73 B, incomplete
/dev/ttyUSB0: unit 12 input 14+14 | quiet: 100 ms | sent: 0C 04 00 0E 00 0E 11 10 | received: 33 B, 0C 04 1C [...] | reply begin: 17 ms, end: 52 ms | CRC failed
```

The quiet time is how long the line was idle before the request; `reply begin`
and `end` are when the reply's first and last bytes came, counted from when the
request went out. A request
with no whole reply is logged when its poll fails, just before the error. A
reply that is fine is shortened to its first three and last two bytes; any
other is shown whole (the last two are cut short here). Bytes that come with
no request out are logged on their own line.

tmodbus logs each piece of traffic a port hands over on its own line, and a USB
adapter hands it over about a byte at a time. While debug logging is on, the
integration takes tmodbus's `tmodbus.raw_traffic` logger over for this, which
covers every integration using tmodbus, and hands it back when debug logging is
turned off. Traffic other than serial or RTU over TCP is passed on unchanged.

### Read sequence

The `selec_em.read_sequence` action reads registers from meters on a port in a
sequence you write, with the waits you choose, and returns each read's values
and what happened on the line: for custom reads from a script, or for timing
the line by hand. See [READ_SEQUENCE.md](READ_SEQUENCE.md).

## Examples

The entity ids below follow a meter named "Selec EM4M unit 10"; use your own.

Notify when the generator starts:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.selec_em4m_unit_10_dg_running
    to: "on"
actions:
  - action: notify.notify
    data:
      message: "The generator is running."
```

Warn once this billing cycle's grid energy passes 300 kWh:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.selec_em4m_unit_10_grid_energy_this_cycle
    above: 300
actions:
  - action: notify.notify
    data:
      message: "Grid energy this cycle is over 300 kWh."
```

Read a register straight from the meter in a script, here the EM4M's DG
sensing input (input register 30710) as a raw value; any register on the line
can be read the same way:

```yaml
sequence:
  - action: selec_em.read_sequence
    data:
      sequence: "10i710+1"
    response_variable: read
  - action: logbook.log
    data:
      name: Selec
      message: "Register 30710 reads {{ read.results[0]['values'][0] }}"
```

## Known limitations

- **Line timing.** An EM2M misses a request that comes within about 30 ms of
  its own reply, and right after an EM2M's reply other meters now and then
  miss one too. The integration keeps 200 ms of quiet around EM2M requests,
  which leaves about one missed request in 80 at fast polling; each costs a
  2 s timeout and that poll's readings. Slower EM2M polling makes it rarer.
- **No discovery.** Modbus meters cannot be found on the line: the port, unit
  id and line settings are entered by hand.
- **Line settings live on the meter.** Baud rate, parity and stop bits are set
  on the meter's front panel; Home Assistant only follows them.
- **Settings covered.** Wiring, input terminals, dual source and backlight off
  can be changed here; demand interval, pulse output, byte order and factory
  reset cannot.
- **One link per port.** A modbus hub in `configuration.yaml` cannot share a
  serial port or transparent gateway with these meters.
- **Read sequence.** It reads only, pauses the Selec meters' polling on the
  port while it runs, and returns raw registers for a script to decode.
- **Register map.** Taken from Selec's datasheets and tested on one
  installation of an EM4M and three EM2Ms.

## Troubleshooting

| Symptom | What to check |
|---|---|
| "The meter is not answering" when adding a meter | The unit id and the baud rate, parity and stop bits match the meter's front panel; A and B are not swapped; the port path is right (prefer `/dev/serial/by-id/...`). |
| A meter's entities go unavailable now and then | One missed request; it recovers on the next poll. If it happens often, turn on debug logging and look at the bus lines just before the error, or poll the EM2Ms less often. |
| All meters on a port unavailable | The adapter or gateway: unplugged, renamed, or taken by another program. |
| Readings far off, such as huge voltages | The wrong model was chosen for the unit id, or another device answers at that unit id. |
| A warning that an energy counter "fell" | The meter was reset or wrapped past 99999.99; the integration has counted on from 0. |
| A repair issue about a YAML modbus hub | A hub in `configuration.yaml` drives the meter's port; remove it or move it to another port. |
| "Another integration uses this port with other line settings" | Another integration has the port open with different line settings; make them match. |

For anything else, turn on debug logging (below), reproduce the problem and
attach the log and the meter's diagnostics to an issue.

## Removing the integration

1. **Settings → Devices & services → Selec energy meters.** For each meter
   entry, open its menu and choose **Delete**. Its device and entities go with
   it; its recorded history stays in the database until purged.
2. If you installed through HACS, remove **Selec energy meters** there;
   otherwise delete `custom_components/selec_em`.
3. Restart Home Assistant.

## Versions

Releases follow semantic versioning; see [CHANGELOG.md](CHANGELOG.md) for what
changed and [RELEASING.md](RELEASING.md) for how a release is made. Beta
versions appear in HACS only with **Show beta versions** turned on for this
integration.

## Development

The device library lives in [selec-em-modbus](https://github.com/rgitha/selec-em-modbus)
and is copied into `custom_components/selec_em/selec_em_modbus` so HACS users need no
extra package. After changing the library, copy it in again:

```bash
scripts/vendor
```

Set up and run the tests:

```bash
scripts/setup
```

```bash
scripts/test
```

`scripts/develop` starts Home Assistant with the integration loaded, using the
configuration in `config/`.

## License

Apache License 2.0; see [LICENSE](LICENSE). The bundled selec-em-modbus library in
`custom_components/selec_em/selec_em_modbus/` is under the GNU LGPL v3.0 or later,
with its licence texts in that folder. Parts of the repository scaffolding come
from integration_blueprint under the MIT License. See [NOTICE](NOTICE).
