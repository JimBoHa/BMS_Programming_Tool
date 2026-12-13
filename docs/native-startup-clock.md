# Check the controller clock after a restart

A controller can restart with its program intact and report a calendar date
near the beginning of 1970. An advancing application timer alone cannot
establish the wall clock. A historical restart or restore stamp can also
retain that old date after the current clock has recovered.

## Read the current clock

Use the authenticated Studio API with a connected BACnet/IPv4 interface.
POST to `/api/bacnet/controller/native-application/startup-clock/inspect`.
Supply the selected `address`, explicit `device` identifier and a new
`operation_id`. For a routed station, supply its exact `router` and `dnet`
together. The request takes no date, time, credentials or confirmation flags.

For a slow routed link each identity and clock property in this inspection
has a single read with at least four seconds allowed for the reply. The
inspection does not extend other requests or resubmit a missing read.

Studio checks the selected controller identity and operating status before
and after the read. The date, standard offset and daylight-saving state
must remain consistent around the time read. A rollover, invalid calendar,
ambiguous route, unresolved transfer, occupied command slot owned by Studio,
or host clock jump can prevent a result. Resolve the reported issue and
inspect again. Midnight alone is enough to require a fresh read.

## Interpret the result

Compare the reported identity and local time to the intended station and
its supervisor. The reference is the Studio host clock. Check the host's
own time before relying on an apparent disagreement. Studio uses the
controller's reported minutes west of UTC. When daylight saving is active
the size of the adjustment is unknown.

| Status | Interpretation |
|---|---|
| `startup-epoch` | The current controller year reads 1970 on a modern host. Check the supervisor's synchronization policy and recheck after synchronization. |
| `within-tolerance` | The controller time lies within 60 seconds of the host for the full measured read interval. |
| `outside-tolerance` | The difference exceeds 60 seconds throughout the interval. |
| `uncertain-at-boundary` | The read interval straddles the 60-second threshold. Repeat the check. |
| `daylight-adjustment-unknown` | Compare the displayed local time with a trusted local reference. No offset was inferred. |

The 60-second tolerance is a diagnostic convention. The two signed bounds
give controller time minus host time at the end and start of the time read,
in seconds. They are absent if the daylight adjustment is unknown.
`advertised_services` reports the BACnet local and UTC synchronization bits
as true, false or null when the service bit is outside the returned string.
Those bits cannot show whether a time message arrived or was accepted.

The endpoint reads standard properties. It sends no time messages, issues
no backup or restore commands, and cannot qualify a transfer. Check the
installed program, supervisory priorities, actual logic and physical response
separately.
