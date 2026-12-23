# Retained native application restoration

`COMM-NATIVE-APPLICATION-RESTORE-001` provides the separate
`native-retained-application-restore/1` profile. It restores one retained native
application and its supported historical saved application values to the same
recorded controller route and complete identity. It is a software-qualified
application transfer profile, not a general logic compiler or whole-controller
backup.

## Check a backup before using it

[Review the firmware and saved settings](native-firmware-review.md) to check
a backup offline or compare two captures of the same device.

## Operator workflow

On M4-CVM03050-0 firmware 10.0.0.2125 and 10.0.2.11 (ACS 66 / DMCS 65)
and 11.0.2.8 (ACS 67 / DMCS 65), File 3 can retain the factory Device 1 or a previous
assignment. **Inspect retained restore image** verifies the assigned Device,
model and both format versions in the original saved settings. A name present
only in File 3 must match the independently captured station name. A root with
a previous assignment must also carry that matching name. **Save saved-application
copy** exports this reconstructed native application and leaves the three source
files intact. The factory source is explicitly labeled in the review. An existing
factory preset needs a separately qualified transfer to an active custom
application. Local recovery-image inspection does not issue a field restore token.

### Saved floating valve direction

On ACS 66 / DMCS 65, a Position Adjust Output (class 251) can store
Polarity (property 84) separately from the base application. Restore review
accepts Normal or Reverse only as an Enumerated value on the matching analog
output. A changed format or mismatched output identity stops this check.
Compare the live polarity, paired terminals and stroke time after transfer.
The requested percentage alone cannot establish physical closure.

### Saved proportional output scaling

On ACS 68 / DMCS 65, the analog output class 241 can save its scaling
endpoints (properties 652 and 653) outside the base application. Backup
review accepts an omitted endpoint only as a Real percentage from 0 to 100
on the original analog output and format. Either endpoint can be higher.
Compare both endpoints and the scaled output with the live command after
transfer. Confirm actuator travel separately.

For a different program with its own point inventory, use the
[whole CV application review](native-cv-replacement.md). It compares the replacement
against a backup and can save an edited native copy independently of field restore.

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

When the base program omits **Default Occupancy**, restore can recover its
saved value on application/data-model pairs 60/60, 62/62, 66/65 and 67/65.
The Occupancy Mode Determination module stores the four-state value as an
Enumerated. The schedule input and its command priorities have their own
settings. [Occupancy Mode Determination](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Tool-Help/15.0/State-Generation-Modules/State-Determination/Occupancy-Mode-Determination/Primary-States-Occupancy-Mode-Determination)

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
build, 540 browser/contract cases and six connection regressions per
source/installed × Chromium/WebKit matrix. That totals 3,228 executions. The preceding
417 backend, 480 browser/contract and six connection case identifiers remain.
The added 105 backend and 60 browser/contract cases cover independent literal
native images, raw/gzip sources, direct/authored routed UDP, large multi-block
images, all three backup roles, current settings/counters, source drift, complete
HTTP/receipt paths, ACK loss, restart and recorded provenance. Each browser
run must include both ACS 66 and ACS 67 factory recovery exports and confirm
that field review stays unavailable for these local copies. Browser cases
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

## Direct CV image representation

For the [direct CV profile](native-runtime-io.md#direct-applications-on-firmware-12),
an exported recovery copy contains the effective application. A reviewed
transfer may instead use the exact original File 3 if replay of the recorded
saved fields reproduces the effective image. Review binds both hashes and
checks the required saved fields against the current capture. Apply repeats
that check. Verification reads the fields independently from the new capture
and rejects any omitted or changed value. An application restore does not
downgrade controller or sensor firmware.

A controller can retain a positive Hardware Period (class 252, property
3545) in its saved settings while the original application contains a
Real value of −1. When exact restoration also depends on a saved SA
setup or empty sequence text, the tool keeps that original representation
only if the saved period is present and matches at review, before transfer
and during independent readback. A value embedded only in the edited
application cannot substitute for the saved slot. Missing settings before
transfer stop the write. Lost settings after transfer leave the result
uncertain. This path does not tune a period or ignore timing changes.
