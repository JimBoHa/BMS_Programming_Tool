# Preserve the selected controller's application and settings

A native instance change must use the selected controller's own application and
saved parameter files. A controller model, program label or expansion-module
count must never select a substitute application or a fixed list of settings.

Before accepting a transfer as verified, BMS Studio now also checks:

1. Merge the actual pre-transfer saved parameters into its original application.
2. Reverse only the Device-instance edit in the expanded readback and require
   byte-for-byte equality with that merged original. This includes program
   records, unknown expansion properties, defaults and configuration values.
3. Compare every captured saved application parameter with the readback,
   accounting for the changed Device object's native identifier.
4. Decode the readback's current saved parameters and reject unexplained value
   differences. Elapsed-active-time and change-of-state counters are runtime
   state: they can advance while the controller operates and can reset during a
   restart. These differences are reported separately from fixed configuration.

Some format 62/62 captures contain an old Analog Value description immediately
before its active replacement. BMS Studio checks both typed strings and their
object and property identifiers. The effective application uses the active
description, including when it is empty. The original backup retains both
records and the merge receipt identifies the historical record by its digest.

Complete application reconstruction on format 62/62 also preserves the current
16-position restore-priority mask when an Analog Output contains adjacent old
and active settings. The merger checks the native owner, both selectors, and
the length and padding of both masks. It records digests of the old entry and
the active value used. The same release supports standalone descriptions on
the qualified Multi-state Value class, including empty strings.

The transfer receipt includes a `preservation` evidence record with verified
parameter counts, hashes and observed counter changes. Original backups retain
their pre-transfer values; the review describes possible resets rather than
promising to restore runtime history. A smaller regenerated
parameter directory is not treated as data loss when those values are preserved
as application defaults. Any unexplained program or saved-setting difference
keeps the transfer unresolved and requires review before another write.

This is configuration evidence from the actual captured formats. It does not
assert that live operating values remain constant, replace point/I/O quality
checks, or establish physical equipment performance. Preserve the original
private backup and complete operational/supervisory verification separately.
