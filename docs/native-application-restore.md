# Retained native application restoration

`COMM-NATIVE-APPLICATION-RESTORE-001` provides the separate
`native-retained-application-restore/1` profile. It restores one retained native
application and its supported historical saved application values to the same
recorded controller route and complete identity. It is a software-qualified
application transfer profile, not a general logic compiler or whole-controller
backup.

## Operator workflow

For a command check during ordinary operation, open the controller’s **Program**,
choose **Read controller application**, then open **Inspect network input commands**.
The tool identifies the inputs from the captured application File and reads their
priorities from the same controller. The file read keeps the controller in service.
Save an initial reading and use **Compare with baseline** to check subsequent
values on the same capture, interface and page.

Under **Restore a retained application**, open **Check network inputs before and after restart**.
With the original controller selected, choose **Read network inputs** before a transfer.
After the controller returns to service, keep the same capture, interface and input page,
select the earlier reading and choose **Compare with baseline**. Larger lists are paged.
The table shows the present value, relinquish default and all occupied BACnet priorities.
Changes identify the priority, its old and new values, and whether it was released.
A command with a numeric value of zero still occupies its slot. Review any incomplete
read or failed quality check before interpreting the comparison.

After reading the command priorities, the tool checks each verified multistate
input for its state names. The present value, default and active priorities show
the reported name beside the numeric value. Each side of a priority change uses
the names recorded in that reading. A missing name leaves the numeric value visible.

For a verified Johnson Controls controller, the same read also checks the
**Restore Command Priority** setting on each identified input. The table shows
which priorities are selected for restoration after a power failure and flags
active priorities outside that setting. After a download, compare a fresh
reading with the baseline to verify the commands actually present. A controller
can report its current priorities even when it cannot report this optional
setting. Older saved reports retain their original evidence.
[Controller Tool Help, Multistate Value Attributes](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/16.0.1/Multistate-Value-Object/Multistate-Value-Attributes)

The input list comes from exposed, commandable root analog, binary and multistate
network inputs in the native File3 application. Unclassified root inputs are listed
separately. A priority array records a value and priority. Identifying the supervisor
or schedule that owns a command requires separate source evidence. These reads send
no commands. **List saved readings** and **Open saved reading** work locally.
**Save exact reading** exports the original JSON and its evidence digest.

1. Open a controller or a local CAF/graph. In **Program → Native backup defaults**,
   select and inspect a retained native backup. Expand **Restore a retained
   application** and **Inspect retained restore image**. The comparison identifies
   the historical source and current selected controller separately.
2. Local reconstruction uses only the original File3/11/12 snapshot. **Save
   saved-application copy** checks the source, review and actual artifact hashes
   before saving its exact `.moz` or `.moi` bytes. **Save exact retained-image
   review** preserves the original received JSON. Both remain available offline
   and grant no controller authority.
3. Select the original controller and plain BACnet/IPv4 interface. Native backup
   and restore credentials remain explicit advanced settings. **Review retained
   application restore** verifies the exact original route, Device, object name,
   vendor, model, firmware and application-software identity. It captures the
   current application into a separate immutable backup and checks matching
   native ACS/DMCS versions.
4. Review native before/restored record counts, added/removed/changed records and
   configuration guards. Confirm both historical application replacement and
   possible control interruption. **Apply retained application to controller**
   keeps a fresh third pre-write backup and attempts the one newly reviewed
   transfer. A complete application and saved-value readback must verify it.
5. An interrupted or unconfirmed operation retains its original durable receipt.
   Select it under **Recorded application restores**, load it, and explicitly
   **Read back original retained-application restore**. Readback never replays the
   application. A proved original pre-write image is labelled recovered-original,
   separately from a verified retained-image restore.

These actions preserve local CAF/graph drafts and original evidence. Source,
target, route, interface, task, workspace, page lifetime and receipt changes retire
write reviews synchronously. Returning to the old source never resurrects a
review. A dispatched operation retains its exact late receipt and uncertainty
state; navigation remains locked while its field operation is active.

## Reconstruction and current-configuration guards

The existing native parameter compiler merges the original Files11/12 values
into their actual File3 application selectors. It preserves native object order,
identities, graph and opaque records. Existing CRC, datatype, selector ambiguity,
omitted-field qualification and file-size limits remain required. Source/model
inventories never generate objects or substitute an application.

The historical source, reviewed current capture and fresh pre-write backup have
distinct identifiers and original hashes. Both source roles are reconstructed
before review and again before durable intent. Any altered source or reviewed
capture is refused. The fresh pre-write source must match reviewed File3, File11
and every current saved configuration value. Flow autocalibration values remain
configuration for this guard. Only actual standard binary COS/elapsed counters,
or the independently qualified ACS/DMCS60 actuator seconds state, may advance
monotonically. Decreases, wraparound and unqualified similarly named properties
require a new review.

The target payload remains fixed to the historical image. It does **not** merge
new current settings or preserve current application-persistent counter values.
It restores the supported historical application values, including those
counters. Non-application runtime slots remain original evidence and are not
converted into application defaults or claimed as restored runtime state.

The common native writer retains fresh identity, interface and credential
guards, actual controller capacity checks, one-use plans, durable pre-dispatch
payload/intents and one attempted restore. Its ordinary five-second preparation,
four-second request budget and inter-block timing remain unchanged. Exact native
image and effective saved-value verification precede success. Known post-restore
runtime/calculated differences remain separately reported by the existing
preservation policy. This restore profile additionally requires every reported
counter difference to resolve to an actual qualified binary or ACS/DMCS60
counter with Unsigned values and a monotonic advance. A global counter label,
changed non-binary configuration or decreased counter cannot verify a restore.
Known calculated flow outputs remain separately reported; the common policy for
other transfer families is unchanged.
The same restore-specific counter check also applies before recognising recovery
of the original pre-write image. An unqualified counter-like setting or decreased
counter cannot release a pending restore as recovered-original.

## Recorded evidence and interfaces

The session-protected `/application-restore/source`, `/export`, `/preview` and
`/apply` endpoints share the existing native-application service. Source/export
perform no field queries. Preview and Apply have closed strict request schemas;
both Apply confirmations are required booleans. The browser admits exact source,
compilation, route, interface, review, receipt and preservation bindings; hashes
prove consistency and do not authenticate a vendor or establish runtime behavior.

Changes and History show the three original backup roles and native record
comparison from the child's own typed receipt. Recorded metadata is explicitly
unverified against current files/devices and grants no field authority. Missing
historical files do not erase the recorded reference. Malformed or future metadata
shows unavailable without breaking the history list. It cannot be mistaken for
another edit/recovery family or authorize a replay.

## Reproducible software qualification and remaining scope

`scripts/qualify_native_order.py` declares 522 backend cases per source/installed
build, 538 browser/contract cases and six connection regressions per
source/installed × Chromium/WebKit matrix: 3,220 executions. The preceding
417 backend, 480 browser/contract and six connection case identifiers remain.
The added 105 backend and 58 browser/contract cases cover independent literal
native images, raw/gzip sources, direct/authored routed UDP, large multi-block
images, all three backup roles, current settings/counters, source drift, complete
HTTP/receipt paths, ACK loss, restart and recorded provenance. Browser cases
exercise graph/CAF, desktop/compact, keyboard confirmations, offline exports,
actual changed settings, malformed reviews, same-turn cancellation, late
responses and immutable receipt downloads.

Collection/execution identifiers must match; failures, skips, retries and flaky
results fail qualification. Individual browser deadlines stay 30 seconds and the
aggregate job allocation stays 45 minutes. Real restore preparation is not
shortened in browser peers. Installed runs compare tracked Python, actual built
assets/provenance, public metadata, reference data and legal files before importing
and serving the packaged code. Original failed logs remain retained separately.

No site, Bluetooth, VM, CCT or physical actions are part of this qualification.
New native identity allocation, arbitrary logic generation, cross-controller or
release migration, firmware/resources/packages, whole-controller backup and
physical/runtime/CCT acceptance remain separate. Both broader JCI-09 and JCI-10
roadmap items remain partial.
