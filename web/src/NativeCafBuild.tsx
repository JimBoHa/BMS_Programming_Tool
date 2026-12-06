import { useEffect, useRef, useState } from "react";
import { api, apiBlobDocument, saveBlob } from "./api";
import { sha256Blob } from "./activityContracts";
import type { NativeFiles } from "./NativeCafOpen";

export type BuildDocument = { file: File; sha256: string; dirty: boolean };
type Review = {
  review_sha256: string;
  output_sha256: string;
  encoding: string;
  input_sha256: Record<string, string>;
  field_writes: boolean;
  firmware_startup_verified: boolean;
  changes: {
    ref: string;
    property: number;
    values: { field: string; old: number | boolean; new: number | boolean }[];
  }[];
};
const digest = (v: unknown) =>
  typeof v === "string" && /^[a-f0-9]{64}$/.test(v);

export function NativeCafBuild({
  files,
  document,
  ready,
  context,
}: {
  files: NativeFiles;
  document: BuildDocument;
  ready: boolean;
  context: () => string;
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const epoch = useRef(0);
  useEffect(
    () => () => {
      epoch.current++;
    },
    [],
  );
  async function run(save: boolean) {
    if (!ready || document.dirty || busy || (save && !review)) return;
    const owner = context(),
      token = ++epoch.current;
    const current = () => token === epoch.current && context() === owner;
    setBusy(true);
    setNotice("");
    setError("");
    if (!save) setReview(null);
    try {
      const all = { ...files, edited: document.file };
      const chosen = Object.entries(all).filter(
        (v): v is [string, File] => !!v[1],
      );
      const form = new FormData();
      for (const [key, file] of chosen) form.append(key, file);
      const path = "/caf/native-files/compile";
      if (!save) {
        const result: Review = await api(path, form);
        if (
          !digest(result.review_sha256) ||
          !digest(result.output_sha256) ||
          result.input_sha256?.edited !== document.sha256 ||
          !Array.isArray(result.changes) ||
          Object.keys(result.input_sha256).length !== chosen.length ||
          result.field_writes !== false ||
          result.firmware_startup_verified !== false ||
          !["moi-v2", "gzip-moi-v2"].includes(result.encoding)
        )
          throw new Error("The native review could not be tied to this CAF.");
        for (const [name, file] of chosen)
          if ((await sha256Blob(file)) !== result.input_sha256[name])
            throw new Error(
              "File identity changed. Review the current files again.",
            );
        if (current()) setReview(result);
      } else if (review) {
        form.append("review_sha256", review.review_sha256);
        const { blob, headers } = await apiBlobDocument(path, form);
        if (
          headers.get("X-Review-SHA256") !== review.review_sha256 ||
          headers.get("X-Native-Output-SHA256") !== review.output_sha256 ||
          (await sha256Blob(blob)) !== review.output_sha256
        )
          throw new Error(
            "Native copy failed verification against the reviewed output.",
          );
        if (!current()) return;
        const filename =
          document.file.name.replace(/\.caf$/i, "") +
          "-reviewed." +
          (review.encoding === "gzip-moi-v2" ? "moz" : "moi");
        saveBlob(blob, filename);
        setNotice("Browser download requested for " + filename + ".");
      }
    } catch (e) {
      if (current()) {
        setReview(null);
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      if (current()) setBusy(false);
    }
  }
  return (
    <div>
      {document.dirty && (
        <p role="status">
          Save and reopen the edited CAF copy to include its current drafts.
        </p>
      )}
      <button
        disabled={!ready || busy || document.dirty}
        onClick={() => run(false)}
      >
        Review native copy
      </button>
      {busy && (
        <p role="status">
          Checking source records and rebuilding the application…
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {review && (
        <section aria-label="Reviewed native application copy">
          <p>
            {review.changes.length
              ? `${review.changes.length} changed ${review.changes.length === 1 ? "property" : "properties"} verified in the reconstructed CAF.`
              : "No property changes. The native copy matches the effective source byte for byte."}
          </p>
          {review.changes.length > 0 && (
            <div
              className="table-scroll native-caf-differences"
              tabIndex={0}
              role="region"
              aria-label="Changed property values"
            >
              <table>
                <thead>
                  <tr>
                    <th>Object reference</th>
                    <th>Property</th>
                    <th>Field</th>
                    <th>Original</th>
                    <th>Edited</th>
                  </tr>
                </thead>
                <tbody>
                  {review.changes.flatMap((row) =>
                    row.values.map((v) => (
                      <tr
                        key={JSON.stringify([row.ref, row.property, v.field])}
                      >
                        <td>{row.ref}</td>
                        <td>{row.property}</td>
                        <td>{v.field}</td>
                        <td>{String(v.old)}</td>
                        <td>{String(v.new)}</td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          )}
          <p>
            Saving creates a local engineering file. Controller startup requires
            a separate field verification.
          </p>
          <button disabled={busy} onClick={() => run(true)}>
            Save reviewed native copy
          </button>
        </section>
      )}
      {notice && <p role="status">{notice}</p>}
    </div>
  );
}
