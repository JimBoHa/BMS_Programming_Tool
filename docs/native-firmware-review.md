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

For ACS 67 and DMCS 65 the compiler recognizes two additional saved fields.
It checks the four-state occupancy domain, state order and native Enumerated
value for the multi-state relinquish default. It checks the expansion object
identity and Unsigned type for its saved property 3590. This preserves existing
values and does not assign a new default or change expansion wiring.

The [Johnson Controls firmware bulletin](https://docs.johnsoncontrols.com/bas/api/khub/documents/lg43HaZZ9Qx8xeMW6xqYcA/content)
describes changes to the preloaded application workflow in firmware 12.
A version number alone cannot establish the active application or recovery
path. The tool does not grant the older custom-bank workflow to firmware 12.
Keep the original program and confirm boot, saved values and independent
readback on suitable hardware before relying on a new release in the field.
