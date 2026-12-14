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
