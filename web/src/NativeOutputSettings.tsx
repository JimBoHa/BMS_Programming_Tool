import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { SnapshotRestoreArchive } from "./nativeSnapshotRestoreContract";
import {
  readOutputReport,
  type Assignment,
  type OutputReport,
} from "./nativeOutputSettingsContract";
import "./native-output-settings.css";

const direction = {
  increasing: "Increasing",
  decreasing: "Decreasing",
  constant: "Constant",
  unknown: "Direction unknown",
};
const objectType = {
  analog: "AO",
  binary: "BO",
  "position-adjust": "AO",
  value: "AV",
};
const number = (v: number | null | undefined) =>
  v == null ? "Unspecified" : String(v);
function Settings({ a }: { a: Assignment }) {
  const slots = [a.slot_a, a.slot_b].filter((k) => k != null);
  return (
    <>
      {a.kind !== "value" && (
        <>
          <span>
            {a.terminal?.replaceAll(",", ", ") || "Terminal unspecified"}
            {slots.length > 0 && (
              <small>
                {" "}
                {slots.length === 1 ? "Slot" : "Slots"} {slots.join(", ")}
              </small>
            )}
          </span>
          {a.kind === "analog" && a.configured_direction && (
            <span>
              {number(a.minimum_output)} → {number(a.maximum_output)}
              <small>{direction[a.configured_direction]}</small>
            </span>
          )}
          {a.stroke_seconds != null && <span>Stroke {a.stroke_seconds} s</span>}
        </>
      )}
      {a.restore_bits !== null ? (
        <span>
          Restore bits{" "}
          <code>
            {a.restore_bits.slice(0, 8)}
            <wbr />
            {a.restore_bits.slice(8)}
          </code>
        </span>
      ) : a.kind === "value" ? (
        <span>No stored mask</span>
      ) : null}
    </>
  );
}

function Table({ result }: { result: OutputReport }) {
  const rows = [...result.outputs, ...result.analog_value_masks];
  const changed = rows.filter((r) => r.changed_fields.length > 0).length;
  if (!rows.length)
    return (
      <p role="status">
        This backup contains no supported output records or Analog Value restore
        masks.
      </p>
    );
  return (
    <>
      <p role="status">
        {rows.length} {rows.length === 1 ? "record" : "records"} · {changed}{" "}
        with saved differences. A decreasing range reduces the configured signal
        as the command rises.
      </p>
      <table>
        <caption>Output assignments and restore settings</caption>
        <thead>
          <tr>
            <th scope="col">Point</th>
            <th scope="col">Drawing</th>
            <th scope="col">With saved settings</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ drawing, saved, changed_fields }) => (
            <tr key={saved.object}>
              <th scope="row">
                {saved.name || "Unnamed"}
                <small title={saved.object}>
                  {objectType[saved.kind]} {saved.object.split(",")[1]}
                </small>
                {changed_fields.length > 0 && <strong>Changed</strong>}
              </th>
              <td>
                {drawing.name !== saved.name && (
                  <span>{drawing.name || "Unnamed"}</span>
                )}
                <Settings a={drawing} />
                {drawing.units !== saved.units && (
                  <span>Units code {number(drawing.units)}</span>
                )}
              </td>
              <td>
                <Settings a={saved} />
                {drawing.units !== saved.units && (
                  <span>Units code {number(saved.units)}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Use the saved range when reviewing the application. Check valve travel
        and wiring in the field. Restore bits describe stored settings. They do
        not show active commands.
      </p>
      {result.historical_box_flow_fields > 0 && (
        <p>
          Historical airflow test results are present. This comparison does not
          verify their preservation on transfer.
        </p>
      )}
    </>
  );
}

export function NativeOutputSettings({
  source,
}: {
  source: SnapshotRestoreArchive;
}) {
  const [result, setResult] = useState<OutputReport | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const ticket = useRef(0);
  useEffect(
    () => () => {
      ticket.current++;
    },
    [],
  );
  async function load() {
    const request = ++ticket.current;
    setPending(true);
    setError("");
    setResult(null);
    try {
      const data = await api(
        "/bacnet/controller/native-application/inspection/output-settings",
        {
          capture_id: source.capture_id,
          snapshot_sha256: source.snapshot_sha256,
        },
      );
      if (ticket.current === request) setResult(readOutputReport(source, data));
    } catch (e) {
      if (ticket.current === request) setError(String(e));
    } finally {
      if (ticket.current === request) setPending(false);
    }
  }
  return (
    <details
      className="native-output-settings"
      onToggle={(event) => {
        if (event.currentTarget.open) void load();
        else {
          ticket.current++;
          setPending(false);
          setResult(null);
          setError("");
        }
      }}
    >
      <summary>Compare saved output settings</summary>
      <p>
        Local backup · {source.target.device} · {source.capture_id.slice(0, 8)}.
        No live readings or controller changes.
      </p>
      {pending && (
        <p role="status">Reading the drawing and saved parameters…</p>
      )}
      {error && (
        <>
          <p role="alert">{error}</p>
          <button type="button" onClick={() => void load()}>
            Retry comparison
          </button>
        </>
      )}
      {result && <Table result={result} />}
    </details>
  );
}
