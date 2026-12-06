# Open a native application as a CAF

In **Start → Open a CAF file**, choose the controller's MOI or MOZ file. Select
`release.xml` and `classCache.xml` from the same locally installed Release Mode
10.2 package and choose **Convert and open CAF**. Use **Logic** to open the actual
control sequences and activities. Use **Save CAF copy** to keep the engineering
file. The same conversion is available in an open Program workspace.

A bare MOI or MOZ holds the application defaults. To include commissioning
values recorded later, expand **Include saved commissioning settings** and
select both static and dynamic parameter files from that same capture. The
existing saved-parameter compiler checks the original native records and
supported slot representations. Keep the original backup with the result.
A pair of loose files carries no independent proof of the controller it came from.

For an offline or repeated conversion, run:

```sh
bms-tool native-to-caf --application archive.moz --release release.xml \
  --catalog classCache.xml --static Static.pss --dynamic Dynamic.pss \
  --output application.caf
```

The command prints each input digest, the effective application and CAF digests,
and the object and property counts. The output path must be new. MOI and MOZ
encodings of identical application bytes produce the same CAF.

The adapter handles framed ACS/DMCS 62/62 applications and the release's
declared types. The application retains its original release-mode property, including older engineering labels on applications with this native format. It preserves engineering references, typed values, block lists,
wire and execution order, and drawing metadata. It attaches the trailing root
drawing record to its matching Control Sequence. Unknown values, incomplete
records and ambiguous drawing ownership stop conversion. The class catalog
supplies enumeration-set labels; older vendor exports can leave the set blank
for the same stored numeric code. Keep both original release XML files private.

Conversion and editing use this computer. Firmware startup, vendor-editor
acceptance and operation of equipment require separate verification.
