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

For uploaded projects the compiler validates bit strings against their
declared width and group, including those nested in network sensor maps.
Earlier exports without group labels remain readable. It also handles
empty display sets on multistate relinquish defaults and occupancy defaults
without changing the stored numeric value. An uploaded CAF can omit saved
sensor settings. Empty job labels are allowed. Populated or unknown job
fields stop compilation. Compare the result with the original backup and retain
both saved parameter files.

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
  names and FC station in the local image. The dedicated FC class (415)
  takes the inspected network even if a conversion omitted that field.
  An omitted network appears as `null` in the original template receipt.
  For a factory pair of class 307 ports, the
  compiler verifies both port roles and retains the local FC network.
  Compare `image_fc_network` with the routed `station.network` in the report.
  The compiler checks the assignment after reopening. The SA bus and
  internal item references stay as authored.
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

## Preserve an existing background image

With a fresh inspection, POST the same selection, a new operation ID and
the returned `inspection_sha256` to
`/api/bacnet/controller/native-application/cv/background-copy`. Use the
authenticated session and save the response to a new private file. Check its
SHA-256 against `X-BMS-Artifact-SHA256` and the selection digest against
`X-BMS-Inspection-SHA256`.

This read is limited to a nonempty, read-only File 13 with normal system and
idle background status. It repeats the metadata and identity checks after
each of two matching stream reads. It never enters backup or restore mode.
An empty slot has nothing to preserve. An existing image may predate the
current Device assignment or control program. Use `compare-cv` to inspect it
separately. Keep the active application and saved settings backup even when
the background copy is available.

## Save the reviewed copy

Repeat the same command and options with `--review-sha256` set to the
reported review digest and `--output` set to a new path. The output is
created without overwriting an existing file.

## Compare a second application

Keep the reviewed native image private. Compare it against either a separately
obtained native file or a CAF saved by another editor. Use the same release
descriptor and catalog. Both inputs must resolve to complete applications.

```sh
python -m bms_tool compare-cv --expected candidate.moi --observed observed.moi \
  --release release.xml --catalog classcache.xml

python -m bms_tool compare-cv --expected candidate.moi --resaved-caf resaved.caf \
  --release release.xml --catalog classcache.xml
```

The second form recompiles the editor's CAF locally. The receipt records which
comparison ran. A resaved project tests compatibility with the editor only.
It provides no evidence of the bytes sent during transfer or executed after
restart.

The command reports compressed and expanded byte equality separately. A
successful comparison permits differences in compression and property order
within each record. It requires identical frame headers, record order, entire
encoded properties, drawings, graph connections and execution order. It never
sorts arrays or the execution list. A mismatch returns a nonzero exit code.
Check the report even when `difference_count` is zero. That count covers
missing or added records and missing, added or modified property values.
Frame or order changes alone can prevent a match. At most 100 differences
are listed by numeric identifier, without the property values. A parse or
validation failure exits with an error instead of a comparison.

## Field qualification

Capacity is a size comparison only. File 13 may hold a different retained
application even with normal system status. Preserve it. Never infer that
an empty file accepts a transfer. The command does not stage, activate or
restart a controller. The connected write profiles remain unchanged.
Further qualification needs independent comparison to an actual transfer,
saved-parameter migration, startup and rollback checks and observed I/O
behavior. See [JCI's activation workflow](https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/Controller-Provisioning-with-Tools/17.1/Using-the-Activate-Files-option/Using-the-Activate-Files-option-in-CCT)
for the distinction between staging and activation.
