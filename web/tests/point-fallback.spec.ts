import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { freePort } from "./workflow-peer";
import { chooseWorkspaceTask } from "./workspace-navigation";

const root = fileURLToPath(new URL("../..", import.meta.url));
async function startFallbackPeer() {
  const child = spawn(
    path.join(root, ".venv/bin/python"),
    ["-u", "-m", "tests.test_point_fallback"],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
      stdio: ["ignore", "pipe", "inherit"],
    },
  );
  const lines = createInterface({ input: child.stdout });
  try {
    const [endpoint] = await once(lines, "line", {
      signal: AbortSignal.timeout(5000),
    });
    expect(endpoint).toMatch(/^127\.0\.0\.1:\d+$/);
    return { endpoint: String(endpoint), process: child };
  } catch (error) {
    child.kill();
    throw error;
  } finally {
    lines.close();
  }
}

test.afterEach(async ({ request }) => {
  const token = (await (await request.get("/api/session")).json()).token;
  expect(
    (
      await request.post("/api/bacnet/disconnect", {
        headers: { "X-Studio-Token": token },
        data: {},
      })
    ).ok(),
  ).toBe(true);
});

test("review and verify a named fallback while its higher priority command remains active", async ({
  page,
}, testInfo) => {
  const target = await startFallbackPeer();
  try {
    await page.goto("/");
    await page
      .getByRole("button", { name: /^Connect to a controller/ })
      .click();
    await page
      .getByLabel("Local bind address / UDP port", { exact: true })
      .fill(`127.0.0.1:${await freePort()}`);
    await page
      .getByRole("button", { name: "Open interface", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Known controller address", exact: true })
      .click();
    const known = page.getByRole("region", {
      name: "Known controller connection",
    });
    await known
      .getByLabel("Known controller address", { exact: true })
      .fill(target.endpoint);
    await known
      .getByLabel("Known Device object", { exact: true })
      .fill("device,42");
    await known
      .getByRole("button", { name: "Open controller", exact: true })
      .click();
    await expect(
      page.getByRole("region", { name: "Controller overview" }),
    ).toContainText("Native device,42");
    await chooseWorkspaceTask(page, "Points & I/O");
    const tools = page.getByRole("navigation", {
      name: "Controller task tools",
    });
    await tools
      .getByRole("button", { name: "Detailed point evidence", exact: true })
      .click();
    const panel = page.getByRole("region", {
      name: "Native point status inspection",
    });
    await panel
      .getByLabel("Selected native points", { exact: true })
      .fill("multi-state-value,11");
    await panel
      .getByRole("button", { name: "Inspect native point status", exact: true })
      .click();
    await expect(
      panel.getByLabel("Native point evidence report", { exact: true }),
    ).toBeVisible();
    await panel
      .getByText("Change a multistate fallback", { exact: true })
      .click();
    await panel.getByRole("button", { name: "Read current fallback" }).click();
    await expect(
      panel.getByText(/Default Automatic\. Field input Maintenance/),
    ).toBeVisible();
    await panel.getByLabel("New fallback").selectOption("2");
    await panel.getByRole("button", { name: "Review fallback change" }).click();
    await expect(
      panel.getByText("Ready to apply", { exact: true }),
    ).toBeVisible();
    await panel
      .getByRole("button", { name: "Apply fallback to controller" })
      .click();
    await expect(
      panel.getByText("Default verified", { exact: true }),
    ).toBeVisible();
    await expect(
      panel.getByText("Readback default Low load. Field input Maintenance."),
    ).toBeVisible();
    await expect(
      panel.getByText(/Default Low load\. Field input Maintenance/),
    ).toBeVisible();
    await expect(
      panel.getByText(/Default Automatic\. Field input Maintenance/),
    ).toHaveCount(0);
    await expect(
      panel.getByText("Active commands P15 Maintenance"),
    ).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    const last = panel.getByRole("button", { name: "Open last change" });
    const earlierError = "The first readback timed out.";
    await page.route("**/api/bacnet/point-default/history", async (route) => {
      const response = await route.fetch();
      const [saved] = await response.json();
      expect(saved.status).toBe("verified");
      await route.fulfill({
        response,
        json: [{ ...saved, error: earlierError, error_is_historical: true }],
      });
    });
    await last.focus();
    await last.press("Enter");
    const earlier = panel.getByText("Earlier attempt", { exact: true });
    await expect(earlier).toBeVisible();
    await expect(panel.getByText(earlierError)).toBeHidden();
    await earlier.focus();
    await earlier.press("Enter");
    await expect(panel.getByText(earlierError)).toBeVisible();
    await expect(
      panel.getByText("Default verified", { exact: true }),
    ).toBeVisible();
    const editor = panel.locator(
      "details[aria-label='Multistate fallback setting']",
    );
    const width = await editor.evaluate(
      (element) => element.getBoundingClientRect().width,
    );
    expect(width).toBeLessThanOrEqual(390);
    const screenshot = testInfo.outputPath("fallback-compact.png");
    await editor.screenshot({ path: screenshot });
    await testInfo.attach("Compact fallback receipt", {
      path: screenshot,
      contentType: "image/png",
    });
    await panel
      .getByLabel("Selected native points", { exact: true })
      .fill("analog-input,1");
    await expect(
      panel.getByRole("button", { name: "Apply fallback to controller" }),
    ).toHaveCount(0);
  } finally {
    target.process.kill();
  }
});
