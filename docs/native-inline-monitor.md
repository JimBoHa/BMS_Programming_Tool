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

The new diagnostic receipt also reports whether its downstream clock advanced,
stayed stationary, or could not be confirmed. Six reads check elapsed time,
countdown direction and rollover, signal reliability and controller identity.
The program and saved-setting verification remains available if the clock stalls,
so the operator can still select and restore the original application.

Read the witness across a complete timer cycle without polling the timer.
Compare each internal sensor observation with its corresponding physical
property. Record time, input quality and discrepancies. An installed graph, an
advancing clock, valid sensor bindings and observed heating operation are
separate results. This diagnostic preserves the existing control program and
output wiring. It publishes no supervisory points.

### Observing one gated sample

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

## Reviewing the inline reheat sequence offline

The full reheat program is an engineering draft for matching 6.2 applications.
During commissioning, one version's elapsed clock advanced while its sample
count stayed at zero. A subsequent version received a complete transfer
acknowledgement and the controller restarted with no application. Operators
recovered the original from its verified pre-transfer backup. New observation
downloads and valve activations for this sequence are disabled on the server.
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
| MAX-DA-T | 125°F | The valve opening limit drops from 100% to zero over the last 10°F below the ceiling. Heat can resume after a 2°F recovery. |

The draft takes one corroborated airflow sample per elapsed second. Thirty
registers hold the rolling history. Two timers with different periods check
that the clock advances in order, including across a missed minute. Invalid
airflow data or timing restarts airflow proof. An invalid discharge reading
also inhibits heat. The valve can reopen by up to five percentage points per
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

In a local draft, choose **Observe existing controls** first. Check both tracks,
the completed sample and the mean through a minute rollover before considering
valve control. A matching file and a changing countdown alone cannot establish
that a particular controller runs the sampling logic.

To reproduce a previously reviewed file, select its original sampling method
and layout. Changing either requires a new review. The CLI accepts
`--sampling completed-second` and `--sampling clock-edge`. Omitting the option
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
