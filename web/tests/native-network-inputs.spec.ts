import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { expect } from "@playwright/test";
import {
  nativeBase,
  openSnapshot,
  snapshotFixture,
} from "./native-snapshot-restore-browser-fixture";

const base = nativeBase + "/network-inputs";
const test = snapshotFixture();
test("inspect, compare and reopen network input priorities in the restore workflow", async ({
  page,
  snapshot,
}) => {
  const { seeded } = snapshot;
  const { panel } = await openSnapshot(page, seeded);
  const section = panel.getByRole("region", {
    name: "Network input command readings",
  });
  const capture = seeded.original;
  const baseline = "a".repeat(32),
    next = "b".repeat(32);
  const readings = new Map<string, string>();
  const field: string[] = [];
  let wrong = false;
  await page.route("**" + base + "/**", async (route) => {
    const url = new URL(route.request().url()).pathname;
    let raw: string;
    if (url.endsWith("/read")) {
      const request = route.request().postDataJSON();
      expect(request).not.toHaveProperty("source_kind");
      expect(request).toMatchObject({
        ...seeded.target,
        capture_id: capture.id,
        snapshot_sha256: capture.snapshot_evidence_sha256,
        offset: 0,
        limit: 16,
      });
      const compared = !!request.baseline_id;
      if (compared) expect(request.baseline_id).toBe(baseline);
      field.push(request.operation_id);
      const slots = Array.from(
        { length: 16 },
        () =>
          ({ type: "null", value: null }) as {
            type: string;
            value: number | null;
          },
      );
      const active = { type: "real", value: 0 };
      if (!compared) slots[7] = active;
      const modeSlots = Array.from({ length: 16 }, (_, i) =>
        i === 14
          ? { type: "unsigned", value: compared ? 2 : 1 }
          : { type: "null", value: null },
      );
      const id = compared ? next : baseline;
      const report = {
        profile: "native-network-input-commands/1",
        read_only: true,
        id,
        evidence_sha256: "c".repeat(64),
        source_sha256: capture.files["3"].sha256,
        selection: {
          target: seeded.target,
          capture_id: wrong ? next : capture.id,
          snapshot_sha256: capture.snapshot_evidence_sha256,
          offset: 0,
          limit: 16,
          scope: "root-exposed-commandable-file-3",
        },
        finished_at: "2026-01-01T10:00:00Z",
        input_count: 2,
        unclassified_root_inputs: [],
        baseline_id: compared ? baseline : null,
        points: [
          {
            object: "analog-value,11",
            name: "Room target",
            verified: true,
            unavailable: {},
            power_failure_setting: compared
              ? { status: "unavailable", reason: "property: unknown-property" }
              : { status: "read", selected: [16] },
            values: {
              "present-value": compared ? 21 : 0,
              "relinquish-default": 21,
              "priority-array": slots,
            },
          },
          {
            object: "multi-state-value,12",
            name: "Operating mode",
            verified: true,
            unavailable: {},
            values: {
              "present-value": compared ? 2 : 1,
              "relinquish-default": 3,
              "priority-array": modeSlots,
              "state-text": compared
                ? ["Ready", "Standby", ""]
                : ["Automatic", "Idle", ""],
            },
          },
        ],
        comparison: compared
          ? [
              {
                object: "analog-value,11",
                status: "changed",
                priority_changes: [
                  { priority: 8, before: active, after: slots[7] },
                ],
                changed_fields: ["present-value"],
              },
              {
                object: "multi-state-value,12",
                status: "changed",
                priority_changes: [
                  {
                    priority: 15,
                    before: { type: "unsigned", value: 1 },
                    after: modeSlots[14],
                  },
                ],
                previous_state_text: ["Automatic", "Idle", ""],
                changed_fields: ["present-value", "state-text"],
              },
            ]
          : null,
      };
      raw = JSON.stringify(report);
      if (!wrong) readings.set(id, raw);
    } else if (url.includes("/history/")) {
      raw = JSON.stringify(
        Array.from(readings.keys())
          .reverse()
          .map((id) => ({
            id,
            finished_at: "2026-01-01T10:00:00Z",
            offset: 0,
            limit: 16,
            verified: 2,
            points: 2,
          })),
      );
    } else raw = readings.get(url.split("/").at(-1)!)!;
    await route.fulfill({
      contentType: "application/json",
      headers: {
        "X-Studio-Artifact-Sha256": createHash("sha256")
          .update(raw)
          .digest("hex"),
      },
      body: raw,
    });
  });
  const summary = panel.getByText(
    "Check network inputs before and after restart",
    { exact: true },
  );
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(
    section.getByRole("button", { name: "Compare with baseline" }),
  ).toBeDisabled();
  await section.getByRole("button", { name: "List saved readings" }).click();
  await expect(section.getByRole("status")).toContainText("No saved readings");
  expect(field).toHaveLength(0);
  await section.getByRole("button", { name: "Read network inputs" }).click();
  await expect(section.getByRole("table")).toContainText("P8 0");
  await expect(section.getByRole("table")).toContainText("P16 selected");
  const mode = section.getByRole("row", { name: /Operating mode/ });
  await expect(
    mode.getByRole("cell", { name: "Automatic (1)", exact: true }),
  ).toBeVisible();
  await expect(
    mode.getByRole("cell", { name: "3", exact: true }),
  ).toBeVisible();
  await expect(mode).toContainText("P15 Automatic (1)");
  await expect(section.getByRole("table")).toContainText(
    "P8 active outside this setting",
  );
  await section.getByRole("button", { name: "Compare with baseline" }).click();
  await expect(section.getByRole("table")).toContainText("P8 0 → Released");
  await expect(mode).toContainText("P15 Standby (2)");
  await expect(mode).toContainText("P15 Automatic (1) → Standby (2)");
  await expect(section.getByRole("table")).toContainText(
    "Unavailable · property: unknown-property",
  );
  await expect(section.getByRole("table")).toContainText(
    "Other changes: present-value",
  );
  const delivery = page.waitForEvent("download");
  await section.getByRole("button", { name: "Save exact reading" }).click();
  const download = await delivery;
  expect(await readFile((await download.path())!, "utf8")).toBe(
    readings.get(next),
  );
  await section.getByRole("button", { name: "List saved readings" }).click();
  await section.getByLabel("Baseline reading").selectOption(baseline);
  await section.getByRole("button", { name: "Open saved reading" }).click();
  await expect(section.getByRole("table")).toContainText("P8 0");
  expect(field).toHaveLength(2);
  wrong = true;
  await section.getByRole("button", { name: "Compare with baseline" }).click();
  await expect(section.getByRole("status")).toContainText("does not match");
  wrong = false;
  await section.getByRole("button", { name: "Compare with baseline" }).click();
  await expect(section.getByRole("table")).toContainText("P8 0 → Released");
  await section.getByRole("table").scrollIntoViewIfNeeded();
});

test("local captures permit only local network input history while disconnected", async ({
  page,
  snapshot,
}) => {
  const { panel } = await openSnapshot(page, snapshot.seeded, true, false);
  const calls: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes(base + "/read")) calls.push(r.url());
  });
  await panel
    .getByText("Check network inputs before and after restart", { exact: true })
    .click();
  const area = panel.getByRole("region", {
    name: "Network input command readings",
  });
  await expect(
    area.getByRole("button", { name: "Read network inputs" }),
  ).toBeDisabled();
  await area.getByRole("button", { name: "List saved readings" }).click();
  await expect(area.getByRole("status")).toContainText("No saved readings");
  expect(calls).toEqual([]);
});
