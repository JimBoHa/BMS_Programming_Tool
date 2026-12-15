import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";
import { chooseWorkspaceTask } from "./workspace-navigation";
import { spawn, execFileSync } from "node:child_process";
import { createSocket } from "node:dgram";
import path from "node:path";
const root = path.resolve("..");
test.afterEach(async ({ request }) => {
  const token = (await (await request.get("/api/session")).json()).token;
  const closed = await request.post("/api/bacnet/disconnect", {
    headers: { "X-Studio-Token": token },
    data: {},
  });
  expect(
    closed.ok(),
    "This test's loopback interface must close even after failures",
  ).toBe(true);
  expect(
    (await (await request.get("/api/bacnet/status")).json()).connected,
  ).toBe(false);
});
async function freePort(): Promise<number> {
  const socket = createSocket("udp4");
  return new Promise((resolve, reject) => {
    socket.once("error", reject);
    socket.bind(0, "127.0.0.1", () => {
      const port = (socket.address() as any).port;
      socket.close(() => resolve(port));
    });
  });
}
async function peer(routed = false, behavior = "normal") {
  const child = spawn(
    path.join(root, ".venv/bin/python"),
    [
      "-u",
      "-c",
      `
import asyncio,sys
from tests.test_point_status import make_point_peer as make_peer
from tests.test_schedule_inventory import text,unsigned,oid,SchedulePeer
async def main():
 peer=await make_peer(routed=sys.argv[1]=='1',behavior='normal');original=peer.datagram_received
 peer.object_list=[(8,42),(0,1),(1,2),(4,3)]
 original_value=peer.value
 def identified(obj,prop,index):
  if int(obj[0])==8:
   if prop in ('vendor-name','model-name','firmware-revision','application-software-version','location'):return text('Test controller '+prop)
   if prop in ('vendor-identifier','protocol-revision','max-apdu-length-accepted'):return unsigned({'vendor-identifier':999,'protocol-revision':24,'max-apdu-length-accepted':1476}[prop])
   if prop in ('system-status','segmentation-supported'):return bytes([145,0 if prop=='system-status' else 3])
   if prop=='object-list':
    if index is None:return b''.join(bytes([196])+oid(*v) for v in peer.object_list)
    return SchedulePeer.value(peer,obj,prop,index)
  return original_value(obj,prop,index)
 peer.value=identified
 if sys.argv[2] in ('different','empty','partial'):
  peer.behavior='normal'
  peer.priority_count=8 if sys.argv[2]=='partial' else 16
  before=peer.value
  def slots(obj,prop,index):
   if prop=='priority-array' and index:
    if sys.argv[2]!='empty' and index in (8,16):
     return bytes([145,1 if index==8 else 0])
    return bytes([0])
   return before(obj,prop,index)
  peer.value=slots
 def observed(data,source):
  print('READ',flush=True);original(data,source)
 peer.datagram_received=observed
 print(peer.endpoint.split(':')[-1],flush=True)
 try:
  assert (await asyncio.to_thread(sys.stdin.readline)).strip()=='inspect'
  if sys.argv[2]=='unsupported':peer.behavior='native_error';peer.corrupt_property='reliability'
  if sys.argv[2]=='hold':peer.behavior='hold'
  print('INSPECT',flush=True)
  await asyncio.Event().wait()
 finally: peer.close()
asyncio.run(main())
`,
      routed ? "1" : "0",
      behavior,
    ],
    {
      cwd: root,
      env: { ...process.env, PYTHONPATH: path.join(root, "backend") },
      stdio: ["pipe", "pipe", "pipe"],
    },
  );
  let count = 0,
    setupReads = -1;
  const port = await new Promise<number>((resolve, reject) => {
    let pending = "",
      error = "",
      ready = false;
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error("Schedule peer startup " + error));
    }, 5000);
    child.stderr!.on("data", (value) => {
      error += String(value);
    });
    child.stdout!.on("data", (value) => {
      pending += String(value);
      while (pending.includes("\n")) {
        const end = pending.indexOf("\n"),
          line = pending.slice(0, end);
        pending = pending.slice(end + 1);
        if (!ready) {
          ready = true;
          clearTimeout(timer);
          resolve(Number(line));
        } else if (line === "READ") count++;
        else if (line === "INSPECT") setupReads = count;
      }
    });
    child.on("error", reject);
    child.on("exit", (code) => {
      clearTimeout(timer);
      if (!ready) reject(new Error(`Schedule peer exited ${code}: ${error}`));
    });
  });
  return {
    process: child,
    port,
    reads: () => count - setupReads,
    async beginInspection() {
      child.stdin!.write("inspect\n");
      await expect.poll(() => setupReads).toBeGreaterThan(0);
    },
  };
}
async function selectController(
  page: Page,
  server: Awaited<ReturnType<typeof peer>>,
  routed: boolean,
) {
  const endpoint = `127.0.0.1:${server.port}`;
  const known = page.getByLabel("Known controller address", { exact: true });
  if (!(await known.isVisible()))
    await page
      .getByRole("button", { name: "Known controller address", exact: true })
      .click();
  await known.fill(routed ? "3001:7" : endpoint);
  await page
    .getByLabel("Known Device object", { exact: true })
    .fill("device,42");
  await page
    .getByLabel("Known router", { exact: true })
    .fill(routed ? endpoint : "");
  await page
    .getByLabel("Known network", { exact: true })
    .fill(routed ? "3001" : "");
  await page
    .getByRole("region", { name: "Known controller connection" })
    .getByRole("button", { name: "Open controller", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "Controller overview", exact: true }),
  ).toContainText("Native device,42");
  const acquisition = page.waitForResponse((r) =>
    r.url().endsWith("/api/bacnet/controller/inventory"),
  );
  await chooseWorkspaceTask(page, "Points & I/O");
  const navigation = page.getByRole("navigation", {
    name: "Controller task tools",
    exact: true,
  });
  const tools = navigation.getByRole("combobox", {
    name: "Controller task tools",
    exact: true,
  });
  await expect(navigation).toBeVisible();
  const label = "Detailed point evidence";
  if (await tools.isVisible()) await tools.selectOption({ label });
  else
    await navigation.getByRole("button", { name: label, exact: true }).click();
  const inventory = await (await acquisition).json();
  expect(inventory.identity_verified).toBe(true);
  expect(inventory.complete).toBe(true);
  expect(inventory.target).toEqual({
    address: routed ? "3001:7" : endpoint,
    device: "device,42",
    router: routed ? endpoint : null,
    dnet: routed ? 3001 : null,
  });
  await server.beginInspection();
  const panel = page.getByRole("region", {
    name: "Native point status inspection",
    exact: true,
  });
  await expect(
    panel.getByRole("button", {
      name: "Inspect native point status",
      exact: true,
    }),
  ).toBeEnabled();
  for (const label of [
    "Point-status source address",
    "Point-status Device identifier",
    "Point-status router endpoint",
    "Point-status DNET",
  ])
    await expect(panel.getByLabel(label, { exact: true })).toHaveCount(0);
  await panel
    .getByLabel("Selected native points", { exact: true })
    .fill("analog-input,1; analog-output,2");
  return panel;
}
async function open(
  page: Page,
  request: APIRequestContext,
  server: Awaited<ReturnType<typeof peer>>,
  routed = false,
) {
  await page.goto("/");
  await page.getByRole("button", { name: /^Connect to a controller/ }).click();
  await page
    .getByLabel("Local bind address / UDP port", { exact: true })
    .fill(`127.0.0.1:${await freePort()}`);
  await page
    .getByRole("button", { name: "Open interface", exact: true })
    .click();
  const panel = await selectController(page, server, routed);
  expect(
    (await (await request.get("/api/bacnet/status")).json()).connected,
  ).toBe(true);
  return panel;
}
async function switchController(page: Page) {
  const replacement = await peer();
  try {
    await page
      .getByRole("button", { name: "Change controller", exact: true })
      .click();
    await selectController(page, replacement, false);
  } finally {
    replacement.process.kill();
  }
}
async function read(panel: ReturnType<Page["getByRole"]>) {
  await panel
    .getByRole("button", { name: "Inspect native point status", exact: true })
    .click();
  await expect(
    panel.getByLabel("Native point evidence report", { exact: true }),
  ).toBeVisible();
  await expect(
    panel.getByRole("button", { name: "Cancel point inspection", exact: true }),
  ).toBeDisabled();
}

for (const sample of ["different", "partial", "empty"] as const) {
  test(
    "review " + sample + " observed command slots without additional reads",
    async ({ page, request }, info) => {
      const server = await peer(true, sample);
      try {
        const panel = await open(page, request, server, true);
        await panel
          .getByLabel("Selected native points", { exact: true })
          .fill("binary-output,3");
        await panel
          .getByLabel("Read optional priority slots and relinquish defaults")
          .check();
        await read(panel);
        const count = server.reads();
        const slots = panel.getByRole("region", {
          name: "Observed command slots binary-output,3",
        });
        await expect(slots).toBeVisible();
        await expect(
          panel.getByText(/Lower priority numbers take precedence/),
        ).toBeVisible();
        const toggle = slots.getByText("Review all 16 slots", { exact: true });
        const summary = slots.getByLabel("Slots with observed values");
        if (sample === "different") {
          await expect(summary).toContainText("Priority 8");
          await expect(summary).toContainText("1 · enumerated");
          await expect(summary).toContainText("Priority 16");
          await expect(summary).toContainText("0 · enumerated");
          await expect(slots.getByText(/Relinquish default/)).toContainText(
            "1",
          );
          await expect(slots).not.toContainText("Partial priority evidence");
          for (const width of [1280, 390]) {
            await page.setViewportSize({ width, height: 850 });
            await slots.evaluate((el) =>
              el.scrollIntoView({ block: "center" }),
            );
            await expect(toggle).toBeInViewport();
            await page.screenshot({
              path: info.outputPath("command-slots-" + width + ".png"),
            });
            expect(
              await slots.evaluate(
                (el) =>
                  el.scrollWidth <= el.clientWidth + 1 &&
                  el.getBoundingClientRect().right <= window.innerWidth,
              ),
            ).toBe(true);
          }
        } else if (sample === "partial") {
          await expect(slots).toContainText("Partial priority evidence");
          await expect(summary).toContainText("Priority 8");
          await expect(summary).not.toContainText("Priority 16");
          await expect(slots).not.toContainText("All 16 slots returned Null");
        } else {
          await expect(summary).toHaveCount(0);
          await expect(slots).toContainText("All 16 slots returned Null");
        }
        await toggle.focus();
        await expect(toggle).toBeFocused();
        await page.keyboard.press("Enter");
        const items = slots.getByRole("listitem");
        await expect(items).toHaveCount(16);
        await expect(items.first()).toContainText("Null");
        await expect(items.last()).toContainText(
          sample === "empty"
            ? "Null"
            : sample === "partial"
              ? "Not read"
              : "0 · enumerated",
        );
        await page.keyboard.press("Enter");
        await expect(items.first()).toBeHidden();
        expect(server.reads()).toBe(count);
        await chooseWorkspaceTask(page, "Program");
        await expect(slots).toHaveCount(0);
      } finally {
        server.process.kill();
      }
    },
  );
}

test("native point quality and command evidence remain distinct and exact on export", async ({
  page,
  request,
}) => {
  const server = await peer();
  try {
    const panel = await open(page, request, server);
    expect(server.reads()).toBe(0);
    await panel
      .getByLabel("Read optional priority slots and relinquish defaults", {
        exact: true,
      })
      .check();
    await read(panel);
    const evidence = panel.getByLabel("Native point evidence report", {
      exact: true,
    });
    await expect(evidence).toContainText("degrees-fahrenheit");
    await expect(evidence).toContainText("no-fault-detected");
    const observed = evidence.getByRole("region", {
      name: "Observed command slots analog-output,2",
    });
    await expect(observed).toContainText("Priority 2");
    await expect(observed).toContainText("−0 · real");
    await expect(observed).toContainText("Relinquish default · 2");
    await expect(
      evidence.getByRole("region", {
        name: "Observed command slots analog-input,1",
      }),
    ).toHaveCount(0);
    await expect(evidence).toContainText("[0,0,0,0]");
    await expect(evidence).toContainText("Not established");
    const pending = page.waitForEvent("download");
    await panel
      .getByRole("button", { name: "Export exact point evidence", exact: true })
      .click();
    const file = (await (await pending).path())!;
    expect(
      execFileSync(
        path.join(root, ".venv/bin/python"),
        [
          "-c",
          `
import hashlib,json,math,sys
raw=open(sys.argv[1],'rb').read();d=json.loads(raw);seal=d.pop('evidence_sha256')
assert hashlib.sha256(json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()==seal
p=d['objects'][1]['properties'];assert p['priority-array']['elements'][0]['value']=={'type':'null','value':None}
assert math.copysign(1,p['priority-array']['elements'][1]['value']['value'])==-1
assert b'"value":-0.0' in raw and b'"value":2.0' in raw
assert d['objects'][0]['properties']['units']['value']['name']=='degrees-fahrenheit'
print('verified')
`,
          file,
        ],
        { encoding: "utf8" },
      ).trim(),
    ).toBe("verified");
    const count = server.reads();
    await panel
      .getByRole("button", {
        name: "Refresh retained point reports",
        exact: true,
      })
      .click();
    await panel
      .getByText("Retained point reports and limits", { exact: true })
      .click();
    await panel
      .getByRole("button", { name: /^Open point report/ })
      .last()
      .click();
    await expect(evidence).toBeVisible();
    await expect(observed).toContainText("−0 · real");
    expect(server.reads()).toBe(count);
  } finally {
    server.process.kill();
  }
});

test("routed optional native unsupported quality remains partial and does not imply bad health", async ({
  page,
  request,
}) => {
  const server = await peer(true, "unsupported");
  try {
    const panel = await open(page, request, server, true);
    await read(panel);
    const evidence = panel.getByLabel("Native point evidence report", {
      exact: true,
    });
    await expect(evidence).toContainText("partial");
    await expect(evidence).toContainText("unsupported_property");
    await expect(evidence).toContainText("Not established");
    await expect(evidence).toContainText(
      `device,42 at 3001:7 via 127.0.0.1:${server.port} / DNET 3001`,
    );
    await panel
      .getByText("Complete point report and transport provenance", {
        exact: true,
      })
      .click();
    await expect(evidence).toContainText('"npdu_source": "3001:7"');
  } finally {
    server.process.kill();
  }
});
for (const action of ["source", "receipt", "navigation"] as const)
  test(`late point export discarded after ${action} change`, async ({
    page,
    request,
  }) => {
    const server = await peer();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let entered!: () => void;
    const started = new Promise<void>((resolve) => {
      entered = resolve;
    });
    let downloads = 0;
    page.on("download", () => downloads++);
    try {
      const panel = await open(page, request, server);
      await read(panel);
      if (action === "receipt") {
        await read(panel);
        await panel
          .getByRole("button", {
            name: "Refresh retained point reports",
            exact: true,
          })
          .click();
        await panel
          .getByText("Retained point reports and limits", { exact: true })
          .click();
      }
      await page.route("**/api/bacnet/point-status/export", async (route) => {
        const response = await route.fetch();
        entered();
        await gate;
        await route.fulfill({ response });
      });
      await panel
        .getByRole("button", {
          name: "Export exact point evidence",
          exact: true,
        })
        .click();
      await started;
      if (action === "source") await switchController(page);
      else if (action === "receipt")
        await panel
          .getByRole("button", { name: /^Open point report/ })
          .first()
          .click();
      else
        await page
          .getByRole("button", { name: "Program", exact: true })
          .click();
      release();
      await page.waitForTimeout(350);
      expect(downloads).toBe(0);
    } finally {
      release();
      server.process.kill();
    }
  });
test("cancel and navigation stop point reads without polling or retries", async ({
  page,
  request,
}) => {
  const server = await peer(false, "hold");
  try {
    const panel = await open(page, request, server);
    await panel
      .getByRole("button", { name: "Inspect native point status", exact: true })
      .click();
    await expect.poll(server.reads).toBe(1);
    await panel
      .getByRole("button", { name: "Cancel point inspection", exact: true })
      .click();
    await expect(
      panel.getByLabel("Native point evidence report", { exact: true }),
    ).toContainText("cancelled");
    await page.waitForTimeout(150);
    expect(server.reads()).toBe(1);
    await panel
      .getByRole("button", { name: "Inspect native point status", exact: true })
      .click();
    await expect.poll(server.reads).toBe(2);
    const cancelled = page.waitForResponse((response) =>
      response.url().endsWith("/api/bacnet/point-status/cancel"),
    );
    await page.getByRole("button", { name: "Program", exact: true }).click();
    expect((await cancelled).ok()).toBe(true);
    await expect
      .poll(
        async () =>
          (await (await request.get("/api/bacnet/point-status/profile")).json())
            .active_operation,
      )
      .toBeNull();
  } finally {
    server.process.kill();
  }
});

test("late point read cannot populate a newly selected source", async ({
  page,
  request,
}) => {
  const server = await peer();
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let entered!: () => void;
  const started = new Promise<void>((resolve) => {
    entered = resolve;
  });
  try {
    const panel = await open(page, request, server);
    await page.route("**/api/bacnet/point-status/read", async (route) => {
      const response = await route.fetch();
      entered();
      await gate;
      await route.fulfill({ response });
    });
    await panel
      .getByRole("button", { name: "Inspect native point status", exact: true })
      .click();
    await started;
    await switchController(page);
    release();
    await expect(
      panel.getByRole("button", {
        name: "Inspect native point status",
        exact: true,
      }),
    ).toBeEnabled();
    await expect(
      panel.getByLabel("Native point evidence report", { exact: true }),
    ).toHaveCount(0);
  } finally {
    release();
    server.process.kill();
  }
});
