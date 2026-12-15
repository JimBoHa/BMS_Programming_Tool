import { useContext, useEffect, useRef, useState } from "react";
import { NativeBooleanTransferContext } from "./NativeBooleanTransferContext";
import { api } from "./api";
import { NativeRecords, type NativeArchiveSource } from "./NativeRecords";
import { NativeOutputSettings } from "./NativeOutputSettings";
import { NativeBackupCapabilities } from "./NativeBackupCapabilities";
import { NativeCapacityEvidence } from "./NativeCapacityEvidence";
import { NativeInlineDraft } from "./NativeInlineDraft";
import { matchesFanSource } from "./nativeParallelArchive";
import { NativeSnapshotRestore } from "./NativeSnapshotRestore";
import type { SnapshotRestoreArchive } from "./nativeSnapshotRestoreContract";
import type { BooleanCopyDrafts } from "./NativeBooleanDefaultCopy";
import type { WireCopyDrafts } from "./NativeWireSourceCopy";
import {
  controllerKey,
  type ControllerContext,
  type ControllerTarget,
} from "./workflow";
import "./controller-application.css";

type Data = Record<string, any>;
const profile = "native-backup-record-inspection/1";
export function NativeBackupInspection({
  selection,
  sources = [],
  controller,
  visible,
  booleanDrafts,
  wireDrafts,
}: {
  sources?: Data[];
  selection: {
    id: string;
    snapshot_sha256: string;
    target: ControllerTarget;
  } | null;
  controller?: ControllerContext | null;
  visible: boolean;
  booleanDrafts: BooleanCopyDrafts;
  wireDrafts: WireCopyDrafts;
}) {
  const fieldBusy =
    useContext(NativeBooleanTransferContext)?.fieldBusy ?? false;
  const owner = JSON.stringify([
    visible,
    selection,
    controller && [
      controllerKey(controller),
      controller.interfaceKey,
      controller.interfaceOpen,
    ],
  ]);
  const epoch = useRef(0),
    ownerNow = useRef(owner),
    alive = useRef(true);
  if (ownerNow.current !== owner) {
    ownerNow.current = owner;
    epoch.current++;
  }
  const [loaded, setLoaded] = useState<{
    data: Data;
    owner: string;
    epoch: number;
  } | null>(null);
  const [failure, setFailure] = useState<{
    text: string;
    owner: string;
    epoch: number;
  } | null>(null);
  const [pending, setPending] = useState<{
    owner: string;
    epoch: number;
  } | null>(null);
  const source =
    loaded?.owner === owner && loaded.epoch === epoch.current
      ? loaded.data
      : null;
  const current = (key: string, ticket: number) =>
    alive.current && ownerNow.current === key && epoch.current === ticket;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      epoch.current++;
    };
  }, []);
  async function inspect() {
    if (!selection) return;
    const key = ownerNow.current,
      ticket = ++epoch.current;
    setLoaded(null);
    setFailure(null);
    setPending({ owner: key, epoch: ticket });
    try {
      const data = await api(
        "/bacnet/controller/native-application/inspection/source",
        {
          capture_id: selection.id,
          snapshot_sha256: selection.snapshot_sha256,
        },
      );
      if (
        data.profile !== profile ||
        data.source_kind !== "native-backup-archive" ||
        data.capture_id !== selection.id ||
        data.snapshot_sha256 !== selection.snapshot_sha256 ||
        !/^[a-f0-9]{64}$/.test(data.sha256 || "") ||
        data.files?.["3"]?.sha256 !== data.sha256 ||
        ["3", "11", "12"].some(
          (key) =>
            !/^[a-f0-9]{64}$/.test(data.files?.[key]?.sha256 || "") ||
            !Number.isInteger(data.files?.[key]?.bytes) ||
            data.files[key].bytes < 1 ||
            data.files[key].bytes > 2097152,
        ) ||
        typeof data.target?.address !== "string" ||
        typeof data.target?.device !== "string" ||
        controllerKey(data.target) !== controllerKey(selection.target) ||
        !Number.isInteger(data.application?.record_count) ||
        data.read_only !== true ||
        data.controller_queries !== false ||
        data.field_actions !== false
      )
        throw new Error(
          "Native backup inspection does not match the selected snapshot.",
        );
      if (current(key, ticket)) setLoaded({ data, owner: key, epoch: ticket });
    } catch (error) {
      if (current(key, ticket))
        setFailure({ text: String(error), owner: key, epoch: ticket });
    } finally {
      if (current(key, ticket)) setPending(null);
    }
  }
  return (
    <section
      className="native-compiler-source"
      aria-label="Retained native backup inspection"
    >
      <h2>Inspect original native archive</h2>
      <p>
        Read original File 3 records without a field connection. Inspection does
        not require a recognized saved-parameter schema and prepares no
        controller change.
      </p>
      <button
        disabled={
          !selection ||
          fieldBusy ||
          (pending?.owner === owner && pending.epoch === epoch.current)
        }
        onClick={() => void inspect()}
      >
        Inspect retained native backup
      </button>
      {pending?.owner === owner && pending.epoch === epoch.current && (
        <p role="status">Opening retained archive records…</p>
      )}
      {failure?.owner === owner && failure.epoch === epoch.current && (
        <p role="alert">{failure.text}</p>
      )}
      {source && (
        <>
          <p aria-label="Native archive inspection source">
            Archive {source.capture_id.slice(0, 8)} · {source.target.device} at{" "}
            {source.target.address}
            {source.target.router
              ? ` via ${source.target.router} / DNET ${source.target.dnet}`
              : ""}{" "}
            · captured {source.captured_at}.
          </p>
          <p>
            {source.application.record_count} indexed engineering records ·{" "}
            {source.application.metadata_records} metadata records. These are
            original archive properties, not merged saved settings or current
            live values.
          </p>
          {!source.source_identity_matches && (
            <p role="status">
              The retained acquisition did not verify this archive’s Device
              identity.{" "}
              {source.source_identity_error ||
                "Keep its original source evidence; no compilation or transfer is qualified by inspection."}
            </p>
          )}
          {source.inline_draft_profile ===
            "native-inline-local-program-draft/1" && (
            <NativeInlineDraft
              key={owner + source.snapshot_sha256 + "/inline"}
              source={source as SnapshotRestoreArchive}
              sources={sources}
              edgeSampling={source.inline_edge_sampling === true}
              completedSampling={
                source.inline_completed_second_sampling === true
              }
              guardedSampling={source.inline_guarded_second_sampling === true}
              alternatingPulses={source.inline_alternating_pulses === true}
              earlyTaperAvailable={source.inline_early_taper === true}
              lowGainAvailable={source.inline_low_gain === true}
              catalogue={
                source.inline_primitive_catalogue === "inline-primitives-62/1"
                  ? source.inline_primitive_catalogue
                  : undefined
              }
              identifierCounts={source.inline_identifier_counts === true}
              groupedLayout={
                source.inline_ordered_activities === true
                  ? "ordered-activities"
                  : source.inline_positioned_activities === true
                    ? "positioned-activities"
                    : "activities"
              }
            />
          )}
          {!source.inline_draft_profile &&
            source.parallel_archive &&
            (matchesFanSource(
              source as SnapshotRestoreArchive,
              source.parallel_archive,
            ) ? (
              <NativeInlineDraft
                key={
                  owner +
                  source.snapshot_sha256 +
                  source.parallel_archive.binding_sha256
                }
                source={source as SnapshotRestoreArchive}
                sources={[]}
                parallel={source.parallel_archive}
                catalogue={source.parallel_archive.primitive_catalogue}
                edgeSampling
                alternatingPulses
                identifierCounts
                earlyTaperAvailable
                lowGainAvailable
                groupedLayout="ordered-activities"
              />
            ) : (
              <p role="status">
                Parallel draft unavailable.{" "}
                {source.parallel_archive.available === false &&
                source.parallel_archive.snapshot_sha256 ===
                  source.snapshot_sha256 &&
                source.parallel_archive.capture_id === source.capture_id &&
                typeof source.parallel_archive.reason === "string"
                  ? source.parallel_archive.reason
                  : "The reported fan wiring does not match this backup. Inspect the saved inputs."}
              </p>
            ))}
          <NativeOutputSettings
            key={owner + source.snapshot_sha256 + "/output-settings"}
            source={source as SnapshotRestoreArchive}
          />
          <NativeBackupCapabilities
            key={owner + source.snapshot_sha256}
            source={source as NativeArchiveSource}
          />
          <NativeCapacityEvidence
            key={owner + source.snapshot_sha256 + "/capacity"}
            source={source as NativeArchiveSource}
            controller={controller}
            visible={visible}
          />
          <NativeRecords
            key={owner + source.sha256}
            kind="native-backup"
            source={source as NativeArchiveSource}
            controller={controller}
            visible={visible}
            booleanDrafts={booleanDrafts}
            wireDrafts={wireDrafts}
          />
          <details>
            <summary>Archive provenance</summary>
            <pre>
              {JSON.stringify(
                {
                  snapshot_sha256: source.snapshot_sha256,
                  archive_sha256: source.sha256,
                  files: source.files,
                  identity: source.identity,
                  scope: source.scope,
                },
                null,
                2,
              )}
            </pre>
          </details>
        </>
      )}
      <NativeSnapshotRestore
        source={source as SnapshotRestoreArchive | null}
        controller={controller}
        visible={visible}
      />
    </section>
  );
}
