# Saved-effective native CV local I/O

In **Points & I/O → Configure output points**, an engineer can add an independent
binary or proportional point or move an existing output to a compatible spare
terminal. In **Configure native inputs → Assign or edit dry contacts**, an
engineer can add a maintained dry contact, move it or change its polarity.
Both editors display the selected controller's actual points and free terminals.

## Source and scope

`native-saved-effective-local-io/1` accepts complete File 3/11/12 captures with
ACS/DMCS 66/65, vendor 5 and documented local CV terminal capacities. Factory
images can expose a placeholder Device 1 while their saved parameter directory
contains the assigned Device identity, name and model. The offline compiler
requires all three saved identity fields, CRC-valid ObjectIdentifier storage,
format agreement and an independently captured responding identity. It retains
the original files and produces a separate saved-effective image.

Points & I/O can also reopen factory captures from an M4-CVM03050-0 running
firmware 11.0.2.8 with ACS 67 and DMCS 65. Local review checks both format
versions in the saved Device record as well as the assigned identifier, name
and model. The editor labels these captures for local review only.

The output and dry-contact editors also recognize an earlier assigned Device
number in a retained CVM application. The saved identifier, model and both
format versions must match the separately captured device identity. The
application and responding device must have the same name. Both editors use
the saved identity to display the terminal assignments and review a local
edit. The original capture remains available for recovery. Controller transfer
of a program reconstructed from an earlier Device number requires separate
startup qualification.

The offline compiler supports the documented M4/F4 CVM03050 and CVE03050 model
variants listed in the module. Capacity is supplementary hardware evidence; it
never supplies a point inventory. Physical SA expansion or ambiguous host maps
are rejected. Explicit network-only SA value maps are retained and checked for
unique local owners. Their remote AI references are not local terminal bindings.

On releases with a preset selector, live review and apply require an active,
operational **Custom Application** bank.
The original 10.0.0.2125 profile remains available. On the M4-CVM03050-0 the
editor also recognizes 10.0.2.11 (ACS 66, DMCS 65) and 11.0.2.8 (ACS 67, DMCS 65).
For the latter, the tool checks a matching capture and both saved format fields
before editing the active image. A locally reconstructed file cannot substitute
for that capture. The selector identity, value and indexed
custom-state label are independently read before review and apply. A factory
source remains offline-only in this profile. Switching banks can expose an older
custom application with a different identity; this API never switches banks or
resizes File 3. Additional firmware, model and factory-to-custom workflows need
separate qualification. No claim of universal controller support is made.

## Direct applications on firmware 12

This experimental path applies to the M4-CVM03050-0 on 12.0.2.11 with ACS 68
and DMCS 65. It requires a complete matched capture, the original Device
identity, saved versions and an operational controller. Review checks the
live root and typed versions. Only an explicit unknown-object reply confirms
the missing preset selector. Timeouts and other errors stop the change.

One dry-contact allocation passed transfer, controller restart, published
terminal checks and full application readback. An earlier attempt required
recovery. Keep the native points before the control sequence and the drawing
at the end. Preserve the original representation of a saved-only SA setup
flag and empty sequence text when replay reconstructs every effective byte.
The field trial changed several details together, so it cannot isolate one
cause of the earlier failure.

**Check the design file separately.** CCT opened the uploaded application
and its logic, but Point Assignment showed the new standalone input as
unused. Reserve the terminal in the commissioning record. An edit or later
download from that project could omit the point or reuse its terminal.
The runtime editor does not regenerate the CCT drawing or project database.
Analog voltage and resistance edits on this release are local copies only.
Live output moves, electrical behavior and power recovery require their own
verification.

For an uncertain allocation, use **Read back** after recovery. The
`recovered_original` result requires the original application, effective
settings, active identity and absence of the proposed point. It closes the
pending operation while keeping the failed edit in history.

## Review and transfer

The route prefix is `/api/bacnet/controller/native-application/runtime-io`.

| Route | Behavior |
| --- | --- |
| `POST /output-sources` | List retained captures and output-transfer receipts for the selected device and route. |
| `POST /outputs` | Inspect a retained capture for compatible output points and spare terminals. |
| `POST /contact-sources` | List retained captures and dry-contact transfer receipts for the selected controller and route. |
| `POST /contacts` | Inspect the capture for configured contacts, their polarity and free universal inputs. |
| `POST /source` | Compile a capture-bound local copy and preservation evidence; no controller reads or writes and no apply token. |
| `POST /preview` | Verify the exact route, identity, interface, custom bank, allocator/object presence and old output binding. Issue a one-use, 120-second review. |
| `POST /apply` | Consume the review; recheck credentials, interface, bank, identity and bindings; take a recoverable fresh original; reject changed configuration; journal intent before the first mutation; transfer File 3 once; independently verify. |
| `POST /readback` | Read and verify the retained receipt without replaying a transfer. |

A binary allocation supplies `action: allocate-binary`, an unused public object
instance, a spare local UI slot, a visible name and an optional description.
It creates an independent Off/On binary input. Polarity defaults to normal and
can be set explicitly to reverse.
A binary output move supplies `action: binary-output-terminal`, the existing
object instance, its expected old slot and a spare two-state destination. It
changes only the terminal label and slot and retains output setup and logic.
Both edits preserve all unrelated effective application records.

## Configure a dry-contact input

1. Open the selected controller's **Points & I/O → Configure native inputs** and
   select **Assign or edit dry contacts**. Choose **Inspect saved inputs** or
   **Capture current application**. A fresh backup can interrupt control briefly.
2. Choose **Assign a new dry contact** to create an independent binary point.
   Enter a name and unused instance, choose a spare universal input and select
   normal or reverse polarity. **Move an existing dry contact** retains its
   identifier, state labels, polarity and program references. **Change contact
   polarity** swaps how that contact reports its state on its present terminal.
3. **Review local input edit** checks the saved application. **Review on
   controller** checks the exact target and the current binding. Confirm the
   wiring and restart window, then choose **Apply input change**.
4. Readback verifies the application, saved settings, published binding,
   polarity, labels and input quality. The screen reports the sampled active
   or inactive state. Operate the wired contact and observe both states to
   verify physical wiring. An uncertain transfer remains available under
   **Recorded input transfers → Read back transfer**.

The API actions for existing points are `binary-input-terminal` and
`binary-input-polarity`. Both require the original slot. Newly added points
have no control-logic wires. A move or polarity change is rejected if saved
parameters would restore the old assignment. The original application is
retained for recovery. [Native application restore](native-application-restore.md)

## Configure an output point

1. Open the controller's **Points & I/O** tab and choose **Configure output points**.
   Inspect a saved capture or choose **Capture current application**. A fresh
   capture enters the controller's backup service and can interrupt processing.
2. For a new relay on a free dedicated triac, choose **New two-state output** under
   **Output source**. Enter its name and instance and choose the terminal.
   This also works on a controller whose application has only proportional outputs.
   To copy an existing point's signal setup, select it and choose **Add independent
   point**. **Move existing point** keeps a selected point's identity and control
   logic and changes its terminal.
3. **Review local output edit** checks the retained application. **Review on
   controller** verifies the source assignment, controller identity and, for
   an addition, the allocator and the proposed object's absence. The operator
   verifies the connected load, signal type and restart window before Apply.
4. **Apply output change** retains the original application and independently
   reads the transferred image, settings and published point back. A new
   point must read zero or inactive, with a neutral default, healthy status
   and clear engineering priorities. Use **Review point command** to command
   an installed point and release the owned override afterward. Actuator travel,
   voltage and load operation require separate field evidence.
5. If a transfer outcome is uncertain, use **Recorded output transfers → Read
   back transfer**. To remove temporary points, release their commands and
   review the [retained application restore](native-application-restore.md).
   Inspect the current-versus-original comparison for intervening changes.

The new actions are `allocate-binary-output`, `allocate-proportional-output`
and `proportional-output-terminal`. An addition takes the existing
`template_instance`, its `expected_slot`, a new `object_instance`, `name`
and destination `slot`. Binary points can use dedicated OUT1–3 or a free configurable OUT4–5. The
destination selector identifies the internally powered dedicated triacs and the
externally powered configurable triacs. A proportional point uses a free
configurable terminal in 0–10 VDC mode. Binary and proportional assignments
share its physical capacity. Review checks engineering priorities before moving
either output type. Moving a binary point preserves its identifier, state texts,
slot aliases and control connections. A transfer to a configurable output
requires explicit wiring confirmation at Apply. The source's
recorded two-state or percentage configuration supplies the electrical profile.
A separate `allocate-discrete-output` action builds a normal, initially inactive
On/Off output on dedicated OUT1–3. Its review checks the physical terminal,
the live instance allocator and every existing output assignment. Both the
physical command and the current switch can then be observed from Points & I/O.
A new relay becomes part of automatic equipment control when its program drives it.
A new point starts without control-logic connections. Integral actuator pairs,
ambiguous slot ownership, occupied terminals and unqualified electrical profiles
are excluded. The new actions require `output_wiring_confirmed` at Apply.
[Johnson Controls CV terminal ratings](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/M4-CV-Series-VAV-Box-Controllers-Installation-Guide/F/13.0/Wiring/Terminal-wiring-guidelines-functions-ratings-and-requirements/Input-and-Output-wiring-guidelines/I/O-terminal-blocks-ratings-and-requirements) · [Johnson Controls CV termination diagrams](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/M4-CV-Series-VAV-Box-Controllers-Installation-Guide/K/15.0/Wiring/Termination-diagrams)

Fresh saved parameters are remerged before transfer. The configuration review
binds every effective property except separately typed binary runtime counters
and the finite Real airflow-autocalculated offset. Changes to other settings,
record membership, program, identity or wiring invalidate the review.

Apply requires strict `local_io_testing_confirmed` and
`application_transfer_confirmed` booleans. It uses the existing native operation
lock, bounded source-pinned BACnet requests, private credentials and original
archive storage. Only File 3 is written; saved-directory, firmware and boot Files
are not written. A timeout, cancellation or rejected transfer after dispatch
retains an uncertain receipt and blocks another mutation. A successful ACK alone
is not completion. Verification checks the full native image, saved parameters,
operational identity and independently published I/O properties.

## Validation and remaining work

Authored UDP peers test both edits, assigned/factory source identities, stale
settings, invalidated reviews, unsupported banks/firmware, typed absence,
capacity, wrong published I/O and readback without replay. Fixtures contain no
site captures or credentials. Authored peer tests do not establish physical
commissioning acceptance or qualify every listed model. Deployment-specific
wiring, field trials and commissioning records belong outside this repository.

The output editor is software-qualified using authored controller images and
a loopback BACnet peer. The tests cover binary and proportional commands,
priority release, uncertain readback and restoration of both original terminal
assignments. Supervisor mappings, field wiring and physical actuator feedback
have separate commissioning workflows.

Browser and UDP tests exercise dry-contact assignment, terminal moves and
polarity reversal. The test controller models both contact states and reports
the published value independently of the saved edit. Additional tests cover
changed source bindings, out-of-service feedback and recovery by readback.
