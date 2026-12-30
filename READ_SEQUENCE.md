# Read sequence action

`selec_em.read_sequence` reads registers from meters on one port in a sequence
you write, with the waits you choose, and returns each read's register values
and what happened on the line. Use it for custom reads, for example a register
the integration has no entity for or a set of meters read at chosen moments
from a script, without a chain of separate actions; or to time the line by
hand, which is how the meters' quiet time between requests was found.

## Running it

**Developer Tools → Actions → Selec energy meters: Read sequence.**

Only admin users can run it, since it pauses polling on a port and reads any
register there. Scripts and automations can call it too, unless a user who
is not an admin started them.

| Field | |
|---|---|
| Meter | Any Selec meter's device. Its port is the one read, and the unit ids and models of the Selec meters on that port are what `h`, `l` and `e` refer to. Can be left out when all the Selec meters are on one port. |
| Sequence | The requests and gaps, as below |

Press **Perform action**. It runs the sequence once and returns when the last
request is done; the response appears under the button. A script or
automation can call it too, with `response_variable` to keep the response.

```yaml
action: selec_em.read_sequence
data:
  sequence: "(3000-11h-200-10l){20}"
  # meter: the device id of a meter on the port, when meters are on several
```

In YAML mode, **Fill example data** fills in the sequence only, which is
enough when all the Selec meters are on one port.

## What it touches

- **The port:** the chosen meter's port. Nothing on other ports is touched.
- **The devices:** only the unit ids the sequence names. Shorthand reads (`h`,
  `l`, `e`) need a Selec meter on that port with that unit id. Exact reads
  (`i`, `h` with registers) work for any unit id 1 to 247, including devices
  that are not Selec meters.
- **Reads only.** A sequence cannot write to anything.
- **Selec polling:** while it runs, every Selec meter on the port stops
  polling. Polls already under way finish first, and the run waits for them
  (`SEQUENCE run N WAITING`). Polling resumes as soon as the run ends, and the
  meters' entities keep their last values meanwhile.
- **Gaps:** while it runs, the integration's own gap is 0 for the units the
  sequence reads, so only the sequence's gaps apply. When it ends they are back
  to 200 ms for an EM2M, 100 ms for the EM4M and 0 for other units.
- **Timeout:** the port's reply timeout, 2 s unless another device on the port
  asked for longer.
- **Other integrations on the port are not paused.** Their requests can fall
  between the sequence's; they show in the log as bus lines without `SEQUENCE`.
- **One run at a time per port.** Starting another while one runs is refused.
- **Debug logging** for the integration is on while it runs, and set back after.

## Writing a sequence

Steps are separated by `-`. Spaces are allowed.

Limits, checked before anything runs:

| Limit | |
|---|---|
| Length | 1,000 characters |
| Steps | 1,000 a run; every read, every wait and every pass of a repeated group counts |
| One wait | 60,000 ms |
| One repeat count | 1,000 |
| Run time | 10 minutes: all the waits, plus 2 s for each read in case it times out |

A group must hold at least one step. Selec polling on the port stays paused
for the whole run, which is why the run time is capped.

| Step | Meaning |
|---|---|
| `11h` | Unit 11's settings read |
| `10l` | Unit 10's first live read |
| `10e` | Unit 10's first energy read |
| `10i710+1` | Input registers of unit 10: 1 register from 710 |
| `11h13+1` | Holding registers of unit 11: 1 register from 13 |
| `200` | Wait 200 ms after the reply before, or after a timeout |
| `( … ){5}` | The group 5 times. Groups can nest. |

What `h`, `l` and `e` read:

| | EM4M | EM2M |
|---|---|---|
| `h` (settings) | holding 4+12 | holding 13+1 |
| `l` (first live read) | input 0+58 | input 14+14 |
| `e` (first energy read) | input 58+56 | input 0+34 |

Waits:

- A number is a wait in ms, counted from the end of the reply before (or its
  timeout). Numbers in a row add up.
- Two requests with no number between them go out back to back. tmodbus still
  keeps 3.5 characters of quiet, about 4 ms at 9600 baud, so `0` or no number
  comes out as about 4 to 6 ms on the line.
- A number at the start is a wait before the first request; one at the end is
  a wait before the run ends and polling resumes.

Examples:

| Sequence | Tests |
|---|---|
| `(3000-11h-10l){20}` | The EM4M 5 ms after an EM2M's settings reply, 20 times, each from 3 s of quiet |
| `(3000-11h-200-10l){20}` | The same with 200 ms between |
| `(20-11l){40}` | One EM2M asked again 20 ms after its own reply |
| `(25-12l){5}(50-12l){5}(100-12l){5}` | One EM2M at three gaps in one run |
| `(30-11l-30-12l){20}` | Two EM2Ms taking turns 30 ms apart |

## Reading the results

The response has a record per step, in order. A read gives its register
values; a wait gives its length. Each record also has `line`, the same line
the log gets, which tells what happened on the wire.

```yaml
port: serial:/dev/ttyUSB0
sequence: (3000-11h-10l){3}
requests: 6
ok: 5
failed: 1
results:
  - time: "17:00:16.484"
    step: ([3000]-11h-10l){1/3}
    wait_ms: 3000
    line: "17:00:16.484 SEQUENCE run 3: ([3000]-11h-10l){1/3} | wait: 3000 ms"
  - time: "17:00:19.487"
    step: (3000-[11h]-10l){1/3}
    unit: 11
    table: holding
    address: 13
    count: 1
    ok: true
    values: [0]
    line: "17:00:19.487 SEQUENCE run 3: (3000-[11h]-10l){1/3} | unit 11 holding 13+1 | quiet: 3004 ms | sent: 0B 03 00 0D 00 01 15 63 | received: 7 B, 0B 03 02 00 00 20 45 | reply begin: 45 ms, end: 52 ms | ok"
  - time: "17:00:19.540"
    step: (3000-11h-[10l]){1/3}
    unit: 10
    table: input
    address: 0
    count: 58
    ok: true
    values: [17254, 13107, ...]
    line: "17:00:19.540 SEQUENCE run 3: (3000-11h-[10l]){1/3} | unit 10 input 0+58 | quiet: 6 ms | sent: 0A 04 00 00 00 3A 71 62 | received: 121 B, 0A 04 74 … 5E 2F | reply begin: 88 ms, end: 214 ms | ok"
  - ...
  - time: "17:00:22.866"
    step: (3000-11h-[10l]){2/3}
    unit: 10
    table: input
    address: 0
    count: 58
    ok: false
    values: null
    error: "read_input_registers(0, 58): Response timeout after 2.0 seconds"
    line: "17:00:22.866 SEQUENCE run 3: (3000-11h-[10l]){2/3} | unit 10 input 0+58 | quiet: 5 ms | sent: 0A 04 00 00 00 3A 71 62 | received: nothing | timed out after 2.0 s"
```

`values` are the raw 16-bit registers, in order from `address`. A meter's
floats take two registers each, in the meter's word order (the EM2M's are
word-swapped); a script decodes them as it needs.

Each `line` has:

- **When:** the time the request went out, or the wait began.
- **Where it is in the sequence:** the sequence as you typed it, with the
  request or wait in `[brackets]`. Each repeat around it shows its pass: `{2/3}` is
  the second of three.
- **What was asked:** unit, table and registers.
- **Quiet:** how long the line was quiet before the request went out, as
  measured on the line; `NA` when the bus log has not seen the line before,
  as for the first request when debug logging was off. This is the gap that really happened.
- **What was sent and what came back,** in hex. A good reply longer than 16
  bytes is cut to its first three and last two bytes.
- **Timing:** `reply begin` and `end` are when the reply's first and last
  bytes came, counted from the moment the request went out.
- **How it ended:** `ok`; `exception N`; `CRC failed`; `N of M B, incomplete`;
  `no reply frame in it`; or `timed out after 2.0 s` (no reply at all).

In the Home Assistant log, a line written after its request (a timeout) adds
`at` and the time it went out after the sent bytes.

A wait's line only says how long it was; the quiet actually measured on the
line is on the next request's line.

On a link the bus log does not see (Modbus TCP), a line is only the step and
`ok` or the error.

The same lines go to the Home Assistant log (**Settings → System → Logs**, the
full raw log), with these around them; search for `SEQUENCE`:

| Line | Means |
|---|---|
| `SEQUENCE run N WAITING` | Polls already under way are finishing first |
| `SEQUENCE run N START` | The run, its sequence and how many requests it has |
| `SEQUENCE FAIL run N: …` | A request that got no good reply, with the error |
| `SEQUENCE run N END: x ok, y failed` | The run is over and polling resumes |

Bytes that arrive with no request out are logged on a line of their own,
named by the port.
