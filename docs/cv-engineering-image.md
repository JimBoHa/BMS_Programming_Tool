# Compile a local CVM engineering image

This command line workflow accepts an engineering CAF for M4-CVM03050-0.
It builds the whole application from its declared objects, properties, graphs
and drawings. The program can have different I/O and logic from the active
application. Supply a local release XML and class catalog from the same
package. Keep the files and the printed receipts in a private workspace.

| ACS / DMCS | Database version |
| --- | --- |
| 66 / 65 | 10.6.1.392 |
| 67 / 65 | 10.7.1.13 |

The release descriptor selects a format. The compiler checks each used class
version, property shape and value against the supplied catalog. It records
both file hashes. Package authenticity and firmware compatibility require
separate verification.

## Open a native base image

```sh
python -m bms_tool native-to-caf --cv --application base.moi \
  --release release.xml --catalog classcache.xml --output editable.caf
```

This reads the base image only. Keep the original backup and both saved
parameter files. They can hold commissioning settings that differ from
the image. This path does not merge or migrate them. The existing 62/62
workflow continues to use its own saved-parameter checks.

## Review a complete CAF

```sh
python -m bms_tool compile-cv --caf proposed.caf \
  --release release.xml --catalog classcache.xml
```

Inspect the reported identity, sizes, diagram and connection counts. The
compiler keeps the native item references, encodes typed fields, separates
the root drawing table and reopens the compressed result. It compares
the encoded fields, graph topology and execution order. The report counts
excluded simulation properties and identical duplicate editor rows. A
conflicting duplicate, unresolved graph, unexpected structure or missing
class declaration stops compilation.

Choose at most one of these options during both review and save.

- Use `--reference base.moi` to retain the original framing and text encoding
  of unchanged records with the same record identities and order. This can
  preserve an earlier drawing table followed by later additions. A new
  template with different objects uses a fresh layout.
- Use `--inspection inspection.json` to assign a template to a recorded
  routed target. This sets the Device instance, matching Device and sequence
  names, FC network and FC station in the local image. It checks those fields
  after reopening. The SA bus and internal item references stay as authored.
  The input must have one FC bus and matching Device and sequence names.
  Review the actual terminal allocations and application settings separately.

To obtain an inspection, send the selected Device, address, router, network
and a new operation ID with the same request shape as native capture to
`POST /api/bacnet/controller/native-application/cv/background-inspection`.
Save the response as private JSON. This operation reads standard and native
identities and checks sizes, capacities, read-only flags, format and status
twice on the pinned route. It does not enter backup mode or change a file.
A saved inspection is historical evidence. Its digest detects changes to the
inputs and provides no authentication or guarantee of freshness.

## Save the reviewed copy

Repeat the same command and options with `--review-sha256` set to the
reported review digest and `--output` set to a new path. The output is
created without overwriting an existing file.

Capacity is a size comparison only. File 13 may hold a different retained
application even with normal system status. Preserve it. Never infer that
an empty file accepts a transfer. The command does not stage, activate or
restart a controller. The connected write profiles remain unchanged.
Further qualification needs independent comparison to an actual transfer,
saved-parameter migration, startup and rollback checks and observed I/O
behavior. See [JCI's activation workflow](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Provisioning-with-Tools/17.1/Using-the-Activate-Files-option/Using-the-Activate-Files-option-in-CCT)
for the distinction between staging and activation.
