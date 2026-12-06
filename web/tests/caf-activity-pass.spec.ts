import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import path from "node:path";

async function openActivity(page: Page, supported = true) {
  const root = path.resolve("..");
  const buffer = execFileSync(
    path.join(root, ".venv/bin/python"),
    [
      "-c",
      "from tests.test_caf_activity_evaluation import authored; import sys; sys.stdout.buffer.write(authored(code=int(sys.argv[1]))[0])",
      supported ? "43" : "399",
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
    },
  );
  await page.goto("/");
  await page.getByLabel("Open local CAF application").setInputFiles({
    name: "example.caf",
    mimeType: "application/octet-stream",
    buffer,
  });
  await expect(
    page.getByRole("heading", { name: "example.caf", exact: true }),
  ).toBeVisible();
  const compact = page.getByRole("combobox", { name: "CAF application tasks" });
  if (await compact.isVisible()) await compact.selectOption("logic");
  else
    await page
      .getByRole("navigation", { name: "CAF application tasks" })
      .getByRole("button", { name: "Logic", exact: true })
      .click();
  const disclosure = page.getByText("Test this activity with local values", {
    exact: true,
  });
  await disclosure.focus();
  await expect(disclosure).toBeFocused();
  await disclosure.press("Enter");
}

for (const width of [390, 1440]) {
  test(`evaluate the saved activity and invalidate a changed input at ${width}px`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 900 });
    const fieldRequests: string[] = [];
    page.on("request", (r) => {
      if (new URL(r.url()).pathname.startsWith("/api/bacnet/"))
        fieldRequests.push(r.url());
    });
    await openActivity(page);
    const first = page.getByRole("spinbutton", { name: /Input 7000/ });
    await first.fill("12");
    await page.getByRole("spinbutton", { name: /Input 7001/ }).fill("3");
    const run = page.getByRole("button", { name: "Evaluate one pass" });
    await run.focus();
    await run.press("Enter");
    const result = page.getByRole("region", {
      name: "Offline activity result",
    });
    await expect(result).toContainText("9 · Reliable");
    await result.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("activity-result.png") });
    await first.fill("11");
    await expect(result).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Reliable Input 7000" }).uncheck();
    await run.click();
    await expect(result).toContainText("8 · Unreliable");
    expect(fieldRequests).toEqual([]);
  });
}

test("an unsupported component identifies why the activity cannot run", async ({
  page,
}) => {
  await openActivity(page, false);
  await expect(page.getByRole("alert")).toContainText(
    "unsupported native class/component 561/399",
  );
  await expect(
    page.getByRole("button", { name: "Evaluate one pass" }),
  ).toHaveCount(0);
});

test("an incomplete result cannot appear as a verified output", async ({
  page,
}) => {
  await openActivity(page);
  await page.getByRole("spinbutton", { name: /Input 7000/ }).fill("1");
  await page.getByRole("spinbutton", { name: /Input 7001/ }).fill("2");
  await page.route("**/activity-pass", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), outputs: {} },
    });
  });
  await page.getByRole("button", { name: "Evaluate one pass" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Activity result differs",
  );
  await expect(
    page.getByRole("region", { name: "Offline activity result" }),
  ).toHaveCount(0);
});
