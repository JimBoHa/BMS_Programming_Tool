# Local occupancy default

A controller with an Occupancy Mode Determination module uses its **Default Occupancy** after its schedule, sensor, override and timed bypass release. For example, a controller with an Unoccupied default can still run Occupied during a scheduled workday. **Not Set** on a schedule input lets the module consider its other inputs. The schedule can issue either an Occupied or an Unoccupied command.

## Change a controller's fallback

1. Open the controller from its trunk scan or known address. In **Program**, retain a current native application backup.
2. Open **Schedules → Local occupancy default** and select **Find controller backups**. Select the backup and the desired default.
3. Select **Review change**. Check the controller, current default, effective mode, schedule, sensor, override and bypass timer. An already configured controller completes here with a readback.
4. Apply the reviewed default. Verification reads the live module, its separate effective output, the application file and its saved parameters. It also compares the schedule input's relinquish default and all 16 command slots.
5. If the response is interrupted, use **Read back controller setting**. An outstanding receipt can be reopened from the controller. A lost reply requires a readback before a new edit.

This workflow changes one retained setting on a supported native module. It supports switching between Occupied and Unoccupied. The original backup and change receipt remain available if the prior value is needed. For a subsequent edit, capture the current state and review the change again. A peer-controlled terminal with no local occupancy module requires inspection of its upstream sequence.

On slower networks the reader can request related properties together. It checks the controller identity, module inputs, effective output and schedule priorities in separate replies. Where the controller supports a large enough reply, one request reads the identity, type, size and modification time of all three configuration files. The reader compares this directory before and after retrieving the files. Controllers that report an unsupported multiple-property service can use individual reads. A mismatched identity, property, datatype or explicit property denial ends the review.

During a backup or saved-setting check, a missing file reply can be read again at the same byte offset. The retry budget grows with file size, up to twelve extra reads per file and four at any one offset. An ordinary file or grouped property request can wait up to 15 seconds for its reply. The reader checks the source and length and reads both saved-parameter files twice. This retry applies only to reads.

Some format 62 applications retain an earlier copy of an Analog Output's Restore Command Priority setting alongside the current copy. The occupancy review checks the owning output, the order of the two records, and the encoding of all 16 priorities in each copy. After the occupancy edit, verification compares both copies byte for byte with the original backup.

The same review preserves paired Analog Value descriptions on supported applications. It validates the native owner for class 526 or 527 and the text in both copies, including on controllers that also retain priority masks.

A running binary input can save its elapsed active time while an occupancy change is being verified. When the backup identifies one supported input, Review records its live counter. If that counter advances during Apply, verification checks the original and closing counter checksums, takes two more readings from the same input and compares every other saved byte. The receipt records all three readings and both saved values. A second changed setting, an input fault or a counter that cannot be reconciled leaves the change pending for readback.

On CVM03050 controllers running 10.0.0.2125 or 11.0.2.8, the factory application may carry an earlier Device instance. The occupancy workflow can establish the current assignment from the saved Device identifier, model, format versions and controller name. It checks the occupancy block and schedule connection against both copies, then reads the selected controller again before applying the reviewed default. The original backup supplies the byte comparison for verification.
