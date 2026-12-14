# Application types for omitted saved fields

A valid saved-parameter checksum establishes storage integrity. It does not
establish that the storage datatype is valid in a controller application. The
binary event timestamp described in [parameter storage](native-parameter-storage.md)
is one example: PSS uses an integer while the application defines a read-only
date/time structure.

Native field transfers now qualify every saved field materialized onto an
existing application record. Qualification uses the actual native class and
property, the recorded application version where required, and the resulting
application tags. It does not select objects, programs or inventories by model.
Root properties use the actual root record rather than an assumed Device class.

The first qualified group covers root timezone/DST settings, configured binary
counts and elapsed time, input-presence state, retained PID tuning fields, flow
calibration and control-sequence identifiers. The legacy actuator property 978
is qualified as an application-persistent Unsigned only for ACS/DMCS 60/60; later
data models do not inherit that declaration. An unknown property or mismatched
application datatype blocks capture eligibility and transfer review before a
restore can begin. Original application and PSS files remain available locally.

For ACS/DMCS 62/62, the analog output class (241) stores its minimum and
maximum output settings (652 and 653) as BACnet Real values. A reversed
output range can have a maximum of zero. The qualifier checks the tag even
when an integer would have the same numeric value.

On ACS/DMCS 62/62, reconstruction preserves finite minimum and maximum values
on native Analog Outputs and the finite relinquish default of a position-adjust
output. It also preserves the Boolean COV minimum-send-time selection on the
qualified native analog input and output classes. Each field requires the
corresponding declared BACnet object type and application datatype.

For a format 62/62 application with root Device class 194, the verifier also
preserves a saved BACnet Location when it is one CharacterString. It accepts an
empty location and checks that saved settings did not change the Device identity
or format used to qualify the field.

## Retaining settings in a parallel reheat draft

The local draft workflow checks the saved directory before it rewires
a valve. Some release 62 directories keep the previous description for
an analog value or the previous priority restore mask for a position
output next to its replacement. Use the same unmodified application,
static directory and dynamic values for review and export.

The reader verifies the object, field, native class and datatype on
both rows. It accepts exactly one superseded row followed immediately
by one active row. The drawing contains the active description or
16-bit restore mask. The original files still contain both rows.
The readback check compares the reconstructed value with the active
row. An ambiguous pair blocks the draft.

The same review checks a saved Device location and supports qualified
four-state occupancy defaults, keeping them distinct from the schedule
input. Changing even a retired description changes the input digest.
Review the files again before saving. A local export does not authorize
transfer or verify a physical input.

The storage merger remains independently usable for local analysis. Its ability
to decode a saved slot does not grant field-transfer eligibility. Identity,
point-name, Real/Boolean-default and wire-source transfers all enforce the same
qualification boundary before compiling a proposed field change.

Tests use authored native records and checksummed slots: unknown properties,
known properties with incorrect tags, unlisted Device classes, binary timestamps,
version-scoped actuator fields and an owned UDP capture/review with zero restore
requests for an unqualified field. This is an omitted-field datatype guard, not
general application compilation or support for every native property.
