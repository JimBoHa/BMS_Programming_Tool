import { connectionSame as same } from "./nativeConnectionContract";
import {
  restoreHash,
  type SnapshotRestoreArchive,
} from "./nativeSnapshotRestoreContract";

type Data = Record<string, any>;

const paths = {
  relay: ["native-parallel-reheat-draft/1", "Relay fan"],
  "variable-speed": [
    "native-variable-speed-reheat-draft/1",
    "Variable-speed fan",
  ],
  "zone-state": ["native-zone-state-reheat-draft/1", "Zone-state fan"],
  follower: ["native-follower-reheat-draft/1", "Follower with local fan proof"],
} as const;

export type FanArchive = {
  binding_sha256: string;
  draft_profile: string;
  fan_mode: keyof typeof paths;
  points: Record<string, { name: string; object: string; terminal: string }>;
  master_instance: number | null;
  master_bindings: Record<
    string,
    {
      source_device: string;
      source_object: string;
      local_input: string;
      port: number;
    }
  >;
  inputs_sha256: Data;
  effective_sha256: string;
  primitive_catalogue: string;
};

export function fanLabel(source: FanArchive) {
  return paths[source.fan_mode][1];
}

const matches = (target: unknown, type: string) => {
  if (typeof target !== "string") return false;
  const [actual, value, ...rest] = target.split(",");
  return (
    !rest.length &&
    actual === type &&
    /^(0|[1-9]\d{0,6})$/.test(value) &&
    Number(value) <= 4194302
  );
};

function savedMaster(a: Data, source: SnapshotRestoreArchive) {
  if (
    !a.master_bindings ||
    Array.isArray(a.master_bindings) ||
    typeof a.master_bindings !== "object"
  )
    return false;
  const keys = Object.keys(a.master_bindings);
  if (a.fan_mode !== "follower")
    return a.master_instance === null && keys.length === 0;
  const device = "device," + a.master_instance;
  if (
    !Number.isSafeInteger(a.master_instance) ||
    !matches(device, "device") ||
    source.target.device === device ||
    keys.length !== 4
  )
    return false;
  const entries = [
    ["MSTRFAN-C", "binary-output", "multi-state-value"],
    ["MSTRHTG-O", "analog-output", "analog-value"],
    ["MSTRFLOW-S", "multi-state-value", "multi-state-value"],
    ["MSTRFLOW-PERCENT", "analog-value", "analog-value"],
  ];
  return (
    entries.every(([key, type, local]) => {
      const ref = a.master_bindings[key];
      return (
        ref?.source_device === device &&
        matches(ref.source_object, type) &&
        matches(ref.local_input, local) &&
        Number.isSafeInteger(ref.port) &&
        ref.port >= 7000 &&
        ref.port < 8000
      );
    }) &&
    new Set(keys.map((k) => a.master_bindings[k].port)).size === 4 &&
    new Set(keys.map((k) => a.master_bindings[k].local_input)).size === 4
  );
}

export function matchesFanSource(
  source: SnapshotRestoreArchive,
  a: Data,
): a is FanArchive {
  if (
    source.source_identity_matches !== true ||
    !a ||
    a.available !== true ||
    a.profile !== "native-parallel-archive/1" ||
    !Object.hasOwn(paths, a.fan_mode) ||
    paths[a.fan_mode as keyof typeof paths][0] !== a.draft_profile ||
    !same(a.target, source.target) ||
    a.capture_id !== source.capture_id ||
    a.snapshot_sha256 !== source.snapshot_sha256 ||
    a.primitive_catalogue !== "inline-primitives-62/1" ||
    a.production_transfer_qualified !== false ||
    a.controller_queries !== false ||
    a.physical_proof_verified !== false ||
    !restoreHash(a.binding_sha256) ||
    !restoreHash(a.effective_sha256) ||
    !["3", "11", "12"].every(
      (key) =>
        a.inputs_sha256?.[key] ===
        source.files[key as keyof typeof source.files].sha256,
    ) ||
    !savedMaster(a, source)
  )
    return false;
  const speed = a.fan_mode === "variable-speed";
  const names = [
    [
      "fan_command",
      speed ? "SF-O" : "SF-C",
      speed ? "analog-output" : "binary-output",
    ],
    ["fan_status", "SF-S", "binary-input"],
    ["duct", "DA-T", "analog-input"],
    ["valve", "HTG-O", "analog-output"],
  ];
  return (
    names.every(([k, name, type]) => {
      const point = a.points?.[k];
      return (
        point?.name === name &&
        matches(point.object, type) &&
        typeof point.terminal === "string" &&
        point.terminal.trim().length > 0
      );
    }) &&
    new Set(names.map(([k]) => a.points[k].object)).size === 4 &&
    new Set(names.map(([k]) => a.points[k].terminal)).size === 4
  );
}

export function validReheatSettings(settings: Data | undefined) {
  const low = settings?.["VLV-LOCKOUT-CFM"],
    high = settings?.["MAX-DA-T"];
  return (
    low?.units === 84 &&
    low.default === 30 &&
    high?.units === 64 &&
    high.default === 125 &&
    matches(low.object, "analog-value") &&
    matches(high.object, "analog-value") &&
    low.object !== high.object
  );
}

function matchesFanOutput(
  archive: FanArchive,
  report: Data,
  first: number,
  enabled: boolean,
) {
  const output = report.effective_fan_output;
  const drawing = report.compilation;
  const reader = drawing?.runtime?.fan_output_reader;
  if (!enabled) return output === undefined && reader === undefined;
  if (typeof reader !== "string" || !/^556,[1-9][0-9]{0,6}$/.test(reader))
    return false;
  const instance = Number(reader.slice(4));
  return (
    instance > first &&
    instance <= 4194302 &&
    Array.isArray(drawing.added_objects) &&
    drawing.added_objects.filter((id: unknown) => id === reader).length === 1 &&
    output?.reader === reader &&
    output.object === archive.points.fan_command.object &&
    output.property === 85 &&
    output.field_verified === false
  );
}

export function matchesFanReview(
  source: SnapshotRestoreArchive,
  expected: FanArchive,
  report: Data,
  purpose: string,
  first: number,
  checkFanOutput = false,
) {
  const drawing = report.compilation;
  const delta = report.comparison;
  const observe = purpose === "observe";
  return (
    matchesFanOutput(expected, report, first, checkFanOutput) &&
    report.profile === expected.draft_profile &&
    report.parallel_fan === true &&
    report.physical_proof_verified === false &&
    same(report.identity, source.identity) &&
    same(report.parallel_archive, expected) &&
    same(report.inputs_sha256, expected.inputs_sha256) &&
    same(report.master_bindings ?? {}, expected.master_bindings) &&
    (expected.fan_mode !== "follower" ||
      (report.master_identity_verified === false &&
        report.communication_freshness_verified === false)) &&
    drawing?.effective_native_sha256 === expected.effective_sha256 &&
    validReheatSettings(drawing.new_avs) &&
    drawing.first_instance === first &&
    drawing.shadow === observe &&
    drawing.old_wires_replaced === (observe ? 0 : 1) &&
    drawing.original_order_preserved === true &&
    drawing.verified_native_structure === true &&
    drawing.field_execution_verified === false &&
    drawing.production_transfer_qualified === false &&
    Object.entries(expected.points).every(
      ([k, p]) => drawing.points?.[k] === p.object,
    ) &&
    (observe
      ? delta === undefined
      : delta?.destination === "HTG-O" &&
        delta.fan_wiring_unchanged === true &&
        delta.changed_connections === 1 &&
        restoreHash(delta.observed_sha256) &&
        restoreHash(delta.controlled_sha256))
  );
}
