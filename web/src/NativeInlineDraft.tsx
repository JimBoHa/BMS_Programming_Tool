import { useEffect, useRef, useState } from "react";
import { api, download } from "./api";
import { randomUUID } from "./browserCrypto";
import { controllerKey } from "./workflow";
import { NativeFanWiring } from "./NativeFanWiring";
import {
  type FanArchive,
  matchesFanReview,
  validReheatSettings,
} from "./nativeParallelArchive";
import type { SnapshotRestoreArchive } from "./nativeSnapshotRestoreContract";

type Row = Record<string, any>;
const profile = "native-inline-local-program-draft/1";
const base = "/bacnet/controller/native-application/inline-sequence/draft";

const idMetrics = {
  distinct: "Distinct identifiers",
  additional_declarations: "Repeated declarations",
  records_without_typed_identifier: "Records without a typed identifier",
};
function validIdentifierCounts(counts: Row | undefined) {
  const integer = (n: unknown) => Number.isSafeInteger(n) && Number(n) >= 0;
  return (
    counts &&
    [counts.original, counts.proposed].every((image) =>
      Object.keys(idMetrics).every((key) => integer(image?.[key])),
    ) &&
    integer(counts.added) &&
    integer(counts.removed) &&
    counts.removed <= counts.original.distinct &&
    counts.added <= counts.proposed.distinct &&
    counts.original.distinct + counts.added - counts.removed ===
      counts.proposed.distinct
  );
}

export function NativeInlineDraft({
  source,
  sources,
  parallel,
  edgeSampling,
  completedSampling,
  guardedSampling,
  alternatingPulses,
  earlyTaperAvailable = false,
  lowGainAvailable = false,
  catalogue,
  identifierCounts = false,
  groupedLayout = "activities",
}: {
  source: SnapshotRestoreArchive;
  sources: Row[];
  parallel?: FanArchive;
  edgeSampling?: boolean;
  completedSampling?: boolean;
  guardedSampling?: boolean;
  alternatingPulses?: boolean;
  earlyTaperAvailable?: boolean;
  lowGainAvailable?: boolean;
  catalogue?: string;
  identifierCounts?: boolean;
  groupedLayout?: "activities" | "positioned-activities" | "ordered-activities";
}) {
  const candidates = sources.filter(
    (row) =>
      row.source_identity_matches &&
      row.identity &&
      ["model-name", "firmware-revision", "vendor-identifier"].every(
        (k) => row.identity[k] === source.identity[k],
      ),
  );
  const [donorId, setDonor] = useState(
    catalogue ? "built-in" : source.capture_id,
  );
  const [purpose, setPurpose] = useState("observe");
  const [checkFanOutput, setCheckFanOutput] = useState(false);
  const [valveResponse, setValveResponse] = useState("standard");
  const earlyTaper = valveResponse === "early";
  const lowGain = valveResponse === "low-gain";
  const [layout, setLayout] = useState<string>(groupedLayout);
  const [sampling, setSampling] = useState(
    parallel ? "alternating-pulses" : edgeSampling ? "clock-edge" : "paired",
  );
  const [first, setFirst] = useState("3000000");
  const [review, setReview] = useState<Row | null>(null);
  const [pendingSelection, setPendingSelection] = useState<string | null>(null);
  const pendingRef = useRef<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const epoch = useRef(0);
  const alive = useRef(true);
  const donor = candidates.find((x) => x.id === donorId);
  const builtIn = donorId === "built-in" && Boolean(catalogue);
  const canTaperEarly =
    earlyTaperAvailable &&
    builtIn &&
    layout === "ordered-activities" &&
    ["completed-second", "guarded-second", "alternating-pulses"].includes(
      sampling,
    );
  const current = useRef("");
  const selection = JSON.stringify([
    source.capture_id,
    source.snapshot_sha256,
    parallel?.binding_sha256,
    builtIn ? catalogue : null,
    donor?.id,
    donor?.evidence_sha256,
    controllerKey(source.target),
    purpose,
    layout,
    sampling,
    canTaperEarly,
    lowGainAvailable,
    valveResponse,
    checkFanOutput,
    guardedSampling,
    alternatingPulses,
    first,
    identifierCounts,
  ]);
  if (current.current !== selection) {
    current.current = selection;
    epoch.current++;
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      epoch.current++;
    };
  }, []);
  const working = pendingSelection === selection;
  const applicable = review?.selection === selection ? review : null;
  const valid =
    /^\d+$/.test(first) &&
    Number(first) >= 1 &&
    Number(first) <= 4194302 &&
    (builtIn || Boolean(donor)) &&
    (!earlyTaper || canTaperEarly) &&
    (!lowGain || (canTaperEarly && lowGainAvailable)) &&
    (sampling !== "guarded-second" ||
      Boolean(edgeSampling && guardedSampling)) &&
    (sampling !== "alternating-pulses" ||
      Boolean(edgeSampling && alternatingPulses));
  function reset(change: () => void) {
    epoch.current++;
    setReview(null);
    setError("");
    setMessage("");
    pendingRef.current = null;
    setPendingSelection(null);
    change();
  }
  async function run() {
    if (pendingRef.current === selection || !valid) return;
    const ticket = ++epoch.current;
    const active = () =>
      alive.current &&
      epoch.current === ticket &&
      current.current === selection;
    const request = {
      ...source.target,
      operation_id: randomUUID(),
      capture_id: source.capture_id,
      snapshot_sha256: source.snapshot_sha256,
      ...(builtIn
        ? { prototype_source: "built-in" }
        : {
            prototype_capture_id: donor!.id,
            prototype_sha256: donor!.evidence_sha256,
          }),
      first_instance: Number(first),
      purpose,
      layout,
      ...(parallel
        ? {
            parallel_fan: true,
            parallel_archive_sha256: parallel.binding_sha256,
            ...(checkFanOutput ? { check_fan_output: true } : {}),
          }
        : {}),
      ...(identifierCounts ? { include_identifier_counts: true } : {}),
      ...(sampling !== "paired" ? { sampling } : {}),
      ...(earlyTaper ? { early_taper: true } : {}),
      ...(lowGain ? { low_gain: true } : {}),
    };
    pendingRef.current = selection;
    setPendingSelection(selection);
    setError("");
    setMessage("");
    try {
      if (applicable) {
        const saved = await download(
          base + "/export",
          { ...request, review_sha256: applicable.review_sha256 },
          (parallel ? "parallel" : "inline") + "-reheat-" + purpose + ".moi",
          active,
        );
        if (active() && saved)
          setMessage("Saved the reviewed local program file.");
      } else {
        const r = await api(base + "/review", request);
        if (!active()) return;
        const response = r.compilation?.discharge_response;
        if (
          (parallel
            ? !matchesFanReview(
                source,
                parallel,
                r,
                purpose,
                Number(first),
                checkFanOutput,
              )
            : r.profile !== profile || r.parallel_fan === true) ||
          r.snapshot_sha256 !== source.snapshot_sha256 ||
          r.capture_id !== source.capture_id ||
          (builtIn
            ? r.primitive_catalogue !== catalogue ||
              r.prototype_capture_id !== undefined ||
              r.prototype_snapshot_sha256 !== undefined ||
              (parallel
                ? r.prototype_sha256 !== undefined
                : !/^[0-9a-f]{64}$/.test(r.prototype_sha256))
            : r.prototype_capture_id !== donor!.id ||
              r.prototype_snapshot_sha256 !== donor!.evidence_sha256 ||
              r.primitive_catalogue !== undefined) ||
          !r.target ||
          controllerKey(r.target) !== controllerKey(source.target) ||
          r.purpose !== purpose ||
          r.layout !== layout ||
          (r.sampling ?? "paired") !== sampling ||
          (earlyTaper || lowGain
            ? response?.profile !==
                (lowGain ? "low-gain/1" : "early-taper/1") ||
              response.throttle_band_f !== (lowGain ? 125 : 40) ||
              response.max_opening_per_tick_pct !== 0.125 ||
              response.reset_margin_f !== 5
            : response !== undefined) ||
          r.controller_queries !== false ||
          r.production_transfer_qualified !== false ||
          !/^[0-9a-f]{64}$/.test(r.review_sha256) ||
          !/^[0-9a-f]{64}$/.test(r.compilation?.candidate_sha256) ||
          !Number.isSafeInteger(r.compilation?.root_members) ||
          (identifierCounts && !validIdentifierCounts(r.identifier_counts)) ||
          (layout !== "flat" &&
            r.compilation?.activity_layout?.flattened_schedule_verified !==
              true)
        )
          throw new Error(
            "The returned draft does not match this archive and selection.",
          );
        setReview({ ...r, selection });
      }
    } catch (failure) {
      if (active()) setError(String(failure));
    } finally {
      if (active()) {
        pendingRef.current = null;
        setPendingSelection(null);
      }
    }
  }
  const details = applicable?.compilation;
  return (
    <details className="native-compiler-source native-reheat-copy">
      <summary>
        {parallel
          ? "Draft a parallel fan-powered reheat program"
          : "Draft an inline reheat program"}
      </summary>
      <p>
        Build a local copy from the selected backup. The draft averages airflow
        over about 30 seconds and starts with a 30 CFM minimum. It reduces the
        allowed heat as discharge approaches 125 °F and calls for zero heat at
        the limit.
      </p>
      {parallel ? (
        <NativeFanWiring archive={parallel} />
      ) : (
        <p>
          Inline reheat requires a valid airflow average at or above the
          minimum. Otherwise the proposed valve command is closed.
        </p>
      )}
      {!builtIn && !donor && (
        <p role="status">
          Select a verified logic block source captured from the same model and
          firmware.
        </p>
      )}
      <fieldset>
        <legend>Draft settings</legend>
        {edgeSampling && !parallel && (
          <label>
            Airflow sampling
            <select
              aria-label="Airflow sampling"
              value={sampling}
              onChange={(e) =>
                reset(() => {
                  setValveResponse("standard");
                  setSampling(e.target.value);
                })
              }
            >
              <option value="clock-edge">One sample per clock change</option>
              {completedSampling && (
                <option value="completed-second">
                  Last reading each second
                </option>
              )}
              {guardedSampling && (
                <option value="guarded-second">
                  Last reading, stall check
                </option>
              )}
              {alternatingPulses && (
                <option value="alternating-pulses">Alternating pulses</option>
              )}
              <option value="paired">Existing paired-clock drawing</option>
            </select>
            {sampling === "completed-second" && (
              <small>
                Uses the last airflow reading from each of the previous 30
                seconds. Verify the sampler on the controller before using it to
                control heat.
              </small>
            )}
            {sampling === "alternating-pulses" && (
              <span>
                Keeps the last airflow reading from each of the past 30 seconds.
                The two pulse timers can update in either order. A stalled clock
                or sensor fault restarts the wait for airflow.
              </span>
            )}
            {sampling === "guarded-second" && (
              <span>
                Averages the final reading from each of the last 30 seconds.
                Separate timers detect a clock that stalls for two seconds.
                Verify the drawing before enabling valve control.
              </span>
            )}
          </label>
        )}
        {!parallel && (
          <label>
            Logic block source
            <select
              aria-label="Logic block source"
              value={donorId}
              onChange={(e) =>
                reset(() => {
                  setValveResponse("standard");
                  setDonor(e.target.value);
                })
              }
            >
              {catalogue && (
                <option value="built-in">BMS Tool built-in blocks</option>
              )}
              {candidates.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.identity["object-name"]} ·{" "}
                  {new Date(c.captured_at).toLocaleString()}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Program purpose
          <select
            aria-label="Program purpose"
            value={purpose}
            onChange={(e) => reset(() => setPurpose(e.target.value))}
          >
            <option value="observe">Observe existing controls</option>
            <option value="control">Control the heating valve</option>
          </select>
        </label>
        {!parallel && (
          <label>
            Drawing layout
            <select
              aria-label="Drawing layout"
              value={layout}
              onChange={(e) =>
                reset(() => {
                  setValveResponse("standard");
                  setLayout(e.target.value);
                })
              }
            >
              <option value={groupedLayout}>Grouped Activities</option>
              {groupedLayout === "ordered-activities" && (
                <option value="positioned-activities">
                  Earlier grouped file order
                </option>
              )}
              {groupedLayout !== "activities" && (
                <option value="activities">
                  Grouped Activities (previous layout)
                </option>
              )}
              <option value="flat">Single root drawing</option>
            </select>
          </label>
        )}
        {canTaperEarly && (
          <label>
            Heating valve response
            <select
              aria-label="Heating valve response"
              value={valveResponse}
              onChange={(e) => reset(() => setValveResponse(e.target.value))}
            >
              <option value="standard">Standard</option>
              <option value="early">Early taper for slow coils</option>
              {lowGainAvailable && (
                <option value="low-gain">Low gain for high-output coils</option>
              )}
            </select>
            <span>
              {lowGain
                ? "Allow 0.8 percentage points of opening per °F below the limit. With a 125°F limit, the cap is 52% at 60°F and 8% at 115°F. Check warm-up capacity."
                : earlyTaper
                  ? "Limit heat over the last 40°F. Open by at most 0.125 percentage points per timer tick. Reopen 5°F below the limit after a trip."
                  : "Limit heat over the last 10°F. Open by at most 5 percentage points per timer tick. Reopen 2°F below the limit after a trip."}
            </span>
          </label>
        )}
        {parallel && (
          <label>
            Fan command check
            <select
              aria-label="Fan command check"
              aria-describedby="fan-command-check-hint"
              value={checkFanOutput ? "effective" : "request"}
              onChange={(e) =>
                reset(() => setCheckFanOutput(e.target.value === "effective"))
              }
            >
              <option value="request">Automatic request and current</option>
              <option value="effective">Also check the effective output</option>
            </select>
            <span id="fan-command-check-hint">
              {checkFanOutput
                ? "The automatic request, output after overrides and current switch must agree. If all three are off, heat also requires primary airflow. This draft still needs field verification."
                : "This checks the automatic request against the current switch. A higher-priority override can change the fan output without changing the request."}
            </span>
          </label>
        )}
        <label>
          First new object instance
          <input
            aria-label="First new object instance"
            type="number"
            min="1"
            max="4194302"
            step="1"
            value={first}
            onChange={(e) => reset(() => setFirst(e.target.value))}
          />
        </label>
      </fieldset>
      {parallel && (
        <p>
          Local copy only. This uses built-in blocks, ordered Activities and two
          alternating pulse timers. Review and save leave the controller
          unchanged.
        </p>
      )}
      {parallel && applicable?.effective_fan_output && (
        <p role="status">
          The local drawing reads the present value of{" "}
          {applicable.effective_fan_output.object} after overrides. Its fan
          output reader is {applicable.effective_fan_output.reader}. No field
          proof has been collected for this drawing.
        </p>
      )}
      {details && (
        <p role="status">
          {details.root_members} root blocks · {details.added_records} added
          records
          {details.activity_layout && (
            <>
              {" "}
              · {details.activity_layout.activities_added} Activities ·{" "}
              {details.activity_layout.signal_connections_traced} verified
              signal connections
            </>
          )}
          .{" "}
          {purpose === "observe"
            ? "The existing valve wiring is preserved."
            : "The draft connects the valve to the protected heat command."}
          {parallel &&
            purpose === "control" &&
            " The fan wiring stays in place."}
          {earlyTaper &&
            " Early taper selected. Verify discharge temperature under load."}
          {lowGain &&
            " Low gain selected. Check warm-up and peak temperature under load."}
        </p>
      )}
      {details && validReheatSettings(details.new_avs) && (
        <table className="native-fan-sources">
          <caption>
            Draft adjustments · Verify mapping separately in the supervisory
            system
          </caption>
          <thead>
            <tr>
              <th scope="col">Point</th>
              <th scope="col">BACnet object</th>
              <th scope="col">Default</th>
            </tr>
          </thead>
          <tbody>
            {[
              ["VLV-LOCKOUT-CFM", "CFM"],
              ["MAX-DA-T", "°F"],
            ].map(([k, unit]) => (
              <tr key={k}>
                <th scope="row">{k}</th>
                <td>{details.new_avs[k].object}</td>
                <td>
                  {details.new_avs[k].default} {unit}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {identifierCounts && applicable && (
        <details>
          <summary>Object identifiers in the program files</summary>
          <table aria-label="Program object identifier counts">
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col">Original</th>
                <th scope="col">Reviewed program</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(idMetrics).map(([key, label]) => (
                <tr key={key}>
                  <th scope="row">{label}</th>
                  <td>{applicable.identifier_counts.original[key]}</td>
                  <td>{applicable.identifier_counts.proposed[key]}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            The revision adds {applicable.identifier_counts.added} distinct
            identifiers and removes {applicable.identifier_counts.removed}.
            Running table usage and startup require a controller check.
          </p>
        </details>
      )}
      <button
        type="button"
        disabled={!valid || working}
        onClick={() => void run()}
      >
        {working
          ? "Working…"
          : applicable
            ? "Save reviewed program file"
            : "Review local program"}
      </button>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
