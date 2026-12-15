import { fanLabel, type FanArchive } from "./nativeParallelArchive";

export function NativeFanWiring({ archive }: { archive: FanArchive }) {
  const points = [
    ["fan_command", "Fan output"],
    ["fan_status", "Current switch"],
    ["duct", "Duct probe"],
    ["valve", "Heating valve"],
  ];
  return (
    <>
      <h3>{fanLabel(archive)} · Saved wiring</h3>
      <p>
        When the fan is commanded on, the current switch must confirm it is
        running. A mismatch blocks heat even with primary airflow. When both
        signals are off, the primary airflow must meet the minimum.
      </p>
      {archive.fan_mode === "variable-speed" && (
        <p>
          Check the current request, the preceding request used by the drive,
          the speed output and the current switch together.
        </p>
      )}
      {archive.fan_mode === "zone-state" && (
        <p>
          The existing zone selection makes the final fan decision. The new
          interlock uses that decision and the local switch.
        </p>
      )}
      {archive.fan_mode === "follower" && (
        <p>
          The draft preserves four saved links to master device{" "}
          {archive.master_instance}. Verify the actual device and confirm the
          readings are current before field use.
        </p>
      )}
      <table className="native-fan-sources">
        <caption>Saved fan and heating assignments</caption>
        <thead>
          <tr>
            <th scope="col">Signal</th>
            <th scope="col">BACnet point</th>
            <th scope="col">Terminal</th>
          </tr>
        </thead>
        <tbody>
          {points.map(([key, title]) => {
            const p = archive.points[key];
            return (
              <tr key={key}>
                <th scope="row">{title}</th>
                <td>
                  <strong>{p.name}</strong>
                  <br />
                  {p.object}
                </td>
                <td>{p.terminal}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {archive.fan_mode === "follower" && (
        <details>
          <summary>Saved master references</summary>
          <table className="native-fan-sources">
            <thead>
              <tr>
                <th scope="col">Input</th>
                <th scope="col">Master source</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(archive.master_bindings).map(([k, b]) => (
                <tr key={k}>
                  <th scope="row">{k}</th>
                  <td>{b.source_object}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      <p>
        Confirm fan start and stop at the current switch in the field. The saved
        program cannot establish that the fan runs.
      </p>
    </>
  );
}
