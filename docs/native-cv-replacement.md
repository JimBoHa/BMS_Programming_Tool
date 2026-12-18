# Review a replacement CV program

Use this local engineering command when a replacement native program introduces
points and control logic that are missing from the installed application. Start
with an exported BMS Tool controller backup and an assigned native MOI application
for that same device. A CAF project needs a separate compilation step.

This command supports the retained M4-CVM03050-0 profiles for firmware 10.0.0.2125
(ACS 66, DMCS 65) and 11.0.2.8 (ACS 67, DMCS 65). It runs offline from the backend
environment. Keep all inputs and reports in private storage.

## Review the program and optional terminal edits

Run the following from the repository with the backend environment active.

```sh
PYTHONPATH=backend python -m bms_tool.native_cv_replacement backup.zip assigned.moi
```

The replacement supplies the entire graph. The old program may lack the fan
relay or proof input. The review lists added, removed and reassigned terminals
and the final physical inventory. It checks target identity, model, format,
local host, terminal conflicts and saved-parameter replay. Rebuild a stale
replacement from a fresh backup if replay would change its bytes.

Read `point_changes` for additions, removals and changes to named analog,
binary and multistate objects. It compares identifiers, names, units, native
classes and references. Unnamed internal values are excluded when neither
side has a name. A renamed or relocated point can affect supervisory links.
The report cannot tell which links are actually configured on the supervisor.

Compare `network_sensors` and `network_inputs` before relying on a room
sensor. Offline review recognizes the class 628 NetSensor analog input only
with an unambiguous SA Bus, class 627 parent at address 199, matching identifiers
and no local terminal fields. This leaves universal terminals available for
local contacts. Physical sensor compatibility still requires commissioning.

### Compare sensor signals

Review `network_sensors` for both applications. For class 910, expand
`mappings` to compare each remote object with its local point, description,
range, units and relinquish default. An unchanged sensor address or object
can still carry a different meaning, such as an adjustment versus an absolute
setpoint. A missing field or unrecognized remote reference is reported as
`null`. Confirm compatibility before using the new sequence. These are
program declarations. They do not establish the live sensor configuration.

### Keep the existing SA sensor registration

A replacement may point to the right sensor address but declare a different
registration. If the same physical sensor stays in service, review a local
copy with its existing registration.

```sh
PYTHONPATH=backend python -m bms_tool.native_cv_replacement backup.zip assigned.moi --retain-sensor-profile
```

This option requires one class 910 sensor in each application, the same
bus and address, and a recognized registration layout. Each replacement
channel must match a captured remote declaration including its metadata
and local object type. The replacement keeps its own local IDs and graph.
Only property 4872 on the replacement sensor is copied from the backup.
An incompatible mapping stops this operation. Ordinary review is unchanged.

Inspect `retained_sensor_profile` for the two hashes, the affected object,
and the retained and omitted channel counts. Check the meanings of the local
values and any omitted functions separately. Repeat the same options when
saving the reviewed copy. After a separately authorized transfer, check
sensor identity, online status and reliable point values at the controller.
The offline result alone cannot establish communication.

### Resolve omitted settings

Replay checks settings with a matching destination. Read `saved_parameters`
for unchanged counts, changed owners or values, unmatched fields and selectors
that resolve only in the replacement. Each unmatched field needs a disposition.
An unchanged count does not establish that the new logic uses those settings.

Use `--fill-omitted` during review and save to recover omitted fields.
The tool checks the original saved selector, the application datatype, owner,
terminal data and exact effective bytes. It lists each addition under
`filled_parameters`. An explicit conflicting value, changed owner or unknown
field type stops the operation. This option does not create objects, reassign
old settings to a new point by name or modify the backup.

An uploaded project may omit the saved Boolean on a class 910 network sensor.
Recovery checks the original address, mapping and owner on the proposed
sensor. It verifies the recovered Boolean against the original effective
value and requires a second saved-parameter replay to leave the copy unchanged.

### Edit terminals

Use `--edits edits.json` to make ordered changes within the replacement. This
example moves an existing binary output and adds a contact. Adapt it to the
actual object identifiers and wiring. Allocating a contact alone creates no
logic connections.

```json
[
  {"action":"binary-output-terminal","object_instance":123,"expected_slot":4,"slot":1},
  {"action":"allocate-binary","object_instance":456,"slot":2,"name":"Proof"}
]
```

Supply `--file3-capacity BYTES` only with the active application limit measured
on the selected target. A backup archive's capacity describes a separate file.
If the limit is omitted, `fits_active_file3` remains unknown. Oversize programs
can still be reviewed locally.

## Save the reviewed copy

Repeat the same command with `--review-sha256 DIGEST --save-copy new.moi`
using the digest from the review. The tool reopens both files, replays all edits
and compares the digest before creating a new file. Choose a fresh output path.
The command will refuse to overwrite an existing file.

## Field acceptance

The review does not open a network session, grant a transfer token, activate
a custom application or verify how control logic runs. Confirm engineering
settings, graph connections and field wiring separately. A first installation
from a factory preset still needs a qualified activation and recovery procedure.
The [existing application restore](native-application-restore.md) and
[capacity checks](native-capacity-evidence.md) keep their own requirements.
