import { useEffect, useRef, useState } from "react";
import {
  FileArchive,
  Upload,
  Download,
  Search,
  FileCheck2,
} from "lucide-react";
import { api, apiBlobDocument, saveBlob } from "./api";
import { sha256Blob } from "./activityContracts";
import { cafEnumMetadata, cafScalarRequestSha } from "./cafScalarCopy";
import { CafGraphPanel } from "./CafGraphPanel";
import {
  createdCafFile,
  type CafCreationHint,
  type CreatedCafCopy,
} from "./cafCreatedCopy";
import type { ConstantDrafts } from "./cafConstantContract";
import {
  removedCafFile,
  type RemovedCafCopy,
  type CafRemovalHint,
} from "./cafConnectionRemovalContract";
import {
  combinedCafFile,
  type CombinedCafCopy,
} from "./cafCombinedCopyContract";
import type { CafRemovalDrafts } from "./cafRemovalDrafts";
import type { OrderDrafts } from "./cafExecutionOrderContract";
import { NativeCafOpen, type NativeFiles } from "./NativeCafOpen";
import { CafHardwarePanel } from "./CafHardwarePanel";
import { CafInstancePanel } from "./CafInstancePanel";
import { JciPreflight } from "./JciPreflight";
import { CafNativeCorrelation } from "./CafNativeCorrelation";
import { CafScalarDraftRecovery } from "./CafScalarDraftRecovery";
import type { RestoredScalarDraft } from "./cafScalarDraftContract";
import type { CafDocument, ControllerContext, FileRequest } from "./workflow";
import { controllerKey } from "./workflow";
import { WorkflowToolTabs } from "./WorkflowChrome";
import { ResponsivePanel } from "./ResponsivePanel";
import "./caf-enum-copy.css";

export type CafView =
  | "objects"
  | "logic"
  | "hardware"
  | "compatibility"
  | "changes";

function scalarSignature(changes: any[]) {
  return JSON.stringify(
    [...changes].sort(
      (a, b) =>
        String(a.ref).localeCompare(String(b.ref)) ||
        String(a.property).localeCompare(String(b.property)),
    ),
  );
}

export function NativeCaf({
  embedded = false,
  visible = true,
  incomingFile,
  onDocumentChange,
  view,
  onViewChange,
  saveRequest,
  controller,
}: {
  embedded?: boolean;
  visible?: boolean;
  incomingFile?: FileRequest | null;
  onDocumentChange?: (document: CafDocument) => void;
  view?: CafView;
  onViewChange?: (view: CafView) => void;
  saveRequest?: string;
  controller?: ControllerContext | null;
}) {
  const [localView, setLocalView] = useState<CafView>("objects");
  const currentView = view || localView;
  const sourceFile = useRef<File | null>(null);
  const handledFile = useRef("");
  const sourceContext = controller ? controllerKey(controller) : "local";
  const lastNative = useRef<{ context: string; files: NativeFiles } | null>(
    null,
  );
  const [nativeInput, setNativeInput] = useState<File | null>(null);
  const handledSave = useRef("");
  const changeView = (next: string) => {
    setLocalView(next as CafView);
    onViewChange?.(next as CafView);
  };
  const [caf, setCaf] = useState<any>(null),
    [objects, setObjects] = useState<any[]>([]),
    [total, setTotal] = useState(0),
    [query, setQuery] = useState(""),
    [offset, setOffset] = useState(0),
    [selected, setSelected] = useState<any>(null),
    [properties, setProperties] = useState<any[]>([]),
    [changes, setChanges] = useState<any[]>([]),
    [error, setError] = useState("");
  const [filename, setFilename] = useState("controller.caf");
  const [archiveGeneration, setArchiveGeneration] = useState(0);
  const [opening, setOpening] = useState(false);
  const [creationHint, setCreationHint] = useState<CafCreationHint | null>(
    null,
  );
  const [removalHint, setRemovalHint] = useState<CafRemovalHint | null>(null);
  const [loadingObjects, setLoadingObjects] = useState(false);
  const [loadingProperties, setLoadingProperties] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [graphDirty, setGraphDirty] = useState(false);
  const constantDrafts = useRef<ConstantDrafts>(new Map());
  const removalDrafts = useRef<CafRemovalDrafts>(new Map());
  const orderDrafts = useRef<OrderDrafts>(new Map());
  const [hardwareDirty, setHardwareDirty] = useState(false);
  const [instanceDirty, setInstanceDirty] = useState(false);
  const [savedScalarKey, setSavedScalarKey] = useState("[]");
  const [exported, setExported] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const mounted = useRef(false);
  const uploadRequest = useRef(0);
  const externalCafReplacement = useRef(0);
  const currentCafReplacement = externalCafReplacement.current;
  const propertyRequest = useRef(0);
  const exportRequest = useRef(0);
  const activeArchive = useRef<string | null>(null);
  const enumFields = useRef(new Set<string>());
  const scalarMutation = useRef(0);
  const combinedRevision = useRef(0);
  const combinedBusy = useRef(false);
  const scalarExportBusy = useRef(false);
  const combinedRenderRevision = combinedRevision.current;
  const scalarKey = scalarSignature(changes);
  const unsavedScalars = changes.length > 0 && scalarKey !== savedScalarKey;
  const enumChanges = changes.some((item) =>
    enumFields.current.has(
      JSON.stringify([caf?.sha256, item.ref, item.property]),
    ),
  );
  useEffect(() => {
    if (caf)
      onDocumentChange?.({
        name: filename,
        sha256: caf.sha256,
        model: caf.model || "Unknown",
        release: caf.release_mode || "Unknown",
        changes: changes.length,
        dirty: unsavedScalars || graphDirty || hardwareDirty || instanceDirty,
        structuralDirty: graphDirty || hardwareDirty || instanceDirty,
        file: sourceFile.current,
      });
  }, [
    caf,
    filename,
    scalarKey,
    unsavedScalars,
    graphDirty,
    hardwareDirty,
    instanceDirty,
    onDocumentChange,
  ]);
  useEffect(() => {
    if (!visible || !incomingFile || handledFile.current === incomingFile.id)
      return;
    handledFile.current = incomingFile.id;
    openFile(incomingFile.file);
  }, [visible, incomingFile]);
  useEffect(() => {
    if (!visible || !saveRequest || !caf || handledSave.current === saveRequest)
      return;
    handledSave.current = saveRequest;
    void exportScalars();
  }, [visible, saveRequest, caf]);
  useEffect(() => {
    if (!unsavedScalars && !graphDirty && !hardwareDirty && !instanceDirty)
      return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsavedScalars, graphDirty, hardwareDirty, instanceDirty]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      uploadRequest.current++;
      propertyRequest.current++;
      exportRequest.current++;
    };
  }, []);
  useEffect(() => {
    if (!caf) return;
    let active = true;
    setObjects([]);
    setTotal(0);
    setLoadingObjects(true);
    api(
      `/caf/${caf.sha256}/objects?q=${encodeURIComponent(query)}&offset=${offset}`,
    )
      .then((r) => {
        if (active) {
          setObjects(r.objects);
          setTotal(r.total);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoadingObjects(false);
      });
    return () => {
      active = false;
    };
  }, [caf, query, offset]);
  async function openCreatedCopy(copy: CreatedCafCopy, current: () => boolean) {
    if (!visible || !current() || activeArchive.current !== copy.sourceArchive)
      return false;
    const file = await createdCafFile(copy, current);
    if (!file) return false;
    return upload(file, { kind: "creation", copy, current });
  }
  async function openRemovedCopy(copy: RemovedCafCopy, current: () => boolean) {
    if (!visible || !current() || activeArchive.current !== copy.sourceArchive)
      return false;
    const file = await removedCafFile(copy, current);
    if (!file) return false;
    return upload(file, { kind: "removal", copy, current });
  }
  async function openCombinedCopy(
    copy: CombinedCafCopy,
    current: () => boolean,
  ) {
    if (!visible || !current() || activeArchive.current !== copy.sourceArchive)
      return false;
    const file = await combinedCafFile(copy, current);
    return file ? upload(file, { kind: "combined", copy, current }) : false;
  }
  function openFile(file?: File) {
    if (!file) return;
    if (/\.(moi|moz)$/i.test(file.name)) {
      setNativeInput(file);
      return;
    }
    void upload(file);
  }
  async function upload(
    file?: File,
    handoff?: { current: () => boolean } & (
      | { kind: "creation"; copy: CreatedCafCopy }
      | { kind: "removal"; copy: RemovedCafCopy }
      | { kind: "combined"; copy: CombinedCafCopy }
    ),
    conversion?: { current: () => boolean; digest: string },
  ) {
    const owned = () =>
      (conversion?.current() ?? true) &&
      (!handoff ||
        (handoff.current() &&
          activeArchive.current === handoff.copy.sourceArchive));
    if (!file || !visible || !owned()) return false;
    if (
      (unsavedScalars || graphDirty || hardwareDirty || instanceDirty) &&
      !window.confirm(
        handoff
          ? handoff.kind === "creation"
            ? "Open the reviewed CAF copy? Creation drafts remain available with their original file. Other unexported CAF edits will be cleared. Cancel to keep editing or export those changes first."
            : "Open the reviewed CAF copy? Removal and creation drafts remain available with their original file. Other unexported CAF edits will be cleared. Cancel to keep editing or export those changes first."
          : "Discard unexported CAF edits and open another file? Cancel to keep editing or export the current changes first.",
      )
    )
      return false;
    if (!owned()) return false;
    if (!handoff) externalCafReplacement.current++;
    scalarMutation.current++;
    scalarExportBusy.current = false;
    const request = ++uploadRequest.current;
    exportRequest.current++;
    setExporting(false);
    // A creator owns its handoff. Globally disabling it would retire that same
    // ownership guard; its own pending state already locks the action.
    if (!handoff) setOpening(true);
    setError("");
    try {
      const form = new FormData();
      form.append("file", file);
      const next = await api("/caf", form);
      if (!mounted.current || request !== uploadRequest.current || !owned())
        return false;
      if (
        (handoff && next.sha256 !== handoff.copy.sha256) ||
        (conversion && next.sha256 !== conversion.digest)
      )
        throw new Error(
          "The opened CAF identity does not match the reviewed copy. The original file remains active.",
        );
      activeArchive.current = next.sha256;
      setCreationHint(
        handoff?.kind === "creation"
          ? {
              archive: next.sha256,
              diagram: handoff.copy.diagram,
              prototype: handoff.copy.prototype,
              kind: handoff.copy.kind,
            }
          : null,
      );
      setRemovalHint(
        handoff?.kind === "removal" || handoff?.kind === "combined"
          ? { archive: next.sha256, diagram: handoff.copy.diagram }
          : null,
      );
      sourceFile.current = file;
      propertyRequest.current++;
      exportRequest.current++;
      setCaf(next);
      setArchiveGeneration((value) => value + 1);
      setFilename(file.name);
      setNativeInput(null);
      setObjects([]);
      setTotal(0);
      setQuery("");
      setChanges([]);
      scalarMutation.current++;
      enumFields.current.clear();
      setSavedScalarKey("[]");
      setGraphDirty(false);
      setHardwareDirty(false);
      setInstanceDirty(false);
      setExported("");
      setExporting(false);
      setSelected(null);
      setProperties([]);
      setLoadingProperties(false);
      setError("");
      setOffset(0);
      return true;
    } catch (e) {
      if (mounted.current && request === uploadRequest.current && owned()) {
        if (handoff) throw e;
        setError(String(e));
      }
      return false;
    } finally {
      if (!handoff && mounted.current && request === uploadRequest.current)
        setOpening(false);
    }
  }
  async function select(object: any) {
    if (opening || !caf) return;
    const request = ++propertyRequest.current;
    const archive = caf.sha256;
    setSelected(object);
    setProperties([]);
    setLoadingProperties(true);
    setError("");
    try {
      const result = await api(
        `/caf/${archive}/properties?ref=${encodeURIComponent(object.ref)}`,
      );
      if (
        mounted.current &&
        request === propertyRequest.current &&
        activeArchive.current === archive
      )
        setProperties(result);
    } catch (e) {
      if (
        mounted.current &&
        request === propertyRequest.current &&
        activeArchive.current === archive
      )
        setError(String(e));
    } finally {
      if (mounted.current && request === propertyRequest.current)
        setLoadingProperties(false);
    }
  }
  function change(p: any, value: string) {
    combinedRevision.current++;
    scalarMutation.current++;
    const enumKey = JSON.stringify([caf.sha256, selected.ref, p.id]);
    if (cafEnumMetadata(p, selected, caf.sha256))
      enumFields.current.add(enumKey);
    else enumFields.current.delete(enumKey);
    setChanges((previous) => {
      const rest = previous.filter(
        (c) => !(c.ref === selected.ref && c.property === p.id),
      );
      if (value !== p.scalar.text)
        rest.push({
          ref: selected.ref,
          property: p.id,
          old: p.scalar.text,
          value,
        });
      return rest;
    });
    setError("");
  }
  function restoreScalarDraft(
    restored: RestoredScalarDraft,
    expectedMutation: number,
  ) {
    if (
      !visible ||
      opening ||
      activeArchive.current !== restored.checkpoint.caf_sha256 ||
      scalarMutation.current !== expectedMutation
    )
      return false;
    scalarMutation.current++;
    combinedRevision.current++;
    exportRequest.current++;
    scalarExportBusy.current = false;
    setExporting(false);
    setExported("");
    setSavedScalarKey("[]");
    setError("");
    enumFields.current = new Set(restored.enumKeys);
    setChanges(restored.checkpoint.changes.map((row) => ({ ...row })));
    return true;
  }
  async function exportScalars() {
    if (
      !caf ||
      exporting ||
      scalarExportBusy.current ||
      opening ||
      !visible ||
      combinedBusy.current
    )
      return;
    scalarExportBusy.current = true;
    combinedRevision.current++;
    const request = ++exportRequest.current;
    const archive = caf.sha256;
    const snapshot = changes.map((item) => ({ ...item }));
    const key = scalarSignature(snapshot);
    const basename = filename.replace(/\.caf$/i, "");
    const name = `${basename}-${snapshot.length ? "scalars" : "original"}.caf`;
    const current = () =>
      mounted.current &&
      request === exportRequest.current &&
      activeArchive.current === archive;
    setExporting(true);
    setError("");
    try {
      const requestSha = await cafScalarRequestSha(snapshot);
      if (!current()) return;
      const result = await apiBlobDocument(`/caf/${archive}/export`, {
        changes: snapshot,
      });
      const outputSha = result.headers.get("X-CAF-Output-SHA256");
      if (
        result.headers.get("X-CAF-Source-SHA256") !== archive ||
        result.headers.get("X-CAF-Request-SHA256") !== requestSha ||
        !outputSha ||
        !/^[a-f0-9]{64}$/.test(outputSha) ||
        (await sha256Blob(result.blob)) !== outputSha
      )
        throw new Error(
          "CAF copy differs from the exact source, proposal or artifact digest. Review the current changes again.",
        );
      if (!current()) return;
      saveBlob(result.blob, name);
      setSavedScalarKey(key);
      setExported(
        `Browser download requested for ${name} with ${snapshot.length} scalar change${snapshot.length === 1 ? "" : "s"}. This view still shows the original archive; current scalar drafts remain visible.`,
      );
    } catch (e) {
      if (current())
        setError(
          `Scalar CAF export failed: ${e instanceof Error ? e.message : String(e)}`,
        );
    } finally {
      if (request === exportRequest.current) scalarExportBusy.current = false;
      if (current()) setExporting(false);
    }
  }
  return (
    <div className="workspace-page">
      <div className="page-intro">
        <div>
          <span className="eyebrow">JOHNSON CONTROLS · NATIVE FILES</span>
          <h1>
            {filename === "controller.caf" && !caf
              ? "Open a CAF application"
              : filename}
          </h1>
          <p>
            Inspect FX and Metasys files. Preserve unknown objects and export a
            separate edited copy.
          </p>
        </div>
        {!embedded && (
          <button className="primary" onClick={() => input.current?.click()}>
            <Upload size={16} /> Open CAF file
          </button>
        )}
        <input
          type="file"
          accept=".caf,.moi,.moz"
          hidden
          ref={input}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            openFile(file);
          }}
        />
      </div>
      {visible && (
        <NativeCafOpen
          key={JSON.stringify([
            archiveGeneration,
            sourceContext,
            currentView === "changes",
          ])}
          initial={nativeInput}
          build={
            currentView === "changes" && sourceFile.current && caf
              ? {
                  file: sourceFile.current,
                  sha256: caf.sha256,
                  dirty:
                    changes.length > 0 ||
                    graphDirty ||
                    hardwareDirty ||
                    instanceDirty,
                }
              : undefined
          }
          reuse={
            lastNative.current?.context === sourceContext
              ? lastNative.current.files
              : undefined
          }
          remember={(files) => {
            lastNative.current = { context: sourceContext, files };
          }}
          context={() =>
            JSON.stringify([activeArchive.current, uploadRequest.current])
          }
          open={(file, current, digest) =>
            upload(file, undefined, { current, digest })
          }
        />
      )}
      {opening && <p role="status">Opening CAF archive…</p>}
      {caf && (
        <WorkflowToolTabs
          label="CAF application tasks"
          value={currentView}
          onChange={changeView}
          items={[
            { id: "objects", label: "Objects & parameters" },
            { id: "logic", label: "Logic" },
            { id: "hardware", label: "Hardware mapping" },
            { id: "compatibility", label: "Compatibility" },
            ...(!embedded ? [{ id: "changes", label: "CAF changes" }] : []),
          ]}
        />
      )}
      {!caf ? (
        <div
          className="upload-zone"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            openFile(e.dataTransfer.files[0]);
          }}
        >
          <FileArchive size={52} />
          <h2>Drop a CAF or native application here</h2>
          <p>Files remain on this computer. Originals stay unchanged.</p>
          <button onClick={() => input.current?.click()}>Choose file</button>
        </div>
      ) : (
        <>
          <p aria-label="Current CAF archive">{filename}</p>
          <div
            className="stat-grid caf-statistics"
            role="region"
            aria-label="CAF archive summary"
            hidden={currentView !== "objects"}
          >
            <div>
              <small>CONTROLLER</small>
              <strong>{caf.model || "Not identified"}</strong>
            </div>
            <div>
              <small>RELEASE MODE</small>
              <strong>{caf.release_mode || "Not identified"}</strong>
            </div>
            <div>
              <small>OBJECTS</small>
              <strong>{caf.objects.toLocaleString()}</strong>
            </div>
            <div>
              <small>LOCAL EDITS</small>
              <strong>{changes.length}</strong>
            </div>
          </div>
          <div className="notice" hidden={currentView !== "compatibility"}>
            <FileCheck2 size={20} />
            <div>
              <b>XML/container checks passed</b>
              <p>
                Scalar changes are offline edits. The matching CCT/PCT version
                must validate the edited file before a field download. Full
                native logic creation, simulation and download are pending.
              </p>
            </div>
          </div>
          <div hidden={currentView !== "objects" && currentView !== "changes"}>
            <CafInstancePanel
              key={`instance:${caf.sha256}:${archiveGeneration}`}
              id={caf.sha256}
              filename={filename}
              disabled={
                opening ||
                !visible ||
                (currentView !== "objects" && currentView !== "changes")
              }
              otherChangesPending={
                unsavedScalars || graphDirty || hardwareDirty
              }
              onDirtyChange={setInstanceDirty}
            />
          </div>
          <div hidden={currentView !== "compatibility"}>
            <CafNativeCorrelation
              key={`correlation:${caf.sha256}:${archiveGeneration}`}
              id={caf.sha256}
              filename={filename}
              visible={!opening && visible && currentView === "compatibility"}
              controller={controller}
              hasLocalProposals={
                changes.length > 0 ||
                graphDirty ||
                hardwareDirty ||
                instanceDirty
              }
            />
            <JciPreflight
              key={`preflight:${caf.sha256}:${archiveGeneration}`}
              id={caf.sha256}
              disabled={opening || !visible || currentView !== "compatibility"}
            />
          </div>
          <div hidden={currentView !== "hardware"}>
            <CafHardwarePanel
              key={`hardware:${caf.sha256}:${archiveGeneration}`}
              id={caf.sha256}
              filename={filename}
              disabled={opening || !visible || currentView !== "hardware"}
              onDirtyChange={setHardwareDirty}
            />
          </div>
          <div hidden={currentView !== "logic"}>
            <CafGraphPanel
              constantDrafts={constantDrafts.current}
              removalDrafts={removalDrafts.current}
              orderDrafts={orderDrafts.current}
              removalHint={removalHint}
              onOpenRemovedCopy={openRemovedCopy}
              objectCount={caf.objects}
              sourceGeneration={currentCafReplacement}
              sourceCurrent={() =>
                activeArchive.current === caf.sha256 &&
                externalCafReplacement.current === currentCafReplacement
              }
              creationHint={creationHint}
              onOpenCopy={openCreatedCopy}
              reviewContext={
                controller
                  ? JSON.stringify([
                      controllerKey(controller),
                      controller.interfaceKey,
                      controller.interfaceOpen,
                    ])
                  : "offline"
              }
              key={`${caf.sha256}:${archiveGeneration}`}
              id={caf.sha256}
              filename={filename}
              disabled={opening || !visible || currentView !== "logic"}
              scalarRows={changes}
              scalarRevision={combinedRenderRevision}
              combinedCurrent={() =>
                combinedRevision.current === combinedRenderRevision &&
                !scalarExportBusy.current &&
                activeArchive.current === caf.sha256 &&
                externalCafReplacement.current === currentCafReplacement
              }
              onCombinedBusy={(busy) => {
                combinedBusy.current = busy;
              }}
              onCombinedSaved={(commitGraph) => {
                if (
                  combinedRevision.current !== combinedRenderRevision ||
                  activeArchive.current !== caf.sha256 ||
                  externalCafReplacement.current !== currentCafReplacement ||
                  scalarExportBusy.current
                )
                  return false;
                commitGraph();
                setSavedScalarKey(scalarSignature(changes));
                return true;
              }}
              onOpenCombinedCopy={openCombinedCopy}
              scalarChangeCount={changes.length}
              onDirtyChange={setGraphDirty}
              onInspectObject={(block) => {
                void select(block);
                changeView("objects");
              }}
            />
          </div>
          <div className="caf-layout" hidden={currentView !== "objects"}>
            <section className="card">
              <div className="card-header">
                <h3>Controller objects</h3>
                <div className="search">
                  <Search size={15} />
                  <input
                    value={query}
                    placeholder="Search name, class, reference…"
                    onChange={(e) => {
                      setQuery(e.target.value);
                      setOffset(0);
                    }}
                  />
                </div>
              </div>
              <div className="table-scroll" aria-busy={loadingObjects}>
                <table>
                  <thead>
                    <tr>
                      <th>Name / description</th>
                      <th>Class</th>
                      <th>Stored value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {objects.map((o) => (
                      <tr
                        key={o.ref}
                        className={o.ref === selected?.ref ? "active-row" : ""}
                        onClick={() => void select(o)}
                      >
                        <td>
                          <b>
                            <button
                              type="button"
                              className="caf-object-inspect"
                              aria-label={`Inspect CAF object ${o.name || o.description || o.ref}`}
                              onClick={(event) => {
                                event.stopPropagation();
                                void select(o);
                              }}
                            >
                              {o.name ||
                                o.description ||
                                o.ref.split(".").at(-1)}
                            </button>
                          </b>
                          <small>{o.description || o.ref}</small>
                        </td>
                        <td className="mono">
                          {o.class_id}
                          <small>{o.class_name}</small>
                        </td>
                        <td>{o.stored_value || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="pagination">
                <button
                  disabled={!offset}
                  onClick={() => setOffset(Math.max(0, offset - 200))}
                >
                  Previous
                </button>
                <small>
                  {total ? offset + 1 : 0}–{Math.min(offset + 200, total)} of{" "}
                  {total}
                </small>
                <button
                  disabled={offset + 200 >= total}
                  onClick={() => setOffset(offset + 200)}
                >
                  Next
                </button>
              </div>
            </section>
            <ResponsivePanel
              name="CAF properties"
              panel="caf-properties"
              side="right"
              triggerText="Object properties"
              triggerLabel="Open CAF properties"
              closeLabel="Close CAF properties"
              context={`Local CAF · ${filename}`}
              error={error}
              retireKey={`${caf.sha256}:${archiveGeneration}:${currentView}:${visible}`}
              openSignal={
                visible && currentView === "objects" && selected
                  ? `${selected.ref}:${propertyRequest.current}`
                  : null
              }
            >
              <section className="card">
                <div className="card-header">
                  <h3>{selected?.name || "Object properties"}</h3>
                </div>
                {!selected ? (
                  <div className="empty-panel">
                    Select an object to inspect scalar values and preserved
                    structured data.
                  </div>
                ) : (
                  <div className="properties-list">
                    <p className="mono ref">{selected.ref}</p>
                    {loadingProperties && (
                      <p role="status">Reading selected object properties…</p>
                    )}
                    {properties.map((p) => {
                      const enumCopy = cafEnumMetadata(p, selected, caf.sha256);
                      const canEdit =
                        p.editable && (p.scalar?.type !== "enum" || enumCopy);
                      const edited =
                        canEdit &&
                        changes.find(
                          (c) => c.ref === selected.ref && c.property === p.id,
                        );
                      return (
                        <div
                          key={p.kind + ":" + p.id}
                          className={
                            "property-row " +
                            (edited ? "edited" : "") +
                            (p.scalar?.type === "enum" && p.editable
                              ? " caf-enum-property"
                              : "")
                          }
                        >
                          <label>
                            <b>{p.name || "Property " + p.id}</b>
                            <small>
                              {p.kind} {p.id} ·{" "}
                              {p.scalar?.type || "structured data"}
                            </small>
                            {p.scalar ? (
                              canEdit ? (
                                <input
                                  aria-label={"CAF property " + p.id}
                                  aria-describedby={
                                    enumCopy ? "caf-enum-code-note" : undefined
                                  }
                                  disabled={opening}
                                  value={edited?.value ?? p.scalar.text}
                                  onChange={(e) => change(p, e.target.value)}
                                />
                              ) : (
                                <span className="mono property-value">
                                  {p.scalar.text || "(empty)"}
                                </span>
                              )
                            ) : (
                              <details>
                                <summary>Inspect preserved XML</summary>
                                <pre>{p.xml}</pre>
                              </details>
                            )}
                          </label>
                          {enumCopy && (
                            <p className="help-text" id="caf-enum-code-note">
                              Stored Enum code, 0–4294967295. Set reference:{" "}
                              <code className="property-value">
                                {enumCopy.set_reference ?? "not recorded"}
                              </code>
                              . Membership and state meanings are unverified.
                              The set reference stays unchanged in the local
                              copy.
                            </p>
                          )}
                          {p.scalar?.type === "enum" &&
                            p.editable &&
                            !enumCopy && (
                              <p role="alert">
                                Enum edit evidence differs from this file or
                                block. Reopen the object.
                              </p>
                            )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>
            </ResponsivePanel>
          </div>
          {currentView === "changes" && (
            <section className="card" aria-label="Local CAF change review">
              <div className="card-header">
                <h2>Local CAF changes</h2>
                <span className="pill">OFFLINE FILE</span>
              </div>
              <div className="card-body">
                <p className="help-text">
                  Saving prepares a local CAF copy. It does not send changes to
                  the connected controller.
                </p>
                {enumChanges && (
                  <p className="help-text">
                    Enum edits copy numeric codes and retain their set
                    references. Membership and state meanings are unverified.
                  </p>
                )}
                <CafScalarDraftRecovery
                  id={caf.sha256}
                  visible={visible && !opening}
                  context={JSON.stringify([
                    caf.sha256,
                    archiveGeneration,
                    visible,
                    opening,
                    controller && [
                      controllerKey(controller),
                      controller.interfaceKey,
                      controller.interfaceOpen,
                    ],
                  ])}
                  changes={changes}
                  mutation={scalarMutation.current}
                  onRestore={restoreScalarDraft}
                />
                {changes.length ? (
                  <div
                    className="table-scroll"
                    role="region"
                    aria-label="Current scalar proposals"
                    tabIndex={0}
                    onKeyDown={(event) => {
                      if (
                        event.target !== event.currentTarget ||
                        event.altKey ||
                        event.ctrlKey ||
                        event.metaKey ||
                        event.shiftKey
                      )
                        return;
                      const table = event.currentTarget;
                      const maximum = table.scrollWidth - table.clientWidth;
                      if (maximum <= 0) return;
                      const next =
                        event.key === "ArrowRight"
                          ? Math.min(maximum, table.scrollLeft + 64)
                          : event.key === "ArrowLeft"
                            ? Math.max(0, table.scrollLeft - 64)
                            : event.key === "Home"
                              ? 0
                              : event.key === "End"
                                ? maximum
                                : null;
                      if (next === null) return;
                      event.preventDefault();
                      table.scrollLeft = next;
                    }}
                  >
                    <table>
                      <thead>
                        <tr>
                          <th>Object</th>
                          <th>Property</th>
                          <th>Original value</th>
                          <th>Proposed value</th>
                        </tr>
                      </thead>
                      <tbody>
                        {changes.map((item) => (
                          <tr key={item.ref + "/" + item.property}>
                            <td>{item.ref}</td>
                            <td>{item.property}</td>
                            <td>{item.old || "(empty)"}</td>
                            <td>{item.value || "(empty)"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p>
                    No scalar edits to review. An unchanged copy preserves the
                    original file bytes.
                  </p>
                )}
              </div>
            </section>
          )}
          <div className="export-strip" hidden={currentView !== "changes"}>
            <div>
              <b>{changes.length} proposed scalar changes</b>
              <small>
                Unchanged export preserves the original file bytes exactly.
              </small>
              {unsavedScalars && (
                <small>Current scalar edits have not been exported.</small>
              )}
              {graphDirty && (
                <small>
                  Scalar copies exclude pending native connection proposals. Use
                  Logic → Scalar + wiring CAF copy to combine scalar edits with
                  one rewire or addition.
                </small>
              )}
            </div>
            <button
              disabled={opening || exporting || !changes.length}
              onClick={() => {
                if (
                  unsavedScalars &&
                  !window.confirm("Discard unexported scalar CAF edits?")
                )
                  return;
                scalarMutation.current++;
                combinedRevision.current++;
                setChanges([]);
              }}
            >
              Discard edits
            </button>
            <button
              className="primary"
              disabled={opening || exporting}
              onClick={exportScalars}
            >
              <Download size={15} />{" "}
              {exporting ? "Preparing CAF copy…" : "Save CAF copy"}
            </button>
          </div>
          {currentView === "changes" && (graphDirty || hardwareDirty) && (
            <div className="workflow-capability">
              Native logic and hardware proposals have their own guarded
              exports.{" "}
              <button
                onClick={() => changeView(graphDirty ? "logic" : "hardware")}
              >
                Review {graphDirty ? "logic" : "hardware"} changes
              </button>
            </div>
          )}
          {exported && (
            <p
              className="caf-graph-exported"
              role="status"
              aria-label="Scalar CAF export result"
            >
              {exported}
            </p>
          )}
        </>
      )}
      {error && (
        <div className="inline-error" role="alert">
          {error}
        </div>
      )}
    </div>
  );
}
