import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import "./caf-activity-pass.css";

type Port = {
  ref: string;
  name: string;
  kind: "Float" | "Boolean";
  port?: number;
  stored?: number | boolean;
};
type Profile = {
  source_sha256: string;
  diagram: string;
  inputs: Port[];
  outputs: Port[];
  memory: Port[];
};
type Value = { value: boolean | number; reliable: boolean };
type Pass = {
  outputs: Record<string, Value>;
  next_memory: Record<string, Value>;
};
type Typed = Record<string, { text: string; reliable: boolean }>;

function matchesPorts(values: unknown, ports: Port[]) {
  if (!values || typeof values !== "object" || Array.isArray(values))
    return false;
  const records = values as Record<string, Partial<Value> | undefined>;
  return (
    Object.keys(records).length === ports.length &&
    ports.every(({ ref, kind }) => {
      const v = records[ref];
      return (
        v &&
        typeof v.reliable === "boolean" &&
        (kind === "Boolean"
          ? typeof v.value === "boolean"
          : typeof v.value === "number" && Number.isFinite(v.value))
      );
    })
  );
}

export function CafActivityPass({
  archive,
  diagram,
}: {
  archive: string;
  diagram: string;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [values, setValues] = useState<Typed>({});
  const [result, setResult] = useState<Pass | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const active = useRef(0);
  useEffect(
    () => () => {
      active.current++;
    },
    [],
  );
  async function load() {
    const n = ++active.current;
    setBusy(true);
    setError("");
    try {
      const p: Profile = await api(
        "/caf/" +
          archive +
          "/activity-pass?diagram=" +
          encodeURIComponent(diagram),
      );
      if (active.current !== n) return;
      if (p.source_sha256 !== archive || p.diagram !== diagram)
        throw new Error("The activity selection changed.");
      setProfile(p);
      setValues(
        Object.fromEntries(
          [...p.inputs, ...p.memory].map((r) => [
            r.ref,
            {
              text: r.stored === undefined ? "" : String(r.stored),
              reliable: true,
            },
          ]),
        ),
      );
    } catch (e) {
      if (active.current === n)
        setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (active.current === n) setBusy(false);
    }
  }
  function change(key: string, text: string, reliable: boolean) {
    active.current++;
    setResult(null);
    setError("");
    setBusy(false);
    setValues((v) => ({ ...v, [key]: { text, reliable } }));
  }
  async function run() {
    if (!profile || busy) return;
    const n = ++active.current;
    setBusy(true);
    setResult(null);
    setError("");
    try {
      function group(items: Port[]) {
        return Object.fromEntries(
          items.map((p) => {
            const v = values[p.ref];
            if (
              !v ||
              !v.text.trim() ||
              (p.kind === "Float"
                ? !Number.isFinite(Number(v.text))
                : !["true", "false"].includes(v.text))
            )
              throw new Error("Enter a value for " + (p.name || p.ref) + ".");
            return [
              p.ref,
              {
                value: p.kind === "Float" ? Number(v.text) : v.text === "true",
                reliable: v.reliable,
              },
            ];
          }),
        );
      }
      const r = await api("/caf/" + archive + "/activity-pass", {
        source_sha256: archive,
        diagram,
        inputs: group(profile.inputs),
        memory: group(profile.memory),
      });
      if (n !== active.current) return;
      if (
        r.source_sha256 !== archive ||
        r.diagram !== diagram ||
        r.native_runtime_executed !== false ||
        r.field_writes !== false ||
        !matchesPorts(r.outputs, profile.outputs) ||
        !matchesPorts(r.next_memory, profile.memory)
      )
        throw new Error("Activity result differs from the selected file.");
      setResult(r);
    } catch (e) {
      if (active.current === n)
        setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (active.current === n) setBusy(false);
    }
  }
  function input(p: Port) {
    const v = values[p.ref];
    return (
      <div className="activity-pass-row" key={p.ref}>
        <label>
          <span>
            {p.name || p.ref}
            {p.port !== undefined && <small> · {p.port}</small>}
          </span>
          {p.kind === "Boolean" ? (
            <select
              value={v.text}
              onChange={(e) => change(p.ref, e.target.value, v.reliable)}
            >
              <option value="">Choose a value</option>
              <option value="true">True</option>
              <option value="false">False</option>
            </select>
          ) : (
            <input
              type="number"
              step="any"
              value={v.text}
              onChange={(e) => change(p.ref, e.target.value, v.reliable)}
            />
          )}
        </label>
        <label>
          <input
            type="checkbox"
            aria-label={"Reliable " + (p.name || p.ref)}
            checked={v.reliable}
            onChange={(e) => change(p.ref, v.text, e.target.checked)}
          />{" "}
          Reliable
        </label>
      </div>
    );
  }
  return (
    <details
      className="caf-activity-pass"
      onToggle={(e) => {
        if (e.currentTarget.open && !profile && !busy) void load();
        else if (!e.currentTarget.open) {
          active.current++;
          setBusy(false);
        }
      }}
    >
      <summary>Test this activity with local values</summary>
      <p>
        One pass uses the saved block order and wiring. Enter the inputs and the
        memory from the previous pass.
      </p>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">Checking the activity…</p>}
      {profile && (
        <>
          <fieldset>
            <legend>Activity inputs</legend>
            {profile.inputs.map(input)}
          </fieldset>
          {profile.memory.length > 0 && (
            <fieldset>
              <legend>Previous memory</legend>
              {profile.memory.map(input)}
            </fieldset>
          )}
          <button disabled={busy} onClick={run}>
            Evaluate one pass
          </button>
          {result && (
            <section aria-label="Offline activity result">
              <h4>Calculated outputs</h4>
              <dl>
                {profile.outputs.map((p) => (
                  <div key={p.ref}>
                    <dt>
                      {p.name || p.ref} · {p.port}
                    </dt>
                    <dd>
                      {String(result.outputs[p.ref].value)} ·{" "}
                      {result.outputs[p.ref].reliable
                        ? "Reliable"
                        : "Unreliable"}
                    </dd>
                  </div>
                ))}
              </dl>
              {profile.memory.length > 0 && (
                <button
                  onClick={() => {
                    setValues((v) => ({
                      ...v,
                      ...Object.fromEntries(
                        Object.entries(result.next_memory).map(([k, s]) => [
                          k,
                          { text: String(s.value), reliable: s.reliable },
                        ]),
                      ),
                    }));
                    setResult(null);
                  }}
                >
                  Use result as previous memory
                </button>
              )}
            </section>
          )}
        </>
      )}
    </details>
  );
}
