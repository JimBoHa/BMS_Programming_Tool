# Interrupted native backup diagnostics

An interrupted File read can also lose the reply to End Backup. Previously,
the first exception left the cleanup block immediately and hid that second
failure from the operator. The capture error now retains both failures. A File
read reports its exact File identifier and stream byte offset. The active phase
also identifies the attempt to end the backup session.

Cancellation and the overall operation deadline retain the same cleanup detail
alongside their existing cancellation/timeout notice. By default the workflow
sends each File request once. It never resends Start Backup or End Backup,
starts a restore or publishes an incomplete backup as editable.
After unconfirmed cleanup, check the controller status and any retained transfer
receipt before another operation. A failed verification backup after a restore
does not prove that the preceding application change failed to apply.

Owned UDP tests drop the File reply, the End Backup reply and both replies. They
verify a single cleanup attempt, no file writes, no eligible capture after
unconfirmed completion, released transactions/ownership, and visible cleanup
detail after both explicit cancellation and the overall deadline. They do not
claim that an unavailable controller has returned to operational status.

## Routed standalone captures

Include `"recover_missing_backup_reads": true` in a standalone native capture
request to handle occasional silence on a busy route. The option is off by
default. Starting and ending backup can still affect controller operation.

- The backup can repeat an unanswered standard controller identity, status,
  maximum APDU or application file type read up to twice, with at most four
  additional metadata reads across the entire capture.
- One unanswered block can be read one more time at the same file, offset
  and length with a fresh invoke ID. Files 11, 12 and 3 share that allowance.
- Explicit errors, rejected packets and an uncertain route still stop the
  operation. Existing operation deadlines and backup cleanup rules apply.

The returned capture includes `read_recovery.properties` and
`read_recovery.files` in its evidence digest. Empty lists mean that no
extra reads were needed. The stored snapshot keeps its own original digest.
This option does not apply to downloads, restores or I/O changes.
