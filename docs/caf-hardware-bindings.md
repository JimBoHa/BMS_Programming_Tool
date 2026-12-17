# Offline native CAF terminal edits

**Open a CAF file → Hardware mapping** can move an existing local analog
or binary input between universal terminals on the same base controller. It
downloads a separate native CAF containing the actual edited records. It does
not compile that file, transfer it, change a running controller, or move wires.

The initial profile covers the observed `MS-VMA1630-0`, `FX-PCV1630-0`, and
`FX-PCV1615-0` models, CAF release modes 10.1/10.2, and hardware class version
1.0. All have three universal inputs. Manufacturer capacity references are the
[VMA installation guide, revision K](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/VMA1615/1626/1628/1630-VAV-Controllers-Installation-Guide/K/Technical-specifications)
and [FX-PCV installation instructions, revision H](https://docs.johnsoncontrols.com/bas/r/Facility-Explorer/en-US/FX-PCV1615/1626/1628/1630-Programmable-VAV-Box-Controllers-Installation-Instructions/H/Accessories/Technical-specifications).
These establish physical capacity, not a published CAF editing specification.

The reader verifies one native controller root, its model and external Device
identity, and the exact local parent references of existing physical inputs.
Class 240 identifies observed AI hardware records; class 242 identifies BI
hardware records. Property 75 retains the external BACnet identity, which is
different from the native class number. A movable input must have matching
property 519 (`unsignedByte` slot) and property 31 (`string`, `UI INn`).

A reviewed edit changes only those two scalar leaves. Object identity, item
references, signal setup/curve, application logic, connections, unknown
properties, and unrelated XML bytes remain unchanged. The original ZIP entry
metadata and archive comment are retained. An unchanged request returns the
original archive bytes exactly. Exported bytes are reopened and the resulting
hardware bindings must match the exact requested change.

Source SHA-256, original slot, and a deterministic preview-plan SHA-256 guard
export. Source or destination changes require another preview. Occupied slots,
conflicting identities, unknown physical-looking records, unsupported models
or versions, SA/IOM hardware, and explicit SA/device-host bindings are refused.
The integrated differential-pressure input (`AI1-Int`, slot 4) is fixed and
cannot be moved. This profile neither creates new points nor changes electrical
signal modes. It cannot relocate an alarm between expansion modules.

Review also checks that the two edited leaves support loss-preserving byte
replacement. CDATA and comment-bearing leaf encodings are refused before an
edit can be reviewed; an unchanged request can still return the original bytes.

Authored public fixtures test the native record edits and refusal cases without
redistributing building programs. Optional compatibility tests edit authorized
private CAFs entirely in memory and verify the source files remain unchanged.
Vendor acceptance remains specific to the tested project and operation.

## CVM inputs and outputs

For the M4-CVM03050-0, the observed CAF reports property 12 as `10.6`
and format markers 4128 and 4129 as 67 and 65. CCT opened that document
in release mode 10.7 with the 11.0 firmware family selected. These are
separate version fields.

| Physical terminal | Observed label | Allowed move |
| --- | --- | --- |
| IN1–IN3 | UI IN1–3 | Another unassigned universal input |
| OUT1–OUT3 | BO OUT1–3 | Another unassigned binary output |
| OUT4–OUT5 | CO OUT1–2 | Another unassigned configurable output of the same signal type |
| Internal actuator | BO1-Int,BO2-Int | Fixed pair, excluded from destinations |

Use the physical terminal number when matching the wiring. A configurable
output labelled CO OUT1 is on OUT4. The [CVM installation guide](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/M4-CV-Series-VAV-Box-Controllers-Installation-Guide/F/13.0/Wiring/Terminal-wiring-guidelines-functions-ratings-and-requirements/Input-and-Output-wiring-guidelines/I/O-terminal-blocks-ratings-and-requirements)
describes the physical terminals. The archive encoding comes from inspecting
the project and reopening edited copies in CCT. Output moves update properties
990 and 31 together. Analog and binary outputs use different classes and
occupancy is checked independently from the inputs. Keep the original file
and reopen each exported copy before making another edit.

A class 910 sensor on the SA bus can coexist with local terminal edits
when every local destination in its mapping resolves to a distinct
analog, binary or multistate value under that sensor. The editor preserves
the sensor and its remote references. A missing or conflicting destination,
a physical input in that map, or an unsupported module stops the edit.
This check does not verify communication with the installed sensor.

## Add fan proof to proportional reheat

1. Open a complete **parallel fan** CAF template with local fan status, fan
   relay and a proportional heating valve. Choose **Hardware mapping**.
2. Check the actual terminal assignments. Use **Move a point to another
   terminal** for compatible moves, saving and reopening each copy.
3. Choose **Add fan proof to proportional reheat** and **Review fan proof
   logic**. Confirm which input is the current switch and that a zero
   percent command closes the valve. The archive cannot prove wiring,
   actuator direction, input reliability or effective command priority.
4. Download the separate CAF, reopen it and inspect the Program connections.
   Store its review JSON privately with the original project.

The edit recognizes the observed 10.7.1.13 application standard and
checks the standard function identities, port types, units, defaults,
execution order, physical references and existing drivers. It inserts two
equality tests and two selectors ahead of the heating output. Where the
diagram groups inputs, control logic and outputs, each new block follows
its drivers in the corresponding logic pass. Interleaved diagrams keep
the four blocks together before the valve. The copy retains every original
block's relative order and checks the new wires after reopening. The parallel
fan control still drives the relay independently. When the program asks for
the fan and the current switch reads On, the selectors pass through the
existing heating percentage. Otherwise the final command is zero. A stuck or
overridden proof value can falsely indicate fan operation. The edit leaves
the existing temperature reset and heating PID in place. It adds no separate
temperature high limit, alarm delay or airflow permissive.

The **opened template** supplies the entire application. An existing
cooling-only program on the destination does not need a pre-existing fan.
Opening a cooling-only *source file* for this particular edit will fail
because it contains no parallel fan sequence to modify. Selecting a template
does not reconcile the target's address, tuning, saved settings or I/O.

### Acceptance evidence

In a disconnected CCT 18.0 session, a wizard-generated project reopened after
three BMS moves. CCT displayed the dry contact on IN3, relay on OUT2 and
proportional valve on OUT5. After CCT saved a copy, BMS moved all three
back in memory. CCT can consolidate identical repeated internal damper
labels into a single value.

On a second copy with the original wiring, CCT displayed the four added
blocks and six additional connections. With an occupied 58°F zone, a 72°F
setpoint and a 55°F discharge, the original control logic requested full
heat without fan proof. The edited project gave the following simulated
outputs at 100% demand.

| Fan requested | Proof | Heating command |
| --- | --- | --- |
| On | Off | 0% |
| On | On | 100% |
| On | Returned to Off | 0% |

With proof restored and simulated discharge raised to 127°F, the existing
loop reduced heat through 34.3% and 6.3% to 0%. This does not establish
a hard 125°F cutoff. CCT saved the edited project with the same object
identities and connections across 20 diagrams. It rescheduled the new
blocks, consolidated repeated values and retained simulation startup inputs.
Do not expect a byte-identical CCT save.

These are offline project and simulator results. A CAF ZIP cannot be sent
as a controller's executable application. Native compilation, target
capacity, application transfer, readback, physical operation, restart
persistence and rollback require separate evidence. This workflow never
opens a field connection.
