import { useEffect, useRef, useState } from "react";
import { api } from "./api";

type Target = {
  address: string;
  device: string;
  router: string | null;
  dnet: number | null;
};
type Reading = {
  target: Target & { object_id: string };
  identity: { name: string; point_name: string };
  states: string[];
  default: number;
  value: number;
  commands: (number | null)[];
};
type Receipt = {
  id: string;
  status: string;
  before: Reading;
  after?: Reading;
  requested: number;
  error?: string;
  error_is_historical?: boolean;
};
type Choice = { object: string; name: string };
const base = "/bacnet/point-default/";
const labels: Record<string, string> = {
  reviewed: "Ready to apply",
  verified: "Default verified",
  "requested-value-observed-priorities-changed":
    "Requested default observed with changed command slots",
  "requested-value-observed":
    "Requested default observed after an uncertain write",
  "original-value-observed":
    "Original default observed after an uncertain write",
  rejected: "Controller rejected the change",
  uncertain: "Readback needs review",
  dispatching: "Change in progress",
  stale: "Review expired after a field change",
  expired: "Review expired",
};

export function PointFallbackEditor({
  target,
  choices,
}: {
  target: Target;
  choices: Choice[];
}) {
  const [objectId, setObjectId] = useState(choices[0]?.object || "");
  const [reading, setReading] = useState<{
    reading: Reading;
    snapshot: string;
  } | null>(null);
  const [state, setState] = useState("");
  const [change, setChange] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = useRef(0);
  const locked = useRef(false);
  useEffect(
    () => () => {
      current.current++;
    },
    [],
  );
  const selected = { ...target, object_id: objectId };
  const unresolved =
    change?.status === "uncertain" || change?.status === "dispatching";
  async function run(
    action: "read" | "review" | "apply" | "verify" | "history",
  ) {
    if (locked.current) return;
    locked.current = true;
    const epoch = ++current.current;
    setBusy(true);
    setError("");
    try {
      if (action === "read") {
        setChange(null);
        setReading(null);
        setState("");
        const data = await api(base + action, selected);
        if (epoch === current.current) setReading(data);
      } else if (action === "history") {
        const saved: Receipt[] = await api(base + action, selected);
        if (epoch === current.current) {
          setChange(
            saved.find((r) =>
              ["dispatching", "uncertain"].includes(r.status),
            ) ||
              saved[0] ||
              null,
          );
          setReading(null);
          setState("");
          if (!saved.length)
            setError("No previous fallback changes for this point.");
        }
      } else {
        const payload =
          action === "review"
            ? {
                ...selected,
                expected_snapshot: reading?.snapshot,
                state: Number(state),
              }
            : { ...selected, receipt_id: change?.id };
        const data = await api(base + action, payload);
        if (epoch === current.current) {
          setChange(data);
          if (action !== "review") {
            setReading(null);
            setState("");
          }
        }
      }
    } catch (e) {
      if (epoch === current.current) {
        setError(e instanceof Error ? e.message : String(e));
        if (action === "apply") {
          setChange((old) => (old ? { ...old, status: "uncertain" } : null));
          setReading(null);
        } else if (action === "review") {
          setReading(null);
          setChange(null);
        }
      }
    } finally {
      if (epoch === current.current) {
        setBusy(false);
        locked.current = false;
      }
    }
  }
  const observation = reading?.reading || change?.after || change?.before;
  const activeCommands = observation?.commands.flatMap((value, index) =>
    value == null ? [] : [`P${index + 1} ${observation.states[value - 1]}`],
  );
  return (
    <details className="nested" aria-label="Multistate fallback setting">
      <summary>Change a multistate fallback</summary>
      <p>
        The controller uses this default when all 16 command slots are clear.
        The edit writes the standard BACnet relinquish default.
      </p>
      <label>
        Point
        <select
          value={objectId}
          disabled={busy}
          onChange={(e) => {
            current.current++;
            setObjectId(e.target.value);
            setReading(null);
            setState("");
            setChange(null);
            setError("");
          }}
        >
          {choices.map((v) => (
            <option key={v.object} value={v.object}>
              {v.name} · {v.object}
            </option>
          ))}
        </select>
      </label>
      <div className="actions">
        <button
          disabled={busy || !!unresolved}
          onClick={() => void run("read")}
        >
          Read current fallback
        </button>
        <button disabled={busy} onClick={() => void run("history")}>
          Open last change
        </button>
      </div>
      {observation && (
        <p>
          {observation.identity.name} · {observation.identity.point_name}.
          Default {observation.states[observation.default - 1]}. Field input{" "}
          {observation.states[observation.value - 1]}.
        </p>
      )}
      {activeCommands && (
        <p>
          {activeCommands.length
            ? "Active commands " + activeCommands.join(", ")
            : "All 16 command slots are clear."}
        </p>
      )}
      {reading && change?.status !== "reviewed" && (
        <>
          <label>
            New fallback
            <select
              value={state}
              disabled={busy}
              onChange={(e) => setState(e.target.value)}
            >
              <option value="">Select a controller state</option>
              {reading.reading.states.map((v, i) => (
                <option
                  key={i}
                  value={String(i + 1)}
                  disabled={i + 1 === reading.reading.default}
                >
                  {v}
                </option>
              ))}
            </select>
          </label>
          <button disabled={busy || !state} onClick={() => void run("review")}>
            Review fallback change
          </button>
        </>
      )}
      {change && (
        <div aria-live="polite">
          <p>
            <strong>{labels[change.status] || change.status}</strong> ·{" "}
            {change.before.states[change.before.default - 1]} →{" "}
            {change.before.states[change.requested - 1]}
          </p>
          {change.status === "reviewed" && (
            <button disabled={busy} onClick={() => void run("apply")}>
              Apply fallback to controller
            </button>
          )}
          {unresolved && (
            <button disabled={busy} onClick={() => void run("verify")}>
              Verify existing change
            </button>
          )}
          {change.after && (
            <p>
              Readback default {change.after.states[change.after.default - 1]}.
              Field input {change.after.states[change.after.value - 1]}.
            </p>
          )}
          {change.status === "verified" && (
            <p>
              Controller readback and command slots verified. Restart
              persistence requires a saved configuration check.
            </p>
          )}
          {change.error &&
            (change.error_is_historical ? (
              <details>
                <summary>Earlier attempt</summary>
                <p>{change.error}</p>
              </details>
            ) : (
              <p>{change.error}</p>
            ))}
        </div>
      )}
      {busy && <p role="status">Checking the selected controller…</p>}
      {error && <p role="status">{error}</p>}
    </details>
  );
}
