# Local occupancy default

A controller with an Occupancy Mode Determination module uses its **Default Occupancy** after its schedule, sensor, override and timed bypass release. For example, a controller with an Unoccupied default can still run Occupied during a scheduled workday. **Not Set** on a schedule input lets the module consider its other inputs. The schedule can issue either an Occupied or an Unoccupied command.

## Change a controller's fallback

1. Open the controller from its trunk scan or known address. In **Program**, retain a current native application backup.
2. Open **Schedules → Local occupancy default** and select **Find controller backups**. Select the backup and the desired default.
3. Select **Review change**. Check the controller, current default, effective mode, schedule, sensor, override and bypass timer. An already configured controller completes here with a readback.
4. Apply the reviewed default. Verification reads the live module, its separate effective output, the application file and its saved parameters. It also compares the schedule input's relinquish default and all 16 command slots.
5. If the response is interrupted, use **Read back controller setting**. An outstanding receipt can be reopened from the controller. A lost reply requires a readback before a new edit.

This workflow changes one retained setting on a supported native module. It supports switching between Occupied and Unoccupied. The original backup and change receipt remain available if the prior value is needed. For a subsequent edit, capture the current state and review the change again. A peer-controlled terminal with no local occupancy module requires inspection of its upstream sequence.
