# Observing legacy VAV input and timer behavior

When a template uses elapsed time or an input's service status, qualify the
behavior on the controller before connecting that template to a heating output.
A timer can report its current remaining time in response to a read. Read a
separate downstream block to establish that changes propagate through the
controller application under its own power. Johnson Controls describes the
timer update interval and the event-driven behavior of Last Value in its
[Timer](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/15.0/Logic/Timing/Timer)
and [Last Value](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/15.0/Logic/Timing/Last-Value-Float)
references.

In the native application API, capture the selected station and pass the capture
ID and its `snapshot_evidence_sha256` to `inline-monitor/review`, together with the
same route, Device, operation ID and first free instance. The review checks
the manufacturer, exact model and firmware, source graph, saved settings,
recoverable original application, live I/O quality, command priorities and
the availability of each proposed object. The current profile covers native
62/62 applications on MS-VMA1630-0 and FX-PCV1630-0 firmware 6.2.0.1054 with
an integral damper and either a proportional heat output or an external floating
valve. For a floating valve, review and apply both read the numbered opening and
closing terminals, their order in the device type, the full stroke time and the
command priorities. These values must match the selected controller's capture.
The floating valve and integral damper keep their existing control connections.

For firmware 6.2.2.6 on either model, start with the basic seven-block clock and input
monitor on a proportional inline application. Leave the sample register off.
The review verifies the original capture and live terminal assignments before
offering a download. After restart, inspect the downstream clock and the
original valve and damper control, then restore the retained application.
Review and apply both check the exposed commandable root inputs. A program
restart can clear a scheduled command even when the displayed value matches
its fallback. Coordinate release and reissue with the supervisory owner.

### Coordinated clock tests on 6.2.2.6

The basic clock and compact window reviews stop if any exposed commandable input has
an occupied priority. An operator who has verified the source and arranged
reissue can identify the following inputs in the clock review.

| Field | Required state on the controller |
| --- | --- |
| `scheduled_reissue_object` | The exact `OCC-SCHEDULE` input has only priority 15 at state 2, labeled Unoccupied. Its local fallback and present value are both 2. |
| `auto_reissue_object` | The distinct `SYSTEM-MODE` input has only priority 16 at state 6, labeled Auto. Its local fallback and present value are both 6. This option also requires the schedule field. |

On 6.2.0.1054, the grouped parallel fan observation and valve reviews
also accept this pair. Select both inputs in each review when the two
commands are active. Use the existing Unoccupied fallback on the schedule
input. The paired selection does not apply to a separate local occupancy
module or to a standalone clock test. Check both priorities after each
restart, even if the displayed state matches the fallback.

The review binds these selections to the original route, application and
controller. A missing input, additional priority, different mode or changed
fallback stops the transfer. The basic clock leaves all control wires in place.
The application transfer can interrupt control and clear command slots.

After a coordinated monitor transfer, read
`result.diagnostic_execution.network_inputs`. An input marked `present`
retained or regained the expected priority. An input marked `cleared` has
the expected local fallback and an empty array. A different command or
fallback is marked `changed` or `unconfirmed`. Verify the intended command
with its current owner before any reissue. Recheck all controller inputs
against the baseline after restoring the original program as well.
The diagnostic never issues or releases commands. File verification and
clock progression do not establish supervisory recovery.

A confirmed `inline-monitor/apply` uses the one-use review token and digest,
`monitor_confirmed` and `application_transfer_confirmed`. Transfer temporarily
interrupts control. The seven internal blocks add one connection between the
timer and its downstream witness. A fresh capture and a durable intent precede
the transfer. Readback checks the native graph, identity and saved settings.
Use the receipt for readback after a lost reply. The original capture remains
available for a separately reviewed restoration.

Firmware 6.2 archives may store the root's Block Position List and Continuation
List in a separate trailing record. The encoder preserves each existing drawing
row, inserts the new native objects before the trailing record and extends its
tables by one row per added block or wire. It checks both counts again after
serialization. An inconsistent original drawing stops the new graph edit at
review. Receipts from the previous encoder still reproduce their original bytes.

The diagnostic receipt also reports whether its downstream clock advanced,
stayed stationary, or could not be confirmed. Six reads check elapsed time,
countdown direction and rollover, signal reliability and controller identity.
The program and saved-setting verification remains available if the clock stalls,
so the operator can still select and restore the original application.

### Observing a retriggerable timer

Select `sample_register: true` and `pulse_witness: true` in the existing
clock-monitor review to include a five-second retriggerable timer. The
sixty-second countdown supplies rising edges at 48 and 46 seconds remaining.
Under `compilation.sampling_register.retriggerable_timer`, the review lists the
two downstream BACnet objects. Read `active` and `remaining` alongside the
existing `clock_witness` to observe their change through a cycle.

Before the first trigger the pulse should be inactive. At the second rising
edge its remaining time should return to five seconds and the pulse should
stay active beyond the first trigger's expiry. After the second interval it
should become inactive with zero remaining. Record the request and reply
times and the quality of all three observations. The ordinary six-read
receipt checks only the original free-running clock. A reviewer can recover
the original program independently of these observations.
[Johnson Controls timer reference](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/15.0/Logic/Timing/Timer)

Read the witness across a complete timer cycle without polling the timer.
Compare each internal sensor observation with its corresponding physical
property. Record time, input quality and discrepancies. An installed graph, an
advancing clock, valid sensor bindings and observed heating operation are
separate results. This diagnostic preserves the existing control program and
output wiring. It publishes no supervisory points.

### Observing one gated sample

Set `sample_register` to `true` and `register_source` to `supply-airflow` to
sample the selected application's calculated supply flow in CFM. This uses the
existing calculation linked to its local velocity-pressure pickup. The review
records the source object, native reference, output port and units in
`compilation.sampling_register.airflow_source`. The countdown still opens the
gate at 30 seconds and above. During the lower half of the cycle the register
holds the last admitted airflow value. Read the source, its status flags and the
register across the transition. An overridden source limits any conclusion
about actual duct airflow. The program's original damper and valve connections
stay in control throughout the diagnostic.

Set `sample_register` to `true` in a clock-monitor review to add three
internal blocks from the selected application's own primitive definitions.
The comparator selects the countdown at 30 seconds and above. Below 30, the
selector takes the previous sample. The review identifies the comparator,
memory and selected output in `compilation.sampling_register`. The original
seven-block monitor remains the default. Use the internal objects listed in
the review to check at least one complete cycle. Record whether the selected
value tracks the high half, holds through the low half and resumes tracking on
rollover. The six clock reads in the transfer receipt verify timing only.

With the gated register selected, set `activity_input` to `true` to route the
countdown through a native Activity before it reaches the comparator and
selector. The original clock witness still reads directly from the timer.
The review lists the Activity and its Float input and output in
`compilation.register_input_activity`. Compare the downstream register with the
direct witness over both halves of the countdown to check signal propagation
through the Activity. Readback also checks the nested drawing, declared port
types and execution order. Existing receipts replay their recorded layout.

## Isolating timer, sample and startup problems

Use the same backup, review, apply and readback endpoints with the optional
`window_probe` field. Omit it to reproduce the original clock and register
receipts. Window tests require a proportional inline application. The default
two-input calculation supports firmware 6.2.0.1054. The compact sum supports
6.2.0.1054 and 6.2.2.6. Neither can be combined with `sample_register`.

| Selection | Calculation added to the existing controller program | Independent check |
| --- | --- | --- |
| `airflow-edge` | Track airflow during one second and hold the preceding second's final reading. | Compare both tracks with the source through a change in flow. |
| `clock-30` | Feed a known, repeating countdown into 30 addressed registers and a balanced sum. | After a full minute, compare the mean to the last 30 integer phases. |
| `airflow-30` | Feed the captured airflow into the same register bank. | Compare the mean to 30 consecutive, independently timed CFM readings. |

Select `compact_window: true` with `clock-30` or `airflow-30` to use a three-input
layout from the controller's own application. The compiler checks each arithmetic
block and its typed ports. If no compatible layout exists, the review stops.
This version sums the same 30 registers with 14 three-input additions and one
two-input addition. It saves 14 blocks and 42 native records. Existing binary
sum receipts retain their original calculation and record order. Start with
the known countdown before trying to interpret a measured airflow signal.
Firmware 6.2.2.6 requires the compact layout for both windows and does not
offer the separate `airflow-edge` probe.

The clock rolls from 1 to 0 to 59. A reload value of 60 represents phase 0.
Revision 2 uses alternating even and odd tracks. The open track follows
changes in the current second. The other track supplies one stable value
from the completed second. A Last Value clock witness can already equal
the new clock by the time a comparison executes. The sampler no longer
relies on seeing a momentary difference. Existing receipts can still
reconstruct the earlier drawing.

For a stable phase `s` after warm-up, expect a sample of `(s + 1) % 60`
and a mean of `sum((s + i) % 60 for i in range(1, 31)) / 30`. Read the downstream clock
witness before and after the sample and mean. Discard a read spanning two
seconds. Check data quality, rollover and repeated executions within a second.
Include a period with no engineering reads. A stationary pickup cannot prove
sampling of a changing signal. A timing gap invalidates the comparison until
another full fresh interval has been observed.

Each trial reports object identifiers and sizes under
`compilation.window_probe`. The review and final preflight count the pins
and blocks against the live controller allocation and read available object
memory. This fixed test keeps a flat drawing of at most 200 members, 1,800
records and 5,500 root record bytes. It uses at most 85% of the reported
identifier table. These are bounds on the diagnostic supported here. They do
not establish a controller loader limit or guarantee startup.

Check network commands before each interruption. The default window review
refuses active inputs. For a coordinated restart, the optional
`scheduled_reissue_object` must be the exact captured `OCC-SCHEDULE` input
with Unoccupied at priority 15, the same current and fallback value, and no
other active inputs. On firmware 6.2.2.6 the coordinated test can additionally
include the distinct `auto_reissue_object` described above. Arrange to restore
each command with its owner first.

For full window trials and grouped drawings on 6.2.0.1054, a separate
`local_unoccupied_module` option accepts the exact native class 524
identifier when the schedule's relinquish default is state 4, Not Set.
Select it together with `scheduled_reissue_object`. Keep the ordinary
handoff for a schedule that defaults directly to Unoccupied.

The tool checks the wire from the named schedule to that module, the
persisted and live Default Occupancy, and the effective output belonging
to the module. Only a single priority 15 Unoccupied command qualifies.
The override and occupancy sensor must be Not Set, bypass must be
inactive, and the effective output must confirm Unoccupied. The review
and the fresh transfer both require the same evidence. After a diagnostic
restart, a cleared command with Not Set at the input can still show
Unoccupied at the output. It is recorded as cleared and requires an
owner check. Confirm the original command, all other priorities and
the effective state independently after each transfer.

Changing the default or entering the identifier cannot create a schedule.
This diagnostic never writes to the schedule or any priority. Compare all
slots after both installation and restoration, including when the effective
occupancy value appears unchanged.

Use the verified source to restore the original between tests. On a lost reply
or a controller reporting no application, keep the pending receipt and follow
[startup readback](native-application-transfer.md#checking-an-acknowledged-program-after-a-failed-start)
before considering another transfer. The diagnostic does not drive any
previously connected logic or qualify a valve control change. In particular,
its unfilled or stale register bank must never be used as an airflow permissive.

### Checking the running window

After a verified revision 2 monitor transfer, POST to
`inline-monitor/observe` in the native application API. Supply the original
address, router, network and Device, the transfer's `receipt_id`, and a
fresh `operation_id`. The request uses the confirmed source and reads the
running file directly. It sends no point commands or backup or restore
requests. It cannot resolve a pending transfer or authorize a control change.

The returned comparison includes individual readings, request and reply
times and a count of excluded readings. A read crossing a countdown
transition cannot establish a stable sample. A missed second clears the
independent history. Repeated readings in one second check that the completed
sample holds its value. Only the final input reading in each second belongs
in the controller's next sample.

- `matched` requires all 60 clock positions, a rollover, a repeated reading,
  changing samples and input agreement. The countdown trial checks the exact
  value and mean expected at each clock position. The airflow window checks
  a mean only after observing 30 consecutive completed samples. Each full
  window trial requires at least ten mean comparisons.
- `inconclusive` includes insufficient time coverage or an unchanged supply
  reading. Check the source and repeat the read-only observation.
- `mismatch` reports disagreement in the timing, track selection, source,
  sample or mean. Review the raw observations before making any further change.

The check reads the station identity, restore timestamp, operating state and
signal quality. It stops on a changed target, missing signal or unreliable
reply. A successful check covers the diagnostic only. It cannot prove duct
airflow or valve movement.

### Checking identifiers in pairs

On routes that take a long time to confirm hundreds of identifiers, set
`"paired_allocation_reads": true` when reviewing a full `clock-30` or
`airflow-30` monitor or a grouped observation. The default method remains
available when this option is absent. Use the default method for a direct
serial connection.

The service checks two identifiers at a time. It starts the second read
120 milliseconds after the first and waits for the pair before moving on.
Every single identifier requires its own attributed unknown-object response.
An ambiguous reply, an in-use address or a cancelled read cannot count as a
free address. The existing single retry for a lost read applies only to that
identifier. Either the service deadline or the local BACnet client timer
may expire first. For a client abort, the service checks the invoke ID,
dispatch progress and absence of a matching or filtered reply before one
new read. A remote error cannot trigger that retry. No file write or
transfer is retried. If the route cannot handle overlapping transactions, repeat the
review with the default method.

The review records the choice. Applying a reviewed drawing repeats the
complete check on the same route and rechecks capacity, identity and operating
conditions. Neither the review lifetime nor any file-write behavior changes.

### Reading retained samples on a slower route

The default observation uses direct reads. If network delays skip seconds,
select `"method": "registers"` on the same `inline-monitor/observe` request.
This read-only method permits up to 480 requests or seven minutes of sampling,
whichever comes first. It can stop sooner when the evidence is conclusive.
The controller must accept a 480-byte APDU. No timer or trend configuration
is written.

For either full window the service takes the 30 register addresses from the
verified drawing. Beginning with the second request, each read also asks for
the last known register and the next three positions in countdown order.
Each value and its reliability travel in the same reply as the bracketing
clock readings. Only matching brackets shorter than one second contribute
samples. The other readings still constrain the elapsed time. All brackets
must fit a single advancing clock. A gap in polling or a read taking longer
than 2.5 seconds invalidates the run.

The service distinguishes successive uses of each register by elapsed second.
It compares new readings with any existing observation for that same second.
It never interpolates missing flow or repeats an earlier value to fill a gap.
An airflow mean needs 30 individually observed seconds. A full window also
requires all 30 register positions and at least 30 overlapping observations,
alongside the phase, rollover, repeat, changing input and ten-mean checks.
The small track-only monitor has no history registers. On that drawing the
method extends the direct check to cover more clock cycles.

When a later register read fills a gap, the service checks every earlier
settled reading whose 30 samples are now available. A disagreement appears
as `recovered_mean` and makes the observation a mismatch, even when a second
poll in the same second returned a correct average. These extra checks can
reject a result. They add no credit to `compared_means`, which still counts
only distinct seconds with a complete window when the reading arrived.
An incomplete window stays unverified.

The journal rechecks the actual addresses and calculations when it opens the
result. A later incomplete or unsuccessful observation supersedes an earlier
pass. The review for a grouped observation still requires successful returns
to the original application.

### Timing reads between countdown changes

If a read catches the countdown changing before downstream arithmetic has
finished, select `"method": "aligned"` on the monitor or grouped observation.
The service first makes 18 requests for just the two clock readings and
their quality. The two responses may arrive as separate objects or as four
ordered properties on one object. Each needs its own value and quality.
The service uses the request and reply times to estimate the start of
each second. It initially aims 100 milliseconds into the estimated second.
On a slow route a request can consume most of a second. If a reply takes
600 milliseconds or more, the service varies the timing of the remaining
clock reads to estimate when a new countdown value becomes available. It
can move a request earlier to leave time for a second independent reading.
After a cycle it can wait one more second to reach a missing clock position.
These decisions depend only on clocks and timestamps.

Once it observes a pair in the same second, the service aims 270 milliseconds
into the estimated second. Every request leaves at least 150 milliseconds
after the previous response. The same 480-request and seven-minute limits
include alignment. Grouped valve observations use their existing timing.

The service stores the clock brackets in `clock_alignment`. They count
toward elapsed-time checks only. The same register comparison checks all
subsequent responses, including any incorrect sample or mean. If the route
cannot provide a repeated sample or all clock positions, the result remains
inconclusive. An inconsistent clock or an interruption invalidates the
observation. Timing changes cannot establish physical airflow or correct
an error in the controller logic.

### Measuring time on the controller

For a slow or variable route, select `"method": "controller-time"` on the
sampling monitor or the window portion of a grouped observation. This
requires a working BACnet Device Local Time property. The service does
not set the clock. Its wall time can differ from the workstation's.

Each request reads Local Time before and after the two countdown readings
and the intervening signals. The first 18 requests read only the clocks.
The service intersects the possible countdown transition times, using
hundredths of a second from the device. It retains both time witnesses
for every request in `controller_time.bounds` and checks them again when
the observation is used.

If the route often misses a sample near a clock change, add
`"centered_registers": true` to a controller-time observation of
`clock-30`, `airflow-30` or the grouped drawing. After the first signal
read the tool requests four slots relative to the preceding closing
countdown. The default reads that slot and the next three. The centered
option reads the two preceding slots, that slot and the next one. For
example, after slot 0 the centered request reads 2, 1, 0 and 29 in that
order. The number of properties and the time limits stay the same.

On centered reads, the tool uses the last round trips and the controller
clock to target the transition from zero to 59. A busy link can skip that
transition even after all 60 positions have appeared in separate minutes.
The tool still needs two settled reads across one such transition and two
separate reads of a single second. It never infers either from a delay or
from the values in the registers.

The tool records this choice as `controller_time.register_layout` with
value `centered`. Replay checks the exact addresses for every read, including
replies that crossed a clock change. An airflow comparison still needs
30 measured seconds per mean. Reusing a slot after it wraps cannot fill an
earlier gap. Existing observations without the field use the original
layout. The option is unavailable on single-edge probes and on other timing
methods.

On a slow route the centered reader may see every countdown value once
without ever getting two separate replies in the same second. If this
continues for 75 countdown seconds and the recent median round trip is
at least 600 milliseconds, the reader alternates targeted reads with a
short pause of 150 milliseconds. If the reader still lacks a repeat
after 150 countdown seconds, it uses the minimum pause after six of
every seven reads outside the reserved rollover interval. This helps
when alternating pauses always miss the link's quickest reply. The
reader still waits for each reply and uses the same time and request
limits. It returns to its usual timing when it measures a repeat.
The late sampling option retains its own timing. A planned repeat
never counts as evidence.

The device must bracket a read within 100 milliseconds. The service waits
for evidence of at least 150 milliseconds since the latest possible tick
before counting a frame. During this interval a new countdown may be
visible while intermediate blocks still contain the previous result.
The time test uses only clocks. Both included and excluded frames remain
in the report. A clock change during a read still excludes that frame.
Round trips of one second or longer can count when the device proves a
short, settled read. The report gives the number of long round trips and
the maximum span on the device. The host interruption, total time and
request limits still apply.

For a calculation that updates in stages after a countdown change,
add `"late_samples": true` to a centered controller-time observation.
The tool aims later in the second and checks the same raw evidence twice.
The standard check still uses the 150 millisecond threshold. A second
replay uses only frames measured at least 450 milliseconds after the
latest possible tick. Both thresholds are fixed. Each replay must see
all 60 positions, a same-second repeat, a minute rollover and enough
complete mean comparisons. The two replays cannot borrow samples from
one another. Either mismatch blocks the observation.

The report keeps the standard measurements and records their decision
under `standard_status`. Inspect `late_replay` for the second comparison.
The outer `status` covers both. A late match cannot clear an earlier
error. If late readings are too sparse, the result remains inconclusive
even when every standard check passes. This option changes read timing
only. It cannot change the program or establish physical valve behavior.

#### Reviewing slower controller replies

With `controller-time`, one poll can take up to five seconds across the
network. The two controller timestamps still have to bracket the signals
within a tenth of a second. The read and replay use the same timing checks.
An unrecorded pause between requests over 2.5 seconds still fails. A
host-timed poll keeps its 2.5-second limit.

#### Checking a clock value during a scan

For a `clock-30` diagnostic that publishes its average after the countdown,
use `"clock_settling": true`, `"method": "controller-time"` and
`"centered_registers": true`. Leave `late_samples` and `airflow_indication`
off. The normal comparison and the stricter two-pass option remain available.

The `clock-settling/1` report requires all 60 positions, a same-second pair,
a rollover and the full register check using only readings taken at least
450 ms into a controller second. Every average in that set must match
exactly. The report retains the 150 ms comparison under `standard_replay`.
An early reading can still show the exact preceding second’s computed
average. The tool lists it in `early_previous_mean_reads` only when the
entire time estimate is before 450 ms. Such a reading contributes no
coverage to the settled check. Other disagreements remain failures.

The tool records unanswered reads and retries them within the existing
request budget. A disagreement between device time and the countdown can
span up to five seconds across the observation. The tool excludes the
sample that forces a realignment. This check observes a diagnostic clock.
Use the separate airflow and valve checks to assess actual operation.

#### Combining two clock observations

If a slow bus prevents a single run from covering every second, set
`"combine_clock_observations": true` in the grouped observation review.
The service replays only its last two observations of the clock receipt.
Both must be complete, inconclusive `clock-settling/1` runs of the same
application on the same controller, route and restart. An intervening
unfinished attempt blocks the review. Each result must still be within
the 24-hour evidence window. The service never imports a client trace.

Both runs must agree at the standard and settled sample times, with no
early reading of a previous mean. Each must span at least a minute,
check all 30 registers and supply at least 30 mean comparisons and 30
register cross-checks. Together they must cover every settled clock
position. A standard replay must observe an actual rollover, and a
settled replay must observe two readings in one second. The tool never
counts a transition across the gap between observations.

The combined digest binds both original observations in time order.
Neither original result changes. Omitting the option keeps the usual
single-run requirement. Airflow and valve observations always need
their own evidence.

On both the diagnostic and grouped observation paths, controller-time
mode allows four seconds for each standard identity or operating-state
property at the beginning and end of the check. This applies to the
selected Device and the five points in its verified drawing. Indexed
reads, the samples themselves and all other targets retain their usual
limits. The phase label distinguishes a missing final identity reply
from an interruption in the sampling window. If the bounded recovery
described below is unavailable or fails, repeat the read-only check in full.

For a route that occasionally loses a File reply, both read-only observation
endpoints accept `recover_missing_file_reply: true`. By default the first
missing reply stops the check. When enabled, the service may repeat one
unanswered File 3 request at the same offset and size with a fresh invoke
ID.

For a grouped observation, set `max_extra_file_reads` to 2 or 3 together
with `recover_missing_file_reply: true` to allow for separate missing
replies on a slow route. The default is one extra read when enabled.
Both file comparisons draw from the same allowance. Each offset is
eligible only once, even if the reply is missing again during the second
comparison. If a replacement read gets no reply, the observation stops.
The report records the selected higher limit and the individual attempts.

An actual device rejection, a malformed response
or an unexpected matching packet stops verification. The complete program
still has to match the verified transfer receipt.

The observation report includes a `file_read_recovery` list when requested.
An empty list means no extra read was needed. This option applies only to
the program comparison. It never repeats a sample or a file write, and
does not enter backup mode.

A missing timestamp, time reversal or clock disagreement stops the read.
Normal midnight rollover is supported. Coarse clocks can make the result
inconclusive. Choose another method explicitly in that case. Clock coverage,
independent repeat reads, register checks and the mean tolerance are
unchanged. This is read-only evidence and cannot activate outputs.

## Measuring timing and airflow in one observation

For a supported proportional inline or parallel reheat controller, the
alternating-pulse observation can measure timing and airflow together.
It uses the same calculation as the separate diagnostic path. This
workflow takes two transfers instead of six. Each transfer interrupts
controller operation and may clear supervisory commands.

1. Confirm the target, firmware, schedule and existing command priorities.
   Capture the current program and saved settings and verify the recovery
   copy. Review an output-independent draft at
   `inline-sequence/draft/review`. Select `prototype_source=built-in`,
   `purpose=observe`, `layout=ordered-activities`,
   `sampling=alternating-pulses` and `include_identifier_counts=true`.
   For a parallel box select `parallel_fan=true` and verify the independent
   current input. Preserve the measured fan and occupancy history when present.
2. Set `combined_observation=true` on `inline-sequence/grouped/review`.
   Keep the same source, draft digest, sampling method, valve response and
   fan selection. Omit the previous clock, airflow and return receipts.
   Check the proposed identifiers, available capacity and unchanged output
   connections. The sampling plan shows `awaiting-live-measurement`.
3. Confirm the reviewed transfer at `inline-sequence/grouped/apply`,
   including `combined_observation_confirmed=true` with the usual transfer,
   grouped observation and applicable history confirmations. Check that
   the original output logic still controls the valve after restart.
   Verify the file, saved settings, priorities and schedule.
4. Call `inline-sequence/grouped/observe` with the verified receipt,
   `method=controller-time`, `centered_registers=true`,
   `verify_timer_durations=true` and `airflow_indication=true`. For a
   slower routed connection, `routed_valve_reads=true` is available.
   Review timer durations, clock advance, all 30 airflow registers and
   at least 30 decisions and 30 settled proposed valve readings. The
   five-second tolerance and 90% flow agreement checks remain in force.
   A marked false high with a reference below 27 CFM fails the comparison.
   An incomplete observation can be repeated without another transfer.
5. Take a new backup. The separate valve review requires a matched, fresh
   observation from this controller. Check the active drawing against the
   observed one before confirming the valve transfer. Both transfers on
   routed targets pause between acknowledged file blocks. If a reply is
   lost, review the receipt and reconcile before taking further action.
   Check the running command, fan proof where applicable, delivered
   temperature and the final backup. An idle test cannot verify valve
   travel or high-temperature performance.

## Testing a grouped observation

Use the native application API for this separate commissioning step. The
original application continues to drive the equipment after startup.
Transferring the observation interrupts controller operation and can clear
supervisory commands. Preserve the original backup and arrange for the
existing owners to restore any cleared schedule or mode priorities.

The following steps use separate clock and airflow diagnostics.

1. Review, apply and verify a full `clock-30` diagnostic. Call
   `inline-monitor/observe` and inspect the comparison. Return the controller
   to that diagnostic's original capture and verify the return. Repeat these
   steps with `airflow-30` on the same effective program.
2. Capture the original again. Use `inline-sequence/draft/review` with
   `prototype_source=built-in`, `purpose=observe`, `layout=ordered-activities`,
   `sampling=completed-second` and `include_identifier_counts=true`. Inspect the
   drawing, limits, original control connections and proposed identifiers.
   For separate stall timers, set `sampling=guarded-second` on both the local
   draft and the grouped review. Keep that choice for the control draft.
3. POST the target, operation ID, capture ID, snapshot hash, first instance,
   `draft_review_sha256`, `clock_receipt` and `flow_receipt` to
   `inline-sequence/grouped/review`. Include any explicitly coordinated
   schedule and Auto input identifiers. Inspect projected memory use and
   live values before proceeding.
4. POST the one-use token, review hash, a new operation ID and explicit
   `grouped_observation_confirmed` and `application_transfer_confirmed`
   flags to `inline-sequence/grouped/apply`. Check the receipt, running
   application, saved settings and command priorities. Resolve an uncertain
   outcome through readback before any further transfer.

Studio records each attempted observation in its private local database.
A failed or incomplete check leaves the previous result in the history and
prevents it from qualifying a new transfer. Both latest results must match
within 24 hours. Studio independently recomputes the comparisons. This API
does not accept a client-supplied trace. The standard review requires the two
trials and their recoveries to be the most recent four transfers for the target.

### Using alternating pulses

On a supported native backup, open **Program → Native backup defaults**.
In **Draft an inline reheat program**, choose **Alternating pulses** under
**Airflow sampling**. For a local file use `--sampling alternating-pulses`.
Start with **Observe existing controls** and review the original output
connections and both valve settings before any transfer.

Some controllers decrement the active pulse as it starts, then decrement
it again before publishing the next clock phase. Requiring four seconds
remaining at that instant can restart the 30-second wait despite a normal
countdown. This option requires both five-second pulses to be active and
at least three seconds left on the newer one. It uses the same timers,
one-second sample spacing and 30 stored values as **Last reading each second**.
The time taken to detect a frozen clock depends on the order of timer
updates. With the modeled timer behavior the drawing detects a stall
within three seconds. A skipped phase or a sensor fault still invalidates
the window. The controller needs a fresh history before reopening heat.

Use `"sampling": "alternating-pulses"` on the grouped review. Verify
the configured and effective timer durations during readback. The tool
reconstructs the selected method for the subsequent valve review. Selecting
a different method invalidates the local review. The existing options
retain their original thresholds. The airflow decision check below is
independent of this choice.

### Checking the airflow decision

For an airflow observation or a grouped readback, use
`"method": "controller-time"`, `"centered_registers": true` and
`"airflow_indication": true` together. Leave late sampling off. The tool
compares the decision at the initial 30 CFM threshold. Keep the default
comparison to check numerical equality. Earlier evidence replays using
its original method.

Each comparison uses 30 completed samples from the controller. A retained
register may supply a sample that the network missed. A missing sample
leaves the window unscored. Every observed second gets at most one vote.
If either reply disagrees with the independently calculated decision, the
second counts as a disagreement. A reference below 27 CFM paired with
a reported mean of 30 CFM or more fails even once. A negative reading
or contradictory register also fails.

The check requires at least 60 seconds of countdown advance, 30 distinct
direct observations, coverage of all 30 registers, 30 cross-checks, at
least five adjacent pairs with two matching source readings and at least
30 comparable decisions. At least 90% must agree. Inspect the separate
counts below and above the threshold, both directions of disagreement
and numerical differences in `airflow_indication`. Overlapping windows
are related. Their agreement measures this trace, not long-term reliability
or the calibration of the sensor. Recheck the other operating condition
when all readings are on the same side of the threshold.

The centered `airflow_indication` and `clock_settling` checks accept up to
five seconds of disagreement between the controller's local time and the
sampling countdown over the whole run. Live acquisition, register comparison
and saved evidence replay all use that same limit. When the prior estimate
loses alignment, the tool excludes the uncertain read and estimates the
next transition again. Each adjustment counts against the original bounds.

Host and controller timestamps must still agree within the request brackets
and the existing 50 ms tolerance. The ordinary timing checks still require a
common countdown origin. The controller's sampling program, the maximum
100 ms span inside a single reply, the temperature limit and the checks on
each proposed valve value are unchanged.

#### Brief communication outages

With `airflow_indication` enabled, an unanswered airflow or proposed-valve
poll gets up to two new requests, spaced by a quarter second and then a
half second after the missed replies. Each uses a new transaction. The
tool allows at most eight missed polls per trace within the existing
request and time budgets. It records the index and actual start and end
times of each lost poll in `controller_time.missed_polls` or
`missed_control_polls`. A grouped valve review uses the same rule for
the final proposed-output check.

The ordinary 2.5-second pause limit still applies to unexplained gaps.
Recorded misses can account for a gap of up to 15 seconds. The controller
clock must still advance consistently with elapsed host time. The next
poll must be a complete new reading. A missing reply supplies no data,
no vote on airflow and no evidence of sustained demand. A conflicting
register or unsafe valve reading on either side remains a failure.

For the selected identity and operating properties, the indication and
grouped reviews allow two additional reads per timeout, with at most four
extra reads across those identity checks. The report records recovered
timeouts in `missed_identity_reads`. Rejection, cancellation, an unexpected
route or a conflicting identity stops the check. The recovery policy does
not repeat writes or replace the separate File 3 read policy.

A stopped supply fan does not establish zero airflow. Record consistent
flow for review. Consider stack effect, exhaust, leakage and sensor
accuracy. Keep the reported CFM in the calculation. A sensor fault,
test mode or unsafe heat proposal still requires investigation.

#### Recovering a verification read

For a grouped observation or valve connection, the caller can set
`recover_missing_file_reply` to `true` on that Apply request. It defaults
to `false`. This option only affects the first verification backup. The
original backup, review and write procedure stay the same.

After the application and end of restore are acknowledged in that order,
the tool checks readiness and the pending receipt. If one file request
receives no reply, the tool may read the same offset and length once
more with a different transaction ID. Files 11, 12 and 3 share one extra
read. An explicit error or an unexpected reply remains a failure.

Inspect `result.file_read_recovery.attempts` for the file, offset,
transaction IDs and result of the extra read. The tool still checks the
complete application and saved settings. When verification is uncertain,
use the original receipt to check the controller. Avoid a second download.
Confirm valve behavior separately with live measurements.

#### Recovering a preflight read

Grouped observation and proportional valve reviews can check many proposed
identifiers before inspecting the network inputs. If the route misses a
priority, status or device identity reply, the tool can repeat that read at
the same station. This includes the application software version and the
status flags on the relay, current switch and temporary occupancy input.
The reader checks the new reply. Any unhealthy fan flag or changed
identity still stops the transfer. Each review and each final check has
its own retry budget.

The reader waits up to four seconds for selected station metadata. It can
make up to two more attempts for an unanswered read, with pauses of 250
and 500 milliseconds. At most four extra reads are available per preflight.
For typed input and capacity properties the reader also requires evidence
that the original request was dispatched and no reply or rejected candidate
was observed. Existing identifier checks have their own limits.

The live review and transfer intent each record their own recovered reads
in `missed_preflight_reads`, including the phase, object, property and
time. An exhausted read budget identifies the property that could not be
confirmed. Inspect the route and repeat Review. A route mismatch, changed
identity, unexpected priority or invalid reply still stops the check. No
write, restore request, controller command or whole transfer is retried.

### Reviewing a timing change after a verified return

If the first grouped observation used `completed-second` and the controller
has already returned to the exact original, you can review a second observation
with `guarded-second` without reinstalling both diagnostics. Capture the
restored controller again and review a fresh local observation as in step 2.
Include the first grouped transfer ID as `prior_observation_receipt` and its
verified return ID as `prior_return_receipt` in step 3. Supply both IDs along
with the clock and airflow trial IDs.

Studio checks the six consecutive transfers, their order, route, controller,
interface and recorded results. It replays both unexpired window comparisons,
reconstructs the earlier drawing and original return, and checks both readbacks
and the current saved configuration. An intervening operation, changed program,
unresolved transfer or missing backup prevents reuse. A failed valve proposal
from the old observation remains a failed proposal. The new drawing needs its
own live comparison and a separate review before connecting a valve.

The historical comparison allows the flow module's calculated autocalibration
offset to vary. Every new review and its fresh backup must still agree.
The controller must have room for the entire drawing, including each port.
The review rejects projected identifier use above 85% and an increase in
expanded file bytes that equals or exceeds reported free object memory.
These are screening checks. Verify startup and the running calculations
separately on each supported controller. This operation cannot connect a
new heat command to an output.

### Checking the proposed valve before connection

After a verified grouped observation transfer, POST the same target, a new
operation ID and the grouped receipt ID to `inline-sequence/grouped/observe`.
This is a local service operation. Keep the route available throughout the
test. Studio checks the controller identity, operating conditions, restore
time and complete running application before and after the observations.
It reads no addresses supplied by the caller beyond the selected route.

#### Checking the schedule and mode after restart

Set `include_network_inputs` to true in either grouped observation request
(`inline-sequence/grouped/observe` or `inline-sequence/grouped/valve/observe`).
The service reads the exact occupancy and mode objects selected in the
transfer receipt. It checks the controller identity before and after
reading the priority arrays. The original file and restart checks still run.

Read `network_inputs` separately from the valve comparison. A station can
show Unoccupied because that is its local default while the scheduled
command has disappeared. The field value alone cannot prove ownership.

| Result | Operator check |
|---|---|
| `present` | The selected inputs match the coordinated commands and defaults. |
| `owner-check-required` | Inspect the individual rows for a cleared slot or a changed priority, value or owner. Check the current schedule before taking any action. |
| `unconfirmed` | Check the error and repeat the read when the connection is stable. |
| `not-coordinated` | The receipt selected no inputs. No input addresses were inferred. |

The service retains missed property reads under `missed_reads`. It repeats
only unanswered reads within the observation budget. This check cannot
write a command, release an override or change a shared schedule.

#### Checking the timer durations

Add `"verify_timer_durations": true` to the grouped observation request
to check every timing block before and after sampling. Studio reads both
Duration and Effective Duration with their reliability from the controller.
It derives the block addresses from the verified drawing and compares each
reading with the expected number of seconds. A missing, unreliable or
different value stops the observation. A successful result includes the
timer addresses and both sets of readings in `timer_durations`. A later
review reconstructs the addresses and checks the readings again.

Use this check when commissioning **Last reading, stall check**. The
[Timer documentation](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/16.0/Logic/Timing/Timer)
lists five seconds as the minimum configured duration and one second as
the minimum effective duration. Verify that both phase timers report
two seconds on the selected firmware. A match confirms the settings.
It cannot establish how the timer responds to an actual stalled clock.
Earlier observations without `timer_durations` have no such readback.

#### Reviewing the sampled values

The first trace checks the elapsed clock, current and held readings, all
30 sample registers and the independent rolling average. The next trace
checks the history flag, limits, temperature, heat request, permission and
proposed opening at each stable clock position. The actual valve output
remains connected to the original application. Its current command can
differ from the proposal.

Review the counts of low-flow, taper, at-limit and positive-output readings.
A zero count leaves that condition untested. A matched result covers only
the conditions observed. Confirm pressure calibration and airflow separately
with the serving equipment in known states. A calculated flow above the
threshold alone cannot establish mechanical airflow. Repeat the observation
after an interruption or inconclusive result. This operation cannot command
the valve or authorize a transfer.

### Connecting the observed proportional valve

This separate native API operation can change heating. Use the current
controller's working observation. Verify the airflow pickup with the serving
fan running and the damper in known positions. Review the actual output type,
polarity, response and control of the coil. Keep both the pretrial backup
and a fresh backup of the running observation.

1. Review a second local draft from the original grouped source with the same
   starting identifier and settings. Choose `purpose=control`, built-in blocks,
   completed-second sampling, ordered activities and identifier counts. Retain
   the draft's `review_sha256` and the latest matched observation's
   `evidence_sha256`.
2. POST to `inline-sequence/grouped/valve/review` with the same target, a new
   operation ID, the running observation's new `capture_id` and
   `snapshot_sha256`, its `observation_receipt_id`, the `observation_sha256`
   and the `control_draft_sha256`. Identify any coordinated schedule and Auto
   inputs as in the grouped review. Inspect the two existing destinations,
   the additional output port and the fresh response trace. A later grouped
   observation, restart, modified tuning or changed source requires review.
   For a slow routed connection, you can include `"routed_valve_reads": true`
   in this review. The review and the last check before transfer will count
   a reply taking up to five seconds only when both controller ticks match.
   A change of tick excludes that reading. A longer reply fails the check.
   The review reports the longest poll in seconds. At least 30 stable reads,
   35 seconds of controller progress, full airflow history and all output
   checks are still required. Omitting the option preserves the original
   timing rules and receipt format. This setting never retries a write.
3. POST the one-use token, review digest and new operation ID to
   `inline-sequence/grouped/valve/apply` with both `valve_connection_confirmed`
   and `application_transfer_confirmed`. Studio repeats the checks, backs up
   current files, reconstructs the drawing with the current saved data and
   transfers that image. The restart can clear supervisory commands.
4. Check the receipt before taking further action. On an uncertain result,
   use readback and retain the existing receipt. After verified startup,
   compare the new backup, all supervisory priorities and the running inputs.
   Test low flow, recovery, the temperature taper and the actual valve. The
   receipt keeps `runtime_valve_response_verified` false because file integrity
   and an operating controller do not prove actuator movement.

### Choosing the heating valve response

Use **Heating valve response** in the local inline draft to review a
proportional valve on an ordered drawing with built-in blocks. Select
completed seconds, guarded seconds or alternating pulses first. Parallel
drafts use alternating pulses and a separate fan status input.

| Response | Begin limiting below MAX-DA-T | Maximum increase per timer tick | Recovery after a trip |
| --- | ---: | ---: | ---: |
| Standard | 10°F | 5 percentage points | 2°F below the limit |
| Early taper for slow coils | 40°F | 0.125 percentage points | 5°F below the limit |
| Low gain for high-output coils | 125°F | 0.125 percentage points | 5°F below the limit |

The ceiling limits room demand. It does not call for heat on its own.
With a 125°F ceiling, early taper caps the valve at 50% at 105°F, 25% at
115°F and zero at 125°F. A trip blocks heat until discharge falls to
120°F or below. A reduction takes effect without waiting for the opening
ramp. A full increase from closed takes at least 800 timer ticks, so
check room warm-up and capacity as well as the peak discharge temperature.

Low gain allows 0.8 percentage points of opening per degree Fahrenheit
below the ceiling. With a 125°F ceiling, it caps the valve at 52% at
60°F, 16% at 105°F and 8% at 115°F. At 125°F it commands zero and blocks
heat until discharge falls to 120°F or below. The 125°F band stays fixed
when the adjustable ceiling changes. Low gain can reduce available heating
capacity even during a cold start. Check that the occupied space reaches
its setpoint. The coil can continue heating the air after a close command.
Check peak discharge and verify actual shutoff in the field.

Choose the interlock separately from the discharge response. Explicit
`fan-status` uses the current switch. Explicit `fan-command` uses the
effective relay command on supported contact-free zone layouts. Neither
uses primary airflow as a substitute for its required fan input.
`inline-flow` requires a complete airflow average strictly above the
adjustable threshold. Older parallel applications without an explicit
selection can allow primary airflow to permit heat when both fan signals
are off. Verify the actual wire to the valve before classifying a program.

#### Inline equipment with unused fan objects

Some single-duct terminals have a controller drawing that still includes
a fan relay and a current switch. Verify the installed equipment and
heating airflow requirement independently. An unmapped or failed switch,
or a zero runtime count, cannot establish that a box is fanless.

For a confirmed inline installation with a retained release-62
MS-VMA1630-0 proportional fan drawing, use the source layout command
`parallel-reheat-draft` with `--heat-proof inline-unused-fan` for both
drafts. This explicit selection keeps the old relay wiring and input
assignments. The valve requires a full history with average airflow
strictly greater than the adjustable lockout. Neither fan signal can
enable it. Heating demand, sensor quality and the adjustable discharge
temperature limit still govern the valve. Verify the existing application
can establish primary airflow during a call for heat.

For the grouped API, use `parallel_fan=true` to identify the retained
drawing, `heat_proof="inline-unused-fan"`, alternating pulses, combined
observation and the measured unchanged history including temporary
occupancy. The supported transfer is limited to firmware 6.2.0.1054.
A nonzero current-switch count or runtime blocks the transfer.
Review the calculation-only drawing, verify its live trace, then review
the separate connection. Only one existing input wire to HTG-O changes.
Verify saved counters, priorities, the installed drawing, airflow proof
and the valve response after restart. Retain the original capture for
recovery.

For a new installation choose at most one of `--early-taper` and
`--low-gain` for local CLI drafts. In the API set `early_taper: true` or
`low_gain: true` on both retained draft reviews, the grouped observation
review and the grouped valve review. The same response must appear in all
four reviews. A change requires a fresh review and observation. Omitting
both options retains the standard response and its original receipt
format. Both options require supported proportional outputs.

### Changing the response of an installed inline valve

Use this API workflow when an existing grouped proportional inline program
commands the valve closed at the limit but the measured air temperature
continues to climb during a loading cycle. First check the probe, airflow,
actual shutoff and direction of travel. Persistent heat with a closed command
requires a field check. A slower opening curve cannot correct a valve that
will not close.

This operation uses the latest verified standard valve receipt. It keeps the
airflow interlock, heating enable, physical output and adjustable settings
in the drawing throughout the change. The controller restarts during the
transfer. Arrange a suitable operating window and verify who owns the
schedule and mode commands. Keep the complete pre-change capture for recovery.

1. **Edit.** Observe the connected valve. Retain the result's
   `last_restore_time`, `native_sha256` and `receipt_id`. Review a local
   control draft with `early_taper: true` or `low_gain: true` using the original observation's
   source capture, built-in ordered Activities, first instance, sampling
   method and identifier comparison. Capture the currently installed
   application and saved settings separately.
2. **Review.** At `inline-sequence/grouped/valve/review`, use the current
   capture and its snapshot digest. Keep the original observation receipt,
   observation digest, local fallback, routed-read selection and handoff
   objects. Select the same response as in step 1, supply `control_draft_sha256`
   and place the three connected valve observation fields from step 1 in
   `previous_valve`. The review independently reconstructs the installed
   program. Inspect all four constants and three labels in `changed_fields`.
   Added objects and connection changes must both be empty.
3. **Apply.** Use a fresh operation ID and the one-use review token and
   digest at `inline-sequence/grouped/valve/apply`. Confirm
   `application_transfer_confirmed`, `valve_connection_confirmed` and
   `response_change_confirmed` together. A rejected confirmation consumes
   the review. Review and preflight both require zero proposed and actual
   heat commands with discharge below the limit during a healthy observation.
   Restart, program or settings changes require another review.
4. **Verify.** Check the transfer receipt, running file, saved parameters
   and command priorities. Observe using the new receipt. Verify both peak
   discharge and room recovery under demand. Retain a second backup after
   confirming operation. If the transfer is uncertain, reconcile its receipt
   before any other change. Use the reviewed snapshot restore workflow with
   the pre-change capture if recovery is necessary.

This change applies once to an eligible standard inline program. Parallel
programs retain their separate observation and fan proof requirements.

### Checking the running heating valve command

After the grouped **valve connection** has a verified receipt, POST the
controller target, that `receipt_id` and a new `operation_id` to
`inline-sequence/grouped/valve/observe`. An observation-only receipt cannot
be used here. Check the same station, its active program and its command
priorities before using an observation to investigate performance.

During the opening and closing station checks, the tool can repeat an
unanswered property read twice. The two checks share a limit of four
extra reads. This covers properties such as duct temperature units and
reliability. Recovered reads appear in `missed_identity_reads` with the
phase, object, property and time. A changed route, explicit rejection or
invalid response stops the check. File reads and timed command samples
retain their own limits. No command or transfer is repeated.

The response separates three readings in percent.

| Field | Meaning |
| --- | --- |
| `demand` | What the heating loop requests before the final cap. This can drop to zero when protection disables the loop. |
| `proposed_valve` | What the connected limiter sends after airflow and discharge protection |
| `actual_valve` | The heating output object's present value at the controller |

The operator can see a request for full heat while both commands are zero.
For example, when the measured mean is below the lockout setting, examine
`low_flow_with_demand` alongside the command readings. If flow stays above
the setting throughout the run, this run alone cannot confirm low-flow shutoff.

Check `comparison.discharge_observation` even if the command comparison
matches. It reports the peak paired temperature, maximum excess, the
indices above the active limit and how often the command was already
zero on those samples. A high reading across a timer transition is listed
separately. Missing or unpaired readings cannot establish a safe result.
An output reading is a command. Check actuator travel, airflow, the probe
and coil response separately. A reported excursion with zero command
needs investigation before extending the rollout.

Set `include_permission_inputs` to true to see why the heating loop stopped.
The service resolves the original `HTG-EN` and the airflow and temperature
proofs in this controller's connected application. Check `heat_enable`,
`flow_proof` and `temperature_proof` alongside `permit` in each sample.
The `permissions` summary separates disabled heating, single lockouts and
both protections blocking heat together. A single lockout counts only
with heating enabled, a filled history, the other proof present and both
commands settled at zero. Temperature lockout counts require the measured
temperature to reach the limit. Conflicting permission logic fails the
comparison. A zero count means the recording did not demonstrate that cause.

The zero-based sample numbers in `permissions.air_lockout_indices`
explain each settled `flow_lockout` reading. On an inline box,
`primary_flow_below_threshold` marks low average primary flow. A parallel
box uses that reason when both the fan command and current contact are off.
A fan request without current is `fan_current_missing`, even with enough
primary airflow. Current with no request is `fan_current_unexpected`.
`fan_conversion_mismatch` identifies a conflict between a point and its
converted signal. Check the source and the failed comparison before
drawing conclusions about the fan.

These lists exclude a disabled heating input, an incomplete history, a
second blocking condition, a changing timer and a valve command still
settling. The loop demand can itself fall to zero when the heating
permission drops. Use the original heat enable and the recorded proofs to
check which condition blocked heating. Verify actual motor and valve
operation separately.

The check verifies the program file, identity and restart time at both ends
of the observation. It records missed replies and starts a new settling
interval after a communication gap. A steady limiter output gets two seconds
to reach the output object. A difference above 0.1 percentage point after
settling is reported with the row index. A match requires the existing
protection checks, a filled history and at least 30 settled readings.
For a connected output, a response taking up to five seconds can count when
the controller reports the same countdown on both sides of the signals.
The countdown must still advance consistently across the recording. A
changed tick is excluded and a longer poll is an interruption. This timing
allowance applies only to read-only observations after connection. It leaves
the original pre-transfer review and controller timing unchanged.
Changing and settling readings stay in the record. This read-only request
neither commands the valve nor modifies the transfer receipt. A matching
output value cannot establish valve travel, hot water flow or heat delivery.

#### Checking an adjusted airflow threshold or discharge limit

The connected valve observation expects 30 CFM and 125°F by default.
When the operator has deliberately adjusted either value, include both
expected settings in that same read-only request. For example, add this
field alongside the receipt and target to check a 40 CFM lockout and a
120°F discharge ceiling.

```json
{
  "expected_settings": {
    "lockout_cfm": 40,
    "max_da_t_f": 120
  }
}
```

Use the reviewed operating values. The observer takes no settings from
the first sample. Both values must be positive, finite BACnet REALs.
The response records the pair at controller precision in
`comparison.expected_settings`. Readings must match it exactly.
A changed setting, including one observed over a timer transition, is
reported as `tuning_changed`. The compiled response curve, recovery margin,
fan proof, history window, command settling and observation length checks
remain in effect. A short recording can remain inconclusive.

This field cannot write an adjustment, release an override or authorize a
transfer. Proposal checks and transfer reviews retain their original
requirements. Verify the running setpoints independently before interpreting
a command comparison.

### Allowing for long serial preflight checks

For a large grouped observation, the caller may request
`extended_preflight: true` during review. The reviewed drawing must add at
least 1,000 records and keep all original output connections. The review
returns two time limits.

- Submit the one-use confirmation before `expires_at`, as usual. An expired
  approval cannot start an operation.
- The service must finish its in-progress checks before
  `preflight_expires_at`, ten minutes after the submission deadline.

The extra time is for a fresh backup, identity, allocation, network input
and output checks on the same connection. The service still checks the
credentials and interface immediately before dispatch. The option neither
reissues a write nor extends a valve connection, restore or other change.
Omitting it keeps the single deadline for submission and preflight.

## Reviewing the inline reheat sequence offline

The full reheat program is an engineering draft for matching 6.2 applications.
During commissioning, one version's elapsed clock advanced while its sample
count stayed at zero. A subsequent version received a complete transfer
acknowledgement and the controller restarted with no application. Operators
recovered the original from its verified pre-transfer backup. The older flat
sequence's transfer and valve activation remain disabled. The grouped procedure
above uses a different drawing and requires two independent sampling trials.
Existing diagnostic receipts can still be reconstructed, read back and used
for recovery.

If a legacy observation receipt is pending after the controller acknowledges
the transfer and reports no application, submit its `receipt_id` and a fresh
`operation_id` to the native application API's `/readback` endpoint. On the
matching model, firmware and route, BMS Tool compares each byte of the
acknowledged image with the controller archive and checks the controller
identity and last restore time again. A full match returns
`image_present_application_not_running`, the number of bytes compared and
the verified original capture and export digests. The existing
`/application-restore/source` and `/application-restore/export` endpoints
can use that capture to verify and save the original locally. Readback leaves the
receipt pending. A missing acknowledgement, a changed identity or an
incomplete match leaves the startup diagnosis unconfirmed.

Open the local draft with `inline-sequence/observe/review`. Supply the target's
retained capture and a verified primitive-library capture from the same model
and firmware, including their snapshot digests. The response contains the
proposed graph, its two point definitions, file size, expanded size, native
record count and root member count. It works with the field interface
disconnected. It returns `can_apply: false` and issues no transfer token.

| Proposed tuning point | Default | Intended control action |
| --- | --- | --- |
| VLV-LOCKOUT-CFM | 30 CFM | Heat requires a complete 30-second window of measured airflow at or above the threshold. |
| MAX-DA-T | 125°F | The standard curve limits the opening over the last 10°F and resets after a 2°F recovery. Early taper uses 40°F and low gain uses 125°F. Both reset after a 5°F recovery. |

When the existing zone setpoint includes a description, it stays with the
original setpoint. The new adjustments use their own point names as their
descriptions. A description must be a single text value. The tool stops if
the source includes an unknown field or a different description type.

The draft takes one corroborated airflow sample per elapsed second. Thirty
registers hold the rolling history. Two timers with different periods check
that the clock advances in order, including across a missed minute. Invalid
airflow data or timing restarts airflow proof. An invalid discharge reading
also inhibits heat. The standard response can reopen by up to five percentage points per
second. Independent simulation exercises these connections and the discharge
limit.

The 62/62 draft uses a zero-differential Float Equal comparison for each
clock second. It groups additions and Boolean reductions when a matching
native block in the source or library demonstrates that input layout.
Both use the normal release 6.2 primitive types. [Johnson Controls comparison blocks](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/15.0/Logic/Compare)

For a 62/62 inline application with an external floating heating valve, the
offline review reads its two binary output assignments and configured actuator
stroke time. The assignments must agree with the captured terminal label, and
the command must use percent units. The review reports the terminals in their
stored order. The observation draft preserves the valve and damper records,
their travel settings and the existing control connections.

Qualification of the complete reheat application requires a matching off-equipment controller or
firmware simulator. Verify startup, the complete sample window with changing
inputs, input loss, timing gaps, adjustable limits, valve action and recovery
of the original application. Object count and compressed archive size alone
cannot establish that an application will execute. Johnson Controls describes
separate BACnet and controller object limits and recommends simulation above
85% of system capacity. [System Capacity Indicator](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/16.0.1/User-Interface/User-Interface-Concepts/Status-Bar/System-Capacity-Indicator)

### Reviewing a grouped inline reheat program

In **Program → Native backup defaults**, select the retained controller backup and choose **Inspect retained native backup**. Supported inline valve programs show **Draft an inline reheat program**. Choose **BMS Tool built-in blocks** to prepare a drawing from the selected backup alone on MS-VMA1630-0 and FX-PCV1630-0 firmware 6.2.0.1054 or 6.2.2.6 using native format 62/62. BMS Tool takes suitable blocks from the target first and supplies missing blocks from its versioned library. You can also select a verified archive from the same model, firmware and vendor.

Choose **Observe existing controls** to keep the captured valve connections, or **Control the heating valve** to connect the protected valve command in the local copy. The exposed settings start at 30 CFM for the 30-second airflow window and 125 °F for the discharge limit. The compiler preserves the captured valve output type and its physical bindings.

**Grouped Activities** keeps the two adjustable settings on the root drawing and puts the calculation and sample registers in subdrawings. Review shows the root size, record count and number of signal connections traced through the typed ports. **Single root drawing** uses the existing flat layout. Changing the source, purpose, layout or first instance requires a new review.

When the capture has a root position table, Studio places the new settings and activities in separate grid slots with clearance around the original blocks. Existing coordinates and display flags are preserved. Choose **Grouped Activities (previous layout)** to reproduce a file reviewed with the earlier placement.

For a controller capture that offers **Airflow sampling**, **One sample per clock change** records the measured flow when the one-second countdown changes. Other input updates during the same second retain that sample. Two alternating retriggerable timers track how recently the clock moved. An expired timer, an out-of-order clock or a bad airflow measurement restarts the 30-second proof period. If a long interruption ends at the same countdown value, the first fresh sample arrives on the following clock change. The discharge limit and the low-flow threshold remain adjustable in both drawings. [Johnson Controls timer behavior](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/13.1/Logic/Timing/Timer)

**Last reading each second** records airflow on two alternating tracks. During
each second one track follows the input and the other holds the previous
second’s final reading. The mean uses the 30 most recent completed seconds.
This method does not need the previous-execution block to retain an earlier
countdown value. On controllers where both clock values already agree when the
drawing runs, a clock-change comparison can leave the sample unchanged.

**Last reading, stall check** uses the same 30 completed seconds. On some
controllers a five-second pulse shows four on its first tick, then three
before the next sample arrives. A drawing that requires four on every
execution can restart its warm-up even while the clock advances correctly.
This option accepts the intermediate count of three and adds two on-delay
timers. Each watches one of the alternating clock phases. If either phase
holds for two seconds, the program clears the airflow proof. The controller
must still see consecutive clock positions, both running pulses and a valid
flow signal for a full window. A fault restarts the wait.

Inspect the extra timers and object allocation before transfer. The grouped
review binds this choice to the local drawing. A later valve review uses
the sampling method from the installed observation receipt. Prior receipts
without a sampling field retain their original drawing.

In a local draft, choose **Observe existing controls** first. Check both tracks,
the completed sample and the mean through a minute rollover before considering
valve control. A matching file and a changing countdown alone cannot establish
that a particular controller runs the sampling logic.

To reproduce a previously reviewed file, select its original sampling method
and layout. Changing either requires a new review. The CLI accepts
`--sampling guarded-second`, `--sampling completed-second` and
`--sampling clock-edge`. Omitting the option
selects paired clocks.

Choose **Review local program**, then **Save reviewed program file** to save a native MOI. This workflow needs no network connection. The local comparison covers graph connectivity, order, port assignments and original records. Controller startup, I/O behavior and interlock response require separate field qualification.

Open **Object identifiers in the program files** to compare the original capture and the reviewed image. Each distinct, explicitly typed BACnet Object Identifier counts once. The comparison shows additions, removals, repeated declarations and records without a typed identifier. Both files can be examined offline. The controller supplies its own table usage and operating status during commissioning.

The command line accepts a native application, its static and dynamic parameter files and the matching logic-block archive.

```sh
bms-tool inline-reheat-draft --application program.bin --static static.bin \
  --dynamic saved.bin --prototype library.bin --first-instance 3000000 \
  --purpose control --layout ordered-activities
```

Use `--built-in-blocks` in place of `--prototype library.bin` to build with the bundled definitions. Repeat the command with the returned `--review-sha256` and a new `--output` filename to save the exact reviewed copy. The review identifies the library version and fingerprint. A change of source requires a new review. The command checks the native model and format in the supplied files. The capture-based interface additionally verifies the recorded firmware and vendor. Controller restart and operational qualification are separate commissioning steps.

For new grouped reviews, Studio writes each generated Activity before its ports and blocks and keeps its descendants together. It checks every record against the reviewed content after reopening the file. The original records retain their relative order and the root drawing footer stays at the end. The record-order check covers file structure. A restart and live sequence readback on the target firmware establish controller operation.

New CLI reviews use `--layout ordered-activities` by default. Previously reviewed files can still be reproduced with `--layout activities` or `--layout positioned-activities`. Exporting an older sealed CLI review that omitted the layout also reproduces its original file.

## Reviewing a saved fan and valve drawing

In **Program**, select a retained native backup and choose **Inspect retained
native backup**. Expand **Draft a parallel fan-powered reheat program**. The
source of the assignments is the saved application and its two parameter
files. No interface is required. Check the fan output, current input, duct
probe and hot-water valve against the intended box. Verify the switch in
the field under both start and stop conditions.

The tool traces the fan wiring before offering the draft. The detected
path determines which existing decision the draft uses.

| Fan control | Decision checked against the local current switch |
| --- | --- |
| Relay | The command feeding the relay |
| Variable speed | The present request, preceding drive request and speed output |
| Zone state | The final decision from the saved state table |
| Follower | The incoming fan request, with all four saved master links checked |

For a follower, review the device and point references under **Saved master
references**. Check the real source device and delivery of current values
separately. An ambiguous reference, missing proof or unrecognized path
cannot qualify a local control drawing.

Start with **Observe existing controls** to leave the valve wiring in place.
For **Control the heating valve**, the review also reconstructs the
observation version and compares their connections. Only the heating valve
may change its source. The parallel sequence requires current proof when
the fan is requested, even if primary flow is adequate. When both fan
signals are off, sufficient primary flow can permit heat. Either design
reduces permitted heat near the discharge ceiling.

Choose **Review local program**. Check the actual object numbers and defaults
under **Draft adjustments**. Supervisory mapping is a separate task.
**Save reviewed program file** rechecks the original capture, fan wiring
and settings before exporting the local copy. Changing the purpose,
response, first instance or selected backup requires a new review.

The local review and export requests use `parallel_fan: true`, the saved
`parallel_archive.binding_sha256` as `parallel_archive_sha256`, built-in
blocks, ordered Activities and alternating pulses. The binding is specific
to the selected archive and route. It gives no authority to transfer the
file. Existing relay transfer requests continue to use their original
receipt format. No live procedure is added for the other fan profiles.

### Checking the effective fan output

Under **Fan command check**, select **Also check the effective output** if
another command can take priority over the automatic request. The draft
reads the original fan output's Present Value after priority resolution.
An active output still needs a separate current switch. The output value
alone cannot establish that the fan ran.

| Automatic request | Effective output | Current switch | Fan condition for heat |
| --- | --- | --- | --- |
| On | On | On | Satisfied, even at low primary airflow |
| Off | Off | Off | Requires adequate average primary airflow |
| Any disagreement | Any | Any | Block heat |
| Invalid or unreliable signal | Any | Any | Block heat |

For a drive, a positive speed is on. The valid output range is 0 to 100%.
The existing drive checks still apply. The controller must also have
valid sample history, a valid discharge temperature and heating demand.
The discharge limit still reduces the valve command as temperature rises.

The default **Automatic request and current** keeps the original drawing.
For example, with the automatic request and contact both off and adequate
primary flow, that drawing cannot detect a separate command holding the
fan on. The additional check blocks this case. A change to either option
requires a new review before saving.

For local files, add `--check-fan-output` to `parallel-reheat-draft` for
both review and export. With a retained backup, send
`check_fan_output: true` with the verified archive binding. The report identifies
the output, property 85 and the new reader. The comparison verifies the
valve connection and preserves fan wiring. These are local drawing checks.
Before field use, verify the reader on the target release, priority changes
in both directions, switch polarity, loss of proof, restart and valve closure.
Existing live transfer procedures do not accept this extra option.

## Inspecting parallel fan inputs before a draft

Use the three files from one controller capture. This check runs locally and
requires no object allocator. Choose the same fan profile you intend to review.

```sh
bms-tool parallel-reheat-draft --inspect-inputs --zone-state \
  --application file-3.bin --static file-11.bin --dynamic file-12.bin
```

Omit `--zone-state` for a discrete relay. For other programs, select
`--variable-speed` or `--master-instance` with the expected master device
number. The controller name, instance, model, file hashes and application
format identify the source of the result. The format numbers come from the
application. They do not identify a firmware revision.

- Check `local_inputs` for the duct sensor and the actual SF-S terminal.
  The integral pressure pickup and network room sensor have separate entries.
  A terminal in `unassigned_in_capture` may still have a wire connected.
- A named binary input is only a candidate. `fan_path_matches` means the
  selected drawing passed the existing fan topology checks, including the
  local source used by the status block. Check `limitations` when the
  selected path could not be verified. The full draft still requires its
  own review.
- Confirm the current switch in the field at a fan start and a stop.
  Check its state labels and polarity against the actual circuit. A null
  polarity means no explicit value was saved. A relay command or an
  operator display of fan demand cannot prove motor operation.
- For format 60/60, this command checks the FX floating zone-state fan path
  when selected, and otherwise reports the terminal inventory.
  It also shows supported historical box flow results, when present, under
  `historical_box_flow_results`. These readings have no live timestamp and
  cannot establish current airflow. The original three files remain the
  source of the stored results.

Inspection creates no program copy, export approval or controller session.
It cannot be combined with an allocator, purpose, response option or output
path. It does not qualify a transfer or establish retention of flow history
across a restart.

## Select the coil interlock explicitly

Match the selection to the installed relay, sensor and valve wiring. Use
`--heat-proof` when reviewing a new interlock. Omitting the option keeps the
earlier sequence available for existing drawings and reproducible recovery.

| Application | Selection | Condition required before heat |
|---|---|---|
| Parallel with a wired fan current switch | `fan-status` | The independent current input is healthy, in service and ON. Primary airflow cannot substitute for fan proof. |
| Parallel without a current switch | `fan-command` | The binary relay's effective present value is healthy, in service and ON. The reader sees the winning command after priority arbitration. Motor operation remains unverified. |
| Inline without a fan | `inline-flow` | The complete running mean of the last 30 airflow samples exceeds the exposed lockout setting. At the default of 30 CFM, exactly 30 keeps the valve closed. |

An installed contact that fails or reads OFF cannot switch to command-only
operation. If a current switch is stuck ON, a status-only gate can still
permit heat when the relay is commanded OFF. Compare both values in the
field. Investigate disagreement before accepting the installation.

The sequence retains startup and input-quality checks, the existing heat
enable, loop demand, valve configuration and opening-rate limit. It reduces
the allowed output near `MAX-DA-T` and closes the demand at the ceiling
(default 125°F) or on loss of a valid discharge reading. Check the response
of the actual hardware separately. A zero command on a floating output can
take the full configured stroke time to close the valve.

### Review a local pair

For a supported fixed-speed zone-state application with a contact, use

```sh
bms-tool parallel-reheat-draft --application file-3.bin --static file-11.bin \
  --dynamic file-12.bin --first-instance 3000000 --zone-state \
  --heat-proof fan-status --purpose observe
```

Select an unused starting instance. Use `fan-command` only for a
contact-free zone-state program with a proportional valve. Omit
`--zone-state` for a conventional supported relay sequence with status.
For inline, select `inline-reheat-draft --built-in-blocks --sampling
alternating-pulses --heat-proof inline-flow` with the same input files and
allocator. The review rebuilds both images, opens the exported records and
checks the changed connections. A saved control file requires its own
`--purpose control` review and exact `--review-sha256`. Saved box test
records require the complete offline ZIP. No local export commands a device.

### Confirm an installed calculation

For a supported release-62 grouped transfer, select `heat_proof` in the
retained draft and combined observation. Use `fan-status` with
`parallel_fan` or `inline-flow` for inline. The connected drawing inherits
the selection from the verified observation. The zone-state fan profile
also requires `zone_state`, both fan counters, both current-switch counters
and both temporary occupancy counters. When two complete samples exactly
match the capture, use the `unchanged_binding_sha256` from the totals review
as the fan history binding. This preserves the original bytes and requires
the same live confirmation before and after restart. A separate wired
occupancy override must have a verified Not Set fallback, no active priority,
and a matching live value.

Keep the original valve connection until the device has completed the
observation checks. Recheck the active owners, available memory, saved
parameters, timer durations, fan and discharge signals and recovery image.
Confirm the connected drawing separately, then verify the restarted
application, command priorities, physical outputs and final backup.

The [FX floating fan pilot](#fx-floating-fan-pilot) supports one release-60
profile with a separate fan contact.
The standard transfer path still rejects a fan output held by a higher
priority. Do not clear an existing override to obtain a passing review.

### Relay-only heat on FX firmware 6.2

This profile supports FX-PCV1630-0 backups in native format 62/62 on
firmware 6.2.0.1054 and 6.2.2.6. If the firmware changes after review,
capture the new application and review it again. The previous review
expires even when both releases are supported.

Select this profile only for zone-state fan logic with
a fixed-speed relay on OUT1, discharge sensor on IN1 and proportional
heat on OUT4. The retained drawing must have no current switch, SF-S
or competing input on IN2. A missing trend or an offline switch is
insufficient evidence. Check the installed wiring independently.

1. Capture and review the original application and recovery image. Set
   `command_only` and `include_occupancy` to true for
   `inline-monitor/fan-totals/review`. The transition count and elapsed
   time for both the fan relay and ZN-TOCC must each match the capture
   on two reads. A mismatch requires investigation.
2. Select `heat_proof=fan-command`, `parallel_fan` and `zone_state` for
   the retained draft and combined observation. Use ordered activities,
   alternating pulses and the built-in source. Bind the observation to
   `unchanged_binding_sha256` with occupancy history included.
3. Confirm all external commands can survive the transfer and the relay,
   valve and damper are at rest. Higher-priority fan commands block
   transfer even if the winning command is OFF. The observation keeps
   the current valve wire. Verify the installed file, timers, priorities,
   counters, signal and valve calculations before connecting the output.
4. Review the valve connection separately. Recheck the installed file
   and all four counters after restart. Retain the final backup and
   use independent field evidence for motor operation. A relay ON command
   permits heat subject to demand and the discharge limit. Primary
   airflow alone cannot permit heat. The controller has no way to
   confirm that the fan motor actually ran.

For grouped parallel reheat on 6.2.2.6, a schedule input that falls back
to Not Set requires the saved local Unoccupied module, its exact wiring
and a matching live effective state. A second Auto reissue is excluded
from this path. Verify the schedule priority again after each restart.

The isolated tests cover both firmware versions, including return to the
original program and refusal of a held relay. Field operation and
physical motor response need independent evidence.

## FX release 60 floating valve drafts

Use the retained native application, static parameters and dynamic parameters
from the same controller backup. The local compiler checks the FX-PCV1630-0
model, application and data model versions 60/60, the existing execution order,
the local floating driver, and the original stroke time. It keeps the selected
terminal order. Both profiles use a 30 CFM airflow threshold and a 125°F
discharge limit in the drawing.

| Profile | Expected wiring | Connections changed in a control draft |
| --- | --- | --- |
| Inline | Floating heat on OUT1 and OUT2 | Heat enable and valve command |
| Parallel zone-state | Fan relay on OUT1, independent current switch on IN2, discharge sensor on IN1, floating heat on OUT2 and OUT3 | Valve command only |

In the original profile without `--heat-proof`, a parallel fan request requires current proof. With both
signals off, proven primary airflow can permit heat. Mismatched or unreliable
signals inhibit heat. A missing current input, shared output, unknown valve
driver or unverified terminal pair stops the review.

For example, use an unused starting instance appropriate to your drawing.
These commands review local files and do not open a controller session.

```sh
bms-tool inline-reheat-draft --application file-3.bin --static file-11.bin \
  --dynamic file-12.bin --built-in-blocks --sampling alternating-pulses \
  --first-instance 20000 --purpose observe
bms-tool parallel-reheat-draft --application file-3.bin --static file-11.bin \
  --dynamic file-12.bin --zone-state --first-instance 20000 --purpose control
```

Both reviews include `observation_readback`. It identifies the 30 airflow
registers, four expected timers, heat demand, high limit, valve command and
any fan command and proof signals in the observation drawing. Match its
hash to that drawing. These addresses describe where to read the calculated
values during commissioning. The review contains no live samples.

For a control draft, inspect `connection_review`. It compares a separately
built observation drawing with the control drawing after both have been
grouped into activities. It reports the final source and destination ports
and both file hashes. The parallel drawing changes the valve source only.
The inline drawing also changes heat enable. The compiler checks saved
parameter bytes against the effective source before returning either file.

Inspect the output assignments, setpoints and changed connections. To save
a local copy, repeat the same command with `--review-sha256` and the returned
digest, plus `--output` and a new file path. Use `.zip` when `output_format`
is `offline-review-zip`. The package contains the three original files,
the local draft, and a review manifest with hashes and historical test
results. A standalone drawing would omit those historical results.

The local compiler verifies the drawing structure and retained assignments.
It does not qualify an installation. Controller restart, physical fan proof,
valve travel, timer behavior and restoration of test history still need
separate verification. The release 62 transfer path remains separate.

## FX floating fan pilot

**Field qualification on hold.** One observed transfer on 6.0.0.0165
completed at the protocol level but the application stayed disabled.
Do not repeat that installation on operating equipment. See the
[original return procedure](native-application-transfer.md) for the
retained-identity case. A successful return only verifies the original
application. The new calculation still needs startup and execution tests.

The grouped application API accepts an FX-PCV1630-0 running 6.0.0.0165
when its retained program has both format versions set to 60, a zone-state
fan relay on OUT1, independent current proof on IN2, a discharge probe on
IN1 and a floating valve on OUT2 and OUT3. The controller must match the
backup by name, model, device instance, vendor, route and firmware. Review
the original restore image first. An archive with historical airflow test
results remains inspection-only.

1. Open an observation draft with built-in ordered activities,
   `sampling=alternating-pulses`, `zone_state=true`, `parallel_fan=true`
   and `heat_proof=fan-status`. Keep the installed stroke time. Require
   an idle automatic relay, current proof OFF and no higher output command.
2. Review fan totals with `include_occupancy=true`. Both samples must
   match the six saved counters. Use `unchanged_binding_sha256` for the
   fan history binding. Select `combined_observation=true` and
   `include_occupancy=true` in the grouped review. Verify available memory,
   setpoints, supervisory priorities and the local occupancy fallback.
3. Apply the reviewed calculation. Its original valve wire stays connected.
   Verify restart, saved parameters, schedule and counter retention.
   Observe the installed calculation with controller timing, centered
   registers and airflow indication. Confirm the installed timer durations.
4. Capture the observed application again. Review the single valve wire
   against that capture and the matching measurement. The existing contact
   must prove fan operation before heat can be enabled. Airflow alone cannot
   permit heat. Check the discharge limit, active command and feedback after
   restart. Save the final backup separately.

If the installed occupancy timer runs at its original positive value
but the saved value reads zero, follow the [FX timer review](native-application-transfer.md#fx-floating-fan-on-firmware-6000165).
Keep the receipt pending until a fresh read verifies the saved time.

The loopback controller exercises observation installation, activation, readback
and recovery. Physical valve direction, heat response, field persistence and
counter retention after a power cycle require separate measurements.

## Reviewing a parallel fan with a master controller

A follower receives its fan request and heating demand over the network.
Identify the intended master independently. Enter its device instance in
the local draft command. The instance and first unused object number in
this example are fictitious.

```sh
bms-tool parallel-reheat-draft --master-instance 123456 --application original.moi \
  --static saved-static.bin --dynamic saved-dynamic.bin \
  --first-instance 3000000 --purpose observe
```

Check the four reported sources against the master's fan command, heat
demand, flow state and flow percentage. The saved links must all read the
expected object types and present values on the selected master. The
draft preserves the four links and the original fan command. A matching
device number alone cannot prove the remote identity or the freshness of
a value. Resolve duplicate instances and check live command changes at
both ends before relying on a network request.

With `--purpose control`, only the proportional valve input changes. The
local gate accepts a reliable heat request above zero through 100 percent.
Fan demand requires a matching local current switch even at high primary
airflow. With both off, primary airflow must meet the local threshold.
The discharge limit can only reduce the requested heat. Check the
[local fan and airflow conditions](#reviewing-a-discrete-parallel-fan-box)
before saving a copy with its matching review digest.

This profile is exclusive with `--zone-state` and `--variable-speed`.
It prepares release 62 drawings locally. It cannot resolve a network
address, detect a stale value that still reports good quality or transfer
a follower drawing to a controller.

## Reviewing a parallel fan driven by zone state

Some release 62 drawings turn an occupied zone state into a fan command
through a separate activity. Use the local zone-state profile only when
the activity drives a parallel fan relay on OUT1 and an independent current
switch on IN2 supplies the proof. The existing program must have a discharge
probe on IN1 and a proportional heating valve on OUT4.

```sh
bms-tool parallel-reheat-draft --zone-state --application original.moi \
  --static saved-static.bin --dynamic saved-dynamic.bin \
  --first-instance 3000000 --purpose observe
```

Choose an unused starting instance. The tool follows the seven-state signal
through the fan decision table to the final two-state request. It checks the
table structure, signal ranges, execution order and the local input and
output references. The original decision rows and their order stay in
place. This lets the fan start while the valve waits for proof. A requested
fan without proof blocks heating even if primary airflow is high. The same
[airflow and discharge conditions](#reviewing-a-discrete-parallel-fan-box)
apply to both relay profiles.

Use `--purpose control` for the comparison with one changed valve input.
A saved copy requires the matching review digest and a new output path.
The profile cannot be combined with `--variable-speed`. It requires an
independent contact already present in the program. It cannot allocate a
missing switch or infer fan operation from a zone state. These commands
only prepare local drawings. Live transfer, restart and physical operation
remain unverified.

## Reviewing a variable-speed parallel fan box

Use the local draft command with `--variable-speed` when the original
release 62 program controls a parallel fan with a speed loop and a
proportional hot-water valve. Leave the flag off for the relay profile.

```sh
bms-tool parallel-reheat-draft --variable-speed --application original.moi \
  --static saved-static.bin --dynamic saved-dynamic.bin \
  --first-instance 3000000 --purpose observe
```

Choose unused instances. Check the reported terminals against the equipment.
This drawing requires a percent speed output (`SF-O` on OUT5) and independent
current (`SF-S`) and discharge temperature inputs on IN1 and IN2 in either
order. The existing selector feeds a last-value block, then the heating fan
PID. The speed output, drive range, fan PID, selector and damper keep their
original settings and connections. A status calculated from demand cannot
prove fan current.

The proposed valve requires current whenever the selector requests the fan,
the previous request still enables the fan loop or the loop requests positive
speed. This includes startup and coast-down. A missing contact closes the
valve even with high primary airflow. With current proven, low primary flow
alone does not prevent heating. If all requests are off, the contact must be
off and the primary airflow average must meet the adjustable lockout. An
invalid request, an unreliable or out-of-range speed, a fan point out of
service or incomplete history inhibits heating. The discharge limit still
applies when heat is permitted. See [valve response options](#choosing-the-heating-valve-response).

Review `--purpose control` separately. The tool rebuilds both versions and
requires exactly one changed connection to `HTG-O`. Save the reviewed copy
with its own `--review-sha256` and a new `--output` path. These steps use local
files only. The program signals describe automatic demand. They cannot
establish manual override state, drive operation, motor current or airflow
through the coil on site. This profile has no live transfer path. Confirm
actual wiring, activity order, output behavior, startup and recovery before
considering field use.

## Reviewing a discrete parallel fan box

Use `parallel-reheat-draft` on a local capture of a supported release 62
application with a proportional valve. Review the actual terminal references,
polarity, pin types, request path and execution order. The profile requires
a fan relay (`SF-C` on OUT1), a separate current contact (`SF-S` on IN2),
discharge temperature on IN1 and the existing proportional heat signal.
A different assignment, an unverified request path or an additional output
requires a separate review. Series fans, variable speed fans and floating
valves are outside this profile.

```sh
bms-tool parallel-reheat-draft --application original.moi \
  --static saved-static.bin --dynamic saved-dynamic.bin \
  --first-instance 3000000 --purpose observe
```

Choose an unused starting instance for the actual file. The initial report
describes a local copy that keeps every original output connection. For a second
review, use `--purpose control` with the same inputs. The tool reopens and
rebuilds both versions, checks the complete ordered inventory and requires
one changed wire feeding `HTG-O`. The upstream enable, damper and fan wiring
stay intact so that the fan can start before current is proven. To save the
reviewed version, repeat its command with `--review-sha256` and the digest
from that review, plus `--output` and a new file path. Changing purpose needs
a new review. Neither operation communicates with a controller.

The proposed valve obeys the existing automatic heat enable and demand.
It first requires a valid rolling history, healthy signals and both fan points
in service. The table shows the additional conditions for the coil.

| Fan request | Current switch | Airflow condition for heat |
| --- | --- | --- |
| Off | Off | The 30-second mean primary flow must reach `VLV-LOCKOUT-CFM`, initially 30 CFM. |
| On | On | Proven fan operation permits recirculation even at low primary flow. |
| On | Off | Hold closed while awaiting proof. |
| Off | On | Hold closed and check the contact, relay and any overrides. |

Unreliable proof or an invalid state blocks heat. The hotter of the two
discharge readings limits the opening to ten percentage points per °F of
headroom below `MAX-DA-T`. At the default 125°F ceiling the cap is 50% at
120°F and zero at 125°F. After a high limit trip the temperature must fall
to 123°F or lower before reopening. The opening rate is limited to five
percentage points per valid second.

The review establishes a reproducible diagram. For commissioning, confirm
fan start and stop against independent current feedback, the actual airflow
path across the coil, sensor quality, restart persistence, program capacity,
command ownership and valve behavior on the installed release. The local
report leaves physical proof and transfer qualification open.

### Check whether a fan cycle is missing from a backup

Before reviewing a transfer on a discrete fan box, compare its saved relay and
current-switch totals with the controller. Use the existing native application
API and POST to `inline-monitor/fan-totals/review` with the exact selected
device and route, an `operation_id`, `capture_id` and `snapshot_sha256`.
The read-only check requires a release 62 drawing with independent fan proof,
both points at rest and a healthy controller. It reads the change count and
elapsed active seconds twice, with identity and idle checks around both samples.

| Result | Interpretation and next step |
| --- | --- |
| `matched` | Both readings match all four saved totals. Continue the separate transfer review. |
| `live_ahead` | Both points show the same positive even increase in transitions and more active seconds. A complete cycle may still be unsaved. Wait for storage, take a new backup and compare again. |
| `unstable` | The readings changed during the check. Wait for idle conditions and repeat. |
| `diverged` | A decrease, incomplete cycle or other discrepancy needs investigation. Retain the current data and check both points. |

The result includes the two readings, saved values, differences and missed
reads. An unanswered counter read can be repeated twice within the existing
four-retry preflight budget. A rejected request, changed route, bad input or
missing saved total stops the check. It does not start backup mode, issue a
transfer token, set counters or prove physical fan operation.

### Save a local copy with recent fan history

When the review returns `live_ahead`, it also returns a
`copy_binding_sha256` for the selected capture, identity, route, physical
signals and measured totals. Keep the original backup. To save a separate
application draft, POST the same selection, a new `operation_id` and that
binding to `inline-monitor/fan-totals/copy`. The service reads the totals
twice again and rejects a changed cycle, mismatched selection, out-of-service
signal or moving fan. A caller cannot provide counter values or a program.

The downloaded `fan-history-draft.moi` starts with the selected backup and
its saved parameters. It carries the live transition counts and elapsed
active seconds for the fan output and the independent current switch.
The compiler reopens the file, verifies all four values, then reverses those
four edits in memory and compares every expanded byte with the starting
application. Check the download against the `X-Application-SHA256` header.

This is an offline copy of a specific historical program. A live counter
comparison cannot establish that the rest of that program is still current.
The route leaves the selected archive intact and sends no counter or output
commands. It creates no transfer authorization or replacement recovery
snapshot. A restart and independent readback would be needed to demonstrate
controller retention.

### Carry measured fan history through a diagnostic and its return

Use this option when the parallel fan has completed a cycle and its live
counts and run times are ahead of the saved parameters. It applies only to
the compact parallel clock and airflow tests on the supported release 62
profiles. Keep the exact original backup. The local copy remains a separate
download and the transfer service does not accept a replacement file.

1. Keep the relay and independent current switch idle. Use
   `inline-monitor/fan-totals/review` with the original capture. If the
   status is `matched`, use the usual workflow. If it is `live_ahead`,
   retain the returned `copy_binding_sha256`. Resolve changing or divergent
   readings before continuing.
2. Use that digest as `fan_history_binding_sha256` in
   `inline-monitor/review` for the same capture with `parallel_fan` and
   `compact_window` enabled. Select `clock-30` or `airflow-30`.
   Inspect `compilation.fan_history`. Check the relay and proof input,
   old and measured totals, and the diagnostic and return file digests.
   The service reconstructs both files, reverses the four counter edits
   in memory and checks all remaining native bytes.
3. With the normal application transfer and monitor confirmations,
   explicitly set `fan_history_confirmed` to true. The service takes a new
   backup, rebuilds the files and reads the fan totals twice again. A new
   cycle invalidates the review before dispatch. A transfer interrupts
   control and the controller restarts.
4. Check the installed file, saved parameters and `fan_history_readback`.
   If any result is uncertain, use readback on the same receipt. Do not
   repeat the transfer. Retain the original, the new backup and the
   complete receipt.
5. For the return, review the totals against the original capture again.
   Supply the fresh binding and the verified monitor receipt ID as
   `fan_history_binding_sha256` and `fan_monitor_receipt_id` to
   `application-restore/preview`, along with the original restore source.
   Check any additional complete fan cycles. The service must still see
   the installed diagnostic on the same controller. A missing receipt,
   a different program or a decreasing total blocks this return.
6. Use the new review and the usual historical restore and transfer
   confirmations plus `fan_history_confirmed` at
   `application-restore/apply`. Verify the four totals after restart,
   the remaining saved configuration and the original program connections.
   The preservation report identifies the four measured values separately
   from an exact historical restore.

The original backup keeps its historical values. An ordinary historical
restore uses those historical values. The paired option sends no individual
counter or output commands. A successful peer test cannot establish that a
particular controller will retain the new totals or that the current switch
is physically wired.

When reviewing a subsequent grouped observation, check the sampling evidence
for each trial. The service reopens both captures and checks the installed
files, live readings and saved totals against the matching reviews.
`carried_fan_cycles` covers complete cycles included in the measured return.
`intervening_fan_cycles` covers later cycles between that return and the next
backup. A counter reset in either interval invalidates the comparison, even
if the newest totals exceed the initial backup. This check reads retained
evidence only. The next operation still needs a fresh controller review.

### Testing a parallel fan box without changing its output connections

First check the backup and local draft. On a compatible unit, use
`inline-monitor/review` with `parallel_fan: true`, `compact_window: true`
and `window_probe: "clock-30"` or `"airflow-30"`. Keep the original capture,
route and instance range in the request. Omitting the parallel option keeps
the existing inline check. A fan profile must have the captured relay and
current switch, with an inactive default wherever a fan pin supplies one.

The review reads the fan terminals, type, polarity, state labels, service,
reliability, status flags and values. Both points must be off, the automatic
relay entry must be inactive at priority 16 and priorities 1–15 must be empty.
The valve and damper commands must also be zero. The tool repeats these
checks after checking the proposed object identifiers and before transfer.
A fan current input that is off during review does not demonstrate that it
will close during operation.

The separate compact fan diagnostic allows up to 1,300 original records
and 600 additions. The root stays within 200 members and 5,500 bytes.
Projected usage cannot exceed 85% of the reported object capacity. Free
object memory must exceed the increase in expanded file size. Those limits
screen candidate files. A successful restart and independent readback
establish whether the installed controller accepted that specific file.

Apply a reviewed observation once using `inline-monitor/apply` during an
approved service window. The download interrupts controller processing.
Reconcile any uncertain receipt before sending another change. Use
`inline-monitor/observe` to verify the sampling behavior, then restore and
verify the captured application and its command owners. This test preserves
all original output wiring. A connected parallel valve and its fan proof
under load require separate qualification.

### Check the complete parallel program with the original outputs

A fan can run while the original program is in service between trials.
For release 62 parallel applications the historical comparison checks the
clock capture against the airflow capture, then the airflow capture against
the latest backup. It can recognize additional fan runtime when both the
relay and the independent input have unique saved change counts and elapsed
seconds. Each count must advance by the same positive even number, and
both runtimes must increase. A reset, a different
encoding width or a missing counter requires new evidence.

For a completed cycle, the controller may also have saved an updated PRAC
proportional band or integral time. The review reopens the verified return
and requires the same native program and parameter directory. It compares
the two positive, finite REAL fields on tuning blocks marked updated.
Every other program byte must still match under the existing pressure
calibration and fan counter rules. Review each object, property, returned
value and current value in `intervening_fan_cycles.updated_prac_parameters`.
The change alone cannot identify who or what adjusted the tuning.
The new drawing uses the current saved settings. A further tuning change
after review requires a new capture and review.

### Saved tuning and fan cycles

For a parallel application already running its observed calculation, review
the current backup before connecting the valve. If the controller saved a
new PRAC proportional band or integral time, compare the installation and
current values in `retained_tuning.updated_prac_parameters`. Johnson Controls
describes these [runtime tuning changes](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Metasys-System-PID-PRAC-Help-Guide/10.2/PID-Control-and-PRAC-Adaptive-Tuning/PID-Inputs-Outputs-and-Properties).
This comparison cannot identify what caused a particular change.

The verified observation must have the same application and parameter
directory. A changed input, pressure offset, unrelated setting, invalid
tuning field or decreasing counter stops the review. The connection keeps
the current tuning. A later change requires another review. An explicit
return to the original program still uses that original backup's settings.

The fan totals review can also show `saved_during_fan_cycle`. Compare the
initial application counts to the saved totals, then compare the saved
totals to both live readings. On the fan-only comparison, each interval
must show exactly one transition and positive elapsed time on both relay
and proof. Both live samples must agree with the fan at rest. Review and
confirm the measured history before applying. This comparison provides
no evidence of physical airflow or valve travel.

Inspect `intervening_fan_cycles` in the relevant sampling proof for the two
point identifiers, transition counts and elapsed deltas. The inferred cycle
count does not prove the fan started on time or that the valve closed.
Review those behaviors separately. The comparison leaves all saved values
in the latest capture intact. It grants no permission to change counters.

If temporary occupancy has also cycled since the saved backup, select
`include_occupancy` in both the fan totals review and the grouped review.
This adds the change count and elapsed seconds of the unique `ZN-TOCC`
binary value to the two fan points. Review the six values together. The
controller must report a healthy inactive point with all priority slots
released or only inactive Enumerated zero in slot 16. The priority state
must stay the same throughout the sample pair.
Both reads must agree. A partial cycle or a decrease requires investigation.

If the fan cycles while temporary occupancy stays inactive, keep all six
totals in the review. The relay and proof must show the same positive, even
increase in state changes and both elapsed times must increase. Both occupancy
totals must match the backup exactly. The copy carries the four new fan values
and preserves both occupancy fields byte for byte. A further cycle invalidates
the earlier comparison.

The same selection also covers a backup with zero elapsed seconds on an
inactive `ZN-TOCC` when both live readings show the same positive runtime.
The saved and live occupancy change counts must match and be positive.
All four fan totals must match the backup. Only the elapsed value differs
in the proposed and recovery copies. The original backup stays intact.
If a fan starts or a total changes, repeat the review with fresh readings.

Carry the comparison digest into the grouped review and confirm the history
with the transfer. The later valve review and recovery use the same six
values from the recorded scope and check for further activity. Verify the
saved totals after restart. This option preserves history without commanding
occupancy or changing a schedule. Omit it for the two fan points alone.

If the controller still reports the measured seconds but saved a zero after
restart, use the [installed timer check](native-application-transfer.md#temporary-occupancy-measured-before-a-parallel-transfer)
to compare the other five totals and the recorded transfer history.

For the [combined observation](#measuring-timing-and-airflow-in-one-observation)
follow the parallel selections above. For separate diagnostics, use
the two completed fan-profile trials and both verified returns to the
same effective program. Capture the controller again. In the retained
`inline-sequence/draft/review` request select `parallel_fan: true`,
`prototype_source: "built-in"`, `layout: "ordered-activities"`,
`sampling: "alternating-pulses"`, `purpose: "observe"` and
`include_identifier_counts: true`. Use the returned digest, both trial
receipts and the same parallel and sampling options at
`inline-sequence/grouped/review`. Local review and export send nothing to
the controller.

The grouped review checks automatic ownership, wiring and idle status
before and after checking identifiers. The parallel drawing allows up to
1,300 additions within the existing limit of 2,550 records and 85% of
live capacity. A confirmed transfer restarts the application. Keep a
verified return image and check all previous command owners after restart.

If an idle parallel box has completed another fan cycle, compare the live
relay and current-switch totals with the capture used for the grouped
draft. When `inline-monitor/fan-totals/review` reports `live_ahead`,
supply its `copy_binding_sha256` as `fan_history_binding_sha256` in
`inline-sequence/grouped/review`. Check the four counters, the original
draft and the adjusted observation and recovery file digests. The fan,
damper and valve remain on their original connections.

Include `fan_history_confirmed: true` in the separate grouped apply request
only after reviewing those measurements. A changed backup or new fan cycle
requires a fresh review. After restart check both live and stored counters.
To return to the original program with these totals, repeat the comparison
against the original capture. Supply the verified grouped receipt as
`fan_monitor_receipt_id` and the new comparison digest in the paired
historical restore workflow. The transfer interrupts control. Neither
review starts a transfer or writes a point.

On a slow route, select `method: "controller-time"`, `centered_registers: true`,
`airflow_indication: true` and `routed_valve_reads: true` in the grouped
observation. For the proposed valve, the tool counts a reply taking up to
five seconds only if the two controller ticks agree. It still needs 30
settled samples, the full airflow check and idle fan signals. The recorded
comparison includes the option so a later review replays the same checks.
The read leaves the program and command priorities unchanged.

Use `inline-sequence/grouped/observe` to compare the calculation while the
fan is idle. Each reply includes the relay, current switch and the two
Boolean signals derived from them. An active signal during this idle test,
including one seen across a clock transition, invalidates the comparison.
Keep the evidence and repeat the observation when the fan is off. This
test checks the primary-air path. It cannot verify the running fan, switch
closure under load or physical valve travel. The original heating command
continues to control the valve throughout this observation.

### Review a returned calculation after an interrupted connection

Use this path only when the original application has been independently
verified after an interrupted valve connection. A return keeps the existing
valve logic in control. If the timer readback remains pending, first finish
the [returned timer check](native-application-transfer.md#timer-on-a-returned-valve-program).

1. Keep the calculation receipt and the interrupted valve receipt. Reconnect
   to the original controller on its original route. The most recent transfer
   on that route must be the confirmed return. The tool checks the entire
   chain back to the calculation, including settings merged into the return
   image, the recovered file and any elapsed-time confirmation.
2. Call `inline-sequence/grouped/observe` with the calculation receipt in
   `receipt_id` and the interrupted receipt in `recovered_valve_receipt_id`.
   Check the result under `returned_calculation`. The file before and after
   sampling must match the returned image. Measurements before the return
   are ineligible even if the file bytes are unchanged.
3. Take a fresh backup. In the valve review use the same
   `recovered_valve_receipt_id`, the original calculation receipt, the new
   observation digest and the same control draft. Review the current
   settings and exact valve connection again. A different transfer,
   changed program or intervening restart invalidates the review.
4. Apply only the new single-use review. For a routed connection the plan
   reports `routed_block_pause_seconds`. Each matched File 3 reply is
   followed by a quarter-second pause before the next block. A missing
   reply stops transmission by default. A different offset always stops it.
   No block is resent.
   Verify the running program, retained settings, inputs and actual response.

### Check a missing block reply during a parallel valve transfer

The default transfer stops on a missing write reply. For a paced,
routed parallel valve connection, the API can verify a single missing
interior reply while the same restore is still active. Select
`verify_missing_block` together with `parallel_fan` and
`routed_valve_reads` in the valve review. Inspect
`compilation.block_readback_policy`. Apply only the matching plan, with
`block_readback_confirmed` and the usual transfer confirmations.

The controller must still report Download In Progress, its original
identity and restore timestamp, a failure timeout of at least 120 seconds
and exactly the number of bytes dispatched. The tool checks the journal
and reads the complete prefix twice within a 45-second budget. Both
reads must match the reviewed image byte for byte. Each check uses the
same route and session. The tool records `previous_block_readback` in
the next dispatch before sending any further bytes. It never resends
the block. If the controller cannot read its staged file, use the
ordinary interrupted transfer recovery.

The first and final blocks require matching acknowledgments. A second
missing reply, wrong offset, negative reply, failed read or different
prefix stops the transfer. After a successful end of restore, a receipt
with `all_block_acks_received` set to false identifies the missing reply
and its evidence under `block_readback`. This proves only the partial
file at that point. Check the full running program, settings and valve
response after restart. No receipt permits resuming a transfer in another
session.

### Return the original after an unanswered start

If the start request times out before the first parallel valve program
block, the device may already have cleared its application storage. Never
infer that the old application is running from a missing reply. Check the
controller directly. Wait until any active restore ends.

The existing failed-start return review recognizes a single start dispatch
with no acknowledgement or File 3 dispatch. It checks the original device,
firmware, route, last restore time and the two retained application images.
The device must report Download Required and zero bytes in File 3 both
before and after a capacity check. Apply repeats the review. A nonempty
file, another dispatch, a changed station or missing evidence stops the
operation. The review records zero bytes compared. No partial application
is reported as verified.

Confirm only the return of the prior application. The controller restarts.
Verify the full image, preserved settings, priorities and supervisory
commands before closing recovery. The attempted valve change remains
uninstalled.

### Recover one proven gap in the active transfer

JCI-09 and JCI-10 cover the transfer and interrupted return. A missing reply
alone gives no authority to send the same data a second time. The previous
policy above and the default behavior remain available unchanged.

For a routed parallel valve connection, select `deliver_absent_block` in
addition to `slow_routed_transfer` and `verify_missing_block`. Review
`routed-valve-prefix/2` and confirm `absent_block_confirmed` separately
from the two existing options. This choice permits only one exception to
normal delivery in the entire restore.

- If the controller stored the block, both reads must prove the complete
  prefix through that block. The next request advances to the next offset.
- If the file ends exactly at the missing interior block's starting offset,
  two complete reads must match every preceding byte. The controller must
  still be in the same active restore with unchanged identity, route,
  restore time, file length and dispatch history. The tool journals
  `absent_block_readback` before one new request with identical bytes at
  that offset. This requires a fresh invoke ID and a matching write ACK.
- The decision and dispatch have an 85-second budget starting with the
  unanswered request. The controller's restore timeout must be at least
  120 seconds. The enclosing operation deadline still applies. Any other
  outcome stops the transfer. A later interrupted return checks the proof
  and counts those bytes once when validating the partial file.

The receipt keeps `all_block_acks_received` false because the first request
did not receive a reply. Inspect `block_readback.absent` to distinguish the
two cases. Independently read and verify the entire application and saved
settings after restart. This option never starts a second restore.

### Check progress during a slow prefix read

If a reply goes missing late in a large transfer, reading the entire
stored portion twice can take longer than 85 seconds. For the routed
parallel valve API, select `check_prefix_progress` with the proven gap
options above. Check for `routed-valve-prefix/3` in
`compilation.block_readback_policy`. Confirm `prefix_progress_confirmed`
on Apply in addition to the original confirmations. Existing reviews
keep their original deadlines and cannot be upgraded during a transfer.

The operation gets at most 300 seconds from the original unanswered
request to verify both complete reads. At each 12 KiB boundary and
between reads the tool rechecks the selected route, controller identity,
restore timestamp, active restore state, failure timeout, file size and
local transfer record. The tool also checks the bytes as they arrive.
No interval between checks can exceed 85 seconds. The controller must
continue reporting the same staged length. The operator's original
operation deadline still applies.

One missing reply still allows at most one new request, only when both
reads prove the block absent. A read error, changed byte, change in
controller state or expired interval stops the operation. Use the
pending receipt to reconcile the outcome before any further write.
This mode never changes the device timeout or starts a second restore.

### Verify a missing first block reply

For a routed parallel valve connection, select `verify_first_block` with
the progress checks above. Review `routed-valve-prefix/4` and confirm
`first_block_confirmed` on Apply. Earlier policies still require the
first write acknowledgement. This option applies only to the current
valve transfer.

If the first reply never arrives, BMS Studio checks that the controller
is still in the same restore and File 3 contains exactly one complete
block. It reads that block twice, checking identity, route, restore time,
status, timeout and file size before and after each read. Both reads
must match the reviewed bytes. The tool checks the journal again and
records the proof with the next offset before sending that block. The
85-second limit starts with the original first write and includes the
decision to continue. An empty or different file stops the transfer.
The tool never sends the first block again.

This uses the one missing reply allowed for the transfer. Every remaining
block must acknowledge, including the last. The receipt records
`all_block_acks_received` as false and `block_readback.offset` as zero.
Verify the whole application and saved settings after restart. A simulated
transfer can establish software behavior only.

### Allow more space between routed program blocks

For a routed parallel application, select `slow_routed_transfer` during the
combined observation review or the separate valve review. Check that
`compilation.routed_block_pause_seconds` is 1.25 and include
`slow_routed_confirmed` when applying that specific review. Each step has
its own selection. Unselected paced transfers keep their 0.25-second gap.

The longer gap leaves more time for other stations on the bus and extends
the download. The program bytes, controller scan timing and evidence
required for a missing reply stay the same. Never resubmit the operation
because a reply is late. Use its receipt to check what completed.

### Restore the saved calculation after an interrupted return

If both the valve transfer and its original-file return stopped, keep the
existing receipt and backup. Check the actual controller before doing anything
else. A timeout alone cannot establish which bytes arrived.

Use `inline-sequence/valve-repair/review` only for a pending original return
that timed out during a file block. Supply the original receipt, exact route,
device and expected firmware. The tool checks for Download Required and reads
the entire partial file. Its length must match the dispatch journal with the
last block either present or absent. Every byte must match the retained
calculation. A running controller, a changed file or a complete file requires
separate investigation.

Compare the hashes, byte counts and identity. To install that exact original,
submit the one-use review to `inline-sequence/valve-repair/apply` with
`interrupted_return_confirmed`, `original_return_confirmed` and
`application_transfer_confirmed`. The tool checks the controller and receipt
again, records one repair intent, then starts a new restore at byte zero with
1.25 seconds between blocks. This operation interrupts control and restarts
the device. It never sends the proposed valve connection.

Keep both interrupted attempts in the receipt. If verification is still
pending after the end acknowledgment, use readback. A second repair is
blocked. Confirm the running program, saved settings, counters, I/O and
command priorities before accepting the recovery. A `recovered_original`
result still leaves the valve change outstanding.

### Connect a verified parallel valve

After the grouped idle observation, capture the unchanged running
application again and keep the verified return file. Use the original
source capture to review a local parallel control draft. Include
`parallel_fan: true` at `inline-sequence/grouped/valve/review`. Supply the
latest observation receipt and evidence hash, the new backup and the
reviewed control draft digest. Review the command owners before applying.
The tool checks the idle terminals again before transferring the file.

#### Revise an earlier parallel fan program

For an MS-VMA1630-0 running 6.2.0.1054, the grouped valve review can
also recognize a prior low-gain parallel program. This operation requires
both the original controller backup from before the grouped program and a
current backup. Keep both available for recovery and future verification.

Select `prior_parallel` in place of `observation_receipt_id`. Supply the
original `capture_id` and `snapshot_sha256`, its first allocated instance
(`first_instance`), the prior valve connection state (`connected`) and
the live `last_restore_time`. Keep the current capture at the top level.
For this operation `observation_sha256` binds the installed uncompressed
File 3, and `control_draft_sha256` binds the new file from the independent
fan-status compiler before applying the measured totals. Include the
six-counter binding, routed valve reads, slow pacing, staged readback and
first-block checks. The standard review and apply confirmations still apply.

The tool reconstructs the old drawing with current saved values and the
original pressure input's current calibration. An exact comparison with
the effective running application is mandatory. A different diagram,
changed public limits, an occupied identifier, a new restore time or a
non-idle live trace stops review. The new drawing requires independent
fan proof even when there is primary airflow. It keeps the proportional
output and uses the same adjustable discharge limit. Its paired observation
supplies signal locations for verification. It is generated offline and
is never reported as a separate installation.

After the controller restarts, verify its identity, active drawing, retained
settings, counters and command priorities. Use the connected valve observation
to compare the actual command against the limit and proof. An idle observation
cannot establish valve travel or discharge response under heating load.

#### Preserve fan totals when connecting the valve

If the observation carried measured fan totals, the valve review first
rebuilds that observation from the original source. It checks both the
reviewed and installed drawings with the same four totals before it
compares the valve wire. A second backup of the running observation
supplies the current saved settings.

If the fan has cycled since that backup, compare its relay and current
switch totals again. Provide the new comparison's `copy_binding_sha256`
as `fan_history_binding_sha256` on the valve review. Check the proposed
connection, the measured values, and both application digests. If the
observation already carried measured totals and the readings still match,
the review records the matched pair without requiring a new copy.

For either measured path include `fan_history_confirmed: true` as well as
the valve and transfer confirmations at apply. A new cycle before the
write requires another review. Verify the installed file and saved fan
totals before using the result. For a return, select the original
pre-observation backup, the verified **valve** receipt as
`fan_monitor_receipt_id`, and a fresh comparison against the original.
Review and confirm that return separately. Keep the original archive.

The two drawings have the same object list and execution order. Only the
input wire to the proportional heating valve changes. The byte count can
change when the source port number has a different encoded length. Every
other record comes from the running program with its current saved values.
The original fan command, current switch, heating enable and damper remain
in place. Confirm firmware, settings, command priorities and the installed
application after restart.

The connected valve observation checks the physical points and both
conversions. After the history window is ready, the valve may respond to
heating demand when the fan is requested and the current switch is on.
When both are off, primary airflow must reach its adjustable threshold. A
disagreement between command and switch blocks heat even above that
threshold. The temperature and heating enable conditions still apply.
Request permission inputs to check these separately.

The comparison counts idle, proven running and disagreement readings.
A closed valve during a missing fan proof can be a correct interlock
response. Check the disagreement count separately and verify fan start
and stop before accepting the installation. A file match or a matched
command cannot establish mechanical valve movement or air delivery.
