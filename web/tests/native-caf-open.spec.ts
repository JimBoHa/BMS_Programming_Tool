import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import path from "node:path";

const root = path.resolve("..");
const files = JSON.parse(
  execFileSync(
    path.join(root, ".venv/bin/python"),
    [
      "-c",
      "import json,base64; from tests.test_native_caf_export import fixture,catalog,RELEASE; print(json.dumps([base64.b64encode(b).decode() for b in (fixture(),RELEASE,catalog())]))",
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
      encoding: "utf8",
    },
  ),
);
const file = (index: number, name: string) => ({
  name,
  mimeType: "application/octet-stream",
  buffer: Buffer.from(files[index], "base64"),
});

for (const width of [390, 1440])
  test(`opens a native application from Start at ${width}px and displays its real diagram`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await page
      .getByLabel("Open local CAF application")
      .setInputFiles(file(0, "training.moi"));
    const action = page.getByRole("button", { name: "Convert and open CAF" });
    await expect(action).toBeVisible();
    await expect(action).toBeDisabled();
    await page
      .getByLabel("Release definition (release.xml)")
      .setInputFiles(file(1, "release.xml"));
    await page
      .getByLabel("Class catalog (classCache.xml)")
      .setInputFiles(file(2, "classCache.xml"));
    await action.focus();
    await expect(action).toBeFocused();
    await page.screenshot({ path: info.outputPath("open-native.png") });
    const calls: string[] = [];
    page.on("request", (r) => {
      if (new URL(r.url()).pathname.startsWith("/api/bacnet/"))
        calls.push(r.url());
    });
    await action.press("Enter");
    await expect(
      page.getByRole("heading", { name: "training.caf" }),
    ).toBeVisible();
    const tab = page
      .getByRole("navigation", { name: "CAF application tasks" })
      .getByRole("button", { name: "Logic", exact: true });
    const compact = page.getByRole("combobox", {
      name: "CAF application tasks",
    });
    if (await compact.isVisible()) await compact.selectOption("logic");
    else await tab.click();
    await expect(
      page.getByText("Heating limit", { exact: true }).first(),
    ).toBeVisible();
    expect(calls).toEqual([]);
  });
test("rejects a different response digest and keeps the application choices", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByLabel("Open local CAF application")
    .setInputFiles(file(0, "training.moi"));
  await page
    .getByLabel("Release definition (release.xml)")
    .setInputFiles(file(1, "release.xml"));
  await page
    .getByLabel("Class catalog (classCache.xml)")
    .setInputFiles(file(2, "classCache.xml"));
  const action = page.getByRole("button", { name: "Convert and open CAF" });
  await page.route("**/api/caf/native-files/export", async (route) => {
    const r = await route.fetch();
    await route.fulfill({
      response: r,
      headers: { ...r.headers(), "x-caf-sha256": "0".repeat(64) },
    });
  });
  await action.click();
  await expect(page.getByRole("alert")).toContainText("integrity check");
  await expect(action).toBeEnabled();
  await expect(page.getByRole("heading", { name: "training.caf" })).toHaveCount(
    0,
  );
});
