# BMS Studio development roadmap

Updated: 2026-11-08. Implementation baseline: GitHub `main` at
[`80bc5345`](https://github.com/JimBoHa/BMS_Programming_Tool/commit/80bc53450eac163736ec32c7393bf5523c80f50a).

## Baseline and purpose

The grouped API supports a [coordinated heating flow hold](docs/native-inline-monitor.md#coordinating-a-heating-flow-hold)
on routed MS-VMA1630-0 fan-status upgrades running 6.2.0.1054. Both
stages check the same priority 8 reduction. The command owner remains
responsible for restoring any lost override. Live restart behavior under
an operator hold still requires field verification.

A routed parallel valve connection can [verify a missing first block reply](docs/native-inline-monitor.md#verify-a-missing-first-block-reply)
by reading the staged block twice in the same restore. This requires a
separate review choice and confirmation. No first block is resent. The
final acknowledgement and independent verification remain required.

The [relay-only zone fan profile](docs/native-inline-monitor.md#relay-only-heat-on-fx-firmware-62)
on FX-PCV1630-0 firmware 6.2.0.1054 and 6.2.2.6 binds the relay and temporary
occupancy counters to observation, valve connection and return.
Keep independent current proof where it exists. Record live field
results separately from isolated transfer tests.

The FX floating fan pilot can check [saved occupancy time](docs/native-application-transfer.md#fx-floating-fan-on-firmware-6000165)
on an installed observation or its valve connection. The firmware pin,
original positive time and all six counters must agree before review.
Keep isolated protocol results separate from live restart evidence.

Parallel valve review can retain current adaptive tuning from the selected
controller and account for a fan cycle whose two transitions straddle a
saved counter update. [Review the installation and fan evidence](docs/native-inline-monitor.md#saved-tuning-and-fan-cycles)
before connecting the valve.

Parallel fan history review now supports completed relay and proof cycles
while temporary occupancy remains inactive with unchanged totals. The
[six-counter review](docs/native-inline-monitor.md) still checks both
occupancy fields, carries the measured fan totals into the valve drawing,
and rejects stale measurements before a transfer. If the saved occupancy
timer resets to zero on restart, the [installed timer review](docs/native-application-transfer.md#temporary-occupancy-measured-before-a-parallel-transfer)
can verify the original positive time against that same fan history.

JCI-09 and JCI-10 now use an independent reply window for the start and
end of a reviewed File 3 restore. The source qualification includes a
late acknowledgement of each request, a lost start and a lost end.

For JCI-10, an [unanswered valve start](docs/native-inline-monitor.md#return-the-original-after-an-unanswered-start)
can now be reviewed for return of the exact prior application when the
controller requires a download and its application file is empty.

The [installed timer review](docs/native-application-transfer.md#save-the-existing-elapsed-time-on-the-installed-program)
can recover up to three missing file reads per backup on busy routes.
Operators choose the limit during review. Each offset can be read again
once, and the timer write still has a single dispatch.

A [routed parallel valve transfer](docs/native-inline-monitor.md#check-a-missing-block-reply-during-a-parallel-valve-transfer)
can verify one missing interior reply by checking the complete stored
prefix twice during the same restore. This optional check requires
separate review and confirmation. With this choice each block is sent
at most once.

JCI-09 and JCI-10 now include [one proven gap](docs/native-inline-monitor.md#recover-one-proven-gap-in-the-active-transfer)
on a slowly paced parallel valve transfer. This separate API option requires
two exact reads of the preceding bytes and a matching acknowledgement for
the new request. It stops on uncertainty or a second loss. An isolated
protocol peer verified delivery and a return to baseline. Field verification
of this additional path remains open.

The [slow prefix read option](docs/native-inline-monitor.md#check-progress-during-a-slow-prefix-read)
adds bounded progress checks to JCI-09 and JCI-10 for a lost reply
late in a large parallel valve transfer. Both full reads are still
required. This API option needs its own review and Apply confirmation.
Live verification of the additional recovery path remains open.

The [parallel program review](docs/native-inline-monitor.md#coordinated-clock-tests-on-6226)
on 6.2.0.1054 can validate a scheduled Unoccupied input alongside a
separate Auto mode input before both observation and valve transfers.
Each review checks the active priorities and local fallbacks.

The [parallel history review](docs/native-inline-monitor.md#check-the-complete-parallel-program-with-the-original-outputs)
can carry an inactive temporary occupancy timer when the saved seconds
are zero and the other five totals match the controller. Review checks
both live samples and keeps the measured seconds in the recovery copy.

The [combined calculation check](docs/native-inline-monitor.md#measuring-timing-and-airflow-in-one-observation)
lets one output-independent program measure timing, airflow and proposed
valve operation. The running controller must pass its own measurements
before a separate valve review. This reduces the two preliminary
diagnostics and their returns to a single observation transfer, followed
by a separate valve transfer. Both commissioning paths remain available.

The [returned calculation review](docs/native-inline-monitor.md#review-a-returned-calculation-after-an-interrupted-connection)
uses a new live observation and a new backup after a verified original
return. It preserves the original receipt and settings and requires a
separate, confirmed review to connect the valve.

The [returned timer check](docs/native-application-transfer.md#timer-on-a-returned-valve-program)
verifies the original control program after an interrupted valve connection.
The calculation stays separate from the running valve until a fresh review,
transfer and independent verification succeed.

The [installed timer check](docs/native-application-transfer.md#temporary-occupancy-measured-before-a-parallel-transfer)
can verify a temporary occupancy timer on an installed parallel controller
when the live elapsed time matches its reviewed history and only the saved
timer returned to zero. It checks the five other counters, both fan points
and command priorities before saving the existing elapsed time.

The [effective fan output check](docs/native-inline-monitor.md#checking-the-effective-fan-output)
can include the output after overrides in a saved parallel reheat drawing.
It requires agreement with the automatic request and independent current
switch. Verify reader behavior and valve closure on the installed hardware
before extending the live transfer workflow.

The [saved fan and valve review](docs/native-inline-monitor.md#reviewing-a-saved-fan-and-valve-drawing)
shows the actual output and input assignments in a retained backup. It
supports local relay, variable-speed, zone-state and follower drafts.
The review displays both proposed adjustment objects and leaves physical
fan proof and supervisory mapping for commissioning.

The [clock settling check](docs/native-inline-monitor.md#checking-a-clock-value-during-a-scan)
can distinguish an early reading of the previous average from a persistent
calculation error. It requires independent coverage of the full clock cycle
after the controller has had time to publish its result.

[Controller-timed observations](docs/native-inline-monitor.md#reviewing-slower-controller-replies)
allow five seconds for a routed reply when the controller's own timestamps
confirm a short measurement. Pauses between polls still require evidence.

A [routed grouped observation](docs/native-inline-monitor.md) can check
a proposed valve on a slower bus using the same five-second reply limit
and matching controller ticks as valve review.

The grouped review can [combine two clock observations](docs/native-inline-monitor.md#combining-two-clock-observations)
from one restart when the bus misses different positions during each run.
The service replays both original records. An incomplete attempt, changed
application or disagreement prevents the review.

The [grouped schedule and mode check](docs/native-inline-monitor.md#checking-the-schedule-and-mode-after-restart)
reads the priorities selected during transfer on both the observation
and connected valve programs. It distinguishes a missing command from its
local fallback even when both produce the same value.

The [running valve command check](docs/native-inline-monitor.md#checking-the-running-heating-valve-command)
reports upstream heat demand, the limited command and the controller output
separately after a verified grouped valve connection. With permission
inputs, it identifies the readings where low primary flow, missing fan
current or unexpected current blocked heat. It records gaps and
unconfirmed transitions and leaves physical movement for field testing.
The opening and closing station checks share a bounded allowance for
unanswered property reads, including units and quality checks on the I/O.

[Adjusted limit checks](docs/native-inline-monitor.md#checking-an-adjusted-airflow-threshold-or-discharge-limit)
compare an installed valve against an explicit pair of operating settings.
The observer records both values and flags changes without issuing commands.

Native reheat drafts preserve an existing zone setpoint description and
label the two new tuning points separately.

[Early taper](docs/native-inline-monitor.md#choosing-the-heating-valve-response)
adds an optional slower opening curve for proportional reheat in ordered
inline and parallel programs. A connected observation reports measured
temperature excursions separately from whether the valve command matched
the drawing. The low gain option limits opening to 0.8 percentage points per
degree of headroom for high-output coils. Verify peak discharge and room
warm-up under load.

The [installed inline response review](docs/native-inline-monitor.md#changing-the-response-of-an-installed-inline-valve)
can apply early taper or low gain to a verified standard inline drawing.
It preserves
the existing connections and both limits. A separate confirmation, an idle
valve check and a fresh recoverable backup are required for this transfer.
[Backup identity checks](docs/native-application-transfer.md#final-identity-check-after-backup)
can recover individual unanswered properties after backup mode has ended.
The capture retains the missed reads and requires a full identity match.

[Grouped post-transfer verification](docs/native-inline-monitor.md#recovering-a-verification-read)
can repeat one unanswered file read after the controller acknowledges
the image and ends the restore. The backup still needs to match the
reviewed application.

[Grouped transfer checks](docs/native-inline-monitor.md#recovering-a-preflight-read)
can repeat an unanswered station or priority read before a download.
The tool records recovered reads and keeps the original checks for a
changed device, active command or occupied identifier.

The [valve connection review](docs/native-inline-monitor.md#connecting-the-observed-proportional-valve)
can also qualify slower routed replies when the controller reports the same
countdown before and after reading the proposal. The option remains bound
to the reviewed transfer. The airflow, temperature and valve checks still apply.

For [large observations on slow trunks](docs/native-inline-monitor.md#allowing-for-long-serial-preflight-checks),
the service can reserve additional time to finish a preflight already in
progress. The one-use review still expires for submission at the original time.

The [airflow communication checks](docs/native-inline-monitor.md#brief-communication-outages)
can recover from a brief loss of replies on a busy serial trunk. Evidence
retains the missed polls, timing and all received values. No controller
write is retried by this check.

The [alternating pulse option](docs/native-inline-monitor.md#using-alternating-pulses)
uses the original two pulse timers on supported inline reheat drawings.
It handles a timer update that arrives ahead of the next airflow sample.
The observation and control drafts must use the same method.

The [airflow indication check](docs/native-inline-monitor.md#checking-the-airflow-decision)
compares the controller's decision at the flow threshold against thirty retained
samples. The original exact comparison remains available. A match at steady
flow describes that condition only. Test the transition and the protected
valve output separately.

The [inline reheat draft](docs/native-inline-monitor.md#testing-a-grouped-observation)
offers separate stall timers when the pulse countdown can update ahead of
the sampling clock. The method carries through local review, grouped
observation and valve review. The original method remains available.
Commissioning still requires a verified restart and a running comparison
before connecting the valve.

The [grouped timer check](docs/native-inline-monitor.md#checking-the-timer-durations)
compares configured and effective durations on either side of the observation.
Apply it to the selected firmware before relying on short stall timers.

The [review after a verified return](docs/native-inline-monitor.md#reviewing-a-timing-change-after-a-verified-return)
can reuse both recent sampling trials for a new observation with separate
stall timers. It requires the original output connections, exact recovery
and a new controller backup. Any new timing method still needs a fresh
runtime comparison.

The [30-second observation](docs/native-inline-monitor.md#measuring-time-on-the-controller)
can read two earlier sample slots when the route crosses clock changes.
Both the diagnostic and grouped checks retain the same request size and
verify the selected addresses again on replay.
Centered observations on slower routes also vary their timing to
obtain a second independent reading within one countdown second.

Both [read-only inline observations](docs/native-inline-monitor.md#measuring-time-on-the-controller)
can retry one missing File 3 reply when explicitly requested. The receipt
records the extra read. Grouped observations can opt into two or three
extra reads at distinct offsets, shared across both comparisons. Every
returned file must still match the installed program.

The [inline sampling check](docs/native-inline-monitor.md#measuring-time-on-the-controller)
now distinguishes station verification timeouts from gaps in the measurements.
Controller-time reads bound the wait for the selected station's identity
at both ends of each observation.
The [recovered restore check](docs/native-application-transfer.md#verify-an-elapsed-time-after-an-interrupted-restore)
lets an operator verify a single unsaved elapsed counter after a successful
recovery. It requires a complete restart record and two independent
post-recovery captures before the installed timer workflow can save the
existing value once. The original interruption remains in the receipt.

[Saving an existing elapsed time](docs/native-application-transfer.md#save-the-existing-elapsed-time-on-the-installed-program)
supports both the FX-PCV1630-0 and MS-VMA1630-0 on 6.2.2.6 by default.
For an acknowledged installation on 6.2.0.1054, the client can select
that exact firmware in the installed review. This option is covered by
isolated protocol tests. The returned-clock procedure stays on 6.2.2.6. Repeated
matching captures, inactive state and an unchanged command history are
required before saving the existing seconds on either model.
An [inactive priority check](docs/native-application-transfer.md#verify-an-existing-inactive-priority-during-an-elapsed-time-review)
can also verify that an existing inactive command remains in slot 16
throughout the operation. The default still requires an empty array.
[Elapsed-counter inspection](docs/native-application-transfer.md#brief-interruptions-during-the-counter-check)
can repeat an unanswered property read during verification and record the
interruption without repeating a backup or clearing a storage discrepancy.
An installed counter review can also request bounded recovery for its
preflight property reads. The plan and dispatch event record the attempts.
The same limits apply when the operator also verifies an existing
inactive command at priority 16 on either supported controller.
The [file exchange deadline](docs/native-application-transfer.md#file-exchange-deadline)
accounts for synchronous pre-dispatch verification and recording so a
local delay cannot consume the controller's response window.
The application service also aligns the BACnet and host reply timers for
each reviewed File 3 block. It waits up to 15 seconds for a matching reply
and keeps the single-dispatch rule and existing recovery checks.
During [pending readback](docs/native-backup-failures.md#recover-one-lost-verification-read),
an operator can allow up to three extra reads for separate missing file blocks.
The existing one-read allowance remains the default when recovery is enabled.

GitHub is the authoritative implementation baseline, including its newer field
work and controller-centered interface. Future work starts from current `main`,
preserves its graphics and behavior, and adds one reviewed feature or small
coherent group per PR. The older Mac checkout is a source of ideas and historical
evidence, not a replacement implementation to merge wholesale.

This roadmap supersedes the older local roadmap based on `6af07d9`. It captures
the planned work, its order, dependencies, interface placement and acceptance
conditions. It does not change application behavior or claim that planned work
is implemented. Items are ordered within each group by usefulness for configuring,
testing, deploying and verifying controllers. Johnson Controls FX/Metasys comes
first; other manufacturers follow after independent JCI work or blocked work has
been addressed.

### Added priority: SCT and JCT parity

Following the qualified and merged retained native restore delivery in PR #330,
continue the [detailed SCT/JCT parity plan](docs/sct-jct-parity-roadmap.md).
Its 48 work packages cover six shared foundations, 24 SCT engineering and
deployment packages, and 18 JCT archive/graphics/administration packages. The
[machine-readable backlog](docs/sct-jct-parity-backlog.csv) records dependencies,
acceptance and source evidence. These packages are planned work, not additional
implemented criteria or a replacement for the existing register.

Start with the operation/evidence inventory, portable project/original retention,
typed site-object model, source-bound explorer, diagnostic reports and local
comparison. Continue into point/source editing, spaces/equipment and graphics,
then independently qualified supervisory logic, native capture/deployment, job
orchestration and synchronization. Keep useful local engineering independent of
missing vendor-format fixtures. Preserve the existing controller/file workspace,
teal graphics guidance and one-feature-per-PR delivery. SCT/JCT parity is the next
JCI priority; the remaining original JCI and other-brand work stays on this roadmap.

SJ-01 now has a [first read-only source/operation slice](docs/jci-engineering-source-inspection.md) in Help. The package remains partial: native archive/graphics decoding and exhaustive manual/fixture mapping are not completed by a reader match. Source fingerprints, explicit partial coverage and exact report downloads preserve controller/file drafts and grant no field authority.

The [delivery-order table](#delivery-order) includes this priority. Before starting
overlapping source, JCT connection or NAE capture work, review the
[open-PR coordination map](docs/sct-jct-parity-roadmap.md#coordination-with-open-prs).
It maps PRs #327, #329, #332, #334 and #335 to the parity packages. Reuse compatible,
qualified code after integration; draft investigations do not grant completed
capability credit. Preserve existing project revisions, readers, Changes/History
and field-transfer services as those packages expand.

The public requirement register currently records 212 scoped criteria: 158
implemented, 46 partial and eight pending. Those 54 partial/pending rows are
cross-referenced in [the roadmap backlog](docs/roadmap-backlog.csv), together with
additional preserved ideas and workspace gaps. These counts describe the existing
register, not the entire current feature set: some older gap text predates native
commissioning. The backlog preserves those original statements and adds current
scope qualifications rather than silently granting or removing support.

The separate local manual inventory contains 2,343 entries. Many are unassessed,
overlap reusable primitives, or describe already implemented subsets. They are
an evidence inventory, not 2,343 missing features. Reassess before adding work.

## Keep the current interface contract

Implementation progress: **UX-01 has a verified first IPv4 slice** under
[UI-MONITOR-CTX-001](docs/controller-monitoring-context.md): selected-controller
field recording and single-log history now retain the complete target and
captured interface, discovered objects and original saved evidence. Selected
serial field recording and single-log history now have a separately qualified
software profile. Physical bus/BTCVT and other profiles remain under PORT-01. The
following work packages retain their remaining scope; this does not mark the
broader monitoring/transport roadmap complete.

[AGENTS.md](AGENTS.md) and the [workflow style guide](docs/workflow-style-guide.md)
remain the design authority. The deliberate changes in `32d0887`, `dff2273`,
`20eff81`, `847b5b4` and `f43fe8d` are part of the baseline to preserve.

- Start with **Connect to a controller** or **Open a CAF file**. A known address
  can skip discovery; offline editing and saving never require a connection.
- Keep the selected controller, exact interface/router/network/station/Device
  identity, verification age, current file and source visible. An open interface
  and a responding verified controller are different states.
- Add functions within **Overview**, **Points & I/O**, **Program**, **Schedules**,
  **Trends & Alarms**, or **Changes**. Keep reusable assets in **Library**,
  cross-session records in **History**, configuration in **Settings** and research
  in **Help**. Do not restore feature tiles or add a destination per feature.
- Retain explicit **Edit**, **Simulate** and **Commission** modes. Connected
  views acquire the selected controller's actual data; a local CAF or sample graph
  must never silently populate a live view.
- Reuse the authoritative target instead of asking for its address again. Target
  changes retire pending results and write reviews, preserve local drafts and
  leave uncertain operations attached to their original station.
- Discover inventory and capabilities across protocol/format families. A model
  name or expansion count must not select a fabricated point list or substitute
  application. Documented capacities are supplementary compatibility evidence.
- Use focused views, searchable engineering tables, progressive disclosure and
  one visually primary action. Put raw protocol details and hashes in Details.
- Preserve teal accents, neutral surfaces, clear borders, 8/16/24 pixel spacing,
  readable 14–16 pixel body text, aligned numbers, explicit units, visible focus
  and labelled controls. Status colors require text; offline remains neutral.
- Use precise action labels such as **Open controller**, **Save CAF copy**,
  **Review change**, **Apply to controller**, **Read back** and **Release override**.
  Saving a local file does not imply a controller write.
- Field changes follow **Edit → Review → Apply → Verify**. A common Changes view
  is not an atomic batch. Preserve source checks, one-use reviews, transaction
  limits, ownership and durable recovery.

State mapping declarations and standard instance proposals now have
[workspace draft continuity](docs/workspace-draft-continuity.md). Navigation
retains unreviewed work and imported provenance while retiring reviews and
allocation confirmations. Instance text stays with its exact route/interface;
verified Apply or explicit readback clears only its matching completed proposal.
This is in-memory workspace retention, not durable draft storage across reloads.

Native CAF scalar proposals have separate [saved draft checkpoints](docs/caf-scalar-draft-recovery.md).
Explicit save and restore preserve unfinished raw text across restarts, bound to
the original CAF hash and guarded checkpoint revision. These checkpoints do not
include other native edit families or restore field reviews.

## Existing capabilities to preserve and credit

The [application File reader](docs/bacnet-files.md#service-contract) offers
an optional longer read window for one selected File on a slow route.
The existing identity, metadata and completeness checks still apply.

[IP route-change qualification](docs/ip-route-change-qualification.md) now
exercises the genuine guided workflow against two authored routed controllers
with the same Device instance. It preserves the bind and verifies each selected
route. A suspected extra-field product error was traced to inaccurate simulated
status; those fixtures now follow the real IP contract. Production connection
and strict server-admission code remain unchanged.

[Unfinished exception import](docs/unfinished-exception-import.md) now restores
source-bound raw exception text after reload. Strict file/source/buffer checks,
explicit replacement refusal and existing no-eviction workspace limits preserve
partial numeric/time/String/date work without creating native or field authority.
File provenance stays separate from reviewed encoding proof. Separately qualified
[numeric/String weekly recovery](docs/unfinished-weekly-recovery.md) and
[Calendar text recovery](docs/unfinished-calendar-recovery.md) now preserve their
own exact source-bound raw buffers after reload. They retain existing workspace
limits, require explicit discard before replacement and never restore review or
field authority. [Native identity text recovery](docs/unfinished-identity-recovery.md)
now restores name/instance proposals for the same interface configuration and
exact route/Device/edit kind, verifies locally retained original backups and
keeps receipt/recovery references unverified. It restores no plan, confirmation
or field authority. All four recovery families retain separate native admission
and physical acceptance requirements.

[Native review cancellation](docs/native-review-cancellation.md) now retires owned
completed Calendar and numeric/String weekly reviews, including weekly workspace
lifecycle changes. Invalid returned previews also retire their owned server
review. Valid Apply, active-write uncertainty, unrelated reviews and immutable
historical receipts retain their existing contracts. The original profile/rule
seals and journal formats stay unchanged.

[Matching weekday assistance](docs/calendar-weekday-assistance.md) now supplies an
explicit civil-date action in shared Calendar and exception controls. It changes
only the selected weekday for a complete valid date, preserves wildcard/unfinished
text, and uses the existing edit/review retirement path. It queries no clock or
field interface and changes no native profile or deployment authority.

[Native Schedule exception deployment](docs/native-schedule-exception-deployment.md)
now adds fresh selected-controller review, one whole-array write attempt, exact
static context/Calendar identity/revision checks, an independent durable journal
and separate explicit read-only reconciliation. The local exception editor keeps
unfinished work through lifecycle changes and late receipts. This is simulated
plain IPv4 direct/routed software qualification; physical acceptance, Calendar
contents/evaluation and context/link editing remain pending under SCH-01–SCH-03.

[Native Schedule exceptions](docs/native-schedule-exceptions.md) retain their
separate local source/review/exact export/import profile. Typed periods, values,
priorities, order and modern captured week patterns retain native proof and
source-specific unfinished buffers. This local profile queries no references and
issues no field authority; deployment uses the independent profile above.
Existing weekly/String and Calendar rules and writers stay separate.

[Calendar range admission](docs/native-calendar-date-ranges.md) now distinguishes
fully specified or wholly unspecified DateRange endpoints from broader Date
patterns before new field review and request encoding. Invalid new ranges create
no field reads or write authority. Original sources, local exports, no-change
observation and historical receipt readback remain useful without granting a new
write. This does not complete general context/link editing or schedule evaluation.

[Native identity draft capacity](docs/native-identity-draft-capacity.md) now
retains unfinished name/instance contexts without evicting earlier work. Empty
views and passive receipts use no slot; a full 32-context cache refuses new work
until explicit discard. Retained-source inspection and raw-text JSON export do
not change the selected controller or grant field authority. Original backups
and journals stay independent; durable draft storage/import remains separate.

[Weekly workspace continuity](docs/native-weekly-workspace-continuity.md)
now retains exact unfinished numeric/time/String rows and imported provenance by
capture, Schedule and day through task and surface navigation. Bounded buffers
refuse replacement at capacity; explicit discard frees only the selected day.
Restoring local work never restores a field review. Reload persistence remains
an explicit export/import workflow; this does not complete wider scheduling.

[Omitted-field datatype qualification](docs/native-omitted-field-qualification.md)
now guards fields newly materialized by native transfers. Unknown or mismatched
application types retain their original snapshots and block transfer review.
[Parallel draft setting retention](docs/native-omitted-field-qualification.md#retaining-settings-in-a-parallel-reheat-draft)
checks paired descriptions and output restore masks together with saved
location and typed configuration fields. Both drawing variants preserve
the active values. Export requires a new review after a directory change.
[Saved output inspection](docs/native-application-transfer.md#compare-saved-output-settings)
compares native output endpoints, terminals, stroke times and command restore
bits in a local drawing and its saved parameters. Open the comparison under
Program → Native backup defaults or run it locally from the command line.
Physical response, active commands and transfer checks require separate evidence.
[Backup failure diagnostics](docs/native-backup-failures.md) retain both a failed
File read and unconfirmed cleanup. Standalone captures can opt into bounded
recovery of unanswered metadata reads and one file block. State commands
are always sent at most once.
[Legacy actuator state verification](docs/native-legacy-actuator-state.md)
separates one version-scoped changing saved counter from fixed configuration and
shows both values in existing receipts. Exact application bytes and all other
preservation checks remain required. These scopes do not establish arbitrary
native generation or physical acceptance.

[Original native recovery readback](docs/native-original-recovery-readback.md)
now distinguishes complete original-image/settings recovery from applying the
proposed change. Fresh identity, operational status, full image/settings and
published point-name checks precede lock release. Failed intent/results remain
immutable with appended proof; readback does not send a recovery application.
The [additional qualification](docs/native-original-recovery-qualification.md)
also preserves newer local captures and proposals during older receipt readback.
Broader restore orchestration and physical acceptance remain separate.

[Schedule deployment selection](docs/native-schedule-controller-selection.md)
now binds preview, Apply and receipt readback to the exact controller and route
shown in the workspace. Foreign captures remain useful for local review/export,
and original receipt evidence remains available offline. Target transitions
retire authority without changing the weekly/String wire services. The separate
weekly workspace continuity now retains unfinished buffers across navigation;
export remains necessary before reloading or restarting the application.

[Live flow calibration readback](docs/native-runtime-calibration.md) separately
reports one qualified calculated output from each discovered native Flow
Primitive. Stored-image/settings verification does not imply live calibration
equality. Missing/unavailable values and the read budget remain explicit; no
calibration command or old-value write is introduced. This does not complete
physical calibration, actuator tests or general runtime verification.

[Native point-name editing](docs/native-point-names.md) now belongs to the
selected point's Configuration within Points & I/O. It preserves the existing
point identifier, logic references, I/O setup and other merged settings, and
requires both full native readback and the published BACnet name to agree.
Bounded drafts refuse eviction; exact review/operation/receipt ownership and
uncertainty recovery remain explicit. This does not allocate points, move
terminals, rename supervisor objects or complete general native authoring.
The separate [recorded point-name ledger](docs/native-point-name-ledger.md) now
shows attributable before/after metadata in Changes and History without querying
live names or reopening backups. Its tool link retains the current controller
and requires the user to choose a point for any fresh operation.

[Previous point-name recovery](docs/native-point-name-recovery.md) now derives a
local proposal from verified original receipt/backup evidence and an exact current
point source. The web workflow preserves ordinary name text separately, stages
the previous name explicitly, and requires a new confirmed transfer and complete
readback with durable origin binding. JCI-10 remains partial overall; general
application rollback remains separate. The [recorded point-name recovery
lineage](docs/native-point-name-recovery-ledger.md) now separately projects known
origin/child bindings and local parent-ID search in Changes/History without
revalidating originals, parents or field state.

Native parameter preservation now handles qualified repeated unsaved runtime
slots, restores typed saved properties omitted from existing application records,
and resolves only exact declared logical root references across assigned Device
instances. Binary event timestamp slots now retain their validated original epoch
as runtime evidence instead of synthesizing an integer application default;
other saved settings still merge and read back independently. See the
[timestamp qualification](docs/native-runtime-timestamp-qualification.md).
Already-present unqualified date/time encodings and wider runtime schemas need
their own preservation evidence. [Post-restore readiness](docs/native-restore-readiness.md) performs
bounded identity/status reads after a validated commit ACK before full native
verification, without repeating the transfer. Preserve these contracts and their
[additional UDP and recovery regression checks](docs/native-transfer-regression-validation.md).
This extends the existing preservation scope; it does not complete arbitrary
logic/hardware generation, broader restore, other transports or physical acceptance.

[Native Calendar date drafts](docs/native-calendar-drafts.md) add a separate
source-qualified local Date_List editor for captured Date, DateRange and WeekNDay
entries. Exact original/native bytes, stateless reviewed JSON export/import and
source-specific unfinished workspace buffers are retained without field traffic.
Newer week patterns explicitly retain their protocol-revision requirement.
This is the first Calendar authoring slice of SCH-01. A separate
[Date_List transfer backend](docs/native-calendar-write.md) now adds fresh exact
source/target checks, actual protocol-revision qualification, one-use dispatch,
durable intent/results and independent readback/reconciliation. It preserves the
local-only draft boundary and all older weekly authorities. The
[Calendar deployment interface](docs/native-calendar-controller-deployment.md)
now integrates that API into the selected-controller Calendar editor with
explicit fresh review, one-use Apply, immutable receipts, interrupted-intent
recovery and separate read-only reconciliation. Target, source, interface,
navigation and visibility transitions retire field authority while preserving
local dates and original evidence. Special-event/context/link editing, timezone
evaluation and physical acceptance remain separate; SCH-01–SCH-03 stay partial.

[Schedule inventory continuation](docs/schedule-inventory-continuation.md)
retains a verified controller's last completed Object_List offset after a
deadline or cancellation. Preparing the next page changes the form only;
another explicit read is required. Previously discovered objects with unread
fields still require separate explicit selection. This does not complete SCH-01
or imply a coherent controller backup.

[Read-only native backup integrity diagnostics](docs/native-backup-integrity.md)
now expose damaged/unpublished storage entries independently of the ordinary
catalog and check selected original file sizes/hashes. They retain all originals,
quotas, receipts and source eligibility checks. A local hash match is not program
validation, an atomic snapshot or controller restore acceptance.

| Existing scope | Baseline to retain | Remaining boundary |
| --- | --- | --- |
| Controller workspace | Two entry paths, router/trunk explorer, verified opening, authoritative target, persistent CAF context, explicit local/live source selection | Finish older views' target integration and responsive drawers; do not redo the workspace |
| Actual controller data | Discovered inventories, live values/quality, application metadata, native tagged-MOI diagrams and separate live block reads | General native diagram editing and full logic generation remain separate |
| Native JCI identity commissioning | Vendor-5 MCE/tagged-MOI backup, typed instance compilation and connected application transfer/readback; separate name-only editing | This is a narrow verified operation family, not arbitrary CAF/MOI logic compilation or unrestricted application replacement |
| Preservation and recovery | Original application/Static/Dynamic captures, fresh parameter merge, exact application and parameter preservation checks, one-use reviews, durable uncertain receipts | Extend each new edit type with its own typed contract and recovery proof |
| Routed operation budgets | Existing 1,800-second overall native operation budget, 900-second review lifetime, four-second individual File limits and one dispatch | Measure future profiles; do not add hidden retransmission or widen limits to hide failures |
| Hardware and offline CAF work | Saved surveys, archive correlation, candidate spare-input/voltage/relocation plans, guarded existing CAF terminal edits and direct MS/TP software integration | Physical wiring, electrical suitability, broader allocation and native hardware deployment remain distinct |
| Portable programming | Graph editing, simulation, reusable activities, equipment foundations, conformance tests and qualified native/interchange subsets | Full manufacturer sequences, proprietary semantics and physical acceptance remain incomplete |

The native transfer documentation records one physically acknowledged and
verified application transfer, with operational status and exact expanded
application readback. Preserve that positive evidence without generalizing it to
every controller. Name-only commissioning has its own implementation and
preservation contract; do not infer a separate physical rename result merely
from merged code. The user's field-tested baseline is preferred, while exact
coverage continues to be recorded per operation and target.

Relevant current contracts:
[workspace](docs/controller-workspace.md),
[device-driven architecture](docs/device-workspace-architecture.md),
[native transfer](docs/native-application-transfer.md),
[settings preservation](docs/native-settings-preservation.md),
[controller names](docs/controller-name-commissioning.md),
[parameter storage](docs/native-parameter-storage.md) and
[read-only batch observation](docs/batch-controller-observation.md).

## Preserve the older local ideas without restoring older code

All 31 affected files in the original Mac checkout were privately copied and
hashed before this planning work. The original checkout remains unchanged. Do
not publish local state, credentials, source controller archives, site results,
vendor binaries or downloaded manuals as roadmap fixtures.

| Idea/source | Treatment going forward | Placement / planned work |
| --- | --- | --- |
| Hardware survey, saved evidence, archive/live correlation, spare-input and voltage/relocation planning | Already present in newer forms; retain their evidence and extend specific gaps | Points & I/O; IO-01–IO-04 |
| Guarded offline CAF terminal changes and draft protection | Already implemented in a narrow profile; preserve source/preview guards and separate-copy meaning | Program / CAF hardware; Changes; JCI-04 and IO-02 |
| Router handoff and pausing old observations after an interface change | Preserve intent in the newer continuous workflow; do not restore ambiguous “Use” controls or the old monolithic Connect view | Router/trunk explorer; UX-01 and QA-02 |
| `inventory_feature_review.py`, `ocr_feature_review.swift`, `build_feature_review.py`, `prioritize_feature_review.py` | Port useful tooling after removing dated directories and absolute machine links; retain citations, hashes, OCR confidence, ranking and formula escaping | Parameterized developer tools and Help; REF-01–REF-03 |
| Dated native-research and workflow-coverage notes | Preserve useful distinctions and evidence leads; rewrite current operation coverage instead of copying obsolete “no native Apply” or “no serial survey” claims | Help and versioned capability evidence; BASE-01 and REF-03 |
| Browser → production HTTP → independent real loopback BACnet peer → changed sensor on a later survey | Retain missing end-to-end assertions with random identity and proof of zero writes; adapt selectors to current workspace | Existing browser/acquisition suites; QA-02 |
| Nondefault router ports, route propagation, reopen/pause and no implicit discovery on selection | Extend existing workflow/scan tests only where coverage is absent; avoid duplicate test harnesses | Existing connection/workspace suites; QA-02 |

Three preserved files already match GitHub byte-for-byte, 19 paths exist in newer
or different forms, and nine paths are absent. The absent paths are the four
research scripts, two dated notes and three test/support files above. Their ideas
are retained here; their old implementation is not automatically approved for
import. In particular, old October 20 notes must not override current native
commissioning or direct serial survey behavior.

## Delivery order

SCT/JCT parity is the next JCI implementation priority after retained native
restore. Baseline and workspace checks remain prerequisites for each affected
slice. The detailed parity sequence orders the work within its row; the remaining
JCI, shared and other-manufacturer groups retain their place below it.

| Order | Work group | First deliverables | Dependency / completion gate |
| --- | --- | --- | --- |
| 0 | Baseline and evidence | BASE-01–BASE-03: reconcile old claims, preserve current tests and retain local ideas | Current GitHub baseline remains authoritative; no old code/layout replacement |
| 1 | Workspace coherence and acquisition reliability | UX-01–UX-04, QA-01–QA-02 | Complete target propagation, source isolation and regression coverage before broad new UI |
| 2 | SCT/JCT parity: next JCI priority | SJ-01–SJ-06, SCT-01–SCT-24, JCT-01–JCT-18, following the [detailed sequence](docs/sct-jct-parity-roadmap.md#delivery-order-after-the-active-feature) | Review overlapping PRs before adding code; reuse qualified scopes and retain independent native codec, transfer and physical acceptance gates |
| 3 | Remaining JCI configuration, native engineering and hardware | JCI-01–JCI-07, JCI-09–JCI-10, IO-01–IO-04 | Reuse current adapter; supported typed edits, allocation, compilation and transfer expand independently |
| 4 | JCI schedules, application families and commissioning | SCH-01–SCH-03, SEQ-01–SEQ-07, JCI-08 | Build on existing portable foundations; target/code acceptance remains explicit |
| 5 | Shared semantics, diagnostics and portability | RUN-01–RUN-05, QA-03, PORT-01–PORT-03, REF-01–REF-03 | Small useful groups can proceed while a native or hardware dependency is unavailable |
| 6 | Remaining manufacturers | ALC-01, HON-01, TRI-01, SED-01, TEM-01, REF-04 | Each adapter has its own format/runtime/transfer and physical acceptance evidence |

Within a group, implement one feature or a coherent small set, test it, update
its criteria and submit a separate PR. Work that needs unavailable hardware or
new source evidence does not stop independent tasks. If a necessary question is
unanswered after 15 minutes, record the dependency and move to independent work;
elapsed time does not answer the question or authorize a dependent field write.
Bluetooth physical acceptance remains deferred until the adapter is available.

## Johnson Controls FX and Metasys: configure first

The [failed inline transfer return](docs/native-application-transfer.md#return-a-failed-inline-trial-to-its-original-program)
uses the pending operation’s pre-transfer image for two failure cases.
Verify the exact interrupted prefix or the complete acknowledged program
on a station that failed to start. Both require a fresh review and a
separate recovered-original result after startup. A larger original needs
a matching application capacity read during review and before transfer.

The [interrupted restore workflow](docs/native-application-transfer.md#recover-an-interrupted-retained-application)
permits a single reviewed restart of a retained application transfer from
byte zero after an interrupted File 3 write. It requires Download Required,
the original identity, intact backups, an exact live prefix and the original
unresolved receipt. Verify the application and incoming commands separately.

The [elapsed time recovery check](docs/native-application-transfer.md#save-the-existing-elapsed-time-after-a-clock-return)
adds a service operation for one pending original return on FX-PCV1630-0
6.2.2.6. Acceptance requires an unchanged inactive binary point, matching
original and live elapsed seconds, and a new backup showing exactly the saved
counter update. Keep other releases and general elapsed editing separate.
The [installed counter check](docs/native-application-transfer.md#save-the-existing-elapsed-time-on-the-installed-program)
also covers an acknowledged inline program or retained application on that
profile. A second capture, a verified pre-transfer saved value and exact
same-value confirmation can preserve the new installation without a restart.
The installed counter review can opt into one replacement read per backup
for a lost file reply. A saved-value change still invalidates that review.
It can separately allow a longer response time for identity reads of the
selected Device. Other stations and subsequent operations retain their defaults.
The [flow offset check](docs/native-application-transfer.md#flow-offset-check)
can distinguish a new controller-calculated airflow offset from an
unexpected change during elapsed counter verification. It requires an
independent live match and preserves the original byte checks.

The [verification backup](docs/native-backup-failures.md#recover-one-lost-verification-read)
on a reviewed inline monitor or original application return can request
one lost file block again after the controller acknowledges the transfer
and passes readiness checks. The option defaults to off and applies to
one verification only. A pending result still requires receipt review.

The native editing prerequisite integration combines the supported local Real-default
file-copy editor (`FMT-SIGNAL-DEFAULT-COPY-001`) with explicit backup/readback
state effects (`COMM-NATIVE-EFFECTS-001`). Both criteria and scopes remain intact.
This integration enables no new default-value transfer. A separate operation
must review the effective saved value, merge fresh settings, preserve other
application bytes, and verify the edited application and effective settings after
transfer. General logic generation and physical acceptance remain separate.

`FMT-NATIVE-EFFECTIVE-DEFAULT-001` adds snapshot-based compilation of one existing
Real default after merging the retained native saved settings. Program shows
archive versus effective values and exports a source-bound compiled copy; no new
field-transfer operation is enabled. JCI-03 and JCI-09 remain partial overall.

The [native workspace integration](docs/jci-native-workspace-integration.md)
combines source capabilities, actual MOI/MOZ reading and native record inspection
with the default editors/compiler/transfer. Capability analysis distinguishes
local copies, a required native saved-setting snapshot and separately reviewed
transfer, while preserving draft and target ownership. These credits do not
complete general native logic or package/resource validation.

`COMM-NATIVE-DEFAULT-TRANSFER-001` adds a separate one-default transfer operation
with fresh selected-value checks, merging of other fresh saved settings, durable
single-attempt restore and full native/effective-setting verification. Its web
workflow stays in Program and retains uncertain receipts for readback without
replay. Direct and explicit routed IP are qualified against authored protocol
peers; physical acceptance, arbitrary graph edits, package/resource validation and
hardware reassignment remain separate. JCI-03 and JCI-09 remain partial overall.

| ID | Planned addition | Workspace | Acceptance / dependency |
| --- | --- | --- | --- |
| JCI-01 | Build an operation-specific protocol/format/release capability matrix from discovered identity, application structure, packages and retained evidence | Overview / Program; Settings for toolchains | Partial: [captured-source operation support](docs/application-operation-capabilities.md) and [native backup analysis](docs/native-backup-operation-capabilities.md) credit actual readers, saved merging and typed compilers while separating transfer preflight, general logic, packages and physical acceptance. The [typed batch](docs/native-default-batch-result-match.md) and [execution-order](docs/native-order-result-match.md) comparisons now add separate local recorded-result checks; continue package/release evidence, CAF correlation and other retained transfer outcomes |
| JCI-02 | Extend real CAF/MOI inspection and loss-preserving editable intermediate representation | Program | Partial: [actual MOI/MOZ reading](docs/moz-application-reading.md), [native record explorer](docs/native-record-explorer.md), [Boolean archive copies](docs/native-boolean-default-copies.md) and [effective Boolean compilation](docs/native-effective-boolean-compiler.md) expose recorded properties, exact bytes and scoped typed local edits. [Existing-wire source copies](docs/native-wire-source-copies.md) preserve the remaining expanded bytes, identities, ports, targets, order and layout. [Retained backup comparison](docs/native-backup-comparison.md) separately preserves original file, recognized engineering-property and unaligned metadata evidence without field queries. Continue the broader editable representation, units and typed golden edits; no general logic generation is inferred |
| JCI-03 | Implement general native logic authoring: typed parameters, new block identities, links, ordering and full compile/resource validation | Program / Library | Partial: [existing-wire source archive copies](docs/native-wire-source-copies.md) change one observed source index within the original width and independently reparse/preserve the remaining graph bytes. [Effective wire compilation](docs/native-effective-wire-compiler.md) separately merges retained saved settings before that edit and guards original graph structure. [Existing-wire transfer](docs/native-wire-source-transfer.md) separately guards fresh selected configuration and verifies full native/effective readback. Continue full-program transfer, broader typed authoring/new identities and full resource/package/runtime validation; no general compiler or physical acceptance is inferred |
| JCI-04 | Extend FX/Metasys and cross-release conversion with explicit semantics and package migrations | Program → conversion review | Every supported source/target pair has a loss report and round-trip/behavior evidence; reject unresolved semantics instead of dropping logic |
| JCI-05 | Implement executable native Enum/reliability/type mappings and restart/retention rules | Program / Library | Partial groundwork: [original native Enum code copies](docs/native-enum-default-copies.md), [local effective Enum compilation](docs/native-effective-enum-compiler.md) and [CAF Enum default copies](docs/caf-enum-default-copies.md) preserve typing, source metadata and actual captured numeric capacity. Verify set membership, executable codes, fallback, units, precision, reliability and state/restart behavior separately; labels or manual named sets alone do not supply native numeric bindings |
| JCI-06 | Add versioned package provenance, native schema migrations and destination resource accounting | Settings / Program validation | Source/package/runtime compatibility and actual RAM/flash/scan/I/O limits are explicit; no silent hardware-definition substitution |
| JCI-07 | Associate a local CAF/project with a connected application using actual identity and compatibility evidence | Program / Changes | Partial: [original CAF/native identity comparison](docs/caf-native-source-correlation.md) and [retained File comparison](docs/caf-native-file-correlation.md) retain actual root/record IDs, separate source families, source/route/coverage and contradictions. [Saved CAF/source references](docs/caf-source-references.md) preserve explicit user selections and original comparison evidence across restarts without granting program or compiler equivalence. Continue semantic/package compatibility and verified live application association; local files never supply live data implicitly |

### Test before JCI deployment

| ID | Planned addition | Workspace | Acceptance / dependency |
| --- | --- | --- | --- |
| QA-01 | Re-triage historical Schedule/String Schedule/source-filter/host-start and newly retained File/native-capture timeout failures against their exact source and original evidence | Developer checks; History for results | Preserve original failures; establish a concrete cause and repair before claiming fixed; a later pass is not an explanation |
| JCI-08 | Add calibration, balancing, actuator tests and target-specific online watch/force workflows | Points & I/O; Program / Commission | Preserve configuration, identify exact affected outputs and ownership, record readback and release/restoration; physical acceptance is separate |
| QA-03 | Extend native golden applications and reference-compiler/independent-runtime comparisons | Program validation; conformance tools | Cover changed logic, settings, resource limits, faults/restart and originals; use the existing direct native adapter where verified, and external CCT/PCT only where a particular route requires it |

Historical Source41 recorded 4,888 passes, one signed Schedule reference capture
failure and one intentional skip. It is historical evidence from a different
source baseline, not the latest regression result for `eee3836`. Retain its
original timing and evidence; do not mark it fixed by widening a timeout or by
asserting that newer native routed-transfer budgets repair unrelated Schedule
capture behavior.

The focused Calendar/Schedule diagnostic slice extends COMM-DIAG-001: an explicit
single-property trace accompanies the ordinary inventory and its exact original
export, without extra reads or timeout changes. Optional bounded observations at
the existing owned local UDP callback can retain a reflected frame discarded
before the native multiplexer, without changing source acceptance. Direct/routed
deliberate reference loss retains incomplete edit eligibility. Earlier signed primitive success
does not establish the historical Source41 cause; QA-01 remains open for that
cause and the separate String Schedule/source-filter/host-start investigations.

The focused Schedule and owned-UDP diagnostic branches are integrated with the
native Real/Boolean default and existing-wire compiler/transfer workspace. This
integration preserves the separate native capability profiles, source-bound
drafts and durable recovery paths. It does not resolve any historical missing
reply or promote local protocol qualification into physical acceptance.

### Deploy and verify JCI changes

| ID | Planned addition | Workspace | Acceptance / dependency |
| --- | --- | --- | --- |
| JCI-09 | Extend existing native backup/compile/transfer into each additional supported application edit and full-program workflow | Changes | Narrow Real, [Boolean default transfers](docs/native-boolean-default-transfer.md) and [fixed-storage Enum code transfer](docs/native-enum-default-transfer.md) preserve original application/settings, capacity, fresh selected-value guards, one-use typed intent and full readback. Enum meaning/membership remains unverified and previous-value recovery is separate. [Existing-wire source transfer](docs/native-wire-source-transfer.md) adds a separately reviewed graph edit with fresh configuration signatures, saved merging and full readback/recovery. Extend additional edits and full-program workflows separately; support is per operation/format, not all controllers |
| JCI-10 | Add supported restore/recovery operations and a broader post-change verification package | Changes / History | Partial: [Real-default recovery](docs/native-real-default-recovery.md) and the separate [Boolean-default recovery](docs/native-boolean-default-recovery.md) derive local previous-effective-value proposals from verified immutable receipt/source evidence, then require new confirmed one-use transfers and full readback while preserving other current settings. Read-only reconciliation comes first for uncertain outcomes; no automatic replay or assumed inverse write. [Existing-wire-source recovery](docs/native-wire-source-recovery.md) separately derives a previous connection source with current observed-pin/configuration/order/cycle/width proof and requires a new confirmed transfer. [Verified original-pin recovery](docs/native-historical-wire-pin-recovery.md) separately supports a missing current output pin using original connection evidence and unchanged current non-default source configuration, while retaining order/cycle/width checks and new confirmed transfer/readback. [Previous controller-name recovery](docs/native-controller-name-recovery.md) separately qualifies the original/current name-only evidence, preserves the instance and other fresh saved settings, and requires a new confirmed review/transfer/full readback with recorded lineage. [Previous instance recovery](docs/native-controller-instance-recovery.md) separately checks original and verified-after sources/static bindings, latent destination settings, a new reservation/collision/review/transfer and full readback with typed lineage. General application restore remains separate |
| IO-01 | Strengthen discovered hardware/live/archive correlation and candidate spare-input evidence | Points & I/O | Distinguish configured records, exposed objects, published capacities and physical wiring; missing points do not prove unused terminals |
| IO-02 | Extend validated terminal reassignment, electrical modes and cross-module/native allocation | Points & I/O / Program; Changes | [Native local universal-input allocation/mode editing](docs/native-inputs.md) adds source-pinned local copies and one-input native transfer with complete image, published-property and saved-setting readback. [CV output point assignments](docs/native-runtime-io.md#configure-an-output-point) support independent binary and proportional points and same-mode moves across compatible external terminals, including binary assignments on spare configurable outputs. [CV dry-contact configuration](docs/native-runtime-io.md#configure-a-dry-contact-input) adds assignment, terminal moves, polarity changes and independent state readback to the input workflow. Integral/SA allocation and new control-logic connections remain separate. Verify electrical capabilities, native references, package/resource limits and physical wiring; existing narrow CAF edits remain supported |
| IO-03 | Complete outdoor-air temperature/humidity voltage input engineering and supported deployment | Points & I/O | Sensor power, ranges, voltage mode/common/reference and scaling are explicit; any binary-point relocation has its own reviewed native change and restoration path |
| IO-04 | Verify a real unused-input/sensor change and post-deployment I/O quality | Points & I/O / Commission | Exact authorized target/terminal, backup and recovery; verify open-circuit/quality, scaling and actual wiring as applicable. Never infer native allocation from an ordinary point write |

Compatibility coverage must include the intended legacy FX-PCV/VMA 1630 and
cooling-only 1615 families when evidence and hardware allow. A target matrix
describes tested compatibility; it must not become a fixed model-selected live
inventory or an assertion that every release accepts the same application.

### Complete JCI application families and sequence acceptance

The [inline hot-water airflow interlock](docs/native-inline-airflow.md) covers the
controller's measured airflow permissive and proportional valve
command on the qualified custom application. Whole-equipment acceptance also
requires discharge-temperature protection and physical commissioning.
The [legacy VAV timing diagnostic](docs/native-inline-monitor.md) can verify
a captured external floating valve's two output terminals and stroke time
before installing its internal input and timer observations.
The grouped inline exporter preserves the native record hierarchy, the original
record order and the trailing root drawing. The grouped observation API can
stage the completed-second drawing after both full sampling trials and their
verified returns on the same program. It preserves existing valve connections.
The optional retained-register read can verify individual completed samples
when a slow network prevents observing every second directly. It requires
the same controller, an exact running drawing and a complete observed window.
Optional clock alignment schedules those reads between countdown changes.
It adjusts request timing on slow links to sample missed clock positions.
Optional controller timestamps bracket the calculation reads at the device
and separate network latency from elapsed controller time.
The centered option also schedules independent reads around the minute
boundary. It still requires evidence of an actual countdown rollover.
If alternating pauses miss every repeated second on a slow route, the
reader varies the spacing again after 150 seconds. Only two distinct
settled readings within the same second satisfy the repeat check.
The optional late sampling check requires two complete comparisons at
150 and 450 milliseconds. Each uses the same recorded time brackets.
It uses the same comparison for sampling monitors and the airflow history
in grouped observations. The service retains the timing brackets for replay.
When later readings complete a 30-second window, the replay also checks the
earlier reported averages. A stale result invalidates the observation even
if a repeat poll within that second agreed. The correction preserves the
original coverage requirements and the comparison for valid receipts.
Full-window and grouped observation reviews can overlap two independent
identifier reads. Each identifier still needs its own verified response during
review and again before transfer. An unanswered identifier read can use
its single retry when the BACnet client timer expires before the service deadline.
The [grouped readback](docs/native-inline-monitor.md#checking-the-proposed-valve-before-connection)
checks the actual drawing, 30 retained samples, protective limits and proposed
valve independently of the existing command. Its report distinguishes observed
conditions from tests that still require a change of load or sensor state.
The [grouped connection review](docs/native-inline-monitor.md#connecting-the-observed-proportional-valve)
can route those two signals to a proportional program after checking the
live observation again. It checks the extra port, saved parameters, original
destinations and command owners. The transfer receipt documents application
preservation. Operating response still requires a separate field check.
The connected output check accepts routed replies up to five seconds
when the controller countdown agrees before and after the signals. The
pre-connection timing criteria and the minimum settled count stay in place.
Optional heating permission readings distinguish a disabled heating input
from airflow and discharge lockouts when the loop requests zero heat.
The [inline monitor](docs/native-inline-monitor.md) also checks an explicitly
selected Unoccupied module behind a Not Set schedule on supported full
windows. Commissioning still requires independent confirmation of the
schedule owner and the actual command priorities after each restart.
The [parallel input inspection](docs/native-inline-monitor.md#inspecting-parallel-fan-inputs-before-a-draft)
lists recorded input assignments on format 60/60 and 62/62 applications.
It separates contact presence from a verified fan path. The
[FX release 60 floating valve drafts](docs/native-inline-monitor.md#fx-release-60-floating-valve-drafts)
cover inline and zone-state parallel local copies. Control reviews compare
the final connections and saved settings in both drawings. Captures with historical
box test data require a review package containing the three original files.
The [FX floating fan pilot](docs/native-inline-monitor.md#fx-floating-fan-pilot)
adds an opt-in grouped observation and valve transfer for FX-PCV1630-0
firmware 6.0.0.0165 with unchanged fan and occupancy totals. An isolated
peer verifies application transfer, readback and return. A field
observation transfer was acknowledged but failed to start. Keep further
deployment on hold pending diagnosis and verification of startup.
The [failed-start return](docs/native-application-transfer.md) also
covers this disabled observation when the original identity persists.
Power-cycle retention and historical test recovery remain open.
The [parallel reheat draft](docs/native-inline-monitor.md#reviewing-a-discrete-parallel-fan-box)
recognizes a discrete fan relay and its independent current input. The local
comparison verifies that only the proportional valve input changes. Live
qualification still requires matched fan feedback, transfer and restart checks,
and observed heat protection on each supported release.
The [variable-speed draft](docs/native-inline-monitor.md#reviewing-a-variable-speed-parallel-fan-box)
adds a local comparison for a parallel fan PID and independent current switch.
It considers the current and previous requests and speed together, leaving
the fan loop intact. Transfer, live proof and restart qualification remain open.
The [zone-state draft](docs/native-inline-monitor.md#reviewing-a-parallel-fan-driven-by-zone-state)
compares a local proportional valve change after an existing fan command
hierarchy. It requires independent current proof and preserves the existing
zone decision table. This profile has no field transfer path.
The [follower draft](docs/native-inline-monitor.md#reviewing-a-parallel-fan-with-a-master-controller)
checks all four saved master links and applies local current proof and
discharge limits to an incoming heat request. Live master identity,
freshness, transfer and restart qualification remain open.
The [parallel fan diagnostic](docs/native-inline-monitor.md#testing-a-parallel-fan-box-without-changing-its-output-connections)
can transfer a compact clock or airflow test on a verified idle fan box.
Review and apply check the independent fan points and automatic command
priority. These observation transfers preserve the original output wiring.
The [grouped fan review](docs/native-inline-monitor.md#check-the-complete-parallel-program-with-the-original-outputs)
can account for paired fan transitions between returned observation trials.
It compares the two historical intervals separately and records changes to
the saved PRAC proportional band and integral time on updated tuning blocks.
The transfer still requires a fresh capture with matching current settings.
The [fan counter check](docs/native-inline-monitor.md#check-whether-a-fan-cycle-is-missing-from-a-backup)
compares two live samples with the selected capture before transfer review.
It reports unsaved runtime separately from changed or inconsistent readings.
The [local fan history copy](docs/native-inline-monitor.md#save-a-local-copy-with-recent-fan-history)
uses a second pair of readings to carry measured totals into a separate draft.
[Paired fan history](docs/native-inline-monitor.md#carry-measured-fan-history-through-a-diagnostic-and-its-return)
can include those four measurements in a separately reviewed clock or
airflow diagnostic and in the return to the original program. Both
operations require explicit confirmation, a stable idle fan and a fresh
comparison. Independent field retention still needs verification.
When temporary occupancy also cycled, the grouped fan review can include
that point's elapsed time and change count alongside both fan points.
The valve and return reviews retain this selection and verify the saved
counters after restart. Field retention remains a separate check.
Grouped sampling reviews reopen both verified captures and distinguish
cycles carried through a return from those recorded since the return.
An optional paired review carries measured relay and current-switch
totals through a grouped observation with its original connections
and a separately reviewed return.
The [valve review](docs/native-inline-monitor.md#preserve-fan-totals-when-connecting-the-valve)
can retain those totals when the single heating connection is enabled.
It rechecks the two fan signals and ties the return to the original
backup and the confirmed valve receipt.
SEQ-01 still requires startup after
a controller restart and live verification of airflow sampling and valve control
on each target release.

| ID | Planned addition | Workspace | Remaining behavior / acceptance |
| --- | --- | --- | --- |
| SEQ-01 | Six qualified native VAV deliverables: FX and Metasys × cooling-only, inline reheat without a fan, parallel fan-powered reheat | Program / Library; conformance | Extend existing graphs with full required sequence behavior; independently verify native files, exact hardware/releases and project-specific 2025 Title 24 requirements. Inline reheat is not a series fan-powered box |
| SEQ-02 | Complete series-fan and dual-duct VAV variants | Program / Library | Occupancy recovery, variable fan/pickup options, calibration/balancing, reheat/discharge protection, flow/ventilation and native deployment |
| SEQ-03 | Complete single-/dual-deck AHU applications | Program / Library | Return/relief/exhaust coordination, ventilation/CO2/humidity/enthalpy, heat recovery, reset, staging, zones and native protection priorities |
| SEQ-04 | Complete fan-coil, heat-pump and unit-ventilator applications | Program / Library | Coil/fan/changeover/staging options, occupied/unoccupied behavior, frost/condensate/proof protection and native acceptance |
| SEQ-05 | Complete chilled/hot/condenser-water plant sequences and distributed signals | Program / Points & I/O | Staging, pumps/valves, demand, pressure loops, towers/HX/WSE and real supervisory mapping; current hydraulic role/capacity plans are not plant control |
| SEQ-06 | Finish shared thermal/occupancy/request activities | Library | Demand/local adjustment/fallback and bypass; flow/occupancy fan requests, native CO2 airflow reset, CW output/ramp and pulse/Add-8 reliability semantics; reuse existing activities rather than add duplicate cards |
| SEQ-07 | Add complete functional acceptance and AFDD/reference comparisons | Program validation / Commission | Independent expected trajectories, relevant G36/reference cases, fault/recovery and post-transfer behavior. Authored examples and simulator passes do not certify code compliance |

The [November 1 software qualification](docs/software-validation-2026-11-01.md)
records 5,796 distinct backend passes across the original full run and an
explicit-toolchain follow-up. It retains two unexplained BACnet File/native
capture timeout failures and one intentional skip. This is not a single-run
full-suite pass or a repair for earlier Schedule observations.

The [read-only retained-backup comparison](docs/native-backup-comparison.md)
compares original Files 3/11/12 and bounded recognized record/property evidence
without a controller query. It does not merge saved values, infer semantic
compatibility or supply the general restore operation still required by JCI-09.

The [native backup catalog](docs/native-backup-lifecycle.md) adds reversible local
archiving within the unchanged 128 active-capture limit. Original files and
transfer/recovery references remain available, including across restart. This
implements a bounded retention workflow; general controller restore and whole-state
portability under JCI-09/10 and PORT-03 remain separate.

The [original native backup ZIP importer](docs/native-backup-import.md) adds
explicit bounded local ingestion in the same History catalog. Original IDs,
metadata and Files 3/11/12 remain intact, conflicting IDs refuse, and local
provenance stays separate from original acquisition evidence. Identical imports
preserve active/archived state; known unchanged partial imports can resume.
This implements IDEA-NATIVE-BACKUP-ZIP-IMPORT-001 without restoring field
authority, receipts, credentials or pending transfers. General controller
restore and whole-state migration remain separate.

The [native application storage profile](docs/native-application-storage.md)
reuses native POSIX/Win32 safe file handles without changing original backup or
transfer formats. Current computer durability appears separately from original
capture evidence. This extends PORT-03 storage support, while whole-state
migration and physical transport acceptance remain separate.

## Workspace and shared features

| ID | Planned addition | Placement and acceptance |
| --- | --- | --- |
| BASE-01 | Reconcile current capability/validation statements and the old requirement gaps | Delivered [JCI operation evidence ledger](docs/jci-operation-coverage.md): native capture/instance/name credit, scoped Real/Boolean/wire profiles, serial acquisition and historical validation. General logic, hardware deployment, broad restore and exact physical qualification remain separate; BASE-02/BASE-03 continue |
| BASE-02 | Maintain the preferred GitHub baseline and preserve local source ideas | Private original backups plus reviewed idea mapping; no stale whole-tree merge, private data publication or graphics rollback |
| BASE-03 | Keep requirement IDs, evidence classes and dependency/acceptance status current | Update the public register when an implemented slice is verified; distinguish code, simulation, loopback, reference-oracle and physical results |
| UX-01 | Finish full target propagation to older trends and single-log history views | Trends & Alarms: use the complete authoritative ControllerTarget, discovered point choices and stale-result invalidation instead of repeated manual addresses |
| UX-02 | Consolidate a searchable change/receipt ledger | Delivered [read-only recorded Changes ledger](docs/change-ledger.md): local drafts, eight evidence families, exact original route/interface, recorded outcomes/readback, bounded search and recovery navigation. Actual canonical native default references, exact wire indices and recorded Real-recovery lineage/parent search now appear without field dispatch or parent/source revalidation. Remaining: centralize unapplied transient reviews and add providers when they gain retained journals. Separate adapter transactions remain separate |
| UX-03 | Implement responsive navigation and inspector drawers | Delivered [primary responsive workspace panels](docs/responsive-workspace.md): labelled menu/task/tool controls, controller explorer, graph and CAF properties; touch/keyboard focus, repeated selection, retained drafts and resize. Desktop teal tabs/columns remain; full-page manufacturer engineering forms keep their existing task layouts |
| UX-04 | Apply common source, unavailable-capability and recovery presentation | Partial: [native backup and readback effects](docs/native-application-transfer.md#backup-and-verification-effects) are explicit in controls and new evidence. [Source-owned graph inspector drafts](docs/inspector-drafts.md) now preserve unfinished parameter text by exact block/field/source across task/drawer changes. Complete source/capability/recovery presentation in remaining older task views |
| QA-02 | Preserve the useful local real-wire acquisition and route-handoff test ideas | Existing browser suites: random independent peer, actual HTTP/UDP, changed later sensor reading, nondefault ports, no implicit connection/write and no duplicate fixture stack. [CAF race/draft regressions](docs/caf-workflow-validation.md) now follow the current entry/task/save workflow and pin fixture imports; their original eight scenarios remain intact. The [CAF local-scenario harness](docs/caf-local-input-scenarios.md) now follows Open CAF → Simulate while retaining its exact original source, quality, revision and delayed-export assertions. [History evidence regressions](docs/history-evidence-downloads.md) now use current Trends & Alarms navigation and suspend a still-unvisited module while preserving all original numeric, seal, cancellation and delayed-response assertions; [Schedule inventory regressions](docs/schedule-workflow-validation.md) now use verified controller selection and actual request targets at desktop/compact widths, retaining original native-byte/seal, routing, cancellation, no-retry and stale-result checks |
| SCH-01 | Complete native Calendar/exception/context editing and source-safe destination linking | Schedules: preserve existing guarded weekly-day and qualified String Schedule Apply; add typed special events and actual target/time/priority semantics |
| SCH-02 | Complete occupancy/supervisory schedule integration | Schedules / Program: warmup/cooldown, countdown, exceptions, group requests and qualified native mappings |
| SCH-03 | Complete cross-platform schedule semantics and deployment | Schedules: explicit timezone/DST/facets/ORD/status differences, SCT/Niagara/CAF integration and per-target readback/physical verification |
| RUN-01 | Add actual-runtime-dt/live-duration timer contracts | Program / Library: versioned startup, dynamic-duration, reset, quality rollback and target-width behavior; preserve legacy fixed-cadence profiles |
| RUN-02 | Add versioned canonical-unit control/state/gain policies | Program validation: qualify finite-precision and F/C trajectory differences independently; do not silently alter existing PI/control semantics |
| RUN-03 | Complete native reliability, resource, force/watch and retained-state semantics | Program / Points & I/O: connect actual quality and target limits to engineering results; qualify break conditions and metering debounce/overflow/persistence. Labels and finite values alone are insufficient |
| RUN-04 | Extend trends, COV, alarms, notification and history integration | Trends & Alarms / History: discovered points, exact route/source, lifecycle/acknowledgment/retention, supported notification channels, transport/failure coverage and supported vendor services; retain existing webhook/ownership guarantees |
| RUN-05 | Extend bounded operation power leases | Settings / operation status: cover additional capture/transfer and host/VM/platform paths; retire owned resources, never change global power preferences or replay operations |
| PORT-01 | Complete physical serial, direct MS/TP and additional IP transport acceptance | Settings / connection flow: retain existing software/pseudoterminal support; verify adapter direction/timing, physical routing and each supported native transfer profile |
| PORT-02 | Implement verified BTCVT/Bluetooth compatibility; assess additional protocol families | Settings / connection flow: verify actual BTCVT protocol/driver/firmware before claiming support. Evaluate BBMD hosting, BACnet/SC, IPv6, extended MS/TP/N2/proxy support as separate bounded profiles; physical Bluetooth testing waits for hardware |
| PORT-03 | Complete portable engineering environments and toolchain delivery | Settings / distribution: qualify reproducible Mac/Windows installs, source-bound artifacts and safe project/state migration. Preserve the Apple-silicon Mac-to-Mac Windows VM/reference-tool option where needed; licenses, vendor assets, adapter drivers and private credentials remain separate. The current direct native identity adapter does not require that VM |
| REF-01 | Parameterize the local manual inventory/OCR pipeline | Developer tools / Help: optional Apple Vision OCR, documented PyMuPDF dependencies, deduplication/editions, page/section hashes and confidence; no hardcoded Mac folders |
| REF-02 | Publish reproducible feature reports and ranking tools | Developer tools / Help: HTML/XLSX/CSV/JSON, source citations, formula-safe spreadsheets, configurable roots and manufacturer/workflow priorities; no private source documents in Git |
| REF-03 | Reassess the manual feature inventory against reusable implementations | Help/docs: retain original 2,343 IDs and source restrictions; add current scope credit, remaining behavior and evidence, avoiding one block or tile per manual heading |
| REF-04 | Review reusable ASHRAE/BACnet, OpenBuildingControl and Belimo functions | Program / Library / Help: verify sequence references and sensor/protocol behavior; document format/runtime and physical constraints instead of treating all restrictions as removable |

## Other manufacturers after Johnson Controls

For each family, use **Configure → Test before deployment → Deploy → Test after
deployment**. Common UI and interchange do not establish native compatibility.

| ID / order | Configure | Test before deployment | Deploy | Test after deployment |
| --- | --- | --- | --- | --- |
| ALC-01 / 1 | Verified native editable-source bridge, EIKON/WebCTRL types, modules and I/O mapping | Actual supported compiler/runtime and semantic/resource golden cases | Supported application transfer, backup/recovery and supported online edits | Physical application identity, live quality, behavior and restoration |
| HON-01 / 2 | Spyder/CIPer product-family formats, native modules/types, packages and I/O | Correct compiler/runtime, package and controller limits | Supported upload/download and live changes with original preservation | Actual firmware/model execution, faults and readback |
| TRI-01 / 3 | Extend existing Niagara BOG subset to verified components, station services and migrations | Workbench/station runtime, stateful semantics, module signatures and dependencies | Supported station/package transfer and online changes | Native station behavior, schedules, links, permissions and recovery |
| SED-01 / 4 | Extend existing Sedona compiler/runtime/kit support to matching physical platforms | ABI/kits/resources, retained state, native components and target semantics | Physical Sox/application transfer and restart/recovery | Physical I/O and sustained native behavior; host SVM coverage remains separate |
| TEM-01 / 5 | Extend existing Control Basic conversion/compiler/interpreter to supported physical firmware and full-device scope | Calendar/VAR limits, scan cadence, memory and settings | Retain existing slot backup/replace/readback/compensating restore; qualify physical transfer/flash and broader configuration | Physical execution, timing, flash persistence and recovery |

“Universal conversion” remains the goal for supported semantics. Every format pair
must explicitly map types, units, quality, priorities, state, execution order,
schedules, dependencies and physical I/O. Unknown private semantics require a
loss report or refusal, never a plausible but incorrect exported program.

## Per-feature review and release checklist

1. Confirm the task is still missing on current `main`; record its requirement
   IDs, manufacturer/protocol family, supported operation and workspace location.
2. Define the smallest useful behavior and meaningful acceptance criteria. Reuse
   existing primitives, acquisition and design patterns; preserve current layout.
3. Verify both entry paths, target propagation, offline work, draft retention,
   target-change invalidation, partial/error/uncertain results and keyboard access
   when the change affects those workflows.
4. Run checks appropriate to the change. Use authored peers and isolated state
   for mutation tests; do not use live writes to test interface changes. Preserve
   original failed evidence and investigate actual failures before broad reruns.
5. For a native edit, verify original source, type/schema/package compatibility,
   capacity, intended binary/semantic delta, saved settings and readback. Broader
   field acceptance uses its own defined scope and evidence.
6. Update requirement/roadmap status and source-bound test results. Do not replace
   current coverage with old private counts or claim simulator evidence is field
   acceptance. Keep site data and secrets outside commits and public reports.
7. Submit one coherent PR against current `main`. Review the exact final source
   and preserve existing receipts, UI contracts and accepted behavior. Close a
   superseded PR with a delivery mapping rather than replaying older code.

This roadmap publishes the plan and preserved ideas only. Application source,
graphics and current field behavior are unchanged by its publication.


## 2026-10-31 JCI-02/JCI-03 delivery: signal default file copies

The new scoped `FMT-SIGNAL-DEFAULT-COPY-001` criterion is implemented. Program
provides reviewed local copies of existing finite Real Default Value fields in
fully framed native Input Float/Output Float records. Only the four expanded
payload bytes may change; originals, unknown records and metadata are retained.
Exact source/property/route/configuration/review ownership and explicit rounding
are checked before a digest-verified download. Draft text remains attached to its
original source and station. See [the profile](docs/native-signal-default-copies.md).

JCI-02 and JCI-03 remain partial overall. This delivery adds no field write or
native-file upload entry path, saved-parameter update, arbitrary parameter/logic
compiler, resource/package/release qualification, CCT reopen result or physical
controller acceptance. The current operation family does not require a vendor
runtime; general native compilation still needs independent acceptance evidence.

The scoped [signed Integer reader](docs/native-signed-integer-reading.md) adds exact
signed32 stored values under JCI-02, retaining opaque byte evidence for other
widths/structures. It grants no additional write or general logic capability.

[Native backup archive inspection](docs/native-backup-record-inspection.md) extends
JCI-02 to retained File 3 sources without a connection or recognized saved schema.
It retains acquisition identity errors and does not grant a compiler or field action.


## 2026-10-31 QA-02 delivery: actual scan/survey freshness

`QA-ACQUISITION-001` qualifies the real browser → production HTTP → actual UDP
peer path with random identity and changed input values. The peer reuses existing
workspace fixtures; no saved scan or mocked acquisition supplies the results.
The same-configuration reopen test exposed pending metadata automatically
restarting. The scan workspace now retires old owners and requires explicit
resume/reread/new scan after an interface/bind/epoch change, while retaining
original observations. Read-only peer request evidence and owned cleanup are
checked. Current controller-centered navigation and hidden target fields remain.

This implements a concrete part of QA-02 and preserves the original local ideas
without restoring older layout or dated source files. Other operation/transport
and physical acceptance remain independent. See [the scope and tests](docs/scan-survey-freshness.md).


## 2026-10-31 UX-01 delivery: selected serial monitoring

`UI-MONITOR-SERIAL-001` adds explicit selected-controller direct-MS/TP field
recording and single-log history to the earlier IPv4 context work. Actual
object-list/name choices, full original serial interface identity, before/after
Device/object checks, staged samples and exact historical byte evidence use the
existing open master. Changing source/cursor retires visible old pages, and a
newly admitted recording remains selectable before its first catalog entry.
Irrelevant IP route fields are hidden/cleared for serial controller selection.

This is an extension of the earlier selected-monitoring feature and is delivered
as a separate dependent PR. The broader UX-01/PORT-01 work remains partial:
physical RS-485/adapter/controller and BTCVT acceptance, other monitoring profiles
and additional native operations retain separate gates. No native application
write, generic API widening, automatic reconnect/resume, extra retry or timeout
expansion is added. See [the serial profile](docs/controller-monitoring-context.md).

## 2026-11-02 JCI-02 / UX-03 delivery: graphical CAF inspection

Program → CAF file → Logic now displays actual CAF blocks, named ports, arrowed
connections and nested activity/sequence navigation. Readable signal-flow layout,
source-specific view positions, search, upstream/downstream tracing and a
responsive stored-property inspector keep this work inside the existing file
workflow. Dragging native ports stages the existing guarded source-substitution
or prototype-connection export between existing blocks; original archive data
stays separate from the local view and proposed wiring.

Authored backend/browser fixtures cover nested identities, source isolation,
delayed property responses, view-only moves and exports that preserve native
object inventory, positions and order. Local private-file checks supplement these
fixtures without committing controller files or site data. No new native block
creation, complete program compiler or controller download is added. JCI-02 and
JCI-03 remain partial. See [the graphical workspace and guards](docs/caf-native-graph.md).

## 2026-11-02 JCI-02/JCI-03/JCI-05 delivery: original Enum code file copies

`FMT-NATIVE-ENUM-DEFAULT-COPY-001` adds reviewed local copies of actual class
528/529 Enumerated Default Value (3113) fields. The compiler retains the original
width when sufficient, grows only the selected value/framing when necessary and
independently reparses and checks unrelated native bytes. No-op copies preserve
original archive bytes. Sources and all retained Files 3/11/12 remain unchanged.

The existing Program record inspector exposes this operation for captured fields,
with source-specific unfinished text, exact response evidence and digest-checked
artifact downloads. No connection is required. Saved settings, semantic set
membership, executable mappings, Enum transfer and general native compilation
remain separate. The generic backup operation table separately qualifies the local Enum copy
using actual eligible encodings. JCI-02/JCI-03/JCI-05 remain partial overall. See
[the supported profile and qualification](docs/native-enum-default-copies.md).

## 2026-11-02 QA-02 delivery: isolate native copy browser fixtures

`QA-NATIVE-COPY-TEST-ISOLATION-001` moves legacy Boolean/wire copy browser cases
to the existing per-test server and explicit state directory. Combined source
and installed qualification uses the same 106 cases while the global runner
directories are already full at the unchanged 128-backup quota. Original runner
archives remain intact. Production code, assertions, deadlines and retries are
unchanged. See [the failure and qualification scope](docs/native-copy-test-isolation.md).

## 2026-11-02 JCI-01 delivery: original Enum-copy capability reporting

`QUAL-NATIVE-ENUM-COPY-CAPABILITY-001` adds a twentieth operation to retained
backup analysis. Actual native class/property/datatype/encoding eligibility
qualifies local Enum code copies independently of saved schema or transport.
The report preserves identity/framing errors, counts eligible captured fields
and explicitly leaves Enum semantics unverified. Existing controller preflight,
semantic mappings and physical acceptance remain separate. See
[the operation profile](docs/native-backup-operation-capabilities.md).

## 2026-11-02 JCI-02/JCI-03/JCI-05 delivery: CAF Enum default code copies

`FMT-CAF-ENUM-DEFAULT-COPY-001` extends the existing local CAF scalar editor to
actual class 528/529 ordinary Default Value (3113) Enum fields under an explicit
source-bound profile. It retains raw set references and other XML bytes, supports
mixed scalar edits, and preserves the existing clicked-snapshot save behavior
while newer drafts stay dirty. Source/request/artifact hashes now guard scalar
CAF downloads. New controls follow the existing inspector/review layout.

This is a local numeric code copy. Membership, meaning, executable mappings,
Enum simulation, native compilation, field transfer and CCT/physical acceptance
remain separate work. JCI-02/JCI-03/JCI-05 stay partial overall. See
[the supported profile and qualification](docs/caf-enum-default-copies.md).

## 2026-11-02 JCI-02/JCI-03/JCI-05/JCI-09 delivery: local effective Enum compilation

`FMT-NATIVE-EFFECTIVE-ENUM-COMPILE-001` merges identity-qualified retained saved
settings before changing one existing class 528/529 Enum default. Original and
merged values stay separate; an actual fixed Enum slot supplies its numeric
capacity, with no capacity or domain selected from a model name. The compiler
preserves other merged native bytes and all original backup files.

The existing record editor gains an explicit source mode, independent unfinished
raw text and source-bound review/artifact downloads. No connection is required.
Enum meaning/membership, executable mappings, general native compilation and
Enum field transfer remain separate. The generic operation table separately
qualifies the actual effective compiler. These JCI roadmap groups remain partial overall. See
[the compiler profile](docs/native-effective-enum-compiler.md).

## 2026-11-02 JCI-01 delivery: effective Enum compiler capability reporting

`FMT-NATIVE-EFFECTIVE-ENUM-CAPABILITIES-001` adds one source-specific local
effective-Enum compilation operation to the existing native backup support
table. Actual retained identity, saved merge and eligible typed fields determine
support. Captured fixed numeric storage and unknown selected capacity retain
separate counts; neither establishes allowed states or meanings. Archive-only
Enum copies remain independent of the saved format and acquisition interface.

The browser independently binds all original files, saved-merge hashes,
historical identity, counts, error and ordered row status. Readable records and
unfinished drafts remain available when compilation is unsupported or a reply
is rejected. No Enum field preflight, transfer or physical acceptance is added.
JCI-01/JCI-05/JCI-09 remain partial overall. See
[the operation support profile](docs/native-backup-operation-capabilities.md).

## 2026-11-02 JCI-03/JCI-05/JCI-09 delivery: one fixed-storage Enum code transfer

`COMM-NATIVE-ENUM-DEFAULT-TRANSFER-001` separately transfers one existing typed
Enum default with an actual selected fixed saved slot. It adds exact native
IPv4 source/target review, fresh selected code/state-metadata fingerprints and application/
directory guards, merging of other fresh settings, capacity qualification,
durable one-use restore and full native/effective readback. No-slot local
UInt32 copies remain local-only. The support table separately reports its
source/storage/transport preflight requirement.

Program reuses the effective Enum editor and existing transfer panel, with exact
code confirmation, source/navigation locking, preserved drafts, canceled late
review retirement and original review/receipt downloads. Changes identifies the
recorded Enum operation without querying a controller. Uncertain outcomes retain
readback/restart reconciliation without replay. Code meaning, allowed states,
executable mappings, previous-Enum-value recovery, general logic authoring and
physical acceptance remain separate. These JCI groups remain partial overall.
See [the operation's scope and evidence](docs/native-enum-default-transfer.md).

## 2026-11-02 JCI-03/JCI-05/JCI-09 delivery: previous effective Enum code proposals

`COMM-NATIVE-ENUM-DEFAULT-RECOVERY-001` prepares a local previous-code proposal
from a resolved, historically verified separate Enum-default transfer receipt.
It reconstructs the original payload and binds the exact current source/identity,
selected fixed slot, strict codes, actual encoding widths and encoded state
metadata. Other current saved values remain current; an already-previous source
creates no Apply proposal. Missing proof, unrelated codes or changed configuration
refuse preparation without controller queries.

Program retains ordinary raw drafts separately, exports exact proposal JSON and
requires a new review, both confirmations, fresh pre-intent qualification and
full readback. Lifecycle/Stop/source changes retire late proposals and reviews
while preserving dispatched uncertainty. Direct/routed authored software tests
cover new transfers and restart reconciliation without replay. Common Changes
lineage projection, historical slot capacity after removal, Enum semantics,
general native authoring and physical acceptance remain separate. These JCI
groups remain partial overall. See [the recovery profile](docs/native-enum-default-recovery.md).

## 2026-11-02 JCI-03/JCI-09 delivery: recorded Enum recovery lineage

`COMM-NATIVE-ENUM-RECOVERY-LEDGER-001` projects a known sealed previous-Enum
origin and its child receipt into the existing Changes/History table and evidence
drawer. It binds strict codes, actual encodings, selected storage/state metadata,
review snapshot, unchanged identity and recorded confirmations. Original dispatch
facts remain separate from later observations. Missing parent/source availability
does not erase recorded lineage or establish current live state.

The browser validates the projection independently, retains unavailable markers
and exact original JSON, and supports local parent-reference search. No controller
query, original backup load, parent-proof lookup or new field authority is added.
Existing workspace routes, source filters and styles remain in place. Historical
capacity after a saved slot is removed, Enum meanings, general native authoring
and physical acceptance remain separate; these JCI groups remain partial overall.
See [the projection and evidence scope](docs/native-enum-recovery-ledger.md).

## 2026-11-02 PORT-03 / QA-03 delivery: browser build input/output provenance

`UI-BUILD-PROVENANCE-001` prevents a portable package from stamping current source
while reusing unrelated prebuilt browser assets. The standard build compiles a
frozen UI input snapshot, records exact input/output hashes and checks current
input/environment continuity before publication. Failed or changed-source builds
invalidate prior proof; ordinary and development packaging both require a known
matching proof. The Python packager independently checks the declared inputs,
locked compiler versions and actual staged bytes before invoking pip.

The application layout, controller operations and all styles remain unchanged.
The wheel keeps prebuilt browser assets and requires no Node.js on the receiving
computer. This is source/artifact provenance, not a claim of hermetic builds,
cross-platform bit reproducibility, a manufacturer compiler or physical acceptance.
Broader environment/toolchain delivery remains partial. See
[the portable build contract](docs/portable-distribution.md).


## 2026-11-02 JCI-02/JCI-03/JCI-05 delivery: saved CAF Enum simulation codes

`FMT-CAF-ENUM-SIMULATION-001` adds explicit saved-simulation profile version 2 for
existing class 528/529 version 1.0 `simulationProperty 3113` numeric Enum leaves.
Canonical UInt32 text, retained set references, exact-source/full-record guards,
mixed Float/Boolean edits, unchanged ordinary defaults and byte-exact no-ops apply.
Program → Simulate uses the existing searchable table, validates source/profile
and artifact digests, adapts version 1 imports without granting legacy Enum edits,
and retires late file replies through navigation/document lifecycle changes.
Default version 1 APIs and the separate Float/Boolean scenario contract remain.

Authored and authorized private archive tests, browser controls and installed
package checks qualify this local-copy scope. Enum membership/meaning, native
execution, CCT reopen, arbitrary native authoring and physical acceptance remain
separate; these JCI groups remain partial overall. See
[the saved simulation profile](docs/caf-simulation-profiles.md).


## 2026-11-02 JCI-02/JCI-03/JCI-05 delivery: requested simulation artifact proof

`FMT-CAF-SIMULATION-REQUEST-PROOF-001` binds saved CAF simulation downloads to the
exact captured ordered value proposal. Source/version and an artifact's own hash
cannot alone distinguish an earlier valid response. Both profile versions now
return a typed, bounded compact-UTF8 request digest; the browser independently
checks it before download or exported-state changes. Complete native metadata,
readonly/range checks, lifecycle retirement and legacy scenario/ordinary Save
contracts remain. A regression reproduces the stale-response gap against the
prior installed wheel, then refuses it in source and installed applications.
This local-copy guard adds no native execution/transfer or physical acceptance.
See [the request descriptor](docs/caf-simulation-profiles.md#request-bound-simulation-artifacts).


## 2026-11-02 JCI-02/JCI-03/JCI-05 delivery: selected scenario startup copies

`FMT-CAF-SCENARIO-STARTUP-PROOF-001` independently projects the captured local
scenario/selected frame against a complete exact-source version 1 baseline.
Only original supported Float/Boolean input values change; unselected output,
Enum and opaque records remain original. Prepared profiles must match before a
copy request, and the shared verifier checks source/version/request/artifact proof
before download. Startup ownership retires permanently on navigation/document
lifecycle changes and file replacement while preserving local buffers/preview.
An actual wrong-value startup download is retained from the prior installed
application; source and packaged regressions now refuse that case. Backend native
algorithms/styles remain exact. No native execution, Enum scenario semantics,
field transfer or CCT/physical acceptance is added. See
[selected-frame startup checks](docs/caf-local-input-scenarios.md#selected-frame-startup-copies).


## 2026-11-02 JCI-02/JCI-03 delivery: CAF archive attribute preservation

`FMT-CAF-ZIP-ATTRIBUTES-001` retains actual recorded external ZIP entry attributes
across scalar/Enum, graph, hardware, instance and both saved simulation copy paths,
including scenario startup. One shared writer restores even original zero values
before central-directory serialization, rather than accepting zipfile's Unix
permission default. Existing native guards/readbacks, API/profile formats and
byte-exact no-op paths remain. The prior installed wheel reproduces eight affected
variants; the earlier version 2 fix is retained. All original UI/styles/prior tests
and private source files remain unchanged. No native execution, general compiler,
field transfer or physical acceptance is added. See
[the archive preservation scope](docs/caf-archive-preservation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: native matching connection archive copies

`FMT-NATIVE-CONNECTION-COPY-001` appends one prototype-matched connection between
existing native activity/sequence members. It derives matching endpoint classes,
configuration, observed source pins and unused target inputs from the actual
captured graph, guards execution order/cycles and copies only known aligned
continuation metadata. Original tuples, other records, membership, IDs, order and
layout remain exact; native framing, required index-width growth and independent
readback are checked. Strict immutable-backup APIs and the existing Program record
editor provide review and separate file export, retain bounded source-specific
drafts and retire stale reviews through navigation and lifecycle changes.

This separately qualified archive-copy operation grants no new field transfer,
saved-effective connection compilation, new blocks/I/O, full compiler/resource
or CCT/physical acceptance. Existing source substitution/transfer/recovery keep
their contracts. JCI-02, JCI-03 and JCI-09 remain partial. See
[native matching connection copies](docs/native-matching-connection-copies.md).

## 2026-11-04 JCI-02/JCI-03 delivery: saved-effective matching connections

`FMT-NATIVE-EFFECTIVE-CONNECTION-001` merges identity-qualified retained saved
settings before the separately guarded existing-member connection addition.
Existing native identity/membership/wire/order/layout preservation remains, with
an additional exact continuation-property guard across the merge. Original and
effective sources, all three files, prototype/count/endpoints and nested/outer
compilation proofs bind the strict local source/review/export workflow.

The existing Program editor now offers a saved-effective basis with separate
bounded drafts, explicit inspection and stale-result retirement. Original archive
copying and existing wire transfer/recovery keep their own contracts. Captured
effective settings are not current readings; no field transfer, arbitrary blocks
or I/O, full compiler/resources, CCT reopening or physical/BTCVT acceptance is
granted. JCI-02, JCI-03 and JCI-09 remain partial. See
[saved-effective connection compilation](docs/native-effective-connection-compiler.md).

## 2026-11-04 JCI-01 delivery: actual native connection capability discovery

`CAP-NATIVE-CONNECTION-001` adds separate archive and saved-effective matching
connection rows to the existing retained-backup table. Source-bound actual
prototype/endpoints/counts/hashes and original inspector checks qualify a witness;
unsupported saved or identity evidence does not suppress independent original
copying. Bounded native graph reachability preserves existing source-substitution
predicates while avoiding per-edge/per-candidate reparsing. No model inventory or
replacement application supplies results.

Current profile 12 has 24 ordered rows; explicit legacy 11 retains its original
22-row response. The existing Program view checks witness/status/merge/provenance
and exports exact admitted analysis JSON, retiring source-stale results. Final
compilation size/readback and all field, resource/package, arbitrary authoring and
physical/CCT/BTCVT acceptance requirements remain separate. JCI-01 remains partial.
See [native connection capability discovery](docs/native-connection-capabilities.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded CAF constant creation

`FMT-CAF-CONSTANT-COPY-001` creates one new unconnected Float Constant and its
required output child from actual version 1.0 recorded configuration. Two fresh
local identities derive from actual objects and typed references; the graph gains
one member, execution entry and operator position. Original objects, wires,
continuations and opaque bookkeeping retain exact bytes. Numeric values and
standard-name codes are copied as recorded, including omitted values.

The existing Program CAF logic view supplies source inspection, local review and
verified separate export, bounded unfinished drafts and stale-result retirement.
The new block can enter the existing separately guarded connection-copy workflow.
All 121 private original prototypes were copied/read back in memory without
changing their files. No vendor allocator, reserved-resource accounting, arbitrary
block authoring, native File-3 compiler, hardware allocation, CCT/firmware/physical
acceptance or field transfer is granted. JCI-02, JCI-03, JCI-06 and JCI-09 remain
partial. See [recorded constant creation](docs/caf-recorded-constant-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Boolean constant creation

`FMT-CAF-BOOLEAN-COPY-001` separately qualifies actual class-552 constants and
their required class-531/type-5 Boolean outputs. Frozen profile specifications
share the existing local identity-pair, graph and lexical preservation writer;
the original Float selections, seals and artifacts remain exact. Separate strict
Boolean source/review/export routes grant no field authority.

The existing Program Logic task offers a constant-kind selector only when both
types occur in the actual diagram. One focused editor remains visible; unfinished
Float/Boolean drafts share the unchanged bounded cache and inactive reviews/late
outputs retire. Client Unicode reference counting matches the existing backend
codepoint rule without increasing its limit. All four private Boolean pairs were
created/read back in memory, and all 121 Float pairs match PR226 exactly.
Vendor allocation/resources, arbitrary blocks/hardware, native File-3 compilation,
CCT/firmware/physical acceptance and transfer remain unqualified. JCI-02, JCI-03,
JCI-06 and JCI-09 remain partial. See
[recorded Boolean creation](docs/caf-recorded-boolean-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Enumeration constant creation

`FMT-CAF-ENUM-COPY-001` separately qualifies actual class-568 constants and their
required class-529/type-19 outputs. Exact recorded defaults, omissions, counts,
States Text and encoding namespaces remain separate; no enum meaning or code
ceiling is inferred. The shared identity/graph/lexical writer and all prior Float
and Boolean selections/reports/seals/artifacts remain unchanged. Separate strict
Enum source/review/export grants no field authority.

The existing actual-data constant selector now includes Enumeration where it
occurs in the diagram. One task/action remains visible and all three families
share the unchanged bounded unfinished-draft workspace with stale-result
retirement. All 151 private Enum pairs were created/read back in memory, including
six missing defaults and 79 differing recorded namespaces; all 125 prior pairs
match PR227 exactly. Enum semantics, vendor allocation/resources, arbitrary
logic/hardware/ports, native File-3 compilation, CCT/firmware/physical acceptance
and transfer remain unqualified. JCI-02, JCI-03, JCI-06 and JCI-09 remain partial.
See [recorded Enumeration creation](docs/caf-recorded-enum-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Float Comparison creation

`FMT-CAF-COMPARISON-COPY-001` creates one class-560 Float Comparison and its four
recorded port objects as a local CAF copy. Five fresh local identities preserve
native hierarchy/types, setup/standard-name pairs, input defaults, omission and
actual exposure, including a port-637 child that may be unexposed. One graph
member/order/layout record is added; original objects/wires/continuations remain
exact. Enum-input comparisons stay outside this profile.

The existing Program Logic creation task now offers actual comparison templates,
keeps constant labels unchanged in constant-only diagrams, and retains one visible
action, source/target context, exact proof and bounded unfinished drafts with
stale-result retirement. All 93 private Float prototypes were created/read back
in memory; 13 enum-input variants are refused, and all 276 prior constant reports,
seals and artifacts match PR228 exactly. Operator evaluation, vendor resources,
arbitrary logic/hardware/ports, native File-3 compilation, CCT/firmware/physical
acceptance and transfer remain unqualified. JCI-02, JCI-03, JCI-06 and JCI-09
remain partial. See
[recorded Float Comparison creation](docs/caf-recorded-comparison-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Math creation

`FMT-CAF-MATH-COPY-001` copies an actual version 1.0 Math block and its three or
four recorded ports into a separate local CAF. Six Setup/StandardName pairs,
actual exposure, root child order, missing/stored defaults and extra-input
metadata remain exact. Four or five identities fit the unchanged allocation
ceiling; output mapping follows the actual output even when another child
precedes it. Original objects, wires, continuations and unrelated bytes remain.

The focused Program Logic creator retains the selected controller/local source,
existing graphics, draft limit, review retirement and exact export proof.
All 156 private Math templates copy/read back in memory and all 369 earlier
structural selections/reports/seals/artifacts match PR229. Native operator
evaluation, File-3 generation, resource/package validation, CCT/firmware/physical
acceptance and transfer remain separate. JCI-02, JCI-03, JCI-06 and JCI-09 remain
partial. See [recorded Math creation](docs/caf-recorded-math-creation.md).

## 2026-11-04 JCI-02/JCI-03/JCI-05 delivery: recorded Enumeration Comparison creation

`FMT-CAF-ENUM-COMPARISON-COPY-001` adds a separately typed Enumeration Comparison
profile to the existing contextual comparison task and strict API. Actual source
setup selects Float or Enum admission. Four recorded children, including the
hidden Float input, preserve state metadata, default namespaces and omissions.
No guessed Enum meaning or membership is introduced. The five-ID clone/readback
path preserves original objects, graph, connections and unrelated bytes.

All 13 actual Enum comparisons qualify in memory; all 106 comparison-facade
results match their separate inspectors. All 525 prior structural artifacts
match PR230. Existing graphics, constant/Math tasks, draft capacity, controller
provenance and review retirement remain. Native semantics, File-3 generation,
resource/package validation, CCT/firmware/physical acceptance and transfer remain
separate. JCI-02, JCI-03, JCI-05, JCI-06 and JCI-09 stay partial. See
[recorded Enumeration Comparison creation](docs/caf-recorded-enum-comparison-creation.md).

## 2026-11-04 JCI-01/JCI-02 delivery: CAF reference operator/component names

`FMT-CAF-REFERENCE-LABELS-001` adds actual-source-bound reference names to the
existing prototype picker and provenance details. Complete generic Enum sets
287/288/432 come from the pinned public OCT FDB export, with recorded hashes and
packaged attribution/license. Original names, codes, graph payloads and all 538
earlier structural artifacts remain exact. Unknown or unavailable labels retain
raw references and existing workflows.

The labels explicitly identify their FDB Control 10.8 / Firmware 12.0 reference
version; current-archive compatibility and runtime meaning remain unverified.
They do not reinterpret Enum defaults, change typed admission or grant compiler
or field authority. Existing graphics, draft limits, routes and reviews remain.
JCI-01/JCI-02 stay partial. See [CAF reference names](docs/caf-reference-labels.md).
Recorded Timer creation has the separately qualified authoring profile below,
including hidden ports and both outputs; reference labels do not qualify runtime behavior.

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Timer creation

`FMT-CAF-TIMER-COPY-001` copies an actual version 1.0 Timer and seven recorded
ports into a separate local CAF. All four hidden ports, both outputs, original
exposure/order, stored/omitted defaults and metadata remain. Eight local
identities fit the unchanged ceiling. The absent parent setup is explicitly
null; the separate Enum input at port 518 retains its own source metadata.
All seven actual templates qualify in memory and all 538 previous structural
artifacts match PR232.

The contextual Program Logic task shows actual port directions and both outputs,
retains reference-name provenance, drafts, routes, review retirement and exact
export proof, and preserves existing graphics/labels/Save behavior. Timer/Enum
semantics, restart/scan behavior, native File-3 generation, package/resource
validation, CCT/firmware/physical acceptance and transfer remain separate.
JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[recorded Timer creation](docs/caf-recorded-timer-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Boolean logic creation

`FMT-CAF-BOOLEAN-LOGIC-COPY-001` adds separate class-559 Boolean logic copies
from actual version 1.0 subtrees. Three observed Setup/StandardName pairs retain
their original codes. Three- and four-port forms preserve omitted defaults,
additional-input metadata, actual output position and source child/exposure order.
Four or five identities must fit the existing local ceiling; unknown shapes are
refused. Original objects, wires, continuations and unrelated bytes remain exact.

Program Logic gains a contextual Boolean Logic task distinct from Boolean
Constant. It retains reference provenance, mixed drafts, target/lifecycle review
retirement, exact review/export proof and current graphics. The separate local
API family grants no controller write. All earlier constant, comparison, Math and
Timer profiles retain their results. Reference setup set 286 stays unsupported by
the separate three-set label reader; names do not supply runtime semantics.

Native operator execution, restart/retention, scan behavior, package/resource
validation, CCT/PCT/native File-3 and physical/BTCVT acceptance remain separate.
JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[recorded Boolean logic creation](docs/caf-recorded-boolean-logic-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Reliability Check creation

`FMT-CAF-RELIABILITY-COPY-001` separately qualifies actual class-539 version 1.0
Reliability Check subtrees with Float or Enum input. The three-object copy retains
both ports, exposure/child order, absent parent setup, exact Boolean output
spellings and omitted defaults. Enum state metadata stays recorded without
inferring logical membership or reliability behavior. Unknown shapes are refused;
three identities must fit the existing local ceiling.

Program Logic gains one contextual Reliability Check task with explicit recorded
input/output details, reference provenance, both variant drafts, review retirement
and exact review/export proof. Existing graphics, routes, ordinary Save, draft
capacity and earlier profile results remain. A separate local API family grants
no field authority. Native reliability/runtime semantics, package/resources,
CCT/PCT/native File-3 and physical/BTCVT acceptance remain separate.
JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[recorded Reliability Check creation](docs/caf-recorded-reliability-creation.md).

## 2026-11-04 JCI-02/JCI-03 delivery: recorded Float Multiplexer creation

`FMT-CAF-FLOAT-MULTIPLEXER-COPY-001` copies an actual class-562 version 1.0
Float Multiplexer with a Boolean selector and its four recorded ports. Parent
bookkeeping 2381/3122, absent setup, child/exposure order and omitted defaults
remain exact. Five identities must fit the existing local ceiling. Other
Multiplexer variants and unknown structures require separate qualification.

The contextual Program Logic task retains reference provenance, mixed drafts,
review/lifecycle retirement, controller routes, exact review/export proof and
current graphics. A separate local API family grants no field authority. All
earlier supported profile results and ordinary Save remain unchanged. Native
selector/mode meaning, runtime, vendor resources/packages, CCT/PCT/native File-3
and physical/BTCVT acceptance remain separate. JCI-02/JCI-03/JCI-05/JCI-06/JCI-09
stay partial. See [recorded Float Multiplexer creation](docs/caf-recorded-float-multiplexer-creation.md).

Subsequent Multiplexer work must qualify remaining typed selector/output and
additional-input profiles, verify native assignment/fallback bindings, then add
mode editing and simulation. Preserve prior assignments as reviewable drafts
when changing an Enum set, validate unmapped-state fallback and retain exact
source/review/target distinctions. These tasks belong in the current Program
Logic inspector; they do not add global destinations or tiles.

## 2026-11-04 JCI-02/JCI-03/JCI-05 delivery: Float Multiplexer with an Enum selector

`FMT-CAF-FLOAT-ENUM-SELECTOR-MULTIPLEXER-COPY-001` separately qualifies class-562
StandardName 15 with six recorded ports. The seven-object copy retains four Float
inputs, the Float output, Enum selector/state metadata, additional-input names,
stored Float spelling, omitted defaults, absent setup, source order/exposure and
six-entry selector bookkeeping. Seven identities must fit the unchanged ceiling.

The existing Float Multiplexer route selects its own strict engine from actual
source configuration. Boolean-selector results remain identical; other variants
are refused. The existing contextual task displays both supported shapes with
correct port/object counts, separate prototype drafts and exact source/review/
export guards. Current graphics, routes, ordinary Save and prior profiles remain.
No field authority or native assignment/runtime meaning is granted. CCT/PCT,
general File-3, vendor resources/packages and physical/BTCVT acceptance remain
separate. JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[the separately qualified Enum-selector profile](docs/caf-recorded-enum-selector-multiplexer-creation.md).

The subsequent Program Logic continuation workflow is delivered separately below.

## 2026-11-04 JCI-02/JCI-03 delivery: open a proven CAF copy

`UX-CAF-OPEN-COPY-001` offers **Open CAF copy** after successful exact export
verification and the ordinary browser download request. It hands the immutable
bytes to the existing local CAF validator, rechecks their digest and rejects
stale ownership or a mismatched returned identity before replacing the source.
Actual loaded graph inventory confirms the copied diagram, kind and new prototype.

The task retains one primary action, current graphics, controller route and an
explicitly unverified controller/application match. Source-bound creation drafts
retain unfinished text in the existing cache. Other unexported edits require
explicit confirmation before a successful replacement clears them; cancellation
and failure preserve the source and its edits. Ordinary Save remains unchanged.
No field traffic or deployment authority is added.

Both browsers cover all twelve creator shapes, mixed/nested selection, drafts,
pending edits, failed/mismatched uploads, stale completions and both entry paths.
Native runtime, vendor resources/packages, CCT/PCT, general File-3 and physical /
BTCVT acceptance remain separate. JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial.
See [continuing from a reviewed CAF copy](docs/caf-open-reviewed-copy.md).

## 2026-11-04 JCI-02/JCI-03/JCI-05 delivery: recorded Enum Multiplexer creation

`FMT-CAF-ENUM-BOOLEAN-SELECTOR-MULTIPLEXER-COPY-001` separately qualifies class-562
StandardName 16 with an Enum output, two Enum inputs and a Boolean selector.
The five-object copy retains both observed bookkeeping pairs, all three state
metadata shapes, missing States Text, optional selector naming, exact default
namespaces and omissions, exposure/child order and absent setup. Five identities
must fit the existing allocation ceiling.

The contextual task is now named Multiplexer and identifies actual I/O and selector
types. The original route and both Float engines remain compatible; their old
artifacts and Float filenames stay exact. Enum artifacts receive a typed filename.
Mixed drafts, exact review/export proof, Open CAF copy, routes, graphics and
ordinary Save remain. No controller traffic or native assignment/runtime meaning
is granted. CCT/PCT, general File-3, resources/packages and physical/BTCVT acceptance
remain separate. JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[recorded Enum Multiplexer creation](docs/caf-recorded-enum-multiplexer-creation.md).

## 2026-11-04 JCI-02/JCI-03/JCI-05 delivery: Enum I/O with an Enum selector

`FMT-CAF-ENUM-ENUM-SELECTOR-MULTIPLEXER-COPY-001` separately qualifies class-562
StandardName 17. The five-object copy retains the Enum output, Enum selector and
two Enum inputs, including their deliberately different state metadata. Four-state
selector/code 345 stays distinct from two-state data/code 418. Four-entry raw
bookkeeping, retained short 2, selector naming, absent defaults/setup and source
child/exposure order remain exact. Five identities must fit the unchanged ceiling.

The current Multiplexer task identifies the inspected selector type and retains
both selector drafts, exact proof, typed Enum filename, Open CAF copy, controller
routes, graphics and ordinary Save. Earlier engines/results remain compatible;
actual source selects the separate engine, with no fallback after rejection.
No field authority or native assignment/runtime meaning is granted. CCT/PCT,
general File-3, resources/packages and physical/BTCVT acceptance remain separate.
JCI-02/JCI-03/JCI-05/JCI-06/JCI-09 stay partial. See
[the recorded Enum I/O / Enum-selector profile](docs/caf-recorded-enum-io-enum-selector-creation.md).

## 2026-11-04 JCI-02/JCI-03/JCI-05 delivery: Boolean-output Multiplexers

`FMT-CAF-BOOLEAN-MULTIPLEXER-COPY-001` adds two separately admitted class-562
profiles: StandardName 18 with a Boolean selector and StandardName 19 with an
Enum selector. Both retain a Boolean output and two Boolean data inputs. Copies
preserve selector naming, all four recorded bookkeeping/metadata forms, absent
setup, exposure/child order and exact Boolean default spellings. The Enum-selector
profile retains the required second-input default; the Boolean-selector profile
keeps all defaults absent. Five identities must fit the unchanged ceiling.

The existing contextual Multiplexer task identifies the actual I/O and selector
types. It adds a Boolean filename while retaining the original technical route,
earlier typed artifacts, six-profile drafts, review/export proof, Open CAF copy,
one primary action, controller routes and current graphics. Source dispatch uses
separate strict engines without fallback. Neither saving nor opening sends a
controller request or grants native runtime or transfer authority.

These profiles cover the remaining observed Multiplexer copy shapes in the local
compatibility corpus. Unknown structures still require qualification. Next work
must verify native assignments, fallback, Enum meaning and runtime behavior before
claiming native editing or simulation. Continue the broader prioritized roadmap
and justified software regression work; vendor resources/packages, CCT/PCT,
general File-3 and physical/BTCVT acceptance remain separate. JCI-02/JCI-03/
JCI-05/JCI-06/JCI-09 remain partial. See
[recorded Boolean-output Multiplexer creation](docs/caf-recorded-boolean-multiplexer-creation.md).

## 2026-11-04 QA-01 delivery: current and legacy native capability regression checks

`QA-NATIVE-CAPABILITY-VERSION-001` reconciles two older Boolean/Enum regression
tests with the previously delivered version-12 default capability API. All nine
original cases now exercise the current default, explicit version 12 and explicit
version 11. They retain the complete legacy 22-operation projection, current
24-operation shape, original datatype/identity/transport/status assertions,
immutable source files and absence of field authority. Runtime and interface
sources are unchanged.

The new [combined software regression evidence](docs/software-validation-2026-11-04.md)
retains the first run's 8,747 passes, 11 failures and three skips. Nine deterministic
version-assertion failures are addressed by this slice. The separate Sedona DASP
startup and native input mode-change timeout observations remain unexplained;
their original logs and available state are retained. A passing later run does
not establish their cause or repair. QA-01 remains open. Continue diagnosis and
the separately planned native matching-connection transfer; no physical or
Bluetooth acceptance is inferred.

## 2026-11-04 QA-01/QA-02 delivery: isolate authored native peer setup

`QA-NATIVE-PEER-GC-ISOLATION-001` reclaims completed-test cyclic garbage before
the shared native peer fixture opens its UDP endpoints. A traced original-order
reproduction observed a 107.936 ms generation-2 collection between receiving
an input-property request and handing off its reply, exceeding the unchanged
100 ms test request window. The attempt correctly stayed unsent without a new
intent. Existing transfer assertions, protocol requests, reply validation,
deadlines, automatic-GC state and production code remain unchanged.

This addresses cross-test heap coupling in that authored peer fixture. It does
not retroactively identify the cause of untraced historical failures or establish
physical acceptance. Preserve those originals and the separate native timeout
diagnostic work. See [fixture isolation evidence](docs/native-peer-fixture-isolation.md).

## 2026-11-04 QA-01 delivery: native timeout stage and deadline evidence

`COMM-NATIVE-TIMEOUT-STAGE-001` retains the last owned native-operation phase in
timeout errors and reports whether that operation's actual asyncio timeout
context expired. A timed-out child step and expiry of the overall operation
limit are distinguishable. Original error text, cancellation-cause detail,
receipt guidance, cancellation, ownership and final cleanup remain intact.

No operation deadline, request, retry, compiler, transfer or receipt authority
changes. Existing error views show the extra diagnostic text. This improves
future failure evidence; it does not reconstruct missing original packet traces,
locate a first lost reply or repair the retained timeout observations. QA-01
remains open. See [native timeout evidence](docs/native-timeout-stage.md).

## 2026-11-04 JCI-03/JCI-09 delivery: matching-connection transfer backend

`COMM-NATIVE-CONNECTION-TRANSFER-001` adds one prototype-matched connection
between existing members through the shared durable native restore path. Review
binds the exact capture/target and graph/prototype/source/destination guard. Apply
captures fresh settings, checks unchanged application/directory/configuration and
capacity, preserves other newer saved values, retains original/payload/intent
before dispatch and performs one restore. Verification requires the entire native
application, appended effective edge and saved settings. Uncertainty and complete
original-image recovery remain distinct; readback never replays a restore.

Recorded connection evidence is available in the common ledger. Explicit
capability version 13 adds one preflight row while the default and explicit
version 12 and legacy version 11 retain their exact contracts. No new blocks/I/O,
resource/package/runtime compiler, inverse-deletion writer or physical acceptance
is granted. The current local connection-copy workflow and graphics are unchanged.

The separately delivered interface integration is described below.
JCI-03/JCI-09 remain partial. See
[matching-connection transfer](docs/native-matching-connection-transfer.md).

## 2026-11-04 JCI-03/JCI-09 delivery: contextual matching-connection transfer

`UI-NATIVE-CONNECTION-TRANSFER-001` adds a connected-controller destination to
the existing saved-effective Program connection task. It reuses the selected
target and source, validates the exact connection/compiler/guard bindings and
keeps Review/Apply/Verify, interruption confirmations, credentials, explicit
capture, receipt loading and readback in context. Uncertainty stays attached to
the original operation; original-image recovery does not claim the new edge.

Local file mode remains the default. Source-bound drafts use the unchanged
bounded cache; navigation, target/source/proposal changes and late replies retire
field reviews without evicting local work. The common Changes/History views
interpret known recorded connection evidence and open Program without adopting
historical field authority. Capability analysis uses explicit version 13 while
the backend's older contracts remain exact. Existing graphics and styles remain.

Next, qualify the remaining native assignment and runtime semantics needed for
broader JCI authoring and simulation. Assess actual format evidence before adding
another writer; continue independent roadmap work when vendor resources or
hardware are unavailable. General native compilation, resource/package support,
hardware reassignment and physical/BTCVT acceptance remain separate.
JCI-03/JCI-05/JCI-06/JCI-09 remain partial. See
[the matching-connection workflow](docs/native-matching-connection-workflow.md).

## 2026-11-04 QA-01/JCI-09 delivery: local native capture-capacity preflight

`COMM-NATIVE-CAPTURE-CAPACITY-PREFLIGHT-001` checks the existing local 128-snapshot
catalog before capture/readback and before Apply's fresh-original/verification
pair. Capture rechecks before backup commands; Apply rechecks verification space
after fresh compilation and before durable intent or restore. Insufficient space
refuses an avoidable operation while preserving existing sources and one-use
reviews. Existing interfaces display the refusal in context; graphics are unchanged.

This is a point-in-time observation, not an atomic reservation. A competing local
import after dispatch can still leave verification uncertain; original intent and
receipts remain durable. Explicit archiving retains original bytes and can free
one active slot for readback without another restore. Literal boundaries,
direct/routed peers and actual competing ZIP imports qualify the software scope.

The active limit, transaction/request deadlines, save/import/lifecycle writers,
compiler profiles and field authority stay unchanged. Controller resource/package
qualification and physical acceptance remain separate. Previously retained
WebKit/network/Sedona failures remain open under QA-01. Continue the prioritized
JCI assignment/runtime and broader native-authoring work. See
[native capture-capacity preflight](docs/native-capture-capacity-preflight.md).

## 2026-11-04 JCI-03/JCI-09 delivery: local native connection removal

`FMT-NATIVE-CONNECTION-REMOVAL-COPY-001` removes one exact observed connection
and its aligned optional continuation from original or saved-effective retained
native applications. Strict snapshot/source/record/property/tuple guards and
sealed local export preserve all other expanded bytes, graph members, order,
layout, identity and destination configuration. Original record-prefix widths
and explicit empty arrays remain intact. No controller path is used.

The following `UI-NATIVE-CONNECTION-REMOVAL-001` slice puts this operation inside
the existing Program diagram task, preserves source-bound drafts and reuses the
selected workspace target without new global navigation. Native transfer and
inverse recovery require independent qualification; retaining an unwired input's
configuration does not establish runtime fallback behavior. General compilation,
new blocks/I/O, resource/package support and CCT/physical/BTCVT acceptance remain
separate. JCI-03/JCI-09 remain partial. See
[native connection removal copies](docs/native-connection-removal-copies.md).

## 2026-11-04 JCI-03/JCI-09 delivery: contextual native connection removal

`UI-NATIVE-CONNECTION-REMOVAL-001` adds **Remove existing connection** to the
existing Program native diagram operation selector. Original and saved-effective
local copies retain separate source-bound basis/connection drafts within the
existing non-evicting budget. Reviews validate the complete original/effective
compiler chain and exact source, then downloads validate artifact bytes and all
export hashes. Exact review-response bytes remain available separately.

Task, operation, target/interface, source, visibility and editor-collapse changes
retire reviews and pending downloads without losing local selections. No global
destination, style system, field intent or controller transfer is added. The
destination becomes unwired while its configuration stays preserved; runtime
fallback/retention behavior remains unverified. Broader JCI authoring, controller
transfer/recovery, resource/package and physical/BTCVT qualification continue as
separate work. JCI-03/JCI-09 remain partial. See
[the connection removal workflow](docs/native-connection-removal-workflow.md).

## 2026-11-04 JCI-02 / UX-03 delivery: shared engineering logic display

Captured controller applications and local CAF diagrams now share named-pin,
function-symbol graphics in Program. Distinct signal interfaces, stored/live
labels, module navigation, input ordering, signal tracing and an expanded canvas
address the generic rectangles and numbered wires previously shown in connected
controller demonstrations. Display moves preserve original bytes, positions,
execution order and field authority. Unknown functions remain explicit.

Native port names come from actual class/property metadata and unique named
child ports. Native handles remain read-only; existing CAF gestures keep their
guarded local export. Authored binary/XML PID fixtures, real HTTP/UDP acquisition,
delayed-response checks and private retained captures qualify the presentation.
General native authoring and physical acceptance remain separate. See
[engineering logic presentation and source rules](docs/engineering-logic-view.md).

## 2026-11-04 JCI-01/JCI-03/JCI-09 delivery: removal capability evidence

`FMT-NATIVE-CONNECTION-REMOVAL-CAPABILITIES-001` adds two source-specific local
removal rows to the existing Program operation table. Explicit profile 14 reports
27 operations; default 12 and complete 11/12/13 responses remain unchanged.
Actual original/effective native witnesses retain exact graph, tuple, count,
continuation and hash evidence without compiling an edit or using a field path.
An occupied graph may qualify removal even when adding a connection is unavailable.

Strict client admission, source-owned analysis, exact downloads and existing
compact navigation stay in place. The newly shared engineering canvas and all
styles remain unchanged. Source eligibility grants no edit review, field Apply,
fallback/retention, resource/package/runtime or physical/BTCVT acceptance.
JCI-01/JCI-03/JCI-09 remain partial. See
[source-specific removal capabilities](docs/native-removal-capabilities.md).

## 2026-11-04 IO-02 delivery: existing local native terminal copies

`FMT-NATIVE-LOCAL-TERMINAL-COPY-001` adds original and identity-qualified
saved-effective local file copies moving one existing analog/binary input to a
documented free universal terminal on the same controller. Exact source, record,
property, previous-slot and effective-source guards bind review/export. Only the
two original terminal payloads change; all other expanded bytes, identities,
modes, graph and framing are preserved. Existing input transfer and recovery
profiles, shared engineering graphics and all interface files remain unchanged.

Next, expose this operation in contextual Points & I/O with explicit local-copy
language, exact target/source ownership, bounded drafts and review invalidation.
SA/cross-host/dedicated-BI moves, allocation, electrical changes, physical wiring,
general native authoring and field transfer remain separate. IO-02 remains
partial. See [native local terminal copies](docs/native-terminal-copies.md).

## 2026-11-04 IO-02 delivery: contextual terminal-copy review and download

`UI-NATIVE-LOCAL-TERMINAL-COPY-001` places original and saved-effective terminal
copies inside Points & I/O. Actual retained captures supply inputs and occupancy;
the exact selected controller and separate captured source remain visible. Strict
client admission, nested review seals and all artifact/header digests guard local
downloads. Bounded controller/interface-owned drafts survive task navigation;
target, source, basis, draft and lifecycle changes retire reviews and late results.
Existing engineering graphics, styles, native compilers and field profiles are
preserved. There is no Apply action in this workflow.

SA/cross-host/dedicated-BI reassignment, electrical suitability, hardware allocation,
verified deployment, general native authoring and physical/BTCVT acceptance remain
separate. IO-02 remains partial. See [the terminal-copy workflow](docs/native-terminal-copy-workflow.md).

## 2026-11-04 IO-02/JCI-09 delivery: analog terminal transfer profile 2

`FMT-NATIVE-INPUT-TERMINAL-TRANSFER-001` adds an existing-analog terminal move
under a separately paired native input operation profile. The compiler delegates
two fixed-width payload changes after the qualified saved merge; an explicit inner
profile recognizes preserved AO/BO output namespaces. Default inner profile 1 and
older input actions keep their previous contracts. Exact review seals, typed
options, fresh source/published-input/capacity checks, confirmations and one-use
intent precede download. Complete native/saved/published readback verifies the
new binding; uncertain outcomes retain evidence and never replay automatically.

Next, expose profile 2 in structured Changes/History and contextual input controls,
preserving the current local-copy tool. SA/cross-host/dedicated-BI moves, binary
field transfer, physical wiring, resource/package/general compiler qualification
and CCT/BTCVT acceptance remain separate. IO-02 and JCI-09 remain partial. See
[native analog terminal transfer](docs/native-terminal-transfer.md).

## 2026-11-04 IO-02/JCI-09 delivery: recorded terminal movement

`HIST-NATIVE-TERMINAL-001` adds strict profile-2 terminal metadata to the shared
Changes/History journal. Actual recorded bindings supply the previous/destination
terminal, object/reference, preserved configuration and fingerprints. Backend and
client reject incomplete/foreign evidence and any legacy fallback; original JSON
remains downloadable. Listing and viewing do not contact controllers, reopen
backups, validate parents or create transfer authority. The existing input tools
link preserves the current controller/file. Older input metadata, graphics,
styles and native compiler/transfer/recovery paths remain unchanged.

Next, add contextual profile-2 field review/Apply/readback controls in Points & I/O,
with the same exact ownership, confirmations and uncertainty handling. General
SA/cross-host/binary field operations and CCT/physical/BTCVT acceptance remain
separate. IO-02 and JCI-09 remain partial. See
[recorded terminal movement](docs/native-terminal-ledger.md).

## 2026-11-05 IO-02/JCI-09 delivery: contextual analog terminal field workflow

`UI-NATIVE-INPUT-TERMINAL-TRANSFER-001` exposes the separately qualified profile-2
analog terminal move in the existing Points & I/O input task. Captured previous
and destination terminals remain explicit; electrical mode/scaling and program
connections are preserved. Offline saved-effective copies and field review are
distinct. Exact numeric-token review seals, source/target ownership, compiler
proofs and typed confirmations precede the existing one-use Apply/full-readback
path. Unknown results retain receipts without replay. Late responses/digests
cannot restore retired reviews. Older actions, local-copy task, graphics and
styles remain in place.

Binary field moves, SA/cross-host/dedicated-BI reassignment, allocation beyond
qualified profiles, actual wiring, general native/resource/package compilation
and CCT/physical/BTCVT acceptance remain separate. IO-02/JCI-09 remain partial.
See [the analog terminal field workflow](docs/native-terminal-field-workflow.md).

## 2026-11-05 JCI-01/IO-02 delivery: source-specific terminal operation support

`FMT-NATIVE-TERMINAL-CAPABILITIES-001` adds explicit local terminal analysis within
Program's existing retained-source support view. Actual compiler witnesses qualify
original and saved-effective analog/binary terminal copies independently from
existing-analog transfer preflight. Captured free destinations, configuration and
identity/saved/transport requirements stay explicit. Discarded in-memory compiles
retain no file, field review, intent or receipt and contact no controller.

Explicit profile 15 appends three rows to complete profile 14; default 12 and
explicit 11/12/13/14 reports remain exact. The existing main table keeps profile 14;
a separate disclosure requests 15 and saves its exact original response. Source
ownership, CAF context, responsive engineering tables and older controls remain.

Next, qualify additional typed native input/host/runtime and compilation semantics
against actual source evidence. General binary/SA/cross-host/dedicated movement,
resources/packages and CCT/physical/BTCVT acceptance remain separate. JCI-01,
IO-02 and JCI-09 stay partial. See [terminal operation support](docs/native-terminal-capabilities.md).

## 2026-11-05 JCI-10/IO-02 delivery: previous analog terminal draft API

`FMT-NATIVE-TERMINAL-RECOVERY-DRAFT-001` derives a previous-terminal proposal from
a resolved verified profile-2 move, original files and exact current capture.
Complete compilation/payload, identity/route/static-directory and selected input
configuration checks precede an existing-compiler inverse. Other current saved
values remain current. An already-previous merged image supplies no new proposal.

This strict local API creates no field review, intent, receipt update or write.
Its sealed origin records immutable parent proof but does not make the ordinary
field writer enforce recovery lineage. Existing compilers, transfer/readback,
helpers, journal formats and UI remain unchanged.

Next, add contextual draft controls and separately qualify retained parent lineage
through a fresh confirmed transfer/readback. General application rollback,
binary/SA/cross-host movement, resources/packages and CCT/physical/BTCVT acceptance
remain separate. JCI-10/IO-02 stay partial. See [terminal recovery drafts](docs/native-terminal-recovery-drafts.md).

## 2026-11-05 JCI-10/IO-02 delivery: parent-bound terminal recovery transfer backend

`COMM-NATIVE-TERMINAL-RECOVERY-001` adds an explicit fresh recovery-review API and
retained lineage through the existing profile-2 input writer. Exact derived
parent/current target, proposal, configuration and origin bind the review.
Typed options and retained metadata prevent missing/demoted recovery authority.
The parent is revalidated after fresh compilation and before intent/dispatch.

All three confirmations, one-use review, current interface/identity/settings,
full image/published verification and unknown-outcome reconciliation remain.
Other newer saved values stay current; the new intent records immutable lineage.
Ordinary input reviews retain their previous shape; original helpers and all
readback/UI remain separate.

Next, expose previous-terminal preparation and the bound review in contextual
Points & I/O controls, then project retained lineage in Changes/History. General
rollback, binary/SA/cross-host reassignment, resources/packages and CCT/physical/
BTCVT acceptance remain separate. JCI-10/IO-02 stay partial. See
[terminal recovery transfer](docs/native-terminal-recovery-transfer.md).

## 2026-11-05 JCI-10/IO-02 delivery: contextual previous-terminal workflow

`UI-NATIVE-TERMINAL-RECOVERY-001` exposes local parent/current-source preparation,
explicit staging, original evidence download and a separately bound field review
within existing Points & I/O. Exact numeric/source/compiler/lineage admission
precedes any stage or Apply display. Offline graph/CAF work remains useful.

The bounded workspace retains the ordinary raw form separately, including
unfinished numeric text. Navigation retires reviews, explicit return restores
ordinary work, and fresh capture retires the staged origin while preserving that
text. Only matching verified Apply/readback clears the staged recovery; uncertain
or unrelated receipts retain their original evidence and do not overwrite work.
All backend code, engineering graphics, styles and older tests remain unchanged.

Next, project recorded parent lineage in Changes/History while retaining local
source/revalidation distinctions. General rollback, broader input/host operations,
resources/packages and CCT/physical/BTCVT acceptance remain separate. JCI-10/IO-02
stay partial. See [the terminal recovery workflow](docs/native-terminal-recovery-workflow.md).

## 2026-11-05 JCI-10/IO-02 delivery: recorded terminal recovery lineage

`HIST-NATIVE-TERMINAL-RECOVERY-001` projects closed recorded parent/current origin
metadata in existing Changes/History terminal rows and details. Typed origin
seals, base terminal/child/configuration/capture bindings and recorded confirmations
precede the new summary and local parent search. Inconsistent explicit lineage
retains original evidence with unavailable metadata and no recovery-family fallback.

Listing, inspecting, downloading and searching do not query controllers, open
backups, prepare a recovery or revalidate parent/source availability. Recorded
lineage leaves the child outcome and immutable evidence unchanged. Ordinary
records, existing writers/helpers and graphics/styles retain their contracts.

Next, qualify further native input/host and runtime/compilation semantics against
actual source evidence. Broader rollback, binary/SA/cross-host reassignment,
resources/packages and CCT/physical/BTCVT acceptance remain separate. JCI-10/IO-02
stay partial. See [recorded terminal recovery lineage](docs/native-terminal-recovery-ledger.md).

## 2026-11-05 IO-02/JCI-09 delivery: recorded terminal-label encoding

`FMT-NATIVE-TERMINAL-LABELS-001` adds explicit original/effective local-copy APIs
using terminal compiler profile 3. Observed ASCII/UCS-2 labels retain their exact
charset, payload widths and framing; only the reviewed Slot and label payloads
change. Output-only namespaces remain separate, and every other expanded byte
and merged value stays intact. Older routes and compiler profiles remain available.

Authored observed binary schemas contain state labels and counters rather than
invented analog configuration. Actual retained VMA evidence informs encoding
admission; no site inventory or controller archive is committed. Local copies
create no field authority. Existing field compilers, transfers, recovery helpers,
ledger, interface and graphics retain their contracts.

Next, expose the new local profile in contextual Points & I/O, then qualify binary
configuration/runtime and field semantics against actual source evidence. Source
capability reporting, SA/cross-host reassignment, resources/packages and CCT/
physical/BTCVT acceptance remain separate. IO-02/JCI-09 remain partial. See
[encoding-preserving terminal copies](docs/native-terminal-label-encoding.md).

## 2026-11-05 IO-02/UX-03 delivery: contextual encoded terminal copies

`UI-NATIVE-TERMINAL-LABELS-001` switches the existing Points & I/O local-copy task
to explicit profile 3. Actual source/occupancy and recorded ASCII/UCS-2 metadata
bind review; both label payloads retain their charset. Exact original document
and nested compiler seals preserve numeric tokens and Unicode ordering. Local
native/review downloads retain the existing artifact/export checks.

Draft retention, source/basis/target/lifecycle invalidation, controller/CAF entry
and layout remain. Unknown charset/proof/document evidence cannot enable Save;
delayed digest completion cannot revive retired work. Old parser/API defaults and
all backend/field/recovery/ledger/graphics/style contracts remain separate.

Next, add source-specific capability evidence for the explicit encoded profile,
then qualify binary configuration/runtime and field semantics against actual
sources. SA/cross-host moves, resources/packages and CCT/physical/BTCVT acceptance
remain separate. IO-02/JCI-09 remain partial. See
[the encoded terminal workflow](docs/native-terminal-label-workflow.md).

## 2026-11-05 JCI-01/IO-02 delivery: encoded terminal support evidence

`FMT-NATIVE-TERMINAL-LABEL-CAPABILITIES-001` adds explicit capability profile 16,
preserving the full older report while appending independently compiled original
and saved-effective profile-3 local-copy witnesses. Actual captured inputs/free
slots and exact source/record/property/charset/compiler/merge evidence determine
support. Analysis creates no retained edit, plan, receipt or transfer authority.

The existing contextual table shows current original/effective local operations
before the separately qualified analog field row. Legacy copy rows remain in
exact downloadable evidence; the main table and default/older profiles retain
their contracts. Closed browser admission rejects inconsistent new or predecessor
evidence. Source/task retirement, controller/CAF context and graphics stay intact.

Next, qualify binary configuration/runtime and field semantics from actual source
evidence, then further host-specific reassignment. SA/IOM/cross-host operations,
resources/packages and CCT/physical/BTCVT acceptance remain separate. JCI-01,
IO-02/JCI-09 remain partial. See
[encoded terminal support](docs/native-terminal-label-capabilities.md).

## 2026-11-05 IO-02/JCI-09 delivery: existing binary terminal transfer backend

`FMT-NATIVE-BINARY-TERMINAL-001` adds explicit input action `binary-terminal` and
transfer profile 3. Observed typed class-242 state labels/index, optional polarity
and runtime counters replace any assumption of analog scaling fields. Actual
local identity/occupancy and non-counter configuration bind source and review;
fresh counter values remain current. Saved settings that would undo the new
binding prevent compilation before review/dispatch.

The existing input writer retains all confirmations, exact one-use review,
target/interface/identity/source, full image and separately published binary
configuration checks. Explicit profile/compiler/action pairing and numeric-safe
body/options binding prevent substitution. Unknown outcomes retain evidence and
reconcile without replay. Older input/recovery actions, interface and graphics
retain their existing contracts; no site inventory is embedded.

Next, expose contextual binary review/Apply/readback controls, recorded binary
metadata and source capability evidence, then qualify further host-specific
reassignment. Binary allocation/electrical edits, SA/IOM/cross-host movement,
resources/packages and CCT/physical/BTCVT acceptance remain separate. IO-02 and
JCI-09 remain partial. See [binary terminal transfer](docs/native-binary-terminal-transfer.md).

## 2026-11-05 IO-02/UX-03 delivery: contextual binary terminal workflow

`UI-NATIVE-BINARY-TERMINAL-001` exposes profile-3 source, local copy, field review,
all confirmations, Apply, published readback and retained evidence within existing
Points & I/O. Capture and controller route are reused, the ordinary analog form
and unfinished text are retained, and binary work has its own bounded drafts.
Closed source/proposal/compiler/document/receipt admission prevents stale or
inconsistent evidence from enabling a save, Apply or verified outcome.

Local operations retain navigation; field operations keep the existing global
lock. Task/source/target/lifecycle changes cancel reviews, and delayed HTTP/digest
completion cannot restore retired work. Unknown transfers retain exact evidence
and reconcile without replay. Verified transfer marks the previous capture stale
for further input field changes. Backend code and all styles remain unchanged.

Next, add recorded binary metadata to shared Changes/History and source-specific
binary capability evidence, then further host-specific reassignment. Binary
allocation/electrical edits, SA/IOM/cross-host moves, resources/packages and CCT/
physical/BTCVT acceptance remain separate. IO-02/JCI-09 remain partial. See
[the binary terminal workflow](docs/native-binary-terminal-workflow.md).

## 2026-11-05 IO-02/UX-03 delivery: recorded binary terminal movement

`HIST-NATIVE-BINARY-TERMINAL-001` adds closed historical profile-3 metadata to the
existing Changes/History journal. Actual saved transfer evidence binds the binary
object, terminal movement, preserved state configuration, recorded confirmations
and exact compilation/source/output fingerprints. Runtime counters are explicitly
historical. Uncertain outcomes remain uncertain even when metadata is readable.

Independent browser admission withholds tool links for malformed binary records;
explicit binary records cannot fall back to injected analog metadata. Original
endpoint bytes remain downloadable. Local input-tool navigation preserves current
controller/file context, and recorded evidence creates no new transfer authority.
Listing remains disconnected and does not reopen backups or instantiate compilers.
Existing field writers, compilers, recovery and all graphics/styles stay separate.

Next, add source-specific binary capability evidence, then further host-specific
reassignment. Binary allocation/electrical changes, SA/IOM/cross-host movement,
resources/packages and CCT/physical/BTCVT acceptance remain separate. IO-02/JCI-09
remain partial. See [recorded binary moves](docs/native-binary-terminal-ledger.md).

## 2026-11-05 JCI-01/IO-02 delivery: binary source capability evidence

`FMT-NATIVE-BINARY-TERMINAL-CAPABILITIES-001` adds explicit capability profile 17,
appending one actual binary compilation witness while preserving the complete
profile-16 report. The captured closed configuration, saved settings, occupancy,
source/native hashes, charset and compiler result determine source support.
Counters stay historical; saved binding conflicts prevent qualification. Analysis
creates no retained edit, field plan, receipt, network query or transfer authority.

The existing contextual terminal table adds the binary row after local copies and
analog transfer. Closed independent browser admission binds the source and full
predecessor evidence. Exact downloads, source/task retirement, controller/CAF
continuity and horizontal engineering-table behavior retain existing contracts.
The main table, field compilers/writers, recovery, journal and styles stay separate.

Next, qualify further host-specific reassignment and SA host evidence. Binary
allocation/electrical changes, SA/IOM/cross-host movement, resource/packages and
CCT/physical/BTCVT acceptance remain separate. JCI-01/IO-02/JCI-09 remain partial.
See [binary terminal support](docs/native-binary-terminal-capabilities.md).

## 2026-11-05 IO-02 delivery: captured hardware host evidence

`IO-NATIVE-HOST-EVIDENCE-001` corrects host resolution for new MOI/CAF analyses.
Controller-root input references coexist with SA modules and cannot establish a
local terminal assignment. Unknown hosts keep original point/configuration/raw
record evidence, mark inventory incomplete and leave candidate spares unverified.
Unique explicit module addresses and unique module-parent references remain usable;
conflicts, duplicates, orphan/unsupported addresses and unqualified Device Reference
properties cannot become local assignments or enable relocation review.

The existing hardware workbench presents these results within Points & I/O,
including disconnected entry for local archive/report inspection. Field actions
retain their connection guards; current CAF/graph context remains.
Configured module evidence, original source downloads and supported survey paths
remain available. Existing positive fixtures now carry explicit module references;
the original ambiguous root form is retained as a regression case. All field
readers, native compilers/writers, recovery and journals stay separate. Compact
input tables use contained scrolling and readable columns within the existing
teal/neutral workspace. Source archives and original uncommitted work remain intact.

Next, add explicit saved-archive reanalysis against retained source bytes, then
qualify further typed Device Reference and host-specific reassignment semantics.
Historical stored reports are not silently rewritten. SA/IOM/cross-host writes,
resources/packages and CCT/physical/BTCVT acceptance remain separate. IO-02/JCI-09
remain partial. See [captured host evidence](docs/native-hardware-host-evidence.md).

## 2026-11-05 IO-02/UX-03 delivery: saved hardware archive reanalysis

`IO-SAVED-HARDWARE-REANALYSIS-001` adds explicit local reanalysis within the existing
hardware archive details. The exact selected saved bytes, source hash, regular-file
identity and recorded size bind a new analysis record. Earlier cached host claims
do not supply its result. Parent metadata/file remain unchanged; the child records
exact parent/source lineage and retains original capture provenance.

Closed browser admission prevents inconsistent child responses from replacing the
selection. The child option/selection update together before library refresh, and
matching admitted evidence remains visible during reload. Local reviews
retire, and target/task/lifecycle changes withhold delayed results. Existing reports
are not silently correlated. Missing/changed sources and retention/storage failures
cannot become new analyzed evidence or partial retained children. Reanalysis makes
no network query, controller write, plan or physical-identity verification.

Next, qualify further typed Device Reference and host-specific reassignment semantics
against actual source evidence. General allocation/electrical changes, SA/cross-host
writes, resources/packages and CCT/physical/BTCVT acceptance remain separate. IO-02/
JCI-09 remain partial. See [saved archive reanalysis](docs/saved-hardware-reanalysis.md).
## 2026-11-05 UX-03 delivery: guided engine and trunk discovery

Connection setup now offers observed computer networks without requiring a bind
address to be known. The existing discovery task combines router advertisements
with ordinary BACnet/IP responders, reads engine names and loads the selected
engine's networks, retaining the cached-binding fallback. It guides focus from
engine to network to scanned controller and keeps numeric/protocol controls in
Advanced. No top-level feature destination or model-based inventory is introduced.

IP responders remain candidates; reported network identities, current-response
limits and cached provenance remain explicit. Fresh names are bound to actual
identity and interface evidence. Connection changes and reopen retire late replies.
Authored HTTP/UDP workflows and private field reads qualify this discovery slice;
controller writers and transport authority are unchanged. See
[the guided connection scope](docs/guided-controller-discovery.md).

## 2026-11-05 IO-02/JCI-09 delivery: encoded analog terminal transfer backend

`FMT-NATIVE-ENCODED-ANALOG-TERMINAL-001` adds explicit action `encoded-terminal`
and transfer profile 4, preserving original profiles/actions. Typed analog source
configuration, observed ASCII/UCS-2 label encoding and actual recorded availability
bind one existing same-controller universal-input move. Paired absent linear output
endpoints stay absent. Saved overrides cannot undo the new binding after compilation.

The existing writer retains one-use exact reviews, all confirmations, pinned current
interface/target/identity, fresh source/static/settings checks and full-image plus
published readback. Sealed profile/compiler/action pairing and canonical body/options
binding prevent substitution. Unknown outcomes reconcile without replay. No source
inventory is embedded; all other native expanded bytes/configuration remain intact.

Available CAF examples do not supply Device Reference bindings that would qualify
broader host writes; that evidence dependency remains explicit. Next, expose this
encoding-preserving analog profile within existing Points & I/O, then source-specific
capability, recorded evidence and recovery support. SA/cross-host writes, general
compilation, resources/packages and CCT/physical/BTCVT acceptance remain separate.
IO-02/JCI-09 remain partial. See [encoded analog transfer](docs/native-encoded-analog-terminal-transfer.md).

## 2026-11-05 IO-02/UX-03 delivery: contextual encoded analog terminal movement

`UI-NATIVE-ENCODED-ANALOG-TERMINAL-001` adds Move a configured analog input within
existing Points & I/O, using the selected capture and exact controller route.
Closed profile-4 source/review/receipt admission preserves typed configuration,
recorded ASCII/UCS-2 labels and paired absent output endpoints. A read-only table
makes recorded configuration/absence visible before review. Local copies verify
exact output bytes; original review/receipt downloads remain unchanged.

All three field confirmations, one-use reviews and separately published readback
remain required. Delayed responses/digests cannot restore retired authority;
unknown outcomes retain durable evidence and reconcile without replay. Verified
movement marks the old capture stale across ordinary/binary/analog field work.
The original form text, contextual graph/CAF, navigation, styles and separate
binary workflow remain available. Drafts/evidence stay bounded.

Next, add source-specific profile-4 capability, recorded evidence and recovery
support. General native compilation, allocation/electrical changes, SA/cross-host
writes, resources/packages and CCT/physical/BTCVT acceptance remain separate.
IO-02/JCI-09 remain partial. See [analog terminal workflow](docs/native-encoded-analog-terminal-workflow.md).

## 2026-11-05 IO-02 delivery: captured typed analog transfer support

`FMT-NATIVE-ENCODED-ANALOG-CAPABILITIES-001` adds explicit capability profile 18,
appending one actual typed analog compilation witness while preserving the complete
profile-17 report. Exact captured configuration/storage, saved-setting merge,
source/native hashes, recorded availability and observed charset determine support.
Paired absent linear output endpoints stay absent. Saved binding conflicts and
unsupported types/presence cannot qualify a move. Analysis creates no retained
edit, field plan, receipt, network query or transfer authority.

The existing contextual terminal table adds the configured analog row. Independent
closed browser admission binds its full predecessor evidence and new typed witness;
original downloads, source/task retirement, controller/CAF continuity and contained
engineering-table scrolling remain. Main operations, field compilers/writers,
recovery, journal and styles keep their existing behavior. Shared analog admission
predicates are exported without changing their behavior.

Next, add recorded profile-4 Changes/History evidence and previous-terminal recovery.
General compilation, allocation/electrical changes, SA/cross-host writes, resources/
packages and CCT/physical/BTCVT acceptance remain separate. IO-02/JCI-09 remain
partial. See [typed analog support](docs/native-encoded-analog-capabilities.md).

## 2026-11-05 IO-02/UX-03 delivery: recorded configured analog terminal movement

`UI-NATIVE-ENCODED-ANALOG-LEDGER-001` adds a separate closed historical profile for
encoded analog transfer evidence in existing Changes/History. It records terminal
movement, exact stored typed configuration/field presence, preserved charset,
fingerprints and confirmations. Paired absent output endpoints remain visible as
Not stored. Original evidence downloads and uncertain/verified outcomes remain
unchanged; this projection grants no current identity, live values or field authority.

Backend and browser admission independently validate their evidence. Inconsistent
profile-4 metadata cannot fall back to older input/terminal/binary/recovery views
or tool links. Valid local navigation retains the current graph/CAF/controller
context and starts fresh ordinary input work. No backup reopening, compilation,
network query, automatic staging or graphic stylesheet change is introduced.
Existing ledger families and all original uncommitted work remain preserved.

Next, qualify profile-4 previous-terminal recovery from verified original evidence
and an exact current capture, with fresh review/confirmations/transfer/readback.
General compilation, allocation/electrical changes, SA/cross-host writes, resources/
packages and physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-09 remain
partial. See [recorded analog movement](docs/native-encoded-analog-ledger.md).

## 2026-11-05 IO-02/JCI-10 delivery: local configured analog previous-terminal proposal

`FMT-NATIVE-ENCODED-ANALOG-RECOVERY-001` adds explicit local backend preparation
from a resolved verified profile-4 receipt and exact current capture. Original
files, canonical edit/compilation, identity/route/static directory, payload hashes
and typed preservation bind the proposal. Selected configuration/field presence
must remain unchanged; the inverse preserves current saved values, ASCII/UCS-2
label encoding and paired absent output endpoints. An already-recorded previous
binding yields no proposal. Original records/files remain unchanged.

Preparation grants no plan, field token, query, transfer or automatic rollback.
Sealed lineage/evidence remains separate from field authority. Earlier analog/
binary profiles cannot supply the proposal, and earlier recovery/writer/UI
contracts remain unchanged. This delivery adds no web staging control yet.

Next, bind the new origin to a fresh confirmed field review/transfer/readback,
then expose it in the existing configured analog workspace and recorded lineage.
General restore/compilation, allocation/electrical changes, SA/cross-host writes,
resources/packages and physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-10
remain partial. See [local configured analog recovery](docs/native-encoded-analog-recovery.md).

## 2026-11-05 IO-02/JCI-10 delivery: parent-bound configured analog recovery transfer

`FMT-NATIVE-ENCODED-ANALOG-RECOVERY-TRANSFER-001` adds a separate typed field-review
route for the exact local previous-terminal proposal. Its encoded-analog lineage
namespace remains distinct from older recovery contracts. Parent/source origin,
selected guard, typed configuration/field presence, target and terminal pair bind
the new review. Missing/altered lineage cannot demote a plan; parent evidence is
revalidated before durable intent and application dispatch.

The existing profile-4 writer retains current route/interface/identity, fresh
source/settings/capacity checks, all three confirmations, one-use review, complete
native/published readback and no-replay uncertainty recovery. Child receipts retain
parent/origin evidence and unrelated current saved values remain current. Ordinary
inputs and older recovery/transfer families preserve their behavior.

Next, expose preparation, explicit staging, fresh review, Apply and readback inside
the existing configured analog task, then add recorded lineage in Changes/History.
General restore/compilation, allocation/electrical changes, SA/cross-host writes,
resources/packages and physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-10
remain partial. See [configured analog recovery transfer](docs/native-encoded-analog-recovery-transfer.md).

## 2026-11-05 IO-02/UX-03 delivery: contextual configured analog previous-terminal recovery

`UI-NATIVE-ENCODED-ANALOG-RECOVERY-001` adds local preparation, explicit staging,
original evidence download, verified local copies and a fresh confirmed parent-bound
field review/Apply/readback inside the existing configured analog input task.
Independent closed browser admission binds actual typed configuration/storage,
charset, literal payloads, source and original receipt. No automatic rollback,
model-based inventory, global feature destination or stylesheet change is added.

The original analog selection/destination and separate ordinary input form remain
available. Bounded drafts survive task navigation; source/target/draft/lifecycle
retirement withholds late responses and receipt digests. Missing or altered parent
lineage cannot demote a review or verified result. Unknown outcomes retain evidence
and reconcile without replay. Verified movement restores the ordinary draft and
marks the old capture stale across related input writers. Existing compiler,
binary/ordinary/legacy recovery, graph/CAF and interface behavior remain preserved.

Next, present recorded configured analog recovery lineage in Changes/History.
General restore/compilation, allocation/electrical changes, SA/cross-host movement,
packages/resources and physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-10
remain partial. See [configured analog recovery workflow](docs/native-encoded-analog-recovery-workflow.md).

## 2026-11-05 IO-02/JCI-10 delivery: recorded configured analog recovery lineage

`UI-NATIVE-ENCODED-ANALOG-RECOVERY-LEDGER-001` adds historical parent, input,
terminal-pair and verification references inside existing Changes/History.
Backend and browser independently bind the closed encoded-analog origin to the
recorded child and typed terminal evidence; the browser also verifies its original
Python-compatible seal. Missing, mixed or altered lineage cannot fall back to
earlier input/recovery metadata or grant parent/tool links.

Original evidence downloads, unknown outcomes, current graph/CAF/controller context
and the existing graphics remain preserved. Parent search is local and explicit;
valid input navigation starts fresh selection. Projection performs no source/parent
lookup, compilation, controller query or write. Recorded provenance never restores
field authority or silently verifies an uncertain child.

Next, qualify previous-terminal recovery for configured binary inputs, while
continuing the separate evidence work for broader host-specific reassignment.
General restore/compilation, allocation/electrical changes, SA/cross-host movement,
resources/packages and physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-10
remain partial. See [recorded analog recovery](docs/native-encoded-analog-recovery-ledger.md).

## 2026-11-05 IO-02/JCI-10 delivery: local configured binary previous-terminal proposal

`FMT-NATIVE-BINARY-TERMINAL-RECOVERY-001` adds explicit local preparation from a
resolved verified profile-3 binary terminal move and exact current capture.
Original files, canonical compilation, identity/route/static directory and payload
hashes bind the proposal. Selected non-counter configuration and optional-field
presence remain unchanged. The inverse preserves current saved counters, unrelated
saved values and ASCII/UCS-2 terminal-label encoding. An already-recorded previous
binding produces no proposal; original evidence remains immutable.

Preparation grants no field plan, query, transfer or automatic rollback. Earlier
input/recovery families and all field writers remain unchanged. No web staging
control is added in this backend delivery.

Next, bind the binary recovery origin to fresh field review/confirmations and
transfer/readback, then expose the workflow in existing Points & I/O and record
lineage in Changes/History. Broader host-specific reassignment requires separate
evidence. General restore/compilation, allocation/electrical changes, SA/cross-host
movement, packages/resources and physical/CCT/BTCVT acceptance remain separate.
IO-02/JCI-10 remain partial. See [local binary recovery](docs/native-binary-terminal-recovery.md).

## 2026-11-05 IO-02/JCI-10 delivery: parent-bound configured binary recovery transfer

`FMT-NATIVE-BINARY-TERMINAL-RECOVERY-TRANSFER-001` binds the previous-terminal
binary proposal to a fresh confirmed profile-3 field review and transfer. Its own
lineage namespace, original receipt, selected non-counter configuration and exact
source/target/ref/terminal pair prevent removed, altered or substituted recovery
metadata from becoming an ordinary move. Parent evidence is revalidated before
creating durable intent and dispatching the application.

The existing writer retains fresh interface/route/identity/source/settings/capacity
checks, all three confirmations, one-use plans and complete native/published
readback. Current saved counters and unrelated values remain current. Unknown
outcomes preserve evidence and reconcile without replay. Earlier transfer/recovery
families remain preserved.

Next, expose binary preparation, explicit staging and confirmed review/Apply/readback
inside the existing Points & I/O task, then present recorded lineage in
Changes/History. Broader host reassignment, allocation/electrical changes,
SA/cross-host movement, general restore/compilation, packages/resources and
physical/CCT/BTCVT acceptance remain separate. IO-02/JCI-10 remain partial.
See [configured binary recovery transfer](docs/native-binary-terminal-recovery-transfer.md).

## 2026-11-05 IO-02/UX-03 delivery: contextual configured binary previous-terminal recovery

`UI-NATIVE-BINARY-TERMINAL-RECOVERY-001` adds local preparation, explicit staging,
evidence/local-copy download and fresh confirmed parent-bound review/Apply/readback
inside the existing configured binary task. Closed browser admission binds the
report/origin seals, source, selected typed configuration/counter presence, encoded
terminal payloads and original receipt. No automatic rollback or new global
workspace is added.

Ordinary binary drafts remain available and recoverable. Manual edits retire lineage;
discard clears parent, staged recovery and saved ordinary selection. Bounded context
retains local work across navigation while source/target/lifecycle changes retire
field authority and withhold late replies. Verified transfer marks old captures stale;
uncertain outcomes retain evidence and reconcile without replay. Graph/CAF context,
all backend contracts and existing graphics remain preserved.

Next, expose recorded binary recovery lineage in Changes/History. Broader
host-specific reassignment, general restore/compilation, allocation/electrical
changes, SA/cross-host movement, packages/resources and physical/CCT/BTCVT acceptance
remain separate. IO-02/JCI-10 remain partial.
See [configured binary recovery workflow](docs/native-binary-terminal-recovery-workflow.md).

## 2026-11-05 IO-02/JCI-10 delivery: recorded configured binary recovery lineage

`UI-NATIVE-BINARY-TERMINAL-RECOVERY-LEDGER-001` adds original receipt, binary input,
inverse terminal pair and historical verification inside existing Changes/History.
Backend and browser independently bind the closed origin and original seal to valid
child terminal evidence. Missing, altered or mixed binary recovery fields cannot
fall back to older input, recovery, point-name or connection shortcuts.

Historical child counters retain their recorded optional presence and typed values;
no parent/current counter comparison is inferred. Original downloads and uncertain
outcomes remain unchanged. Parent search stays local and explicit. Input navigation
preserves graph/CAF/controller context and starts fresh selection. Projection performs
no parent/source/compiler/controller work and grants no field authority. Existing
workflow styling and prior ledger contracts remain preserved.

Continue source-derived JCI configuration/package evidence and broader host-specific
reassignment qualification. General compilation/restore, allocation/electrical edits,
SA/cross-host movement, resources/packages and physical/CCT/BTCVT acceptance remain
separate. IO-02/JCI-10 remain partial.
See [recorded binary recovery](docs/native-binary-terminal-recovery-ledger.md).

## 2026-11-05 JCI-07 delivery: durable CAF/source references

`JCI-CAF-SOURCE-REFERENCES-001` adds explicit saved references in existing
Program → CAF → Compatibility. Saving recomputes literal identity evidence from
the original opened CAF and selected retained native backup or BACnet File. The
original report, source hashes, exact recorded target and classification persist
across restarts. Reopening the same CAF hash restores its references; changed
CAF bytes do not inherit them.

Complete coverage counts accompany a bounded first detail page. Differences and
incomplete identity remain visible. Listing, downloading and removing a saved
reference need no original source capture and perform no controller queries.
Transactional deduplication and capacity checks retain existing work without
eviction. Removal affects only the reference and its report. Existing comparison
readers, local drafts and field workflows remain preserved.

Continue semantic/package compatibility and verified live application association.
Saved historical references cannot provide live inventories, matching logic,
compiler compatibility or transfer authority. General native authoring, package
qualification and physical acceptance remain separate roadmap work. JCI-07 remains
partial. See [saved CAF/source references](docs/caf-source-references.md).

## 2026-11-05 JCI-02/UX-04 delivery: saved unfinished CAF scalar drafts

`UI-CAF-SCALAR-DRAFTS-001` adds explicit draft checkpoints within existing local
CAF Changes. Exact unfinished scalar text can be saved and restored after reopening
the same original CAF. Source-derived property and Enum eligibility are checked
again without parsing or normalizing incomplete replacement text. Existing guarded
CAF export remains the authority for producing a local copy.

Restoration preserves differing current proposals until explicit replacement,
retires earlier scalar export-success state and keeps other edit families intact.
Saved checkpoints remain until explicit removal. Transactional generation/revision
checks prevent concurrent overwrite and stale updates after deletion/recreation;
bounded storage retains earlier work without eviction.

Continue recovery for other native edit families and broader typed native authoring.
This local scalar scope does not establish compiler/package compatibility, field
write authority or physical acceptance. JCI-02 and UX-04 remain partial.
See [CAF scalar draft recovery](docs/caf-scalar-draft-recovery.md).

## 2026-11-05 JCI-02/JCI-03 delivery: existing CAF connection removal

[CAF connection removal](docs/caf-connection-removal.md) adds a separate local
source/preview/export operation and contextual Program → Logic workflow for one
recorded wire occurrence and its aligned continuation. It preserves other XML
bytes, object identities, blocks, execution order, layout, destination settings
and archive metadata, then reparses the output. Duplicate tuples remain distinct;
review reports other recorded writers at the selected destination port.

Original-source drafts, explicit conflict handling and guarded save/open-copy
steps retain the existing controller-centered workspace. Removal is not silently
combined with scalar, hardware, instance, creation or other wiring proposals.
Existing CAF and native MOI editors keep their separate admission contracts.

This implements a bounded local graph-editing scope under JCI-02/JCI-03. General
native logic generation, compiler/package/resource validation, unwired runtime
behavior and physical deployment remain incomplete. Next independent authoring
priorities are combined scalar/wiring CAF copies and opt-in Enum input scenarios.

## 2026-11-06 JCI-02/JCI-03 delivery: combined scalar and wiring CAF copies

`FMT-CAF-COMBINED-COPY-001` adds one explicit local copy containing current scalar
proposals and one selected existing-source rewire or connection addition. The
contextual Program → Logic task preserves the existing scalar-only Save action,
separate graph operations, original-source drafts and verified explicit copy
opening. If two wiring candidates exist, the operator chooses which one to include.

The adapter admits both operations independently against the original CAF, runs
both composition orders and checks the final XML against independently bounded
original byte deltas. It preserves identities, native types/configuration, unrelated
XML and archive metadata. Raw text, canonical exported values, actual changed-field
counts and literal intermediate reports remain distinct. Fully unchanged output
returns the exact original bytes. Stale work cannot download a partial result or
mark only one proposal family exported.

Continue opt-in Enum input scenarios and recovery for other native edit families.
General authoring, native compilation/package/resource qualification and physical
deployment remain separate work. JCI-02/JCI-03 remain partial.
See [combined CAF copies](docs/caf-combined-copy.md).

## 2026-11-06 JCI-05 delivery: opt-in numeric Enum input scenarios

`FMT-CAF-ENUM-INPUT-SCENARIOS-001` adds explicit local-scenario version 2 for
eligible recorded class-528 version-1.0 Input Enum codes. The default version-1
Float/Boolean contract remains exact. Output Enum blocks stay excluded; actual
set attributes are retained without inventing state membership or code meanings.

The existing scenario task supports separate retained version drafts and saved
records, strict canonical UInt32 events, unchanged timing/local-quality rules and
matching version-2 startup copies. Source/profile/input guards, bounded shared
storage, revisions and exact selected-frame artifact checks remain required.
Version changes synchronously retire pending downloads, including profile ABA.
Only the selected supported saved input leaves change in a startup copy.

Continue recovery for other native edit families and independently qualify native
algorithm execution, resources/packages, broader compilation and deployment.
Local input-stimulus previews do not execute native CAF logic or calculate controller
outputs. JCI-05 remains partial for native simulation and physical acceptance.
See [numeric Enum input scenarios](docs/caf-local-input-scenarios.md#opt-in-numeric-enum-inputs-version-2).

## 2026-11-06 JCI-02/UX-04 delivery: saved unfinished CAF wiring drafts

`UI-CAF-WIRING-DRAFTS-001` adds explicit checkpoints for original-source rewire
and new-connection selections in existing Program → Logic. Partial selectors,
original occurrence identity and source graph evidence persist across reopening
the same original CAF. Differing current choices require explicit replacement;
restoration grants no exported marker or successful compatibility review.

Bounded local storage retains prior contexts without eviction. Generation/revision
checks protect concurrent changes and delete/recreate ABA. Original graph/member
and tuple/count evidence is rechecked before restoration. Late callbacks through
intent, source, target and lifecycle changes cannot replace current choices.
Incomplete connection work participates in existing discard protection; other
edit families and their independent checkpoints remain available.

Continue recovery for additional native edit families and broader typed native
authoring. Compilation/package/resource and physical deployment evidence remain
separate. JCI-02 and UX-04 remain partial.
See [CAF wiring draft recovery](docs/caf-wiring-draft-recovery.md).

## 2026-11-06 UX-03/RUN-03 delivery: offline pulse metering access

`UI-OFFLINE-PULSE-METERING-001` exposes the existing exact integer pulse review
inside **Points & I/O → Pulse metering review** without requiring a selected
controller or an open interface. It uses the existing task navigation and styling.
Raw parameter and batch text remain available across workspace task changes;
review/export authority and native observations are not retained with that draft.
Reloading still requires an exported configuration to restore prior work.

The observed-coefficient workflow stays in **Detailed point evidence**, uses the
actual verified controller route and preserves separate synthetic state. Local
review/import/export performs no extra field reads or writes. Current guided
entry, direct/routed requests, exact signed native evidence, integer arithmetic,
failure and late-response checks qualify this interface scope independently.

Native counter configuration, physical debounce/persistence/overflow, graph
lowering and broader JCI runtime/compilation remain separate. RUN-03 and UX-03
remain partial. See [pulse metering](docs/accumulator-prescale.md).

## 2026-11-06 QA-01/QA-03 delivery: full backend qualification and stable native case names

[The November 6 qualification](docs/software-validation-2026-11-06.md) records
10,747 passing installed-wheel backend cases with three specified skips, together
with the original source run, its 32 Node-path setup errors and the exact passing
follow-up. A separate TypeScript contract run passed 1,737 cases. Original
failures and historical unresolved observations remain retained.

`QA-NATIVE-FIXTURE-IDENTITY-001` fixes three collection-time gzip timestamps and
names the six related native rejection cases explicitly. It preserves test
bodies, source payload semantics, application runtime and native admission.
Compiler-version byte reproducibility and physical/CCT/BTCVT acceptance remain
separate. QA-01 and QA-03 remain partial overall.

## 2026-11-06 RUN-01 delivery: explicit portable single-step duration

`UI-SIMULATION-STEP-DURATION-001` adds opt-in elapsed seconds to the existing
**Program → Simulate** Step action. It reuses the portable engine's optional
`dt` without changing saved scan intervals, timer thresholds or paced Run.
Project interval remains the default and sends the unchanged request shape.
Custom timing disables Run and accepts only a finite duration in `(0, 60]`.

Raw unfinished text survives task navigation; Reset retains the selection and
source replacement returns to Project interval. Admission checks run before
repaint, receipts bind the actual requested duration, and late first receipts
retire only their exact owned engines. Timing changes cannot clear a paced fault
or uncertain outcome. Existing scenarios retain their independent fixed-interval
contract. All operations remain local with field interfaces closed.

Actual-runtime-dt UI access is delivered for portable explicit Step. Native live
Timer duration ports, startup/reset/profile equivalence, target-width lowering,
controller resources and physical acceptance still require separate work.
RUN-01 remains partial. See [simulation timing](docs/simulation-clock.md#explicit-single-step-duration).

## 2026-11-06 JCI-02/UX-04 delivery: saved unfinished recorded-copy drafts

`UI-CAF-CREATION-DRAFTS-001` adds explicit durable X/Y checkpoints inside the
existing recorded block/constant copy task. Original CAF, diagram, prototype,
family and installed inspector evidence stay bound. All existing admitted source
families use their current inspectors; saving/restoring never invokes an encoder.

Raw unfinished text survives reopening and restart. Differing current work gets
a literal coordinate comparison and explicit replacement; replacement rechecks
the saved revision. Restoration clears copy review/export/open-copy authority.
Exact checkpoint download and explicit removal remain local reference operations.
Bounded storage, strict generations/revisions and synchronous context counters
preserve old work and reject stale replies, including text/prototype/type ABA.

Scalar and wiring checkpoints, original CAF Save, copy editors and other local
draft families remain separate. General native authoring, packages/resources,
compilation and physical deployment still require independent work. JCI-02 and
UX-04 remain partial. See [recorded-copy draft recovery](docs/caf-creation-draft-recovery.md).

## 2026-11-06 JCI-03 delivery: combined native default and connection compilation

`FMT-NATIVE-COMBINED-DEFAULT-WIRE-001` compiles one existing Real default and one
existing connection source from the identical identity-qualified retained File
3/11/12 saved-parameter merge. The existing narrow compilers qualify independently
before both composition orders are reparsed and compared with the exact two
original byte-range patches. Other merged bytes, identity and record membership
remain exact; a combined no-op retains the exact merged source.

Program → Native backup defaults reuses the selected backup, route and proposed
default text. Actual retained diagrams, wires and qualified sources supply the
connection choices. Separate bounded drafts, source/proposal counters, review
validation and exact download hashes preserve the existing single-edit workflows.
Literal independent and intermediate reports remain attached to the new combined
profile; neither old transfer profile grants authority to the combined output.

This delivers local review/export. Fresh combined transfer/readback/recovery,
broader authoring, new identities, packages/resources, native execution and
CCT/physical acceptance remain separate. JCI-03 and JCI-09 stay partial. See
[combined native compilation](docs/native-combined-default-wire.md).

## 2026-11-06 JCI-09 delivery: combined native default and connection transfer

`FMT-NATIVE-DEFAULT-WIRE-TRANSFER-001` adds its own reviewed transfer profile to
the existing combined Program task. Apply rechecks the fresh original application,
saved directory, selected effective Real bits and connection configuration, then
preserves unrelated fresh settings through one shared merge and File 3 restore.
Identity, one-use sealed reviews, credentials, expiry, capacity, durable backup,
intent, ownership, cancellation and uncertainty rules remain required.

Readback checks the complete native bytes and both effective edits. Lost replies
retain uncertainty and readback after restart never replays restore. Exact JSON
review/receipt downloads and bounded Changes/History projections preserve both
recorded edits without granting historical field authority. Source/task/route/
disclosure/proposal counters retire stale reviews, including coalesced ABA.
Single-edit workflows and their independent profiles remain available.

This delivers a bounded combined transfer through authored direct/routed UDP and
source/installed browser qualification. General graph generation, new identities,
packages/resources, hardware changes, native execution, CCT comparison, BTCVT and
physical acceptance remain separate. JCI-03 and JCI-09 stay partial. See
[combined native transfer](docs/native-default-wire-transfer.md).

## 2026-11-06 JCI-01 delivery: actual combined-operation source qualification

`FMT-NATIVE-COMBINED-CAPABILITIES-001` adds explicit opt-in profile 19 to the
existing retained-source operation table. One actual paired compilation qualifies
local support; native omitted-field types and captured transport separately
qualify only a future field preflight. Older profiles/defaults and the complete
profile-18 prefix remain intact. No model inventory supplies a witness.

Literal source/selection/compiler reports retain both actual changes, independent
and intermediate proofs and original hashes. Bounded unsuccessful pair search is
not evaluated, rather than a claim that no pair is possible. Analysis stages no
editor draft, export review, field plan or receipt. Source/route/mode ownership
and synchronous counters retire stale results and downloads, including coalesced
mode ABA. The existing table supports keyboard focus and horizontal scrolling.

Packages/resources, broader native authoring, release migration, native execution,
CCT comparison and physical acceptance remain separate. JCI-01 remains partial.
See [combined operation support](docs/native-combined-operation-capabilities.md).


## 2026-11-06 JCI-02 / UX-03 delivery: unfinished native Real text portability

`UX-NATIVE-REAL-TEXT-001` adds explicit source-bound JSON export/import for the
ordinary native Real editor. Empty, incomplete, invalid and negative-zero text
remain raw strings. The same original capture/route/field/default binding is
required on another computer, using the existing native backup ZIP importer to
retain original files separately. Existing work must be explicitly discarded
before replacement; the 64-field no-eviction budgets remain intact.

Parent ownership and edit counters retire stale file completions/downloads,
including coalesced field changes. Import restores no native review, recovery
proposal, controller target or transfer authority. Native encoders/field writers
and the controller-file layout remain unchanged. This completes the scoped raw
text portability feature; JCI-02/03 and general native compilation remain partial.
See [unfinished native Real drafts](docs/native-real-draft-files.md).


## 2026-11-06 JCI-02/JCI-03 delivery: typed native default batch compilation

`FMT-NATIVE-DEFAULT-BATCH-001` compiles one to sixteen existing Real, Boolean or
Enum Default Value fields from one identity-qualified retained saved merge. Each
original narrow compiler report remains intact. Independent outputs must match
their own hashes and one selected byte replacement; forward/reverse archive edit
composition must reproduce the complete literal expected native image. Unknown
bytes, identity, membership/order, graph and captured Enum metadata remain intact.

Program provides actual field names/types/values, bounded source drafts, search,
selected-only filtering, pagination, local review and exact copy/review export.
Parent/local counters retire late results and downloads, including ABA, while
ordinary drafts remain separate. Existing native application transfer plans retire
synchronously across batch task changes; an active write keeps the switch locked.

This completes the scoped local batch compiler. Additional edit kinds, new native
identities/blocks/links, batch field deployment/recovery, packages/resources/native
execution, CCT comparison and physical acceptance remain separate. JCI-02/03/09
remain partial. See [typed default batches](docs/native-default-batch.md).

## 2026-11-06 JCI-01 delivery: actual typed default batch capability evidence

[Typed batch operation support](docs/native-batch-capabilities.md) adds an explicit
profile20 extension to the existing Program capability table. It retains the
complete profile19 prefix, ordinary UI14 and API default12, then runs the actual
batch source reader and compiler over at most sixteen recorded fields.
Independent edit reports, both composition orders and literal output hashes
remain visible without creating a draft, export review, field plan or journal.
Boolean-only and Enum-only sources remain independent of Real fields or diagrams;
serial, BBMD and missing interfaces do not remove local compilation support.
A failed bounded probe is not evidence that every batch is unsupported.

Browser validation retains the source and all previous qualification evidence;
mode counters retire old displays/downloads through rapid away-and-back changes.
Source/task changes, exact received JSON, existing raw drafts and keyboard/mobile
layouts retain their original contracts. JCI-01 remains partial overall. This
extension grants no batch field Apply, general authoring, packages/resources/
native runtime/CCT validation or physical/Bluetooth acceptance.

## 2026-11-06 JCI-02 / UX-03 / PORT-03 delivery: unfinished typed batch files

[Unfinished native batch files](docs/native-batch-draft-files.md) now preserve
selected raw Real/Boolean/Enum text with the original capture, full route, native
files, merge and actual typed field encodings. Strict bounded JSON and complete
file admission retain unfinished/invalid text without parsing it as a native
proposal. Explicit replacement refusal and the existing 32-source/16-field limits
preserve older work without eviction. Monotonic parent/local ownership guards
file read and actual digest awaits through edits, source/task/disclosure/visibility
changes and coalesced away-and-back events.

The controls remain inside the existing local batch task. Importing the original
backup on another computer remains separate; raw text restores no native review,
plan or field authority. Ordinary single-field drafts, native compilers, transfer
profiles and styles keep their existing contracts. Batch field deployment, general
native authoring/packages/resources/runtime and CCT/physical acceptance remain
separate work.

## 2026-11-06 JCI-03/JCI-09 delivery: guarded typed default batch transfer

[Typed default batch transfer](docs/native-default-batch-transfer.md) adds a
separate controller review and one-use File 3 restore inside the existing batch
editor. One to sixteen recorded Real/Boolean/Enum defaults share a fresh saved
merge; selected encodings, effective values, types and actual fixed Enum storage
remain guarded. Other fresh saved values are preserved, every selected value and
complete native application are read back, and lost acknowledgements retain a
durable receipt for explicit readback after restart without replay.

Strict browser evidence, exact exports, synchronous lifecycle/ABA guards, owned
operation locks and bounded local Changes/History preserve the controller/file
workflow and raw draft files. Authored direct and routed localhost peers establish
software behavior only. Previous-value batch recovery authoring, additional native
edit kinds, general authoring/packages/resources/runtime, CCT comparison and
physical/BTCVT acceptance remain separate. JCI-03/JCI-09 remain partial.

## 2026-11-06 QA-01/JCI-09 repair: matching-connection review lifetime

[Matching review lifetime](docs/native-matching-review-lifecycle.md) closes a
confirmed stale-handler gap in the existing controller workflow. Dispatch checks
the current review, parent editor/disclosure and native workspace generations
synchronously, including coalesced away-and-back changes. Late previews cannot
revive authority. Review preparation remains cancellable by closing the task;
capture/Apply/readback retain their ownership lock and late original receipts.

Local drafts, local copies, existing profiles, backend writers, timeouts/retries
and all styles retain their contracts. This repairs an existing acceptance scope
and adds no new feature-count claim. The register stays at 194 criteria: 140
implemented, 46 partial and eight pending. General native authoring, CCT/runtime/
package/resource and physical/BTCVT acceptance remain separate; JCI-09 and the
broader QA-01 work remain partial.


## 2026-11-06 JCI-01 delivery: typed batch transfer source prerequisites

`CAP-NATIVE-BATCH-TRANSFER-001` adds explicit profile21 to the existing operation
support table. The entire profile20 remains independently validated. Actual
retained fields determine fixed-slot exclusions and at most sixteen candidates
for one hypothetical transfer compiler check. Unavailable sources and failed
bounded probes retain separate explanations. No draft, token, journal or
controller query is created. The batch controller panel explains missing Enum
storage while preserving local compilation.

Exact evidence downloads and source/task/mode lifetime checks preserve the
controller/file workflow and unfinished drafts. The register now has 195 criteria:
141 implemented, 46 partial and eight pending. This completes only source
preflight; fresh field review, previous-value batch recovery, general native
authoring/packages/resources/runtime/CCT and physical/BTCVT acceptance remain
separate. See [batch transfer prerequisites](docs/native-batch-transfer-capabilities.md).


## 2026-11-06 JCI-10 delivery: previous effective typed batch preparation

`COMM-NATIVE-BATCH-RECOVERY-PREP-001` derives previous effective Real/Boolean/Enum
values from one resolved, historically verified native batch receipt. Actual
original files, guards, complete compilation and payload must reconstruct exactly.
The current retained source must match route, identity, expanded application and
static directory; each selected value must be previous or recorded-after. Other
current saved values remain current. A bounded hypothetical compilation and exact
JSON report create no controller query, plan, journal or field authority.

The existing receipt view gains a focused preparation task with typed comparison,
keyboard table access and source/task/editor lifetime checks. Ordinary unfinished
drafts remain separate. This completes local preparation only; fresh lineage-bound
recovery deployment is next, with general rollback, authoring/packages/resources/
runtime/CCT and physical/BTCVT acceptance still separate. The register now has 196
criteria: 142 implemented, 46 partial and eight pending. See
[previous batch preparation](docs/native-default-batch-recovery.md).

## 2026-11-06 JCI-09/JCI-10 delivery: previous typed batch controller transfer

`FIELD-NATIVE-BATCH-RECOVERY-001` adds a separate fresh controller review for the
previous values derived by local batch recovery preparation. Original receipt,
files, compiler, typed guards and lineage must reconstruct before review and
again before durable intent. Fresh unrelated saved settings remain current.
One new confirmed restore verifies the complete application and every selected
effective value; uncertain outcomes retain their own immutable receipt for
explicit read-only reconciliation after reload or restart without another restore.

The existing controller/file workflow contains the focused recovery task. Opening
it retires an ordinary batch review while preserving unfinished text. Shared
operation ownership and synchronous task/source/visibility/consumed-review checks
prevent stale callbacks from dispatching. Exact receipt export and loading remain
available without preparing another proposal. Direct/routed authored peers and
source/installed Chromium/WebKit qualify this bounded software scope only.

The register now has 197 criteria: 143 implemented, 46 partial and eight pending.
The ordinary Changes/History batch projection explicitly explains that recovery
lineage is not projected; a searchable recorded recovery ledger is next. General
rollback, new blocks/I/O, package/resource/runtime/CCT comparison and physical/
BTCVT acceptance remain separate. JCI-03, JCI-09 and JCI-10 remain partial overall.
See [previous batch controller transfer](docs/native-default-batch-recovery-transfer.md).

## 2026-11-06 JCI-10 delivery: recorded previous typed batch recovery

`COMM-NATIVE-BATCH-RECOVERY-LEDGER-001` adds a strict bounded local projection of
previous batch recovery lineage to existing Changes and History. Typed original
previous/result, retained-at-review and recovery-proposed values retain their
source order and signed-zero/Boolean/Enum distinctions. Parent search and original
JSON export remain local. Independent browser validation refuses altered metadata
and suppresses unsupported native-program handoff.

This resolves `IDEA-NATIVE-BATCH-RECOVERY-LEDGER-001`. Parent/source availability
and current controller state are not revalidated; uncertain and later inconclusive
child outcomes remain visible. No preparation, review, compilation, controller
query, restore or reconciliation is added. Ordinary records, field services and
teal styles remain independent. The register now has 198 scoped criteria: 144
implemented, 46 partial and eight pending. General rollback, authoring/CCT and
physical/BTCVT acceptance remain separate; JCI-10 remains partial overall. See
[recorded batch recovery](docs/native-default-batch-recovery-ledger.md).

## 2026-11-06 JCI-01/JCI-10 delivery: retained typed batch result comparison

`COMM-NATIVE-BATCH-RESULT-MATCH-001` reconstructs a verified original typed batch
compilation and payload, then compares an explicitly selected retained source.
Captured route/identity, expanded application, effective saved image, selected
typed values and the original before-transfer directory remain separate evidence.
Valid recompression preserves native matches; changed selected or unselected
saved values and different routes remain visible. Supported recovery children
use their own immutable backup and historical proof without reopening parents.

The existing Program receipt view adds local comparison and exact JSON export,
with source/receipt/task/visibility retirement and independent browser checks.
No field interface, recovery proposal, review token, journal, command or transfer
is created. Ordinary unfinished drafts, field contracts and teal styles remain
unchanged. The register now has 199 scoped criteria: 145 implemented, 46 partial
and eight pending. Other operation families, general native authoring/rollback,
CCT/runtime comparison and physical/BTCVT acceptance remain separate. See
[retained result comparison](docs/native-default-batch-result-match.md).

## 2026-11-06 JCI-10 delivery: portable retained comparison evidence

`COMM-NATIVE-BATCH-EVIDENCE-001` exports an explicitly selected current comparison
with original/current native capture archives, the original sealed intent and one
immutable verification proof. Fresh reconstruction must retain the displayed
comparison hash. Source differences remain differences; one shared capture is
packaged once. Existing archive bytes and field/import contracts stay independent.

The Program comparison adds a checked download with bounded fixed ZIP paths,
manifest/member checksums, intent/proof seals and synchronous context retirement.
No field interface, journal write, receipt import, restored credential/review or
controller action is added. This completes a scoped evidence export, with broader
verification packages, complete controller backups, import/viewer support, native
authoring/CCT and physical/BTCVT acceptance remaining separate. The register now
has 200 criteria: 146 implemented, 46 partial and eight pending. See
[comparison evidence export](docs/native-default-batch-evidence-bundle.md).

## 2026-11-06 JCI-02/JCI-03 delivery: guarded CAF execution order

[Execution-order copies](docs/caf-execution-order.md) now support explicit local
reordering of existing observed CAF diagram members. A strict full permutation
preserves each original forward/backward/self wire relationship; only changed
order numeric atoms are patched. Independent graph/XML/ZIP readback and original
source proofs guard the separate reviewed copy. Program keeps bounded drafts,
retiring reviews and stale callbacks across source/context/navigation changes.

General block semantics, resource/package validation, native compilation/download,
CCT/PCT reopening and physical acceptance remain separate. JCI-02/JCI-03 stay
partial overall. Existing graph creation/wiring and field profiles are unchanged.

## 2026-11-07 JCI-02/JCI-03 delivery: saved-effective native order compilation

[Native execution-order compilation](docs/native-execution-order.md) now merges
identity-qualified retained saved settings before changing an existing diagram's
order. Original numeric widths, wire phase relationships and every other expanded
byte remain exact. Independent native/graph readback, source/review seals and
checked downloads retain original evidence. Program reuses the existing diagram
operations and bounded graph drafts, with synchronous context retirement.

A separate [controller-transfer operation](docs/native-order-transfer.md) now
adds fresh capture, one confirmed restore, full readback and durable uncertainty
reconciliation. General native authoring, new identities/links, packages/resources/
runtime, CCT comparison and physical/BTCVT acceptance remain separate.
JCI-02/JCI-03/JCI-09 stay partial.

## 2026-11-07 JCI-03/JCI-09 delivery: guarded native order transfer

[Execution-order controller transfer](docs/native-order-transfer.md) reuses the
common durable native writer with a distinct operation/guard profile. Fresh
configuration guards cover the diagram and every existing member while saved
values are merged again before dispatch. Full native/effective readback verifies
the permutation, original numeric widths and wire phases. One-use confirmation,
capacity and ownership checks remain in the shared transaction.

Dropped acknowledgments retain uncertainty and restart/readback never replays
the restore. Original-image recovery stays distinct from verifying the proposed
order. Contextual Program controls preserve local drafts and late receipts while
retiring stale field reviews. Qualification uses authored direct/routed localhost
peers; physical/BTCVT/CCT acceptance and broader authoring remain unfinished.

## 2026-11-07 JCI-01/JCI-03/JCI-09 delivery: actual native order support

[Execution-order capability analysis](docs/native-order-capabilities.md) now
derives local compilation and separate transfer prerequisites from actual
retained diagrams and saved values. Profile22 preserves the older profile14
prefix and all older API profiles. It runs a bounded actual compiler/readback
witness, checks transfer-field qualification separately and distinguishes
captured transport from current access. Failed bounded searches remain not
evaluated rather than proving that no other permutation exists.

The existing Program source-support disclosure gains an independent optional
order analysis with source/authority/proof checks, exact exports and stale-response
retirement. It creates no controller query, user draft, field review or transfer
intent. Full native authoring, release/package/resource/runtime, CCT comparison
and physical/BTCVT acceptance remain unfinished.

## 2026-11-07 JCI-06/RES-001/UI-003 delivery: native size and capacity evidence

[Application size and capacity](docs/native-capacity-evidence.md) now shows
actual retained File3 bytes, expanded image size and record/diagram counts, plus
a separate explicit observation of the original selected controller's reported
capacity. The owned read validates identity, route/interface and native reply,
requires no backup credentials and sends no backup-state, restore or write.

The contextual backup inspector keeps historical source and observed capacity
separate, checks advisory comparison arithmetic, retires stale callbacks and
preserves exact response exports. Capacity for a retained archive does not
qualify the current program or a fresh merged payload: existing transfer
admission still captures/compiles and rechecks capacity before dispatch.
RAM/flash/scan accounting, native allocation, general compiler/resource/package/
runtime and CCT/physical acceptance remain incomplete.


## 2026-11-07 JCI-10/PORT-03 delivery: inspect portable comparison evidence

`COMM-NATIVE-BATCH-BUNDLE-INSPECTION-001` adds offline inspection of the original
portable typed-batch comparison ZIP in the existing Changes/History ledger. It
checks outer/nested bytes and selected proof, then reconstructs the actual typed
result and comparison in memory. External bundles require no original local
catalog or journal. Historical matches, differences, routes and proof kinds
remain distinct; exact report and original-member exports preserve their bytes.

Source/task/target/lifetime changes and cancellation retire pending observations
and cached exports. No capture, receipt, credential, review, transfer or recovery
is adopted. Internal hashes do not authenticate vendor/source provenance or
current hardware. Catalog ingestion, whole-state migration, complete native
compiler/package/resource/runtime/CCT and physical acceptance remain separate.
See [portable bundle inspection](docs/native-batch-bundle-inspection.md).


## 2026-11-07 JCI-01/JCI-10 delivery: retained execution-order result comparison

`COMM-NATIVE-ORDER-RESULT-MATCH-001` reconstructs a verified original native order
result from its actual backup, guard, compilation and immutable proof. The
existing receipt workflow compares a selected retained source across original
route/identity, expanded/effective applications, membership, order, widths and
wire relationships, while preserving separate archive/directory evidence.

Later unknown observations do not erase a selected historical verified readback
or get replaced by it. Exact local exports and source/receipt/draft/task/lifetime
retirement preserve unfinished work. No field query, review, recovery proposal,
compiler artifact or receipt mutation is added. Other families, general native
authoring/recovery, package/resource/runtime/CCT and physical acceptance remain
separate. See [execution-order result comparison](docs/native-order-result-match.md).


## 2026-11-07 SEQ-01 delivery: declared portable VAV setpoint guard

`VAV-SETPOINT-GUARD-001` adds an explicit runtime range/deadband option to the
existing single-duct equipment wizard. Ordinary editable blocks inhibit invalid
thermal requests, hold temperature PI integrals, retain the minimum position/flow
request and expose diagnostics for the last completed scan. Absolute bounds,
delta deadband and inverse gains convert together. The original default remains
opt-out; 54 reviewed legacy choices/program/export hashes remain unchanged.

This is an authored portable sequence with separately tested host compilation.
Bad input quality retains the entire preceding committed scan, including
diagnostics. Native JCI allocation/reliability/interlocks/CAF/compiler/transfer,
complete ventilation/occupancy/heating/G36/Title24 conformance and physical
acceptance remain unfinished. See [the declared guard](docs/vav-setpoint-guard.md)
for source, unit/precision and operational limits. SEQ-01 remains open.


## 2026-11-07 JCI-03/JCI-10 delivery: previous execution-order local proposal

`COMM-NATIVE-ORDER-PREVIOUS-PROPOSAL-001` reconstructs a verified original native
order result and requires the selected retained after application/effective order
and static directory to match. It compiles the actual guarded original
permutation with independent structure/byte/phase/width checks and exact origin
evidence. Preparation preserves unfinished work; an explicit confirmed action
can replace the local draft and use the existing native copy review/export.

No controller request, review authority, old-plan replay or automatic rollback
is added. Changed sources are refused, not guessed to be already restored. An
ordinary separately confirmed new field transfer remains distinct from recorded
recovery lineage, which is not provided by this local assistance. General native
authoring, package/resource/runtime/CCT and physical acceptance remain separate.
See [previous-order proposals](docs/native-order-recovery-proposal.md).

Qualification also preserves a focused connection draft against automatic
prefills already queued before focus. Controlled desktop/compact regressions
cover network recommendations and saved-status hydration; unchanged connection
and field guards still own interface and controller access.


## 2026-11-07 JCI-03/JCI-09/JCI-10 delivery: previous execution-order controller transfer

`COMM-NATIVE-ORDER-RECOVERY-TRANSFER-001` adds a separate fresh controller
transfer for the verified previous-order proposal. The original actual compiler,
immutable proof, matching retained after source and exact origin are checked
before review and again before a durable intent. A new one-use restore merges
fresh other saved settings and requires complete native/effective readback.
Uncertain outcomes retain their own receipt for explicit readback, without old
plan replay. This extends the earlier local-assistance delivery; that local
proposal itself still grants no controller authority or recorded field lineage.

The selected previous order remains separate from the unfinished local order
draft. Receipt replacement, source/target/mode/task changes and page retirement
invalidate pending authority synchronously. Changes/History show typed recorded
parent/proof/member lineage from the child receipt, without parent-file or field
revalidation. Existing teal controller/file workflows and drafts remain intact.

General native logic/hardware allocation, arbitrary/changed-source recovery,
packages/resources/runtime/CCT comparison and physical/BTCVT acceptance remain
open. JCI-03, JCI-09 and JCI-10 remain partial at their broader scopes. The register
now contains 210 scoped criteria: 156 implemented, 46 partial and eight pending.
See [previous-order controller transfer](docs/native-order-recovery-transfer.md).

## 2026-11-07 JCI-09/JCI-10 delivery: retained native application restoration

`COMM-NATIVE-APPLICATION-RESTORE-001` adds a distinct whole retained-application
restore profile. Program → Native backup defaults → retained backup inspection
reconstructs the historical File3 image with its supported saved Files11/12
application values. Original graph, identities and opaque configuration remain
part of that image. Local inspection and exact `.moz`/`.moi` saving remain useful
offline; neither action creates a field review.

An explicit controller review requires the original route and complete recorded
identity, firmware and ACS/DMCS versions, and captures the current application
separately. Apply requires two confirmations and a fresh third pre-write backup.
Changed current non-runtime saved configuration is refused; only qualified
monotonic counters may advance during review. The desired image contains the
historical application values, including its application-persistent counters.
One ordinary native restore, complete native/effective readback and durable
receipts use the existing transaction and timing rules. Uncertain operations
require explicit readback and never replay automatically.

Reviews retire on source, target, route, interface, workspace, receipt and page
lifetime changes while drafts and already dispatched receipts survive. Typed
Changes/History metadata distinguishes historical source, reviewed current
capture and pre-write backup; the recorded projection performs no file or field
revalidation. The existing teal workspace and original styles remain intact.

JCI-09/JCI-10 remain partial overall. Arbitrary logic generation, new native
identity allocation, cross-controller/release migration, whole-controller/runtime
backups, resources/packages and physical/CCT/BTCVT acceptance remain separate.
Next, assess remaining controller-generated resources and package dependencies
against actual native evidence before extending restoration or authoring scopes.
The register now contains 211 criteria: 157 implemented, 46 partial and eight
pending. See [retained application restoration](docs/native-application-restore.md).

On the two supported 1630 models running 6.2.0.1054, the native transfer workflow
supports the output-independent input and timing diagnostic and restoration of the
original program. The revised encoder keeps the separate root drawing tables in
step with the program. Full elapsed-airflow and discharge-limit control remains
in offline qualification pending an operating test of that complete image.
The procedure covers backup, controller execution evidence and recovery.
[Legacy VAV qualification](docs/native-inline-monitor.md)
