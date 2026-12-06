import { useEffect, useRef, useState } from "react";
import { apiBlobDocument } from "./api";
import { sha256Blob } from "./activityContracts";
import "./native-caf-open.css";
import { NativeCafBuild, type BuildDocument } from "./NativeCafBuild";

const fields = [
  ["application", "Native application (.moi or .moz)", ".moi,.moz"],
  ["release", "Release definition (release.xml)", ".xml"],
  ["catalog", "Class catalog (classCache.xml)", ".xml"],
  ["static", "Static parameters (File 11)", ""],
  ["dynamic", "Dynamic parameters (File 12)", ""],
] as const;
type Key = (typeof fields)[number][0];

export type NativeFiles = Partial<Record<Key, File>>;

export function NativeCafOpen({
  context,
  open,
  initial,
  build,
  reuse,
  remember,
}: {
  build?: BuildDocument;
  reuse?: NativeFiles;
  remember: (files: NativeFiles) => void;
  initial: File | null;
  context: () => string;
  open: (
    file: File,
    current: () => boolean,
    digest: string,
  ) => Promise<boolean>;
}) {
  const [files, setFiles] = useState<Partial<Record<Key, File>>>({});
  const [reused, setReused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const epoch = useRef(0);
  useEffect(
    () => () => {
      epoch.current++;
    },
    [],
  );

  const panel = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (initial) {
      epoch.current++;
      setFiles({ application: initial });
      setBusy(false);
      setError("");
      if (panel.current) panel.current.open = true;
    }
  }, [initial]);
  async function convert() {
    const token = ++epoch.current;
    const owner = context();
    const current = () => epoch.current === token;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      const chosen = Object.entries(files).filter(
        (v): v is [string, File] => !!v[1],
      );
      for (const [key, file] of chosen) form.append(key, file);
      const { blob, headers } = await apiBlobDocument(
        "/caf/native-files/export",
        form,
      );
      for (const [key, file] of chosen) {
        if (
          (await sha256Blob(file)) !== headers.get("X-Input-" + key + "-SHA256")
        )
          throw new Error(
            "The converted file came from different inputs. Choose the files again.",
          );
      }
      const digest = await sha256Blob(blob);
      if (digest !== headers.get("X-CAF-SHA256"))
        throw new Error("The CAF file failed its integrity check.");
      if (!current() || owner !== context()) return;
      const name =
        (files.application?.name.replace(/\.(moi|moz)$/i, "") ||
          "application") + ".caf";
      if (await open(new File([blob], name), current, digest)) remember(files);
    } catch (e) {
      if (current() && owner === context())
        setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (current()) setBusy(false);
    }
  }
  const pair = Boolean(files.static) === Boolean(files.dynamic);
  return (
    <details ref={panel} className="native-caf-open">
      <summary>
        {build
          ? "Build a native application copy"
          : "Open a native controller archive"}
      </summary>
      <p>
        {build
          ? "Compare this saved CAF with its original native application. Review the changes before saving a local copy."
          : "Select the controller application and the two XML definitions from your Release Mode 10.2 package. The CAF opens in this workspace."}
      </p>
      <fieldset
        disabled={busy}
        key={initial ? initial.name + ":" + initial.lastModified : "picker"}
      >
        <legend>Native source files</legend>
        {build && reuse?.application && (
          <button
            onClick={() => {
              epoch.current++;
              setFiles({ ...reuse });
              setReused(true);
              setError("");
            }}
          >
            Use source files from {reuse.application.name}
          </button>
        )}
        {initial ? (
          <div>
            <p>
              Selected application:{" "}
              {files.application?.name || "Choose an application"}
            </p>
            <details>
              <summary>Change native application</summary>
              {field(fields[0])}
            </details>
          </div>
        ) : (
          field(fields[0])
        )}
        {fields.slice(1, 3).map(field)}
        <details>
          <summary>Include saved commissioning settings</summary>
          <p>
            Choose both parameter files from the same backup as the application.
            Omitting them opens the stored application defaults.
          </p>
          {fields.slice(3).map(field)}
          {!pair && (
            <p role="status">Choose the matching parameter file to continue.</p>
          )}
        </details>
        {build ? (
          <NativeCafBuild
            key={epoch.current + ":" + build.dirty}
            files={files}
            document={build}
            context={context}
            ready={Boolean(
              files.application && files.release && files.catalog && pair,
            )}
          />
        ) : (
          <button
            disabled={
              !files.application || !files.release || !files.catalog || !pair
            }
            onClick={convert}
          >
            Convert and open CAF
          </button>
        )}
      </fieldset>
      {busy && <p role="status">Reconstructing the engineering file…</p>}
      {error && <p role="alert">{error}</p>}
    </details>
  );
  function field([key, label, accept]: (typeof fields)[number]) {
    const input = (
      <label key={key}>
        {label}
        <input
          type="file"
          accept={accept || undefined}
          onChange={(e) => {
            const file = e.target.files?.[0];
            epoch.current++;
            setError("");
            setFiles((previous) => ({ ...previous, [key]: file }));
          }}
        />
      </label>
    );
    if (reused && reuse?.[key] && files[key] === reuse[key]) {
      return (
        <details key={key}>
          <summary>
            {label} · {files[key]?.name}
          </summary>
          {input}
        </details>
      );
    }
    return input;
  }
}
