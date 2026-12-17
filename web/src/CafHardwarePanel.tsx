import { useEffect, useRef, useState } from "react";
import { Download, FileCheck2 } from "lucide-react";
import { api, apiBlobDocument, saveBlob } from "./api";
import { sha256Blob } from "./activityContracts";

type Binding = {
  ref: string;
  object: string;
  name: string;
  slot: number;
  device_type: string;
  movable: boolean;
  candidates?: number[];
};
type Inventory = {
  supported: boolean;
  source_sha256: string;
  model?: string;
  device?: string;
  inputs: Binding[];
  outputs?: Binding[];
  unassigned_slots: number[];
  errors: string[];
  boundary: string;
};

export function CafHardwarePanel({
  id,
  filename,
  disabled,
  onDirtyChange,
}: {
  id: string;
  filename: string;
  disabled: boolean;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [fanProof, setFanProof] = useState(false);
  const [source, setSource] = useState("");
  const [destination, setDestination] = useState("");
  const [plan, setPlan] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [exported, setExported] = useState("");
  const mounted = useRef(false),
    epoch = useRef(0),
    active = useRef(false);
  const points = [...(inventory?.inputs ?? []), ...(inventory?.outputs ?? [])];
  const hasOutputs = !!inventory?.outputs?.length;
  const selected = points.find((p) => p.ref === source);
  const sourceLabel = hasOutputs ? "CAF point to move" : "CAF input to move";
  const targetLabel = hasOutputs
    ? "CAF destination terminal"
    : "CAF destination universal input";
  const terminal = (p: Binding) =>
    p.candidates ? `OUT${p.slot} · ${p.device_type}` : p.device_type;
  const endpoint = `/caf/${id}/hardware${fanProof ? "/fan-proof" : ""}`;
  const signature = JSON.stringify([id, fanProof, source, destination]);
  const dirty =
    (fanProof ||
      (!!selected && !!destination && Number(destination) !== selected.slot)) &&
    signature !== exported;
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => {
    mounted.current = true;
    let current = true;
    api(`/caf/${id}/hardware`)
      .then((next) => {
        if (mounted.current && current) setInventory(next);
      })
      .catch((e) => {
        if (mounted.current && current) setError(String(e));
      });
    return () => {
      current = false;
      mounted.current = false;
      epoch.current++;
    };
  }, [id]);
  useEffect(() => {
    if (disabled) {
      epoch.current++;
      active.current = false;
      setBusy(false);
    }
  }, [disabled]);
  function edit(work: () => void) {
    epoch.current++;
    setPlan(null);
    setError("");
    setMessage("");
    work();
  }
  async function review() {
    if (
      (!fanProof && (!selected || !destination)) ||
      disabled ||
      active.current
    )
      return;
    active.current = true;
    setBusy(true);
    setError("");
    setMessage("");
    const generation = ++epoch.current;
    try {
      setPlan(null);
      const next = await api(
        `${endpoint}/preview`,
        fanProof
          ? { source_sha256: id }
          : {
              source_sha256: id,
              ref: source,
              old_slot: selected!.slot,
              destination_slot: Number(destination),
            },
      );
      if (next.source_sha256 !== id)
        throw new Error("Review belongs to a different archive.");
      if (mounted.current && epoch.current === generation) setPlan(next);
    } catch (e) {
      if (mounted.current && epoch.current === generation) setError(String(e));
    } finally {
      if (mounted.current && epoch.current === generation) {
        active.current = false;
        setBusy(false);
      }
    }
  }
  async function exportCaf() {
    if (!plan || disabled || active.current) return;
    active.current = true;
    setBusy(true);
    setError("");
    const generation = ++epoch.current,
      snapshot = signature;
    const current = () => mounted.current && epoch.current === generation;
    try {
      const { blob, headers } = await apiBlobDocument(
        `${endpoint}/export`,
        fanProof
          ? { source_sha256: id, review_sha256: plan.review_sha256 }
          : { ...plan.request, plan_sha256: plan.plan_sha256 },
      );
      if (!current()) return;
      const digest = headers.get("X-CAF-Output-SHA256");
      if (
        headers.get("X-CAF-Source-SHA256") !== id ||
        (fanProof
          ? digest !== plan.result_sha256
          : headers.get("X-CAF-Plan-SHA256") !== plan.plan_sha256) ||
        !digest ||
        (await sha256Blob(blob)) !== digest
      ) {
        throw new Error(
          "The CAF does not match this review. No copy was saved.",
        );
      }
      if (current()) {
        saveBlob(
          blob,
          `${filename.replace(/\.caf$/i, "")}-${fanProof ? "fan-proof" : "hardware"}.caf`,
        );
        setExported(snapshot);
        setMessage(
          "Downloaded a separate CAF. Reopen the copy to inspect it. The controller is unchanged.",
        );
      }
    } catch (e) {
      if (current()) setError(String(e));
    } finally {
      if (current()) {
        active.current = false;
        setBusy(false);
      }
    }
  }
  return (
    <section
      className="card"
      role="region"
      aria-label="Offline CAF hardware bindings"
    >
      <div className="card-header">
        <h3>
          <FileCheck2 size={17} />{" "}
          {hasOutputs
            ? "Offline CAF hardware and fan proof"
            : "Offline CAF terminal binding"}
        </h3>
      </div>
      <div className="card-body">
        {hasOutputs && inventory?.supported && (
          <label>
            CAF edit
            <select
              aria-label="CAF edit"
              disabled={disabled || busy}
              value={fanProof ? "fan-proof" : "move"}
              onChange={(e) =>
                edit(() => {
                  setFanProof(e.target.value === "fan-proof");
                  setSource("");
                  setDestination("");
                })
              }
            >
              <option value="move">Move a point to another terminal</option>
              <option value="fan-proof">
                Add fan proof to proportional reheat
              </option>
            </select>
          </label>
        )}
        {fanProof ? (
          <p>
            Allow heat only when the program requests the fan and the status
            input reads On. Otherwise send 0% heat. Use a parallel fan template
            with an existing relay, proof input and proportional valve where 0%
            means closed.
          </p>
        ) : (
          <p>
            Move a point to a compatible terminal on this controller. The saved
            CAF keeps the original signal configuration and logic connections.
          </p>
        )}
        <p className="help-text">
          Each edit creates a separate local file. Reopen the copy to make
          another change. Your connected controller stays unchanged.
        </p>
        {!inventory && !error && (
          <p role="status">Inspecting terminal assignments…</p>
        )}
        {inventory && !inventory.supported && (
          <p role="status">
            Terminal editing unavailable for this archive:{" "}
            {inventory.errors.join(" ")}
          </p>
        )}
        {inventory?.supported && (
          <>
            <p>
              {inventory.model} · {inventory.device} · Unused universal inputs ·{" "}
              {inventory.unassigned_slots.map((s) => `IN${s}`).join(", ") ||
                "None"}
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">
                      {hasOutputs ? "Existing point" : "Existing input"}
                    </th>
                    <th scope="col">Object / reference</th>
                    <th scope="col">Terminal</th>
                    <th scope="col">Edit scope</th>
                  </tr>
                </thead>
                <tbody>
                  {points.map((p) => (
                    <tr key={p.ref}>
                      <td>{p.name || p.object}</td>
                      <td>
                        {p.object}
                        <br />
                        <code>{p.ref}</code>
                      </td>
                      <td>{terminal(p)}</td>
                      <td>
                        {p.candidates
                          ? p.object.startsWith("analog")
                            ? "Proportional output"
                            : "Binary output"
                          : p.movable
                            ? "Local universal input"
                            : "Internal DPT — fixed"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!fanProof && (
              <div className="form-grid">
                <label>
                  {sourceLabel}
                  <select
                    aria-label={sourceLabel}
                    value={source}
                    disabled={disabled || busy}
                    onChange={(e) =>
                      edit(() => {
                        setSource(e.target.value);
                        setDestination("");
                      })
                    }
                  >
                    <option value="">
                      {hasOutputs
                        ? "Choose a local input or output"
                        : "Choose an existing local UI"}
                    </option>
                    {points
                      .filter((p) => p.movable)
                      .map((p) => (
                        <option key={p.ref} value={p.ref}>
                          {p.name || p.object} · {terminal(p)}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  {targetLabel}
                  <select
                    aria-label={targetLabel}
                    value={destination}
                    disabled={!selected || disabled || busy}
                    onChange={(e) => edit(() => setDestination(e.target.value))}
                  >
                    <option value="">Choose a terminal</option>
                    {selected &&
                      [
                        selected.slot,
                        ...(selected.candidates ?? inventory.unassigned_slots),
                      ]
                        .filter((s, i, a) => a.indexOf(s) === i)
                        .sort()
                        .map((slot) => (
                          <option key={slot} value={slot}>
                            {selected.candidates ? "OUT" : "IN"}
                            {slot}
                            {slot === selected.slot
                              ? " (current)"
                              : " (candidate unassigned)"}
                          </option>
                        ))}
                  </select>
                </label>
              </div>
            )}
            <button
              disabled={
                (!fanProof && (!selected || !destination)) || disabled || busy
              }
              onClick={review}
            >
              {fanProof ? "Review fan proof logic" : "Review CAF terminal edit"}
            </button>
            {plan && (
              <section
                aria-label={
                  fanProof ? "Fan proof review" : "CAF terminal edit review"
                }
              >
                <p>
                  <strong>
                    Offline edit review — native validation pending
                  </strong>
                </p>
                {fanProof && (
                  <>
                    <p>
                      Check these physical assignments before using this copy.
                    </p>
                    <ul>
                      <li>
                        Fan request ·{" "}
                        {plan.fan_request.name || plan.fan_request.object} ·{" "}
                        {terminal(plan.fan_request)}
                      </li>
                      <li>
                        Fan proof ·{" "}
                        {plan.fan_status.name || plan.fan_status.object} ·{" "}
                        {terminal(plan.fan_status)}
                      </li>
                      <li>
                        Heating valve ·{" "}
                        {plan.heating_output.name || plan.heating_output.object}{" "}
                        · {terminal(plan.heating_output)}
                      </li>
                    </ul>
                    <p>
                      Four new blocks route the existing heating demand through
                      both checks. This edit keeps the existing temperature
                      loop. A forced or failed status input can give false
                      proof.
                    </p>
                  </>
                )}
                {!fanProof && plan.changes.length > 0 && selected && (
                  <p>
                    {selected.name || selected.object} ·{" "}
                    {selected.candidates ? "OUT" : "IN"}
                    {selected.slot} → {selected.candidates ? "OUT" : "IN"}
                    {destination} · {plan.changes[1].value}
                  </p>
                )}
                <details>
                  <summary>Technical review</summary>
                  <pre>{JSON.stringify(plan, null, 2)}</pre>
                </details>
                <div className="button-row">
                  <button disabled={disabled || busy} onClick={exportCaf}>
                    <Download size={14} />{" "}
                    {fanProof
                      ? "Download fan-proof CAF"
                      : "Download terminal-edited CAF"}
                  </button>
                  <button
                    disabled={disabled || busy}
                    onClick={() =>
                      saveBlob(
                        new Blob([JSON.stringify(plan, null, 2)], {
                          type: "application/json",
                        }),
                        `${filename.replace(/\.caf$/i, "")}-${fanProof ? "fan-proof" : "hardware"}-review.json`,
                      )
                    }
                  >
                    {fanProof
                      ? "Download fan proof review JSON"
                      : "Download terminal review JSON"}
                  </button>
                </div>
              </section>
            )}
            {dirty && (
              <p className="help-text">
                {fanProof
                  ? "Current logic proposal has not been exported."
                  : "Current terminal proposal has not been exported."}
              </p>
            )}
          </>
        )}
        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
        {message && <p role="status">{message}</p>}
      </div>
    </section>
  );
}
