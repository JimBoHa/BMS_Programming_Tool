import { connectionSame as same } from "./nativeConnectionContract";
import {
  restoreHash,
  type SnapshotRestoreArchive,
} from "./nativeSnapshotRestoreContract";

export type Assignment = {
  object: string;
  name: string | null;
  kind: "analog" | "binary" | "position-adjust" | "value";
  restore_bits: string | null;
  terminal?: string | null;
  slot_a?: number | null;
  slot_b?: number | null;
  units?: number | null;
  minimum_output?: number | null;
  maximum_output?: number | null;
  configured_direction?: "increasing" | "decreasing" | "constant" | "unknown";
  stroke_seconds?: number | null;
};
export type Setting = {
  drawing: Assignment;
  saved: Assignment;
  changed_fields: string[];
};
export type OutputReport = {
  outputs: Setting[];
  analog_value_masks: Setting[];
  historical_box_flow_fields: number;
};

const types = {
  analog: "analog-output",
  binary: "binary-output",
  "position-adjust": "analog-output",
  value: "analog-value",
};
const text = (v: unknown) => v === null || typeof v === "string";
const scalar = (v: unknown) => v === null || Number.isFinite(v);
const slot = (v: unknown) =>
  v === null || (typeof v === "number" && Number.isSafeInteger(v) && v >= 0);
function valid(a: Assignment, value: boolean) {
  if (
    !a ||
    !Object.hasOwn(types, a.kind) ||
    (a.kind === "value") !== value ||
    typeof a.object !== "string" ||
    !text(a.name)
  )
    return false;
  const [type, id, ...extra] = a.object.split(",");
  if (
    type !== types[a.kind] ||
    extra.length ||
    !/^(0|[1-9]\d{0,6})$/.test(id) ||
    Number(id) > 4194302
  )
    return false;
  if (
    a.restore_bits !== null &&
    (typeof a.restore_bits !== "string" || !/^[01]{16}$/.test(a.restore_bits))
  )
    return false;
  if (value) return true;
  if (
    !text(a.terminal) ||
    ![a.units, a.slot_a, a.slot_b].every(slot) ||
    ![a.minimum_output, a.maximum_output, a.stroke_seconds].every(scalar)
  )
    return false;
  if (a.kind !== "analog") return true;
  const lo = a.minimum_output,
    hi = a.maximum_output;
  const calculated =
    lo == null || hi == null
      ? "unknown"
      : lo === hi
        ? "constant"
        : lo < hi
          ? "increasing"
          : "decreasing";
  return calculated === a.configured_direction;
}

export function readOutputReport(
  source: SnapshotRestoreArchive,
  raw: any,
): OutputReport {
  const report = raw?.comparison;
  const files = Object.fromEntries(
    ["3", "11", "12"].map((key) => [
      key,
      source.files[key as "3" | "11" | "12"].sha256,
    ]),
  );
  const invalid =
    "The saved output comparison does not match the selected backup. Reopen the backup and try again.";
  if (
    raw?.profile !== "native-backup-record-inspection/1" ||
    raw.source_kind !== "native-backup-archive" ||
    raw.capture_id !== source.capture_id ||
    raw.snapshot_sha256 !== source.snapshot_sha256 ||
    raw.sha256 !== source.sha256 ||
    !same(raw.target, source.target) ||
    !same(raw.files, source.files) ||
    !same(raw.identity, source.identity) ||
    raw.source_identity_matches !== source.source_identity_matches ||
    raw.controller_queries !== false ||
    raw.read_only !== true ||
    raw.field_actions !== false ||
    raw.identity_verified !== false ||
    report?.profile !== "native-output-inspection/1" ||
    report.source !== "drawing-and-saved-parameters" ||
    report.device !== source.target.device ||
    report.model !== source.identity?.["model-name"] ||
    !restoreHash(report.manifest_sha256) ||
    !same(report.inputs_sha256, files) ||
    report.controller_queries !== false ||
    report.controller_writes !== false ||
    report.production_transfer_qualified !== false ||
    !Number.isInteger(report.historical_box_flow_fields) ||
    report.historical_box_flow_fields < 0
  )
    throw new Error(invalid);
  const objects = new Set<string>();
  for (const [rows, isValue] of [
    [report.outputs, false],
    [report.analog_value_masks, true],
  ] as const) {
    if (!Array.isArray(rows)) throw new Error(invalid);
    for (const row of rows) {
      if (
        !valid(row?.drawing, isValue) ||
        !valid(row.saved, isValue) ||
        row.drawing.object !== row.saved.object ||
        row.drawing.kind !== row.saved.kind ||
        objects.has(row.saved.object) ||
        (isValue && row.saved.restore_bits === null) ||
        !Array.isArray(row.changed_fields)
      )
        throw new Error(invalid);
      const keys = Object.keys(row.drawing).sort();
      if (
        !same(keys, Object.keys(row.saved).sort()) ||
        !same(
          keys.filter((k) => row.drawing[k] !== row.saved[k]),
          [...row.changed_fields].sort(),
        )
      )
        throw new Error(invalid);
      objects.add(row.saved.object);
    }
  }
  return report;
}
