import { test, expect } from "@playwright/test";
import type { Snapshot } from "../src/protocol";

test("中英文切换覆盖四种机型，并保留待审核内容", async ({ page }) => {
  const writes: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST") writes.push(req.url());
  });
  await page.goto("/");
  await page.getByRole("button", { name: "English" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page).toHaveTitle(/Robot Safety Console/);
  for (const [name] of models) {
    await page.locator("#devices button").filter({ hasText: name }).click();
    await expect(page.locator("h1")).toContainText(name);
    await expect(page.locator("#decision-title")).toHaveText("Safety controls");
    const text = (await page.locator("body").innerText()).replaceAll(
      "中文",
      "",
    );
    expect(text).not.toMatch(/[\u3400-\u9fff]/u);
  }
  await page.reload();
  await expect(page.getByRole("button", { name: "English" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.locator("#devices button").filter({ hasText: "PiPER" }).click();
  await page.locator("#event-filter").click();
  await page.getByRole("option", {name:"Critical",exact:true}).click();
  await page.getByRole("button", { name: "中文" }).click();
  await expect(page.locator("h1")).toContainText("PiPER");
  await expect(page.locator("#event-filter")).toHaveText("严重");
  expect(writes).toEqual([]);
  await page.locator("#stop").click();
  await page.locator("#stop-confirm").click();
  await page.locator("#release").click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("textarea").fill("现场记录 42");
  await dialog.locator("#review-confirmed").check();
  const posts = writes.length;
  await dialog.getByRole("button", { name: "English" }).click();
  await expect(dialog.locator("h2")).toHaveText("Review release");
  await expect(dialog.locator("textarea")).toHaveValue("现场记录 42");
  await expect(dialog.locator("#review-confirmed")).toBeChecked();
  expect(writes).toHaveLength(posts);
  await dialog.locator("#release-confirm").click();
  await page.locator("#event-filter").click();
  await page.getByRole("option", {name:"All levels",exact:true}).click();
  await expect(page.locator("#events")).toContainText(
    "Operator approved release · 现场记录 42",
  );
  await page.getByRole("button", { name: "中文" }).click();
  await expect(page.locator("#events")).toContainText(
    "operator 审核放行 · 现场记录 42",
  );
});

test("模拟设备切换、收帧、停机和人工审核", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  const devices = page.locator("#devices button");
  await expect(devices).toHaveCount(4);
  for (const device of await devices.all()) await device.click();
  await expect(page.locator(".camera-card img")).toBeVisible();
  await page.getByRole("button", { name: "软件急停", exact: true }).click();
  await page.getByRole("button", { name: "确认停机", exact: true }).click();
  await page.getByRole("button", { name: "人工审核放行" }).click();
  await page.getByLabel("审核原因").fill("模拟现场已核验");
  await page.getByRole("checkbox", { name: /已确认现场安全/ }).check();
  await page.getByRole("button", { name: "确认放行" }).click();
  await expect(page.locator("#interlock-state")).toHaveText("尚未触发停机锁定");
  await page.getByRole("combobox").click();
  await page.getByRole("option", {name:"严重",exact:true}).click();
  await expect(page.locator("#events .pill:not(.critical)")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("锁定记录更新后关闭旧审核窗口，断线禁用控制", async ({ page }) => {
  const snapshot: Snapshot = {
    demo: false,
    ts_ms: Date.now(),
    frame: null,
    cameras: [],
    events: [],
    links: { control: true, perception: true, heartbeat_age_ms: 80 },
    robots: [
      {
        id: "piper",
        model: "piper",
        hardware_state: "matched",
        name: "PiPER",
        category: "机械臂",
        transport: "CAN",
        interlock: {
          phase: "locked",
          request_id: "first",
          position_hold: true,
        },
        motion_capabilities: { position_hold: true },
        motion_feedback: {
          hold_confirmed: true,
          holding: true,
          control_mode: 1,
        },
      },
    ],
  };
  let publish!: () => void;
  let disconnect!: () => void;
  await page.routeWebSocket("**/ws/dashboard", (ws) => {
    publish = () => ws.send(JSON.stringify(snapshot));
    disconnect = () => ws.close();
    publish();
  });
  const writes: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST") writes.push(req.url());
  });
  await page.goto("/");
  await page.getByRole("button", { name: "人工审核放行" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.locator("#hardware-state")).toHaveText("登记硬件已匹配");
  snapshot.robots[0].interlock!.request_id = "superseding-stop";
  publish();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  snapshot.robots[0].hardware_state = "mismatch";
  publish();
  await expect(page.locator("#release")).toBeDisabled();
  await expect(page.locator("#hardware-state")).toHaveText("硬件身份不匹配");
  disconnect();
  await expect(page.locator("#stop")).toBeDisabled();
  await expect(page.locator("#release")).toBeDisabled();
  expect(writes).toEqual([]);
});

test("窄屏及减少动效下仍显示传输线场和操作", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByRole("button", { name: "链路拓扑" }).click();
  await expect(page.locator(".line-field")).toBeVisible();
  await expect(page.locator("#stop")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
});

test("远程只读快照显示监控画面且隐藏控制操作", async ({ page }) => {
  await page.routeWebSocket("**/ws/dashboard", (client) => {
    const gateway = client.connectToServer();
    gateway.onMessage((message) => {
      const snapshot = JSON.parse(message.toString());
      client.send(JSON.stringify({ ...snapshot, view_only: true }));
    });
  });
  await page.goto("/");
  await expect(page.getByText("远程只读", { exact: true })).toBeVisible();
  await expect(page.locator(".camera-card img:visible")).toHaveCount(1);
  await expect(
    page.locator("#stop, #release, #scenario, #recheck"),
  ).toHaveCount(0);
});

const models = [
  ["Go2", "go2"],
  ["G1-D", "g1d"],
  ["PiPER", "piper"],
  ["RANGER MINI V3", "ranger-mini"],
] as const;

test("切换设备后渲染对应的三维模型", async ({ page }) => {
  await page.goto("/");
  for (const [name, model] of models) {
    await page.locator("#devices button").filter({ hasText: name }).click();
    await expect(page.locator("#topology")).toHaveAttribute(
      "data-loaded-model",
      model,
    );
    await expect(page.locator(".model-stage canvas")).toHaveCount(1);
  }
});

test("桌面拓扑与设备标题同排并默认显示", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/");
  await expect(page.locator("#topology")).toHaveAttribute(
    "data-loaded-model",
    "go2",
  );
  const title = (await page.locator("h1").boundingBox())!;
  const topology = (await page.locator("#topology").boundingBox())!;
  expect(topology.x).toBeGreaterThanOrEqual(title.x + title.width);
  expect(title.y).toBeLessThan(topology.y + topology.height);
  expect(topology.y).toBeLessThan(title.y + title.height);
  expect(topology.width).toBeGreaterThan(560);
  expect(topology.height).toBeLessThan(100);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("#topology")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "链路拓扑" })).toBeVisible();
});

test("缺少 WebGL 时随设备切换本地模型图", async ({ page }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      value(this: HTMLCanvasElement, type: string, ...args: unknown[]) {
        return type === "webgl2"
          ? null
          : Reflect.apply(original, this, [type, ...args]);
      },
    });
  });
  await page.goto("/");
  for (const [name, model] of models) {
    await page.locator("#devices button").filter({ hasText: name }).click();
    const poster = page.locator(".model-poster");
    await expect(poster).toBeVisible();
    await expect(poster).toHaveAttribute("src", "/models/" + model + ".webp");
    await expect
      .poll(() =>
        poster.evaluate(
          (e: HTMLImageElement) => e.complete && e.naturalWidth > 0,
        ),
      )
      .toBe(true);
  }
});

test("收起导航后切换机型，刷新记住布局，品牌资源可加载", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "选择机器人" });
  await page.getByRole("button", { name: "收起导航" }).click();
  await nav.getByRole("button", { name: "AgileX PiPER" }).click();
  await expect(page.locator("h1")).toHaveText("AgileX PiPER");
  await expect(page.locator(".brand-symbol")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "展开导航" }).click();
  await expect(page.locator(".brand-full")).toBeVisible();
  await expect
    .poll(() =>
      page
        .locator(".brand-full")
        .evaluate((img: HTMLImageElement) => img.naturalWidth),
    )
    .toBeGreaterThan(0);
  const icon = await page.locator('link[rel="icon"]').getAttribute("href");
  expect((await page.request.get(icon!)).headers()["content-type"]).toMatch(
    /image\/png/,
  );
  const detailLabel = page.getByText("算法来源", { exact: true });
  await expect(detailLabel).toBeVisible();
  await page.locator(".decision-details summary").click();
  await expect(detailLabel).toBeHidden();
});

test("手机首屏显示链路入口和安全控制，拓扑按需加载", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "展开导航" }).click();
  await page.getByRole("button", { name: "AgileX PiPER" }).click();
  await page.getByRole("button", { name: "收起导航" }).click();
  await expect(page.locator("#stop")).toBeInViewport();
  await expect(page.locator("#interlock-state")).toBeInViewport();
  const result = await page.locator(".decision-panel").boundingBox();
  const camera = await page.locator(".video-panel").boundingBox();
  const toggle = page.getByRole("button", { name: "链路拓扑" });
  const topology = await toggle.boundingBox();
  await expect(page.locator(".line-field")).toHaveCount(0);
  await expect(toggle.locator("img")).toHaveAttribute(
    "src",
    "/models/piper.webp",
  );
  expect(result!.y + result!.height).toBeLessThanOrEqual(camera!.y);
  expect(topology!.y + topology!.height).toBeLessThan(result!.y);
  expect(topology!.height).toBeLessThanOrEqual(40);
  await toggle.click();
  await expect(page.locator("#topology")).toHaveAttribute(
    "data-loaded-model",
    "piper",
  );
  await toggle.click();
  await expect(page.locator(".model-stage canvas")).toHaveCount(0);
});
