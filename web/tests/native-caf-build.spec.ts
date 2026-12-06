import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import {
  chooseWorkspaceTask,
  chooseWorkspaceTool,
} from "./workspace-navigation";
const root = path.resolve("..");
const parts = JSON.parse(
  execFileSync(
    path.join(root, ".venv/bin/python"),
    [
      "-c",
      "import json,base64; from tests.test_native_caf_compile import args,edited_doc; from bms_tool.native_caf_compile import compile_copy; a=args(); e=edited_doc(a); out,_=compile_copy(**a,edited=e); print(json.dumps({k:base64.b64encode(v).decode() for k,v in {**a,'edited':e,'native':out}.items()}))",
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
      encoding: "utf8",
    },
  ),
);
const file = (key: string, name: string) => ({
  name,
  mimeType: "application/octet-stream",
  buffer: Buffer.from(parts[key], "base64"),
});
for (const width of [390, 1440])
  test(`reviews and saves the exact edited native copy at ${width}px`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    const picker = page.getByLabel("Open local CAF application");
    await picker.setInputFiles(file("application", "training.moi"));
    await page
      .getByLabel("Release definition (release.xml)")
      .setInputFiles(file("release", "release.xml"));
    await page
      .getByLabel("Class catalog (classCache.xml)")
      .setInputFiles(file("catalog", "classCache.xml"));
    await page.getByRole("button", { name: "Convert and open CAF" }).click();
    await expect(
      page.getByRole("heading", { name: "training.caf" }),
    ).toBeVisible();
    await picker.setInputFiles(file("edited", "tuned.caf"));
    await expect(
      page.getByRole("heading", { name: "tuned.caf" }),
    ).toBeVisible();
    await chooseWorkspaceTask(page, "Changes");
    await chooseWorkspaceTool(page, "CAF changes");
    await page
      .getByText("Build a native application copy", { exact: true })
      .click();
    const action = page.getByRole("button", { name: "Review native copy" });
    await expect(action).toBeDisabled();
    await page
      .getByRole("button", { name: "Use source files from training.moi" })
      .click();
    await action.focus();
    await action.press("Enter");
    const review = page.getByRole("region", {
      name: "Reviewed native application copy",
    });
    await expect(review).toContainText("30.5");
    await expect(review).toContainText("24.25");
    await review.scrollIntoViewIfNeeded();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await page.screenshot({ path: info.outputPath("review.png") });
    const pending = page.waitForEvent("download");
    await review
      .getByRole("button", { name: "Save reviewed native copy" })
      .click();
    const transfer = await pending;
    expect(transfer.suggestedFilename()).toBe("tuned-reviewed.moi");
    expect(readFileSync((await transfer.path())!)).toEqual(
      Buffer.from(parts.native, "base64"),
    );
    await page
      .getByLabel("Class catalog (classCache.xml)")
      .setInputFiles(file("catalog", "another.xml"));
    await expect(review).toHaveCount(0);
  });
test("changed server output cannot be downloaded", async ({ page }) => {
  await page.goto("/");
  await page
    .getByLabel("Open local CAF application")
    .setInputFiles(file("edited", "tuned.caf"));
  await chooseWorkspaceTask(page, "Changes");
  await chooseWorkspaceTool(page, "CAF changes");
  await page
    .getByText("Build a native application copy", { exact: true })
    .click();
  await page
    .getByLabel("Native application (.moi or .moz)")
    .setInputFiles(file("application", "training.moi"));
  await page
    .getByLabel("Release definition (release.xml)")
    .setInputFiles(file("release", "release.xml"));
  await page
    .getByLabel("Class catalog (classCache.xml)")
    .setInputFiles(file("catalog", "classCache.xml"));
  await page.getByRole("button", { name: "Review native copy" }).click();
  await expect(
    page.getByRole("region", { name: "Reviewed native application copy" }),
  ).toBeVisible();
  const downloads: string[] = [];
  page.on("download", (d) => downloads.push(d.suggestedFilename()));
  await page.route("**/api/caf/native-files/compile", async (route) => {
    const r = await route.fetch();
    await route.fulfill({
      response: r,
      body: Buffer.from("mismatch"),
      headers: {
        ...r.headers(),
        "x-native-output-sha256": createHash("sha256")
          .update("mismatch")
          .digest("hex"),
      },
    });
  });
  await page.getByRole("button", { name: "Save reviewed native copy" }).click();
  await expect(page.getByRole("alert")).toContainText("failed verification");
  expect(downloads).toEqual([]);
});
