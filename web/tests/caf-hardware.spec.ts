import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import path from "node:path";

const root = path.resolve("..");
const python = path.join(root, ".venv/bin/python");
async function openHardware(page: Page, name: string, buffer: Buffer) {
  const choosing = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: /^Open a CAF file/ }).click();
  await (
    await choosing
  ).setFiles({ name, mimeType: "application/octet-stream", buffer });
  await page
    .getByRole("button", { name: "Hardware mapping", exact: true })
    .click();
  return page.locator(
    '.workspace-page .page-intro input[type=file][accept=".caf"]',
  );
}
function fixture(unsupported = false) {
  return execFileSync(
    python,
    [
      "-c",
      `from tests.test_caf_hardware import fixture; import sys; sys.stdout.buffer.write(fixture(model=${unsupported ? "'Unknown-Controller'" : "'MS-VMA1630-0'"}).original)`,
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
    },
  );
}

test("native CAF terminal review exports real guarded binding changes without opening field access", async ({
  page,
}) => {
  await page.goto("/");
  await openHardware(page, "authored.caf", fixture());
  const panel = page.getByRole("region", {
    name: "Offline CAF hardware bindings",
    exact: true,
  });
  await expect(panel).toContainText("Internal DPT — fixed");
  await panel
    .getByLabel("CAF input to move", { exact: true })
    .selectOption("8-1/0_10");
  await expect(
    panel
      .getByLabel("CAF destination universal input", { exact: true })
      .locator("option"),
  ).toHaveCount(3);
  await panel
    .getByLabel("CAF destination universal input", { exact: true })
    .selectOption("3");
  await panel
    .getByRole("button", { name: "Review CAF terminal edit", exact: true })
    .click();
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toContainText('"native_download": false');
  const pending = page.waitForEvent("download");
  await panel
    .getByRole("button", { name: "Download terminal-edited CAF", exact: true })
    .click();
  const downloaded = await pending;
  expect(downloaded.suggestedFilename()).toBe("authored-hardware.caf");
  const readback = JSON.parse(
    execFileSync(
      python,
      [
        "-c",
        "from pathlib import Path; import sys,json; from bms_tool.caf import CafArchive; from bms_tool.caf_hardware import CafHardwareBindings; from tests.test_caf_hardware import fixture; a=CafArchive(Path(sys.argv[1]).read_bytes()); original=fixture(); expected=original.xml.replace(b'>UI IN1<',b'>UI IN3<').replace(b'<unsignedByte>1</unsignedByte>',b'<unsignedByte>3</unsignedByte>'); print(json.dumps({'exact_xml':a.xml==expected,'slots':[p['slot'] for p in CafHardwareBindings(a).summary()['inputs']]}))",
        (await downloaded.path())!,
      ],
      {
        cwd: root,
        env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
      },
    ).toString(),
  );
  expect(readback).toEqual({ exact_xml: true, slots: [3, 2, 4] });
  await expect(panel).toContainText("Downloaded a separate CAF");
  await expect(
    (await page.request.get("/api/session")).json(),
  ).resolves.toHaveProperty("field_network_open", false);
});

test("unknown controller hardware remains visibly unsupported", async ({
  page,
}) => {
  await page.goto("/");
  await openHardware(page, "unsupported.caf", fixture(true));
  const panel = page.getByRole("region", {
    name: "Offline CAF hardware bindings",
    exact: true,
  });
  await expect(panel).toContainText("Terminal editing unavailable");
  await expect(
    panel.getByRole("button", {
      name: "Review CAF terminal edit",
      exact: true,
    }),
  ).toHaveCount(0);
});

test("late terminal preview cannot replace another CAF archive", async ({
  page,
}) => {
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let started!: () => void;
  const ready = new Promise<void>((resolve) => {
    started = resolve;
  });
  await page.route("**/api/caf/*/hardware/preview", async (route) => {
    const response = await route.fetch();
    started();
    await held;
    await route.fulfill({ response });
  });
  await page.goto("/");
  const picker = await openHardware(page, "first.caf", fixture());
  const panel = page.getByRole("region", {
    name: "Offline CAF hardware bindings",
    exact: true,
  });
  await panel
    .getByLabel("CAF input to move", { exact: true })
    .selectOption("8-1/0_10");
  await panel
    .getByLabel("CAF destination universal input", { exact: true })
    .selectOption("3");
  await panel
    .getByRole("button", { name: "Review CAF terminal edit", exact: true })
    .click();
  await ready;
  page.once("dialog", (dialog) => dialog.accept());
  await picker.setInputFiles({
    name: "second.caf",
    mimeType: "application/octet-stream",
    buffer: fixture(true),
  });
  await expect(panel).toContainText("Terminal editing unavailable");
  release();
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toHaveCount(0);
  await expect(page.getByLabel("Current CAF archive")).toHaveText("second.caf");
});

test("terminal proposals invalidate earlier reviews and can cancel archive replacement", async ({
  page,
}) => {
  await page.goto("/");
  const picker = await openHardware(page, "keep-editing.caf", fixture());
  const panel = page.getByRole("region", {
    name: "Offline CAF hardware bindings",
    exact: true,
  });
  await panel
    .getByLabel("CAF input to move", { exact: true })
    .selectOption("8-1/0_10");
  const destination = panel.getByLabel("CAF destination universal input", {
    exact: true,
  });
  await destination.selectOption("3");
  await panel
    .getByRole("button", { name: "Review CAF terminal edit", exact: true })
    .click();
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toBeVisible();
  await destination.selectOption("1");
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toHaveCount(0);
  await destination.selectOption("3");
  page.once("dialog", (dialog) => dialog.dismiss());
  await picker.setInputFiles({
    name: "discarded.caf",
    mimeType: "application/octet-stream",
    buffer: fixture(true),
  });
  await expect(page.getByLabel("Current CAF archive")).toHaveText(
    "keep-editing.caf",
  );
  await expect(destination).toHaveValue("3");
  await expect(panel).toContainText(
    "Current terminal proposal has not been exported.",
  );
});

test("CV output remap and fan proof share a source and discard stale reviews", async ({
  page,
}) => {
  const buffer = execFileSync(
    python,
    [
      "-c",
      "from tests.test_caf_fan_interlock import example,fixture;import sys;sys.stdout.buffer.write(fixture(example()).original)",
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
    },
  );
  await page.goto("/");
  await openHardware(page, "parallel.caf", buffer);
  const panel = page.getByRole("region", {
    name: "Offline CAF hardware bindings",
  });
  await panel.getByLabel("CAF point to move").selectOption("8-1/1_50");
  const destination = panel.getByLabel("CAF destination terminal");
  await expect(destination.locator("option")).toHaveCount(3);
  await destination.selectOption("5");
  await panel.getByRole("button", { name: "Review CAF terminal edit" }).click();
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toContainText("OUT4 → OUT5 · CO OUT2");
  const edit = panel.getByLabel("CAF edit", { exact: true });
  await edit.selectOption("fan-proof");
  await expect(
    panel.getByRole("region", { name: "CAF terminal edit review" }),
  ).toHaveCount(0);
  const review = panel.getByRole("button", { name: "Review fan proof logic" });
  await review.focus();
  await expect(review).toBeFocused();
  await page.keyboard.press("Enter");
  const result = panel.getByRole("region", { name: "Fan proof review" });
  await expect(result).toContainText("OUT4 · CO OUT1");
  await expect(result).toContainText(
    "Fan proof · Authored dry contact · UI IN2",
  );
  const exportButton = panel.getByRole("button", {
    name: "Download fan-proof CAF",
  });
  await page.route(
    "**/hardware/fan-proof/export",
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, body: Buffer.from("changed copy") });
    },
    { times: 1 },
  );
  await exportButton.click();
  await expect(panel.getByRole("alert")).toContainText("No copy was saved");
  const downloaded = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Download fan-proof CAF" }).click();
  const saved = await downloaded;
  expect(saved.suggestedFilename()).toBe("parallel-fan-proof.caf");
  execFileSync(
    python,
    [
      "-c",
      "from tests.test_caf_fan_interlock import example,fixture,prepare;import sys,pathlib;assert pathlib.Path(sys.argv[1]).read_bytes()==prepare(fixture(example()).original)[0]",
      (await saved.path())!,
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
    },
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(result).toBeVisible();
  await expect(
    panel.getByRole("button", { name: "Download fan-proof CAF" }),
  ).toBeEnabled();
  await edit.selectOption("move");
  await expect(result).toHaveCount(0);
  await expect(
    (await page.request.get("/api/session")).json(),
  ).resolves.toHaveProperty("field_network_open", false);
});
