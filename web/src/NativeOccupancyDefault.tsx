import { useEffect, useRef, useState } from "react";
import { api, apiKeepalive } from "./api";
import { randomUUID } from "./browserCrypto";
import type { ControllerContext } from "./workflow";
import "./native-occupancy-default.css";

const base = "/bacnet/controller/native-application";
const endpoint = base + "/occupancy-default";
type Capture = {
  capture_id: string;
  snapshot_sha256: string;
  captured_at: string;
};
type States = {
  default: string;
  effective: string;
  schedule: string;
  sensor: string;
  override: string;
  bypass_timer: boolean;
};
type Review = {
  token?: string;
  review_sha256?: string;
  desired: string;
  receipt_id: string;
  status: string;
  states: States;
  identity: { device: string };
  capture_id: string;
};

export function NativeOccupancyDefault({
  controller,
}: {
  controller: ControllerContext;
}) {
  const { address, device, router, dnet } = controller;
  const target = {
    address,
    device,
    router: router ?? null,
    dnet: dnet ?? null,
  };
  const [captures, setCaptures] = useState<Capture[]>([]);
  const [selection, setSelection] = useState("");
  const [desired, setDesired] = useState("Unoccupied");
  const [review, setReview] = useState<Review | null>(null);
  const [readback, setReadback] = useState<States | null>(null);
  const [receipt, setReceipt] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(true);
  const plan = useRef("");
  const running = useRef(false);
  function discard() {
    if (plan.current) {
      void apiKeepalive(base + "/cancel", { operation_id: plan.current }).catch(
        () => {},
      );
      plan.current = "";
    }
    setReview(null);
  }
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      if (plan.current)
        void apiKeepalive(base + "/cancel", {
          operation_id: plan.current,
        }).catch(() => {});
    };
  }, []);
  async function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (error) {
      if (active.current)
        setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      running.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function load() {
    discard();
    setReadback(null);
    const result = await api(endpoint + "/captures", target);
    if (!active.current) return;
    const pending = result.receipts.find(
      (r: { pending: boolean }) => r.pending,
    );
    setReceipt(pending?.id ?? "");
    setCaptures(result.captures);
    setSelection(result.captures[0]?.capture_id ?? "");
    if (pending)
      setMessage("A previous change is awaiting controller readback.");
    else if (!result.captures.length)
      setMessage(
        "Capture this controller’s native application in Program, then refresh backups here.",
      );
  }
  async function prepare() {
    discard();
    setReadback(null);
    const capture = captures.find((row) => row.capture_id === selection);
    if (!capture) return;
    const id = randomUUID();
    const result: Review = await api(endpoint + "/review", {
      ...target,
      operation_id: id,
      capture_id: capture.capture_id,
      snapshot_sha256: capture.snapshot_sha256,
      desired,
    });
    if (!active.current) {
      if (result.token)
        await apiKeepalive(base + "/cancel", { operation_id: id });
      return;
    }
    if (
      result.identity.device !== device ||
      result.desired !== desired ||
      result.capture_id !== capture.capture_id
    )
      throw new Error(
        "The review does not match the selected controller and backup.",
      );
    if (result.token) plan.current = id;
    setReview(result);
    setMessage(
      result.status === "already_configured"
        ? "The controller’s saved and live settings already match."
        : "Review the current inputs and the requested local default.",
    );
  }
  function showResult(result: any, id: string) {
    if (!active.current) return;
    if (
      result.intent?.id !== id ||
      result.intent?.identity?.device !== device ||
      result.intent?.target?.address !== address ||
      (result.intent?.target?.router ?? null) !== target.router ||
      (result.intent?.target?.dnet ?? null) !== target.dnet ||
      result.intent?.change_kind !== "occupancy-default"
    )
      throw new Error(
        "The receipt belongs to a different controller or operation.",
      );
    const status = result.latest_readback ?? result.result;
    setReadback(status?.states ?? null);
    setReceipt(result.pending ? id : "");
    setMessage(
      status?.status === "verified"
        ? "Saved in the controller and independently read back."
        : status?.status === "rejected"
          ? "Controller rejected the change. " + (status.reason ?? "")
          : status?.status === "original_observed"
            ? "The original setting still reads back. This receipt is open."
            : "The outcome needs a readback. " + (status?.reason ?? ""),
    );
  }
  async function apply() {
    if (!review?.token || !plan.current) return;
    const id = plan.current;
    plan.current = "";
    setReceipt(review.receipt_id);
    setReview(null);
    const result = await api(endpoint + "/apply", {
      ...target,
      operation_id: id,
      token: review.token,
      review_sha256: review.review_sha256,
      confirm: true,
    });
    showResult(result, review.receipt_id);
  }
  const states = readback ?? review?.states;
  return (
    <details className="native-occupancy-default">
      <summary>Local occupancy default</summary>
      <p>
        Set the mode {controller.name} uses when the schedule, sensor, override
        and timed bypass have released.
      </p>
      <button disabled={busy} onClick={() => void run(load)}>
        Find controller backups
      </button>
      {!!captures.length && !receipt && (
        <fieldset disabled={busy}>
          <label>
            Controller backup{" "}
            <select
              value={selection}
              onChange={(e) => {
                discard();
                setSelection(e.target.value);
                setReadback(null);
              }}
            >
              {captures.map((row) => (
                <option key={row.capture_id} value={row.capture_id}>
                  {new Date(row.captured_at).toLocaleString()}
                </option>
              ))}
            </select>
          </label>
          <label>
            Local default{" "}
            <select
              value={desired}
              onChange={(e) => {
                discard();
                setDesired(e.target.value);
                setReadback(null);
              }}
            >
              <option>Unoccupied</option>
              <option>Occupied</option>
            </select>
          </label>
          {!review?.token && (
            <button onClick={() => void run(prepare)}>Review change</button>
          )}
        </fieldset>
      )}
      {states && (
        <dl>
          <dt>Default stored in controller</dt>
          <dd>{states.default}</dd>
          <dt>Effective occupancy</dt>
          <dd>{states.effective}</dd>
          <dt>Schedule input</dt>
          <dd>{states.schedule}</dd>
          <dt>Occupancy sensor</dt>
          <dd>{states.sensor}</dd>
          <dt>Occupancy override</dt>
          <dd>{states.override}</dd>
          <dt>Bypass timer</dt>
          <dd>{states.bypass_timer ? "Active" : "Inactive"}</dd>
        </dl>
      )}
      {review?.token && (
        <button disabled={busy} onClick={() => void run(apply)}>
          Apply {review.desired} default to {controller.name}
        </button>
      )}
      {receipt && (
        <button
          disabled={busy}
          onClick={() =>
            void run(async () =>
              showResult(
                await api(endpoint + "/verify", {
                  ...target,
                  operation_id: randomUUID(),
                  receipt_id: receipt,
                }),
                receipt,
              ),
            )
          }
        >
          Read back controller setting
        </button>
      )}
      <p role="status">
        {busy ? "Checking the selected controller…" : message}
      </p>
    </details>
  );
}
