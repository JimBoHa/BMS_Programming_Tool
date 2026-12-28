import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { test, expect, type Page } from "./nativeScheduleWriteFixture";
import { python } from "./native-connection-fixture";
import { openNativeCompiler } from "./workspace-navigation";

function seed(directory: string) {
  return JSON.parse(
    python(
      `
import asyncio,json,sys,pytest
from contextlib import aclosing
from pathlib import Path
from tests.test_native_applications import native_link
from tests.test_native_inline_monitor import observation_peer
from tests.test_native_inline_sequence import authored_source
from tests.test_native_inline_activity_drawing import drawing_source
async def main():
 with pytest.MonkeyPatch.context() as patch:
  async with aclosing(native_link.__wrapped__(Path(sys.argv[1]),patch)) as fixture:
   peer,_,_,service,target=await anext(fixture)
   observation_peer(peer,"")
   peer.files=authored_source(catalog=True,wide=True)
   donor=await service.capture(**target,operation_id="capture-primitives")
   peer.files=drawing_source(root_layout=True)
   source=await service.capture(**target,operation_id="capture-inline-source")
   print(json.dumps({"source":source["id"],"donor":donor["id"]}))
asyncio.run(main())
`,
      directory,
    )
      .trim()
      .split("\n")
      .at(-1)!,
  );
}
async function openDraft(page: Page, directory: string) {
  const data = seed(directory);
  await page.goto("/");
  await page
    .getByRole("button", { name: "New application", exact: true })
    .click();
  await openNativeCompiler(page);
  const panel = page.getByRole("region", {
    name: "Native backup default compiler",
    exact: true,
  });
  await panel
    .getByLabel("Retained native backup", { exact: true })
    .selectOption(data.source);
  await panel
    .getByRole("button", {
      name: "Inspect retained native backup",
      exact: true,
    })
    .click();
  await panel
    .getByText("Draft an inline reheat program", { exact: true })
    .click();
  await panel
    .getByLabel("Logic block source", { exact: true })
    .selectOption(data.donor);
  await panel
    .getByLabel("First new object instance", { exact: true })
    .fill("200");
  return { panel, data };
}
test("review and save a grouped native control draft with the field connection closed", async ({
  page,
  nativeScheduleWriteServer,
}, testInfo) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  await panel
    .getByLabel("Program purpose", { exact: true })
    .selectOption("control");
  const review = page.waitForResponse(
    (r) =>
      r.url().endsWith("/inline-sequence/draft/review") &&
      r.request().method() === "POST",
  );
  const button = panel.getByRole("button", {
    name: "Review local program",
    exact: true,
  });
  await button.focus();
  await page.keyboard.press("Enter");
  const response = await review;
  expect(response.status()).toBe(200);
  const r = await response.json();
  expect(r.sampling).toBe("clock-edge");
  expect(r.layout).toBe("ordered-activities");
  expect(r.compilation.activity_layout.record_order).toBe("parent-first");
  expect(r.production_transfer_qualified).toBe(false);
  expect(r.controller_queries).toBe(false);
  expect(r.identifier_counts.added).toBeGreaterThan(0);
  expect(r.identifier_counts.removed).toBe(0);
  const counts = panel.getByText("Object identifiers in the program files", {
    exact: true,
  });
  await counts.focus();
  await page.keyboard.press("Enter");
  const identifiers = panel.getByRole("table", {
    name: "Program object identifier counts",
  });
  await expect(
    identifiers
      .getByRole("row", { name: /Distinct identifiers/ })
      .getByRole("cell"),
  ).toHaveText([
    String(r.identifier_counts.original.distinct),
    String(r.identifier_counts.proposed.distinct),
  ]);
  await expect(
    panel
      .getByRole("status")
      .filter({ hasText: "verified signal connections" }),
  ).toContainText("protected heat command");
  const image = testInfo.outputPath("reviewed-inline-draft.png");
  await page.screenshot({ path: image });
  await testInfo.attach("Reviewed inline draft", {
    path: image,
    contentType: "image/png",
  });
  const desktop = page.viewportSize()!;
  await page.setViewportSize({ width: 390, height: 844 });
  await identifiers.scrollIntoViewIfNeeded();
  await expect(
    identifiers.getByRole("columnheader", { name: "Reviewed program" }),
  ).toBeInViewport();
  await page.screenshot({
    path: testInfo.outputPath("reviewed-identifiers-mobile.png"),
  });
  await page.setViewportSize(desktop);
  const file = page.waitForEvent("download");
  await panel
    .getByRole("button", { name: "Save reviewed program file", exact: true })
    .click();
  const dl = await file;
  expect(dl.suggestedFilename()).toBe("inline-reheat-control.moi");
  expect(
    createHash("sha256")
      .update(await readFile((await dl.path())!))
      .digest("hex"),
  ).toBe(r.compilation.candidate_sha256);
  await expect(
    panel.getByText("Saved the reviewed local program file.", { exact: true }),
  ).toBeVisible();
  await panel
    .getByLabel("Airflow sampling", { exact: true })
    .selectOption("paired");
  await expect(
    panel.getByRole("button", {
      name: "Save reviewed program file",
      exact: true,
    }),
  ).toHaveCount(0);
  const priorReview = page.waitForResponse(
    (response) =>
      response.url().endsWith("/inline-sequence/draft/review") &&
      response.request().method() === "POST",
  );
  await panel
    .getByRole("button", { name: "Review local program", exact: true })
    .click();
  const prior = await (await priorReview).json();
  expect(prior.sampling).toBeUndefined();
  expect(prior.compilation.candidate_sha256).not.toBe(
    r.compilation.candidate_sha256,
  );
  const sampler = panel.getByRole("combobox", { name: "Airflow sampling" });
  await sampler.focus();
  await expect(sampler).toBeFocused();
  await sampler.selectOption("completed-second");
  await expect(panel.getByText(/Uses the last airflow reading/)).toBeVisible();
  await expect(
    panel.getByRole("button", { name: "Save reviewed program file" }),
  ).toHaveCount(0);
  const completedReview = page.waitForResponse(
    (response) =>
      response.url().endsWith("/inline-sequence/draft/review") &&
      response.request().method() === "POST",
  );
  await panel
    .getByRole("button", { name: "Review local program", exact: true })
    .click();
  const completed = await (await completedReview).json();
  expect(completed.sampling).toBe("completed-second");
  expect(completed.controller_queries).toBe(false);
  expect(completed.production_transfer_qualified).toBe(false);
  expect(completed.compilation.candidate_sha256).not.toBe(
    prior.compilation.candidate_sha256,
  );
  await sampler.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("completed-second.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await sampler.scrollIntoViewIfNeeded();
  await expect(sampler).toBeInViewport();
  await page.screenshot({
    path: testInfo.outputPath("completed-second-mobile.png"),
  });
  await page.setViewportSize(desktop);
  await expect(
    panel.getByRole("button", {
      name: "Save reviewed program file",
      exact: true,
    }),
  ).toBeEnabled();
  await panel
    .getByLabel("Drawing layout", { exact: true })
    .selectOption("flat");
  await expect(
    panel.getByRole("button", { name: "Review local program", exact: true }),
  ).toBeEnabled();
  await expect(
    panel.getByRole("button", {
      name: "Save reviewed program file",
      exact: true,
    }),
  ).toHaveCount(0);
});
test("separate timers require a fresh offline review before saving", async ({
  page,
  nativeScheduleWriteServer,
}, testInfo) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  const sampler = panel.getByRole("combobox", { name: "Airflow sampling" });
  const review = panel.getByRole("button", { name: "Review local program" });
  const save = panel.getByRole("button", { name: /Save reviewed/ });
  await sampler.selectOption("completed-second");
  await review.click();
  await expect(save).toBeEnabled();
  await sampler.focus();
  await expect(sampler).toBeFocused();
  await sampler.pressSequentially("Last reading,");
  await expect(sampler).toHaveValue("guarded-second");
  await expect(save).toHaveCount(0);
  await expect(
    panel.getByText(/clock that stalls for two seconds/),
  ).toBeVisible();
  const pending = page.waitForResponse((response) =>
    response.url().endsWith("/inline-sequence/draft/review"),
  );
  await review.focus();
  await review.press("Enter");
  const result = await (await pending).json();
  expect(result.sampling).toBe("guarded-second");
  expect(result.controller_queries).toBe(false);
  expect(result.production_transfer_qualified).toBe(false);
  await expect(save).toBeEnabled();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await sampler.focus();
    await sampler.scrollIntoViewIfNeeded();
    await expect(sampler).toBeInViewport({ ratio: 1 });
    await page.screenshot({
      path: testInfo.outputPath(`separate-timers-${width}.png`),
    });
  }
  await sampler.selectOption("completed-second");
  await expect(save).toHaveCount(0);
  await expect(review).toBeEnabled();
});

test("early taper is bound to the local draft and invalidates a previous review", async ({
  page,
  nativeScheduleWriteServer,
}, testInfo) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  const response = panel.getByLabel("Heating valve response", { exact: true });
  const review = panel.getByRole("button", { name: "Review local program" });
  const save = panel.getByRole("button", { name: /Save reviewed/ });
  const sampler = panel.getByRole("combobox", { name: "Airflow sampling" });
  const donor = panel.getByLabel("Logic block source", { exact: true });
  await sampler.selectOption("alternating-pulses");
  await expect(response).toHaveCount(0);
  await donor.selectOption("built-in");
  await expect(response).toHaveValue("standard");
  await review.click();
  await expect(save).toBeEnabled();
  await response.focus();
  await response.pressSequentially("Early");
  await expect(response).toHaveValue("early");
  await expect(save).toHaveCount(0);
  await expect(panel.getByText(/last 40°F/)).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await response.focus();
    await response.scrollIntoViewIfNeeded();
    await expect(response).toBeFocused();
    await expect(response).toBeInViewport({ ratio: 1 });
    await page.screenshot({
      path: testInfo.outputPath(`early-taper-${width}.png`),
    });
  }
  const pending = page.waitForResponse((res) =>
    res.url().endsWith("/inline-sequence/draft/review"),
  );
  await review.focus();
  await review.press("Enter");
  const draft = await (await pending).json();
  expect(draft.compilation.discharge_response).toEqual({
    profile: "early-taper/1",
    throttle_band_f: 40,
    max_opening_per_tick_pct: 0.125,
    reset_margin_f: 5,
  });
  expect(draft.controller_queries).toBe(false);
  await expect(save).toBeEnabled();
  await expect(
    panel.getByText(/Verify discharge temperature under load/),
  ).toBeVisible();
  await sampler.selectOption("completed-second");
  await expect(save).toHaveCount(0);
  await expect(response).toHaveValue("standard");
  await sampler.selectOption("paired");
  await expect(response).toHaveCount(0);
  await sampler.selectOption("alternating-pulses");
  await expect(response).toHaveValue("standard");
});

test("low gain requires its own review and advertises reduced capacity", async ({
  page,
  nativeScheduleWriteServer,
}, testInfo) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  const response = panel.getByLabel("Heating valve response", { exact: true });
  const review = panel.getByRole("button", { name: "Review local program" });
  const save = panel.getByRole("button", { name: /Save reviewed/ });
  await panel.getByLabel("Airflow sampling").selectOption("alternating-pulses");
  await panel
    .getByLabel("Logic block source", { exact: true })
    .selectOption("built-in");
  await response.selectOption("early");
  await review.click();
  await expect(save).toBeEnabled();
  await response.focus();
  await response.pressSequentially("Low");
  await expect(response).toHaveValue("low-gain");
  await expect(save).toHaveCount(0);
  await expect(panel.getByText(/52% at 60°F and 8% at 115°F/)).toBeVisible();
  const pending = page.waitForResponse((res) =>
    res.url().endsWith("/inline-sequence/draft/review"),
  );
  await review.focus();
  await review.press("Enter");
  const reply = await pending;
  const request = reply.request().postDataJSON();
  expect(request.low_gain).toBe(true);
  expect(request.early_taper).toBeUndefined();
  const item = await reply.json();
  expect(item.controller_queries).toBe(false);
  expect(item.compilation.discharge_response).toEqual({
    profile: "low-gain/1",
    throttle_band_f: 125,
    max_opening_per_tick_pct: 0.125,
    reset_margin_f: 5,
  });
  await expect(save).toBeEnabled();
  await expect(panel.getByText(/Check warm-up and peak/)).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 920 });
    await response.focus();
    await response.scrollIntoViewIfNeeded();
    await expect(response).toBeFocused();
    await expect(response).toBeInViewport({ ratio: 1 });
    await page.screenshot({
      path: testInfo.outputPath(`low-gain-${width}.png`),
    });
  }
  await response.selectOption("standard");
  await expect(save).toHaveCount(0);
  await expect(panel.getByText(/Check warm-up and peak/)).toHaveCount(0);
});

test("alternating pulses require a new local review", async ({
  page,
  nativeScheduleWriteServer,
}, testInfo) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  const sampler = panel.getByRole("combobox", { name: "Airflow sampling" });
  const review = panel.getByRole("button", { name: "Review local program" });
  const save = panel.getByRole("button", { name: /Save reviewed/ });
  await sampler.selectOption("completed-second");
  await review.click();
  await expect(save).toBeEnabled();
  await sampler.focus();
  await sampler.pressSequentially("Alternating");
  await expect(sampler).toHaveValue("alternating-pulses");
  await expect(save).toHaveCount(0);
  await expect(panel.getByText(/two pulse timers/)).toBeVisible();
  const pending = page.waitForResponse((response) =>
    response.url().endsWith("/inline-sequence/draft/review"),
  );
  await review.focus();
  await review.press("Enter");
  const result = await (await pending).json();
  expect(result.sampling).toBe("alternating-pulses");
  expect(result.controller_queries).toBe(false);
  expect(result.production_transfer_qualified).toBe(false);
  await expect(save).toBeEnabled();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await sampler.focus();
    await sampler.scrollIntoViewIfNeeded();
    await expect(sampler).toBeFocused();
    await expect(sampler).toBeInViewport({ ratio: 1 });
    await page.screenshot({
      path: testInfo.outputPath(`alternating-pulses-${width}.png`),
    });
  }
  await sampler.selectOption("completed-second");
  await expect(save).toHaveCount(0);
});

test("changing to built-in blocks invalidates the archive review and exports a local copy", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  const button = panel.getByRole("button", {
    name: "Review local program",
    exact: true,
  });
  await button.click();
  await expect(
    panel.getByRole("button", { name: /Save reviewed/ }),
  ).toBeVisible();
  const select = panel.getByLabel("Logic block source", { exact: true });
  await select.selectOption("built-in");
  await expect(button).toBeVisible();
  const pending = page.waitForResponse((r) =>
    r.url().endsWith("/inline-sequence/draft/review"),
  );
  await button.click();
  const response = await pending;
  expect(response.status()).toBe(200);
  const review = await response.json();
  expect(review.primitive_catalogue).toBe("inline-primitives-62/1");
  expect(review.prototype_capture_id).toBeUndefined();
  const copied = page.waitForEvent("download");
  await panel.getByRole("button", { name: /Save reviewed/ }).click();
  const file = await (await copied).path();
  expect(
    createHash("sha256")
      .update(await readFile(file!))
      .digest("hex"),
  ).toBe(review.compilation.candidate_sha256);
});

test("a late draft review cannot save after editing the sample allocation", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel } = await openDraft(page, nativeScheduleWriteServer.directory);
  let release!: () => void, started!: () => void;
  const wait = new Promise<void>((r) => (release = r)),
    got = new Promise<void>((r) => (started = r));
  const route = "**/inline-sequence/draft/review";
  await page.route(route, async (r) => {
    const response = await r.fetch();
    started();
    await wait;
    await r.fulfill({ response });
  });
  await panel
    .getByRole("button", { name: "Review local program", exact: true })
    .click();
  await got;
  await panel
    .getByLabel("First new object instance", { exact: true })
    .fill("201");
  const late = page.waitForResponse((r) =>
    r.url().endsWith("/inline-sequence/draft/review"),
  );
  release();
  await late;
  await expect(
    panel.getByRole("button", {
      name: "Save reviewed program file",
      exact: true,
    }),
  ).toHaveCount(0);
  await expect(
    panel.getByRole("button", { name: "Review local program", exact: true }),
  ).toBeEnabled();
  await page.unroute(route);
  await panel
    .getByLabel("First new object instance", { exact: true })
    .fill("4194303");
  await expect(
    panel.getByRole("button", { name: "Review local program", exact: true }),
  ).toBeDisabled();
});

function fanBackup(directory: string, mode: string) {
  return JSON.parse(
    python(
      `
import asyncio,json,sys,pytest
from contextlib import aclosing
from pathlib import Path
from tests.test_native_applications import native_link
from tests.test_native_inline_monitor import observation_peer
from tests.test_native_parallel_inputs import wired,sample,speed_source,zone_source,follower
async def main():
 with pytest.MonkeyPatch.context() as patch:
  async with aclosing(native_link.__wrapped__(Path(sys.argv[1]),patch)) as fixture:
   peer,_,_,service,target=await anext(fixture)
   observation_peer(peer,"",model="MS-VMA1630-0")
   mode=sys.argv[2]
   files={"relay":sample,"variable-speed":lambda:speed_source(contact=1),"zone-state":zone_source,"follower":follower,"missing":sample,"settings":sample}[mode]()
   peer.files=wired(files,missing=mode=="missing")
   if mode=="settings":
    from tests.test_native_output_inspection_api import saved_analog_demo
    peer.files=saved_analog_demo(peer.files)
   source=await service.capture(**target,operation_id="fan-source")
   peer.files=wired(sample())
   other=await service.capture(**target,operation_id="different-fan-source")
   print(json.dumps({"source":source["id"],"other":other["id"]}))
asyncio.run(main())
`,
      directory,
      mode,
    )
      .trim()
      .split("\n")
      .at(-1)!,
  );
}

async function inspectFan(page: Page, directory: string, mode: string) {
  const seed = fanBackup(directory, mode);
  await page.goto("/");
  await page
    .getByRole("button", { name: "New application", exact: true })
    .click();
  await openNativeCompiler(page);
  const panel = page.getByRole("region", {
    name: "Native backup default compiler",
    exact: true,
  });
  const archive = panel.getByLabel("Retained native backup", { exact: true });
  await archive.selectOption(seed.source);
  await panel
    .getByRole("button", {
      name: "Inspect retained native backup",
      exact: true,
    })
    .click();
  const toggle = panel.getByText(
    "Draft a parallel fan-powered reheat program",
    { exact: true },
  );
  if (mode !== "missing") {
    await toggle.focus();
    await expect(toggle).toBeFocused();
    await page.keyboard.press("Enter");
  }
  return { panel, archive, toggle, other: seed.other };
}

for (const [mode, label] of [
  ["relay", "Relay fan"],
  ["variable-speed", "Variable-speed fan"],
  ["zone-state", "Zone-state fan"],
  ["follower", "Follower with local fan proof"],
]) {
  test(
    "review the " + mode + " fan and valve assignments offline",
    async ({ page, nativeScheduleWriteServer }, info) => {
      const { panel } = await inspectFan(
        page,
        nativeScheduleWriteServer.directory,
        mode,
      );
      await expect(
        panel.getByRole("heading", { name: label + " · Saved wiring" }),
      ).toBeVisible();
      const table = panel.getByRole("table", {
        name: "Saved fan and heating assignments",
      });
      await expect(
        table.getByRole("row", { name: /Current switch/ }),
      ).toContainText(mode === "variable-speed" ? "UI IN1" : "UI IN2");
      await expect(
        table.getByRole("row", { name: /Fan output/ }),
      ).toContainText(mode === "variable-speed" ? "SF-O" : "SF-C");
      await expect(panel.getByLabel("Drawing layout")).toHaveCount(0);
      await expect(
        panel.getByText("Draft an inline reheat program", { exact: true }),
      ).toHaveCount(0);
      if (mode === "follower") {
        await panel
          .getByText("Saved master references", { exact: true })
          .click();
        await expect(
          panel.getByRole("row", { name: /MSTRHTG-O/ }),
        ).toContainText("analog-output,");
      }
      const review = panel.getByRole("button", {
        name: "Review local program",
        exact: true,
      });
      const save = panel.getByRole("button", {
        name: "Save reviewed program file",
        exact: true,
      });
      const first = panel.getByLabel("First new object instance", {
        exact: true,
      });
      await first.fill("24000");
      if (mode === "relay")
        await panel.getByLabel("Program purpose").selectOption("control");
      const result = page.waitForResponse((r) =>
        r.url().endsWith("/inline-sequence/draft/review"),
      );
      await review.focus();
      await page.keyboard.press("Enter");
      const reply = await result;
      expect(reply.status()).toBe(200);
      const data = await reply.json();
      expect(data.parallel_archive.fan_mode).toBe(mode);
      expect(data.parallel_fan).toBe(true);
      expect(data.physical_proof_verified).toBe(false);
      expect(data.production_transfer_qualified).toBe(false);
      await expect(save).toBeEnabled();
      const settings = panel.getByRole("table", { name: /Draft adjustments/ });
      await expect(
        settings.getByRole("row", { name: /MAX-DA-T/ }),
      ).toContainText("analog-value,24001");
      await expect(
        settings.getByRole("row", { name: /VLV-LOCKOUT-CFM/ }),
      ).toContainText("30 CFM");
      if (mode === "relay") {
        await expect(
          panel.getByText(/The fan wiring stays in place/),
        ).toBeVisible();
        const file = page.waitForEvent("download");
        await save.click();
        const download = await file;
        expect(download.suggestedFilename()).toBe(
          "parallel-reheat-control.moi",
        );
        expect(
          createHash("sha256")
            .update(await readFile((await download.path())!))
            .digest("hex"),
        ).toBe(data.compilation.candidate_sha256);
        await table.scrollIntoViewIfNeeded();
        await page.screenshot({ path: info.outputPath("fan-review.png") });
        await page.setViewportSize({ width: 390, height: 844 });
        for (const [idx, view] of [table, settings].entries()) {
          await view.scrollIntoViewIfNeeded();
          await expect(view).toBeInViewport();
          await page.screenshot({
            path: info.outputPath("fan-table-" + idx + ".png"),
          });
          expect(
            await view.evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
          ).toBe(true);
        }
      }
      await first.fill("24100");
      await expect(save).toHaveCount(0);
      await expect(settings).toHaveCount(0);
      await expect(review).toBeEnabled();
    },
  );
}

test("explain missing fan current without offering a local draft", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel, toggle } = await inspectFan(
    page,
    nativeScheduleWriteServer.directory,
    "missing",
  );
  await expect(panel.getByText(/Parallel draft unavailable/)).toContainText(
    "SF-S",
  );
  await expect(toggle).toHaveCount(0);
  await expect(
    panel.getByRole("button", { name: "Review local program" }),
  ).toHaveCount(0);
});

for (const mismatch of ["fan contact", "repeated setting object"]) {
  test(
    "reject a changed " + mismatch + " in the reviewed copy",
    async ({ page, nativeScheduleWriteServer }) => {
      const { panel } = await inspectFan(
        page,
        nativeScheduleWriteServer.directory,
        "relay",
      );
      await page.route("**/inline-sequence/draft/review", async (route) => {
        const response = await route.fetch();
        const json = await response.json();
        if (mismatch === "fan contact")
          json.compilation.points.fan_status = "binary-input,123";
        else
          json.compilation.new_avs["MAX-DA-T"].object =
            json.compilation.new_avs["VLV-LOCKOUT-CFM"].object;
        await route.fulfill({ response, json });
      });
      await panel.getByRole("button", { name: "Review local program" }).click();
      await expect(
        panel.getByText(
          "The returned draft does not match this archive and selection.",
        ),
      ).toBeVisible();
      await expect(
        panel.getByRole("button", { name: "Save reviewed program file" }),
      ).toHaveCount(0);
    },
  );
}

const outputRoute = "**/native-application/inspection/output-settings";
const settingsLabel = "Compare saved output settings";
const settingsTable = "Output assignments and restore settings";
test("compare changed actuator endpoints without opening a field connection", async ({
  page,
  nativeScheduleWriteServer,
}, info) => {
  const { panel, toggle } = await inspectFan(
    page,
    nativeScheduleWriteServer.directory,
    "settings",
  );
  await toggle.click();
  const action = panel.getByText(settingsLabel, { exact: true });
  await action.focus();
  await expect(action).toBeFocused();
  await page.keyboard.press("Enter");
  const table = panel.getByRole("table", { name: settingsTable });
  const valve = table.getByRole("row", { name: /HTG-O/ });
  await expect(valve).toContainText("Changed");
  await expect(valve).toContainText("AO 16");
  await expect(valve.getByRole("cell").first()).toContainText("100 → 0");
  await expect(valve.getByRole("cell").first()).toContainText("Decreasing");
  await expect(valve.getByRole("cell").last()).toContainText("15 → 95");
  await expect(valve.getByRole("cell").last()).toContainText("Increasing");
  await expect(valve.getByRole("cell").last()).toContainText("Stroke 80 s");
  await expect(table.getByRole("row", { name: /SF-C/ })).toContainText(
    "BO OUT1",
  );
  await expect(panel.getByText(/Local backup · device,5136/)).toBeVisible();
  for (const [width, height] of [
    [1440, 1000],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    await table.scrollIntoViewIfNeeded();
    await expect
      .poll(() =>
        table.evaluate(
          (el) =>
            el.scrollWidth <= el.clientWidth + 1 &&
            el.getBoundingClientRect().right <= window.innerWidth,
        ),
      )
      .toBe(true);
    await page.screenshot({
      path: info.outputPath("outputs-" + width + ".png"),
    });
  }
  await action.focus();
  await page.keyboard.press("Enter");
  await expect(table).toBeHidden();
});
for (const problem of ["stale", "range", "write", "changed", "rejected"]) {
  test(
    "ignore " + problem + " output evidence and allow a fresh inspection",
    async ({ page, nativeScheduleWriteServer }) => {
      const { panel } = await inspectFan(
        page,
        nativeScheduleWriteServer.directory,
        "settings",
      );
      await page.route(
        outputRoute,
        async (route) => {
          if (problem === "rejected") {
            await route.fulfill({
              status: 422,
              json: { detail: "Unrecognized saved values." },
            });
            return;
          }
          const response = await route.fetch();
          const data = await response.json();
          const h = data.comparison.outputs.find(
            (v: any) => v.saved.name === "HTG-O",
          );
          if (problem === "stale") data.target.address += "a";
          if (problem === "range") h.saved.configured_direction = "decreasing";
          if (problem === "changed") h.changed_fields = [];
          if (problem === "write")
            data.comparison.production_transfer_qualified = true;
          await route.fulfill({ response, json: data });
        },
        { times: 1 },
      );
      await panel.getByText(settingsLabel, { exact: true }).click();
      const compare = panel.getByRole("table", { name: settingsTable });
      await expect(panel.getByRole("alert")).toContainText(
        problem === "rejected"
          ? "Unrecognized saved values"
          : "does not match the selected backup",
      );
      await expect(compare).toHaveCount(0);
      await panel.getByRole("button", { name: "Retry comparison" }).click();
      await expect(compare).toContainText("15 → 95");
      await expect(
        panel.getByRole("button", { name: "Save reviewed program file" }),
      ).toHaveCount(0);
    },
  );
}

test("discard output comparison when the retained archive changes", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel, archive, other } = await inspectFan(
    page,
    nativeScheduleWriteServer.directory,
    "settings",
  );
  let release!: () => void, started!: () => void;
  const waiting = new Promise<void>((done) => (release = done));
  const ready = new Promise<void>((done) => (started = done));
  await page.route(
    outputRoute,
    async (route) => {
      const response = await route.fetch();
      started();
      await waiting;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await panel.getByText(settingsLabel, { exact: true }).click();
  await ready;
  const response = page.waitForResponse(outputRoute);
  await archive.selectOption(other);
  release();
  await response;
  await expect(panel.getByRole("table", { name: settingsTable })).toHaveCount(
    0,
  );
  await expect(panel.getByText(settingsLabel, { exact: true })).toHaveCount(0);
  await panel
    .getByRole("button", {
      name: "Inspect retained native backup",
      exact: true,
    })
    .click();
  await panel.getByText(settingsLabel, { exact: true }).click();
  await expect(
    panel.getByRole("table", { name: settingsTable }),
  ).not.toContainText("15 → 95");
  await expect(panel.getByRole("table", { name: settingsTable })).toContainText(
    "Direction unknown",
  );
});

test("switching archives invalidates an outstanding fan review", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel, other, archive } = await inspectFan(
    page,
    nativeScheduleWriteServer.directory,
    "relay",
  );
  let release!: () => void, started!: () => void;
  const waiting = new Promise<void>((r) => (release = r)),
    phase = new Promise<void>((r) => (started = r));
  await page.route("**/inline-sequence/draft/review", async (route) => {
    const response = await route.fetch();
    started();
    await waiting;
    await route.fulfill({ response });
  });
  await panel.getByRole("button", { name: "Review local program" }).click();
  await phase;
  const response = page.waitForResponse((r) =>
    r.url().endsWith("/inline-sequence/draft/review"),
  );
  await archive.selectOption(other);
  release();
  await response;
  await expect(
    panel.getByRole("button", { name: "Save reviewed program file" }),
  ).toHaveCount(0);
  await expect(
    panel.getByRole("table", { name: "Saved fan and heating assignments" }),
  ).toHaveCount(0);
});

async function reviewFanOutput(
  page: Page,
  directory: string,
  purpose: "observe" | "control",
) {
  const { panel } = await inspectFan(page, directory, "relay");
  const option = panel.getByLabel("Fan command check", { exact: true });
  const review = panel.getByRole("button", { name: "Review local program" });
  const save = panel.getByRole("button", {
    name: "Save reviewed program file",
  });
  if (purpose === "observe") {
    await expect(option).toHaveValue("request");
    await expect(
      panel.getByText(/A higher-priority override can change/),
    ).toBeVisible();
    await review.click();
    await expect(save).toBeEnabled();
    await option.focus();
    await expect(option).toBeFocused();
  }
  await option.selectOption("effective");
  await expect(save).toHaveCount(0);
  await expect(panel.getByText(/If all three are off/)).toBeVisible();
  await panel.getByLabel("Program purpose").selectOption(purpose);
  const result = page.waitForResponse((r) =>
    r.url().endsWith("/inline-sequence/draft/review"),
  );
  await review.click();
  const reply = await result;
  expect(reply.status()).toBe(200);
  expect(reply.request().postDataJSON().check_fan_output).toBe(true);
  const data = await reply.json();
  expect(data.effective_fan_output.object).toBe(
    data.parallel_archive.points.fan_command.object,
  );
  expect(data.effective_fan_output.property).toBe(85);
  expect(data.effective_fan_output.field_verified).toBe(false);
  expect(data.compilation.shadow).toBe(purpose === "observe");
  const status = panel.getByText(/The local drawing reads the present value/);
  await expect(status).toContainText(data.effective_fan_output.reader);
  await expect(save).toBeEnabled();
  return { panel, option, save, data };
}

test("changing fan proof and program purpose invalidates the observation review", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel, save } = await reviewFanOutput(
    page,
    nativeScheduleWriteServer.directory,
    "observe",
  );
  await panel.getByLabel("Program purpose").selectOption("control");
  await expect(save).toHaveCount(0);
});

test("tie an effective fan output check to the reviewed local copy", async ({
  page,
  nativeScheduleWriteServer,
}, info) => {
  const { panel, option, save, data } = await reviewFanOutput(
    page,
    nativeScheduleWriteServer.directory,
    "control",
  );
  const file = page.waitForEvent("download");
  await save.click();
  expect(
    createHash("sha256")
      .update(await readFile((await (await file).path())!))
      .digest("hex"),
  ).toBe(data.compilation.candidate_sha256);
  for (const width of [1260, 390]) {
    await page.setViewportSize({ width, height: 850 });
    await option.evaluate((e) => e.scrollIntoView({ block: "center" }));
    await page.screenshot({
      path: info.outputPath("fan-output-" + width + ".png"),
    });
    await expect(option).toBeInViewport();
    expect(
      await option.evaluate(
        (e) => e.getBoundingClientRect().right <= window.innerWidth,
      ),
    ).toBe(true);
  }
  await option.selectOption("request");
  await expect(save).toHaveCount(0);
  await expect(
    panel.getByText(/The local drawing reads the present value/),
  ).toHaveCount(0);
});

for (const mismatch of [
  "missing reader",
  "wrong output",
  "wrong property",
  "false proof",
  "unlisted reader",
  "unexpected reader",
]) {
  test(
    "reject a fan review with " + mismatch,
    async ({ page, nativeScheduleWriteServer }) => {
      const { panel } = await inspectFan(
        page,
        nativeScheduleWriteServer.directory,
        "variable-speed",
      );
      if (mismatch !== "unexpected reader")
        await panel.getByLabel("Fan command check").selectOption("effective");
      await page.route("**/inline-sequence/draft/review", async (route) => {
        const response = await route.fetch();
        const json = await response.json();
        const src = json.effective_fan_output;
        if (mismatch === "missing reader") delete json.effective_fan_output;
        if (mismatch === "wrong output")
          src.object = json.compilation.points.valve;
        if (mismatch === "wrong property") src.property = 87;
        if (mismatch === "false proof") src.field_verified = true;
        if (mismatch === "unlisted reader")
          src.reader = json.compilation.runtime.fan_output_reader =
            "556,4194302";
        if (mismatch === "unexpected reader")
          json.compilation.runtime.fan_output_reader = "556,4194302";
        await route.fulfill({ response, json });
      });
      await panel.getByRole("button", { name: "Review local program" }).click();
      await expect(
        panel.getByText(
          "The returned draft does not match this archive and selection.",
        ),
      ).toBeVisible();
      await expect(
        panel.getByRole("button", { name: "Save reviewed program file" }),
      ).toHaveCount(0);
    },
  );
}

test("invalidate a fan review when the valve response changes", async ({
  page,
  nativeScheduleWriteServer,
}) => {
  const { panel } = await inspectFan(
    page,
    nativeScheduleWriteServer.directory,
    "zone-state",
  );
  const response = panel.getByLabel("Heating valve response");
  await response.selectOption("early");
  await panel.getByRole("button", { name: "Review local program" }).click();
  const save = panel.getByRole("button", {
    name: "Save reviewed program file",
  });
  await expect(save).toBeEnabled();
  await response.selectOption("low-gain");
  await expect(save).toHaveCount(0);
  await expect(
    panel.getByRole("button", { name: "Review local program" }),
  ).toBeEnabled();
});
