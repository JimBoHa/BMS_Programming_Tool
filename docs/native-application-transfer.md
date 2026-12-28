# Connected native application instance changes

Overview → Edit instance number → **Connected application transfer** operates on
the selected physical controller through the application's own BACnet connection.
It does not launch CCT/PCT, call a vendor SDK, require a Windows VM, or select point
inventories from controller model names. The standard property-write method
remains separate: a recorded permission denial continues to block that method.

## Operator workflow

Commissioning an inline heating interlock uses a dedicated source-bound review and
checks the valve's automatic output below the commissioned airflow threshold.
[Inline hot-water reheat airflow interlock](native-inline-airflow.md)

1. Open and verify the controller through its exact IPv4 endpoint or router,
   network and station. Stop owned commands, field polling and COV monitoring.
2. Choose **Connected application transfer** in the instance editor. Configure
   the controller family's backup and application-transfer credentials once on
   this machine. Credentials are private local state, absent from receipts and
   source control.
3. **Read application backup**. The app verifies standard and native identity,
   enters backup mode, captures the actual application plus Static and Dynamic
   parameter files, ends backup mode and verifies identity again. Save the
   original backup ZIP for independent retention.
4. Enter the reserved instance and **Review application instance change**. The
   review identifies the exact station, original source, proposed number,
   application edits, parameter preservation policy and collision-query scope.
5. Confirm the number's internetwork allocation and the application transfer.
   **Apply application instance change** makes a fresh backup and collision
   query. The application and parameter directory must still match the review;
   fresh saved parameter values are merged immediately before transfer.
6. The app transfers the application once and reads back the Device identity and
   application from the same station. **Verified** requires the complete native
   application digest to match the transmitted application as well as matching
   controller identity. Then refresh discovery and review dependent references.

A transfer can interrupt controller operation while the controller activates its
application. A protocol acknowledgement alone is not verification. A timeout,
wrong reply, cancellation or lost acknowledgement after dispatch leaves an
unresolved durable receipt. Use **Read back application and instance**; do not
resend the operation or assume an automatic rollback. The app retains the
original bytes and transfer evidence across restarts.

### Return a failed inline trial to its original program

The recovery service uses the backup taken immediately before that trial.
It cannot load an operator-selected file. The original transfer remains in
the history and the receipt stays locked until the readback is conclusive.
Use the exact same station and connection. Review current site conditions
and the priority arrays that may need to be restored after a restart.

| Failure seen | Required evidence |
| --- | --- |
| Trial interrupted during a File 3 write | The journal must end at the interrupted block. The station must retain its identity, have exited download mode and report Download Required. The entire live file must be an exact nonempty prefix at a possible dispatch boundary. |
| Trial acknowledged but unable to start | First read back the pending receipt. It must identify a complete acknowledged application image, a specific restore time and the original backup. The same controller model, firmware, route and vendor must still report No Application and Download Required. |

For the FX-PCV1630-0 floating fan observation on 6.0.0.0165, one
failed startup retained its original name and instance. On this exact
profile the pending readback can also report
`application_start.retained_disabled_fx`. The initial receipt must record
Download Required. The service requires the original identity, an
observation without output changes, and a disabled application (object
`575,1`, property 673) with Download Required before and after comparing
the entire file. A changed restore timestamp or an enabled application
invalidates the return review. This recovery path excludes valve
activation and other firmware profiles. Use the same one-time procedure
below. Verify each supervisory priority separately after a return.

A smaller trial can replace a larger original. The length of the trial
or its remaining file establishes only a lower bound on available storage.
When the retained export exceeds that bound, the service reads application
capacity from File 3. The review records `capacity_check.prior_bound` and
`capacity_check.reported_bytes` in bytes. Verify that the reported capacity
covers the full export. Apply repeats the capacity and identity checks.
The return stops before any restore command if the reply is missing,
changes or reports too little space. Returns within the proven bound
keep their existing checks and require no extra capacity request.

1. Under `/api/bacnet/controller/native-application/inline-sequence/failed-start`,
   POST the target, `receipt_id` and a new `operation_id` to `/review`.
   Compare the identity, failed image digest, length of data checked and
   the original payload against the original transfer record. Resolve
   any unrelated network activity first.
2. To return the original, POST the unused review `token`, `review_sha256`,
   a fresh `operation_id`, `original_return_confirmed` and
   `application_transfer_confirmed` to `/apply`. Both flags must be true.
   The service repeats the live byte comparison, reserves one attempt and
   uses a new restore from byte zero. The controller will restart.
3. Confirm the latest readback is `recovered_original` and `operational`
   with matching application and stored settings. The proposed changes
   remain unverified. Confirm the original command owners, point values and
   physical response separately. A second interruption requires investigation
   and readback. This workflow will not dispatch again.

An empty archive, wrong firmware, ambiguous identity, unknown source,
partial commit or change since review cannot authorize this operation.
Existing restrictions on trial transfers and activation still apply.

### Recover an interrupted retained application

If a historical restore stops during a File 3 write, retain the pending
receipt. Check the controller status first. Download In Progress indicates
an active restore. Wait for it to end. For an operational controller use
ordinary readback. Never commit an incomplete application.

This service workflow covers Download Required with the original identity
and a nonempty, incomplete File 3. The receipt must end at a dispatched
application block. The last block might have arrived even when its reply
was lost. Both permitted lengths require an exact match to every live byte.

1. Under `/api/bacnet/controller/native-application/restore/interrupted`,
   POST the original target, `receipt_id` and a new `operation_id` to
   `/review`. Compare the returned identity, route, source ID, backup ID,
   prefix length and digest, full payload length and digest. The service
   reconstructs the historical application and compares it to the retained
   dispatch file. Keep the original backups and journal available.
2. Confirm the interruption window and any incoming commands that may need
   attention after a restart. Within five minutes POST the unused `token`,
   `review_sha256`, new `operation_id`, `identical_restart_confirmed` and
   `application_transfer_confirmed` to `/apply`. Both confirmations must be
   true. The service rechecks live evidence, reserves one attempt on the
   same locked receipt, then sends the identical application from byte zero.
3. Inspect the receipt events and `latest_readback`. The original result
   stays unknown. Confirm a verified readback, operational state and fresh
   verification backup. Compare incoming priorities and independent field
   behavior with the pre-transfer record. A missing acknowledgment leaves
   the operation pending for reconciliation. Never replay a failed recovery.

This path accepts no replacement file, firmware, arbitrary address change,
empty application or automatic retries. Installations and edited-program
trials need their own evidence and recovery workflows.

### When a saved elapsed-time counter goes backwards

During an inline trial or a retained-image restore, a lower saved elapsed time
can leave the transfer pending even when the controller runs the exact reviewed
application. For a uniquely identified binary object, the receipt's
`counter_readback` compares the application, saved storage and live BACnet
Elapsed Active Time in seconds. The service checks the controller identity and
operational state around two point reads. Both reads must agree and pass the
object identifier, name, service and reliability checks. A changing counter or
failed check yields `unconfirmed`.

#### Brief interruptions during the counter check

During post-transfer verification the tool allows four seconds for each
standard identity property in the counter check. It can repeat a timed-out
identity read or a confirmed, unanswered status or counter property read
once. Two extra reads cover the entire check. The receipt keeps the missed
properties, times and recovery results under `elapsed_read_recovery`, separate
from the measured values in `counter_readback`.

A rejection, invalid response, changed route or conflicting reading stops
the check. The retry never starts a second backup or writes an object. The
original storage discrepancy still requires verification. Recovery reviews
and counter writes have their own unchanged checks.

An exact live match can also support an independent clock observation on a
diagnostic application. It does not certify the saved counter, clear the
pending receipt, or show that the airflow calculation works. Use **Read back
application** to check the same receipt again after storage has updated. This
check never resets a counter or repeats a download.

### Return a diagnostic clock to its original application

For a basic proportional clock trial on a supported 1630 running 6.2.2.6,
an operator can request a narrowly scoped return while the elapsed counter
remains unresolved. First use **Read back application**. The latest readback
must show the exact running trial, a clock that advances and a zero saved
counter whose two live readings agree with both applications. Any coordinated
network commands must be present again. A different input priority, missing
identity, changed saved data, stalled clock or second pending station blocks
the return.

1. Submit the original route and receipt ID to
   `POST /api/bacnet/controller/native-application/inline-monitor/return/review`.
   The only source is the receipt's own verified pre-transfer backup.
   Check the application digest, live operating values, calculated parameters,
   incoming commands and the counter discrepancy in the review. Check the
   serving equipment and command owners independently.
2. Return once with the unused token and review digest at
   `POST /api/bacnet/controller/native-application/inline-monitor/return/apply`.
   Confirm the original return, unresolved counter and application transfer.
   This operation takes a new backup and can interrupt control. The journal
   reserves its one attempt before any restore request. A failure or lost
   acknowledgement requires readback. Never replay the operation.
3. Verify the application and inputs after restart. A `returned_image` with
   an unresolved counter keeps the original receipt pending. Only the normal
   verification path can establish `recovered_original`. Check incoming priorities
   separately with their owners. A matching local fallback does not prove the
   supervisor reissued a command. The return never writes point values.

This recovery is available through the local service API. The original receipt,
including the unsuccessful verification, stays available for inspection. The
operation accepts no replacement file, target, point value or arbitrary edit.

### Save the existing elapsed time after a clock return

This local service operation covers FX-PCV1630-0 and MS-VMA1630-0 running 6.2.2.6 after
one acknowledged original return. Use ordinary readback first. Two distinct
captures must show the original application running with one saved elapsed
counter at zero. The actual elapsed seconds must still equal the positive
value in both the original application and its original saved parameters.
The [FX-PC conformance statement, Table 12](https://s3.us-east-2.amazonaws.com/buildingcontrolsgroup.media/downloads_1/12011658.PDF#page=19)
lists Elapsed Active Time as writable. Storage behavior still needs verification
on each device.

1. Under `/api/bacnet/controller/native-application/inline-monitor/return/elapsed`,
   POST the route, receipt ID and operation ID to `/review`. Check the counter
   identity, seconds, state count, timestamps and new backup. Verify there is
   no conflicting work. The point must be healthy, inactive and uncommanded.
2. POST the unused token, review digest, new operation ID and
   `same_elapsed_seconds_confirmed: true` to `/apply` only to save those same
   seconds. The service repeats the checks, takes another backup and records
   its single attempt before transmission. It accepts no object or value
   argument. It never writes Present Value, requests a reset or transfers an
   application.
3. Inspect the acknowledgement and verification separately. The service checks
   the running counter, state history and new files. Of the original bytes,
   only the four saved seconds bytes and their checksum may change. The
   [flow offset check](#flow-offset-check) covers an entry the controller
   adds during verification. A missing response, rejection or storage
   discrepancy calls for readback and investigation. Never repeat the write.
   Retain the pre-transfer backup and receipt even if the counter later matches.

### Verify an elapsed time after an interrupted restore

Use this option only after [recovering a retained application](#recover-an-interrupted-retained-application)
and receiving confirmation of the complete file and the end of the restore.
Keep the original interrupted result in the receipt. A new readback must
confirm the same running program and the same single unsaved timer as the
first verification after recovery.

Follow the [installed program procedure](#save-the-existing-elapsed-time-on-the-installed-program)
below with `verify_recovered_restore=true` and the exact firmware. The
review checks the recorded prefix against the retained image, the recovery
confirmation, every block starting at byte zero, both state acknowledgements
and the operational restart. Review and apply each require the same receipt,
an inactive point and unchanged saved data. The plan and dispatch record
show the recovery option.

If a required acknowledgement is missing or another action intervened, keep
the receipt pending for investigation. Never repeat a transfer or a timer
write to obtain a missing acknowledgement. After an uncertain timer write,
read back the saved data separately. The original result remains available
even when a later verification succeeds.

### Save the existing elapsed time on the installed program

For an FX-PCV1630-0 or MS-VMA1630-0 running 6.2.2.6 or 6.2.0.1054, check whether the
controller returns the exact new application and the original positive
elapsed seconds while its saved counter reads zero.
The application receipt stays pending. The following workflow applies only
to an acknowledged inline installation or retained application restore.

1. Read the pending receipt back. Compare independent captures against the
   same receipt and reconstructed application. Confirm a single affected
   elapsed-time property, the same positive pre-transfer saved value and an
   inactive, healthy binary value. Check its priority array before review.
   A returned original uses the
   separate clock-return procedure above.
2. POST the same target, receipt ID and new operation ID to
   `/api/bacnet/controller/native-application/installed/elapsed/review`.
   Set `expected_firmware` to the exact version on the receipt. Omitting
   it selects `6.2.2.6`. A controller on `6.2.0.1054` requires that explicit
   selection. The additional version has isolated protocol test coverage.
   The returned-clock procedure above still requires `6.2.2.6`.
   Check that `image` is `installed` and the reviewed firmware agrees with
   the device identity. Confirm the exact point, seconds and
   history in the preview. A changed command or reset invalidates it.
   If the route occasionally loses a file reply, optionally include
   `recover_missing_file_reply=true` in this review. This permits one extra
   read per backup by default. On a busy route, add `max_extra_file_reads=2`
   or `max_extra_file_reads=3` to the same review. Each backup shares that
   limit across all three files. Each missing file offset gets at most one
   extra read. The controller must answer that read before the next block.
   Review, preflight and final verification each start with the reviewed
   allowance. Check `file_read_recovery` in the review, checkpoint event
   and final readback. A lost repeat reply, exhausted allowance, negative
   reply or changed image stops verification. If the final read is incomplete,
   inspect the pending receipt and read back again. The service never
   repeats a state command or elapsed-time write. If a backup ends
   without confirmation, check the controller status before continuing.
   For slow routes, `slow_identity_reads=true` allows four seconds for each
   standard Device identity property on this station during the review and
   its matching confirmation. The plan reports `identity_read_seconds`.
   A longer configured wait stays in force. The option issues no retries
   and leaves the overall operation limit and write timeouts unchanged.
   Set `recover_missing_counter_reply=true` on the installed review to repeat
   an unanswered identity or counter property once. Review and confirmation
   each allow two extra property reads shared by their checks before and
   after the backup. Inspect `counter_read_recovery.attempts` in the plan
   and dispatch event for the property and outcome. Rejections, uncertain
   routes and changed health or history still stop the checkpoint. This
   option leaves the file-read allowance and the single write unchanged.
3. POST the one-use token, review digest and a new operation ID to
   `/api/bacnet/controller/native-application/installed/elapsed/apply` with
   `same_elapsed_seconds_confirmed=true`. The service checks the full backup
   again and reserves one write on the original receipt.
4. Check the fresh files, history and operational status. Of the original
   bytes, only the four elapsed-time bytes and their checksum may change. A verified result
   preserves the installed application and the original receipt history.
   An inconclusive result requires readback. Do not repeat the write.

#### FX floating fan on firmware 6.0.0.0165

Select `expected_firmware=6.0.0.0165` explicitly for an FX-PCV1630-0
running the reviewed floating fan observation or its verified valve
connection. The six original counters must match both preflight reads.
The installed application and running temporary occupancy timer must
agree with the original positive time. Two independent captures must
confirm that only the saved time reset to zero. Use the installed
review and apply steps above. This path excludes returned images,
restores, changed fan history and command-only fans. Qualification uses
an isolated protocol peer. Verify each installation on its own controller.

#### Temporary occupancy measured before a parallel transfer

On supported 6.2 releases, use the measured option only if the grouped parallel transfer receipt
confirmed all six totals. The measured timer may have advanced beyond
the original saved value. It may also match a positive original value
when the occupancy change count stayed fixed and the fan command and
proof completed matching cycles. Both fan runtimes must have increased
in that case.

Review two independent captures. Both
must show that exact application and a zero saved occupancy timer. The
running timer must still match the reviewed measurement. The other five
saved totals must match the measured values.

For this case, supply `measured_history_sha256` from the receipt's
`compilation.fan_history.evidence_sha256` in the installed elapsed review.
Use the controller's exact `expected_firmware` and the current inactive
priority option. If all slots are empty after restart, leave
`verify_inactive_priority_16` off. Set it only if slot 16 holds inactive
Enumerated zero and every higher priority is empty. Check the actual slots
again after a restart. The tool checks both fan points and temporary occupancy
again during review and confirmation. It accepts no replacement seconds
from the caller. A changed counter or other activity invalidates the plan.

The existing confirmation saves the same elapsed seconds once. Reopen the
receipt and check the saved timer and all five other totals. An uncertain
reply requires readback. Never repeat the write.

#### Timer on a returned valve program

An interrupted valve connection can leave a controller running its previous
calculation after a confirmed original return. Keep the original transfer
receipt. The return must match the exact pre-change backup and include both
restore acknowledgments, the entire file and a normal restart. An incomplete
return or a different program cannot qualify.

1. Request two new readbacks of the same receipt. A missing File reply can
   use the existing limited read recovery option after the complete return.
   Each capture must identify the original application, one zeroed saved
   elapsed time and the same nonzero value on the live inactive binary
   value, its original backup and its application.
2. Use the installed elapsed review with `verify_returned_valve=true` and
   the exact firmware. Expect `image=returned-original`. This selection
   excludes historical restore and measured installation options. Verify the
   point, seconds and priority history. A change invalidates the review.
3. Confirm the existing seconds once. The only property write is elapsed
   active time. Check the new capture and the final `recovered_original`
   result. A missing reply requires readback. Never repeat the write.

The original interruption remains visible. Keep `proposed_change_verified`
false. A recovered original does not confirm a new valve connection.

#### File exchange deadline

Before sending a command, the tool checks the reviewed application and
records the intended operation. Large applications can take several seconds
to check. The file exchange watchdog excludes only the time spent in that
synchronous callback. The time spent preparing the connection still counts.
The controller response timer starts at dispatch. The overall operation
deadline and the single-attempt rule stay in effect.

For a reviewed File 3 stream write, BMS Studio waits up to 15 seconds for
the matching acknowledgment of each block. The guarded start and end of
the restore have separate 15-second reply windows. Each timer belongs to
one transaction. A prompt reply permits the next step immediately.
Both the BACnet transaction timer and the service use the same interval.
The destination, invoke ID, service, file offset and packet checks still
have to match. A late reply for another block cannot confirm this one.
The tool never repeats a start or end request on timeout. A missing
block reply stops the default transfer. A separately reviewed parallel
transfer can [verify an absent block](native-inline-monitor.md#recover-one-proven-gap-in-the-active-transfer).
If a historical return stops
partway through, follow [the interrupted return procedure](#recover-an-interrupted-retained-application).

If an acknowledgment is missing, verify the original receipt and read back
the controller. An absent acknowledgment cannot tell you whether the write
took effect.

### Verify an existing inactive priority during an elapsed-time review

Both elapsed-time reviews normally require all 16 priority slots to be
empty. When the only entry is an existing Enumerated zero in slot 16,
confirm the point is inactive and that the entry should stay in place.
Set `verify_inactive_priority_16=true` in the review only. This option
requires that exact entry. It rejects an empty array, additional entries,
a different value or data type, and an active binary point.

Look for `history.inactive_priority_16` with type `enumerated` and value
`0`. The service checks the same priority state before and after each
backup and after the elapsed-time write. A change before dispatch stops
the operation. A change after dispatch keeps the receipt pending for
inspection. The only write remains the existing elapsed seconds. The
tool never releases, issues or restores a priority command in this workflow.

On an installed application, you can combine this check with
`recover_missing_counter_reply=true` on either supported model. If the
first reply is missing, the next reply still has to confirm the reviewed
state. A transition to active or a change to the priority array stops
the operation. The confirmation shares its two extra property reads
across the checks on both sides of the backup.
### Flow offset check

While the tool verifies a saved elapsed counter, a controller can store
its calculated airflow zero offset for the first time. In either counter
workflow BMS Studio can accept one new Flow Primitive **Autocalibrate
Offset** entry. This is a readback check. It sends no calibration command.

The application and existing directory must match byte for byte. The
added selector must resolve to the original class 570 flow object and
property 3506. Its new four-byte Real and checksum must follow the
existing values. The saved offset must agree with an independent live
read of that object in the same verification. Inspect `runtime_calibration`
for the live reading. If the value differs, a read is incomplete or
another setting changed, retain the captures for review. Never repeat a
counter write on the strength of a missing acknowledgement.

## Backup and verification effects

**Read application backup** and **Read back application and instance/name** use
the native backup service: ReinitializeDevice `start-backup`, bounded reads of
Static/Dynamic/application Files 11, 12 and 3, then `end-backup`. A later readback
checks the transferred application and saved parameters through this same
service. It does not start restore or send application File writes. **Apply** is
the separate reviewed application-transfer operation and includes its own fresh
backup and verification phases.

### Final identity check after backup

After the controller acknowledges the end of backup mode, the tool confirms
the device identity against the opening check. It allows up to four seconds
for an individual standard identity read. A timeout can trigger up to two
extra reads of the same property, with at most four extra reads for the group.
The capture records those interruptions in `closing_identity_misses`. The
verification result includes them when the capture follows a transfer.

The controller must still answer all six identity fields. An unexpected
response or an identity change fails verification. Recovery never sends a
second backup request or repeats a file transfer.

The interface explains backup-mode transitions beside these actions. New status,
review, capture and verification data include `backup_effects`, profile
`jci-native-backup-effects/1`. `possible_state_commands` and `file_reads` declare
possible services for the backup phase; `writes_application: false` applies to
that phase. They are not a dispatch log or proof that a command was acknowledged.
An identity, operational-status or other preflight failure may stop before any
backup-state command is sent.

New native captures and verification results set `read_only: false` because they
can send state-changing commands. Older sealed captures and receipt events may
retain `read_only: true`, which historically meant no application reapply and
did not describe those backup-state commands. Existing evidence is retained
without rewriting its bytes or checksums. This correction changes presentation
and effect declarations; it adds no state command, retry, restore, confirmation
step or permission to transfer.

## Implemented protocol and format family

The first native adapter covers vendor 5's MCE command envelope and tagged MOI
application generation 1, including ordinary single-member gzip archives. Native
controller-information replies must agree with the standard Device identity.
Models and expansion counts do not select the parser or manufacture application
records. Unrecognized framing, datatypes or saved parameter layouts prevent a
transfer while retaining readable original evidence.

The transport uses source-pinned BACnet/IPv4, directly or through an explicit
IPv4 router. Backup uses ReinitializeDevice start-backup/end-backup and bounded
AtomicReadFile requests for the family application's virtual Files 11, 12 and 3.
Application transfer reads the controller's application capacity (File 3 property
3380) before entering restore and refuses an oversized payload. It uses
start-restore, a five-second application-storage preparation interval,
AtomicWriteFile for File 3 only, and end-restore. A start-restore acknowledgement
precedes storage readiness; sending the first block immediately can lose that
request and leave the controller reporting download required. Preparation is
journalled, and cancellation during it retains an unresolved transfer without
sending an application block. Boot and firmware writes are excluded. Direct MS/TP, BBMD/foreign
device transfer, firmware conversion and background downloads are outside this
profile.

The independent compiler validates every length-delimited object, including
extended records and unreferenced metadata. An instance edit patches exactly two
four-byte typed identities: the root native object header and the root Device
Object_Identifier property. It does not search and replace numbers or rewrite
peer identifiers. Gzip output receives a regenerated CRC32 and size trailer.

The format 62/62 reader can recover an Analog Value's Restore Command Priority
mask from the saved parameter directory. Each of its sixteen bits belongs to
one command priority. The effective application preserves their order and
values. Field transfer of an omitted property has a separate datatype check.

Saved parameters are merged using the captured parameter directory's native
class, object selector, property, storage type and offset. The compiler validates
slot bounds, overlap, complete dynamic storage coverage and per-value checksums.
Supported scalar storage is Boolean, unsigned byte/short/integer, signed short,
enumerated and IEEE single precision; supported inline values retain their
BACnet tags. Unknown application parameter types fail explicitly. Other object
properties, expansion records, opaque metadata and graph bytes are preserved.
The original Static and Dynamic files are retained unchanged; only the compiled
application File is transferred.

These three files constitute an application and saved-parameter snapshot. They
are not a firmware image, full BACnet internetwork backup, or claim of arbitrary
CAF logic editing. This change implements native connected instance editing;
other application edits require their own typed editor and validation.

## Compare saved output settings

In **Program → Native backup defaults**, choose a retained backup and select
**Inspect retained native backup**. Expand **Compare saved output settings**
to compare each drawing entry with the saved settings. A changed row shows
both sets of values. Check the direction of the range before judging a valve
command. The table also includes any stored Analog Value restore masks.
Changing the selected backup clears the comparison, including a pending
result. If the saved files cannot be interpreted, you can still inspect the
original records.

Run the following local inspection with the application, static directory and
dynamic values from the same capture. Include the original manifest to check
the file hashes, sizes and saved Device identity. A retained CV application
requires this manifest so that a factory root cannot be mistaken for the
assigned Device.

```shell
bms-tool inspect-native-outputs --application file-3.bin --static file-11.bin --dynamic file-12.bin --manifest manifest.json
```

For a 60/60 or 62/62 drawing without the saved files, use
`bms-tool inspect-native-outputs --application file-3.bin --drawing-only`.
In this mode the saved column and change list are null. Selecting only one
saved file or mixing them with drawing-only mode fails.

- Read the two columns together. Each output retains the object identifier,
  stored terminal label, native slots, units, configured output endpoints
  and stroke time when present. The change list compares those settings.
- A decreasing range means that increasing the command reduces the configured
  output signal. A missing endpoint leaves the direction unknown. A zero
  command alone cannot establish valve closure or actual wiring.
- The report shows the 16 restore bits in their encoded order. These settings
  do not report the active priority array. An older inactive record cannot
  supply a value in place of its paired active record.
- Historical box flow results stay in their source files. Their field count
  is available during inspection. The original controls on transferring
  historical results and qualifying omitted application fields still apply.

The command reads local files and prints JSON. It performs no controller
queries, commands, file export or transfer review.

## Ownership and recovery

Reviews bind the selected route, interface object/configuration, current
identity, original snapshot, proposed instance and credential revision. They
expire after 900 seconds, are consumed once, and are invalidated when edited,
cancelled, disconnected or superseded for that station. A fresh preflight also
checks review expiry before any restore request.

The default operation deadline is 1,800 seconds to cover the fresh backup,
application transfer and verified readback across slower routed trunks. A backup
can require hundreds of confirmed chunks even for a modest application.
The native status endpoint reports the normal request limit of four seconds
in `limits.request_seconds` and the reviewed application block limit of
15 seconds in `limits.application_block_reply_seconds`. The reply window for
the guarded start and end is reported in `limits.restore_reply_seconds`.
The controller APDU settings, backup requests and restart commands stay
unchanged. The operation and
review deadlines remain independent of the per-request limits. API
clients must allow their HTTP request to remain open for the operation deadline.
An expired review still stops before restore, and any uncertain dispatched
transfer retains its receipt and requires readback rather than another apply.

Original snapshots and the exact outgoing application reach private durable
storage before a restore can start. A SQLite intent and per-dispatch event are
committed before the corresponding wire request. Requests use one native
transaction attempt, bounded chunks and an overall operation deadline. No
background retransmission, automatic replay, firmware reset or inverse write is
used for recovery. The journal blocks another application or instance attempt
while a prior native transfer remains unresolved.

Responses require matching original-unicast UDP ingress, physical source,
router, socket, invoke ID, service and exact APDU bytes. Readback remains tied to
the receipt's original station even when another controller shares its old
Device instance. Verification also requires the Device to report operational
status before and after application readback. An unchanged instance alone does
not establish recovery: download-required status remains visible and unresolved.

## Verification and current limits

Authored UDP controller peers cover the complete capture/review/apply/readback
path, stale plans, checksum failures, variable models and expansion counts,
changed sources, fresh collisions, lost acknowledgements and durable recovery.
The browser test exercises the same transport through the connected workflow.

A private field capture was acquired directly by this implementation. Its
parameter merge and instance edit were compared byte for byte with offline
reference compiler output. Vendor binaries, source captures and protocol
credentials are not repository fixtures or runtime dependencies. A single
physical application transfer has now been acknowledged and verified by changed
identity, operational status and an exact expanded-application readback. This is
one field acceptance result; it does not establish support for every model.
Read-only acquisition and offline binary equivalence alone do not establish
physical application acceptance.
