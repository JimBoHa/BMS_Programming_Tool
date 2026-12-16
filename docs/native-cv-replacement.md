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
