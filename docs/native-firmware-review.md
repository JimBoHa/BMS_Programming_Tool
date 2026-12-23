# Review a controller backup offline

Use this command to check whether BMS Tool can read a controller backup,
reconstruct its application and replay the saved settings. It never contacts
a controller or imports a file into the working library.

From the repository, activate the backend environment and run one of these
commands. Keep backups and review output in private storage.

```sh
PYTHONPATH=backend python -m bms_tool firmware-review original.zip
PYTHONPATH=backend python -m bms_tool firmware-review original.zip --after later.zip
PYTHONPATH=backend python -m bms_tool firmware-review --image application.moi
```

## Read the results

| Input | Evidence |
| --- | --- |
| File 3 alone | The tool checks native record identities and reports the application format. The firmware field stays empty because the application cannot establish the installed firmware. |
| Complete native backup | The tool verifies the manifest and file hashes, checks the recorded controller identity, reconstructs File 3 with saved application values from Files 11 and 12, and requires a second replay to produce the same native bytes. |
| Two backups | The tool requires a different, later capture of the same route, device, model, firmware, application version and source profile. It reports exact file equality, effective application equality and the saved configuration check separately. |

A comparison exits with code 1 when the settings check needs review. Invalid or
incompatible inputs exit with code 2. Inspect the reason and keep both backups.
A configuration match allows the existing restore policy for qualified increasing
runtime counters. Runtime-only storage can differ. A matching pair cannot prove
a power cycle or establish how the equipment behaved. The tool does not certify
the provenance of a file supplied by another party.

## Transfer boundaries

Firmware build, application release and ACS/DMCS format are independent.
The [CV I/O editor](native-runtime-io.md) checks the active application selector,
the source and the specific edit before transfer. A saved Device number that
differs from the application header keeps that reconstruction local.

For ACS 67 or 68 with DMCS 65, a backup can store the multi-state occupancy
relinquish default in saved parameters even when the application omits it.
The compiler checks the original multi-state object identity, the four-state
occupancy domain, state order and native Enumerated value before replay.
This preserves the saved selection. It does not issue an occupancy command.
The expansion setting on property 3590 remains specific to ACS 67 with
DMCS 65 and requires the expansion object identity and Unsigned type.

For ACS 68 and DMCS 65, a backup may store the SA device flag in the
saved parameters even when the original application omits it. BMS Tool
can replay property 518 as a Boolean for class 910 when the original
device identity and Unsigned SA address match. It rejects a changed
format, a substituted device or address, and a value with a different
application type. The field type was checked against a separate BACnet
ReadProperty response on firmware 12.0.2.11.

Check any supervisory references separately after a firmware upgrade.
The presence of a record in the application does not guarantee that
the running controller exposes the same object through BACnet.

The [Johnson Controls firmware bulletin](https://docs.johnsoncontrols.com/bas/api/khub/documents/lg43HaZZ9Qx8xeMW6xqYcA/content)
describes changes to the preloaded application workflow in firmware 12.
A version number alone cannot establish the active application or recovery
path. The tool does not grant the older custom-bank workflow to firmware 12.
Keep the original program and confirm boot, saved values and independent
readback on suitable hardware before relying on a new release in the field.

## Review an upgrade package and proposed CAF

Use local copies from an approved source. Obtain the SHA-256 independently
from the original file. Keep the JSON output private because a paired review
includes the controller name and network route.

```sh
PYTHONPATH=backend python -m bms_tool firmware-package package.zip
PYTHONPATH=backend python -m bms_tool firmware-package package.zip \
  --expected-sha256 "$PACKAGE_SHA256" --backup original.zip --caf reload.caf
```

The first command inspects the package without installing files. A ReleaseMode
package describes the engineering environment. A supported single-model Device
package has a hardware definition and distinct boot and main images. The
reader checks the model, code number, build, member names and File limits.
It reports the byte length and SHA-256 of each image. A matching digest detects
a changed copy. It does not authenticate the publisher or verify signatures.

With a backup, the command replays the saved values, compares the model and
root class and requires a newer firmware build. The optional CAF check compares
its controller identity, engineering object references and ACS/DMCS formats
to the captured program and package. It reports the application database version
separately. A retained software version string alone can miss a format change.
Exit code 1 means an object or format needs review. Exit code 2 means the inputs
are invalid or the target differs. Exit code 0 covers only the checks requested.
The report cannot establish equivalent logic, preserved tuning or working I/O.

## Audit a completed upgrade

Collect a fresh backup independently after the controller has returned to
service. Specify the exact expected destination firmware.

```sh
PYTHONPATH=backend python -m bms_tool firmware-compare original.zip later.zip \
  --expected-firmware 2.0.0.1
```

The tool requires the same device, route, vendor, name and model and a later
independent capture. It compares effective property bytes and saved storage
locations, including fields that moved into the base image. Encoding changes
can produce differences even when decoded values are equal. Inspect the
differences on exit code 1. This comparison does not change same-release
restore rules or grant transfer permission.

For connected adapter developers, `firmware_readback.verify_backup_images`
takes the existing NativeApplications service, a local Device package, its
independent SHA-256, a post-upgrade native backup and a separately selected
target with a new operation ID. It verifies the active connection and controller
identity, checks the status and restart timestamp, reads the two read-only
backup Files, then checks identity and state again. Empty or unsupported backup
Files, changed state and partial responses cannot establish a match. It never
enters backup or restore mode. A backup File match cannot establish what is
running in flash or prove recovery after power loss.

None of these checks writes firmware. Follow the applicable
[manufacturer upgrade bulletin](https://docs.johnsoncontrols.com/bas/api/khub/documents/LYTnhXkUwHyG_8LAYJPgHg/content)
for the correct boot and main components and application reload. Verify live
points, commands, supervisory mappings and equipment behavior independently.
