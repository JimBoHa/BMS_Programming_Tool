import { expect, test } from "@playwright/test";
import { chooseWorkspaceTask } from "./workspace-navigation";

test("review and verify the local fallback from the selected controller's Schedules tab", async ({
  page,
}, testInfo) => {
  const target = {
    address: "127.0.0.1:49401",
    device: "device,6109",
    router: null,
    dnet: null,
  };
  const config = {
    local_address: "127.0.0.1/32:49400",
    instance: 391009,
    transport: "bacnet-ip",
  };
  const id = "a".repeat(32),
    hash = "b".repeat(64),
    receipt = "c".repeat(32);
  const states = {
    default: "Occupied",
    effective: "Bypass",
    schedule: "Not Set",
    sensor: "Not Set",
    override: "Not Set",
    bypass_timer: true,
  };
  let writes = 0,
    reads = 0;
  const calls: string[] = [];
  await page.route("**/api/bacnet/**", async (route) => {
    const url = new URL(route.request().url()).pathname;
    const body =
      route.request().method() === "POST"
        ? route.request().postDataJSON()
        : null;
    const reply = (json: unknown) => route.fulfill({ json });
    if (url.endsWith("/bacnet/status") || url.endsWith("/bacnet/connect"))
      return reply({ connected: true, config, commands: [] });
    if (url.endsWith("/bacnet/device-details"))
      return reply({
        ...target,
        identity_verified: true,
        properties: {
          "object-identifier": target.device,
          "object-name": "Example terminal",
          "model-name": "Example model",
          "firmware-revision": "1.0",
        },
        finished_at: "2026-01-01T12:00:00Z",
      });
    if (!url.includes("/occupancy-default/")) return route.fallback();
    for (const [key, value] of Object.entries(target))
      expect(body[key]).toBe(value);
    const action = url.split("/").at(-1)!;
    calls.push(action);
    if (action === "captures")
      return reply({
        captures: [
          {
            capture_id: id,
            snapshot_sha256: hash,
            captured_at: "2026-01-01T12:00:00Z",
          },
        ],
        receipts: [],
      });
    if (action === "review") {
      expect(body.desired).toBe("Unoccupied");
      expect(body.snapshot_sha256).toBe(hash);
      return reply({
        status: "reviewed",
        states,
        token: "example-review-token",
        review_sha256: hash,
        identity: { device: target.device },
        receipt_id: receipt,
        capture_id: id,
        desired: "Unoccupied",
      });
    }
    const intent = {
      id: receipt,
      change_kind: "occupancy-default",
      target,
      identity: { device: target.device },
    };
    if (action === "apply") {
      writes++;
      expect(body.confirm).toBe(true);
      return reply({
        intent,
        pending: true,
        result: { status: "unknown", reason: "Reply lost" },
      });
    }
    if (action === "verify") {
      reads++;
      expect(body.receipt_id).toBe(receipt);
      return reply({
        intent,
        pending: false,
        latest_readback: {
          status: "verified",
          states: { ...states, default: "Unoccupied" },
        },
      });
    }
    throw new Error("Unexpected occupancy action");
  });
  await page.goto("/");
  await page.getByRole("button", { name: /^Connect to a controller/ }).click();
  await page
    .getByRole("button", { name: "Known controller address", exact: true })
    .click();
  await page
    .getByLabel("Known controller address", { exact: true })
    .fill(target.address);
  await page
    .getByLabel("Known Device object", { exact: true })
    .fill(target.device);
  await page
    .getByRole("region", { name: "Known controller connection" })
    .getByRole("button", { name: "Open controller", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "Controller overview" }),
  ).toContainText("Example terminal");
  await chooseWorkspaceTask(page, "Schedules");
  const panel = page.locator("details.native-occupancy-default");
  await panel.locator("summary").focus();
  await page.keyboard.press("Enter");
  await panel.getByRole("button", { name: "Find controller backups" }).click();
  await panel.getByRole("button", { name: "Review change" }).click();
  await expect(panel.locator("dd").first()).toHaveText("Occupied");
  expect(writes).toBe(0);
  await panel
    .getByRole("button", {
      name: "Apply Unoccupied default to Example terminal",
    })
    .click();
  await expect(panel.getByRole("status")).toContainText("needs a readback");
  await panel
    .getByRole("button", { name: "Read back controller setting" })
    .click();
  await expect(panel.getByRole("status")).toContainText(
    "independently read back",
  );
  await expect(panel.locator("dd").first()).toHaveText("Unoccupied");
  await expect(panel.locator("dd").nth(1)).toHaveText("Bypass");
  expect(calls).toEqual(["captures", "review", "apply", "verify"]);
  expect(writes).toBe(1);
  expect(reads).toBe(1);
  const screenshot = testInfo.outputPath("verified-occupancy.png");
  await panel.screenshot({ path: screenshot });
  await testInfo.attach("Verified controller fallback", {
    path: screenshot,
    contentType: "image/png",
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(panel).toBeVisible();
  expect(await panel.evaluate((e) => e.scrollWidth <= e.clientWidth + 1)).toBe(
    true,
  );
});
