"use strict";

const { chromium } = require("playwright");

const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8765";
const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

async function inspectRoom(page, roomKind) {
  return page.evaluate((kind) => {
    const room = currentDataset().rooms.find((item) => item.roomKind === kind);
    renderDetail(room);
    const dimensions = [...document.querySelectorAll("#detailBody [data-load-dimension]")].map((card) => ({
      dimension: card.dataset.loadDimension,
      labels: [...card.querySelectorAll(".load-metric-grid span")].map((item) => item.textContent),
      values: [...card.querySelectorAll(".load-metric-grid b")].map((item) => item.textContent),
    }));
    return {
      id: room.id,
      type: document.querySelector("#detailType").textContent,
      dimensions,
      sourceMetrics: room.loadMetrics,
    };
  }, roomKind);
}

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage({ viewport: { width: 1366, height: 800 } });
  const browserErrors = [];
  const externalRequests = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") browserErrors.push(message.text()); });
  page.on("request", (request) => { if (!request.url().startsWith(BASE_URL)) externalRequests.push(request.url()); });
  try {
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#kpiStrip .kpi-card");
    const existing = await inspectRoom(page, "existing");
    const newlyBuilt = await inspectRoom(page, "new");
    const missingStates = await page.evaluate(() => {
      const source = currentDataset().existingRooms[0];
      const noReport = { ...source, loadMetrics: {}, loads: {} };
      renderDetail(noReport);
      const emptyText = document.querySelector("#detailBody .load-empty")?.textContent || "";
      const partial = JSON.parse(JSON.stringify(source));
      partial.loadMetrics.TOB.currentLoad = null;
      renderDetail(partial);
      const tobValues = [...document.querySelector('[data-load-dimension="TOB"] .load-metric-grid').querySelectorAll("b")].map((item) => item.textContent);
      return { emptyText, tobValues };
    });
    const expectedLabels = ["总容量", "当前承载量", "当前承载率"];
    const roomPassed = (room, expectedType) => room.type === expectedType &&
      room.dimensions.map((item) => item.dimension).join(",") === "TOB,TOH,TOC" &&
      room.dimensions.every((item) => item.labels.join(",") === expectedLabels.join(",") && item.values.every((value) => value !== "无数据")) &&
      ["TOB", "TOH", "TOC"].every((dimension) => ["capacity", "currentLoad", "currentRate"].every((field) => Number.isFinite(room.sourceMetrics[dimension][field])));
    const report = {
      existing,
      newlyBuilt,
      missingStates,
      browserErrors,
      externalRequests,
      passed: roomPassed(existing, "现网机房") && roomPassed(newlyBuilt, "新建机房") &&
        missingStates.emptyText.includes("无对应机房数据") && missingStates.tobValues[1] === "无数据" &&
        browserErrors.length === 0 && externalRequests.length === 0,
    };
    console.log(JSON.stringify(report, null, 2));
    if (!report.passed) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exit(1);
});
