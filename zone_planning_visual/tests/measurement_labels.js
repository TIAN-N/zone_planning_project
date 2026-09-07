"use strict";

const { chromium } = require("playwright");

const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8878";
const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage({ viewport: { width: 1440, height: 800 } });
  const browserErrors = [];
  const externalRequests = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") browserErrors.push(message.text()); });
  page.on("request", (request) => { if (!request.url().startsWith(BASE_URL)) externalRequests.push(request.url()); });
  try {
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.locator("#mapCanvas").waitFor();
    await page.waitForFunction(() => mainMap?.lastRoomLabelCount > 0);
    const roomData = await page.evaluate(() => ({
      existing: currentDataset().existingRooms.map((room) => room.name),
      newlyBuilt: currentDataset().newRooms.map((room) => room.name),
      wideLabelCount: mainMap.lastRoomLabelCount
    }));
    await page.setViewportSize({ width: 900, height: 700 });
    await page.waitForTimeout(200);
    const narrowLabelCount = await page.evaluate(() => mainMap.lastRoomLabelCount);
    await page.setViewportSize({ width: 1440, height: 800 });
    await page.waitForTimeout(200);

    await page.locator("#toggleRoomLabels").click();
    await page.waitForFunction(() => mainMap.lastRoomLabelCount === 0);
    const labelsHidden = await page.evaluate(() => mainMap.lastRoomLabelCount === 0 && state.roomLabels.enabled === false);
    await page.locator("#toggleRoomLabels").click();
    await page.waitForFunction(() => mainMap.lastRoomLabelCount > 0);

    await page.locator("#measureDistance").click();
    const canvasBox = await page.locator("#mapCanvas").boundingBox();
    const first = await page.evaluate(() => {
      const room = currentDataset().existingRooms[0];
      return { local: mainMap.worldToScreen(room.coord), name: room.name };
    });
    await page.mouse.click(canvasBox.x + first.local[0], canvasBox.y + first.local[1]);
    await page.waitForFunction(() => state.measurement.points.length === 1);

    const freeLocal = await page.evaluate(() => {
      const objects = [...currentDataset().businesses, ...currentDataset().existingRooms, ...currentDataset().newRooms];
      const screens = objects.map((object) => mainMap.worldToScreen(object.coord));
      let best = { point: [40, 90], distance: -1 };
      for (let y = 80; y < mainMap.height - 50; y += 35) {
        for (let x = 40; x < mainMap.width - 60; x += 35) {
          const distance = screens.reduce((minimum, screen) => Math.min(minimum, Math.hypot(x - screen[0], y - screen[1])), Infinity);
          if (distance > best.distance) best = { point: [x, y], distance };
        }
      }
      return best;
    });
    await page.mouse.click(canvasBox.x + freeLocal.point[0], canvasBox.y + freeLocal.point[1]);
    await page.waitForFunction(() => state.measurement.points.length === 2);
    const measurement = await page.evaluate(() => ({
      firstSnapped: state.measurement.points[0].snapped,
      firstObjectName: state.measurement.points[0].object?.name,
      secondSnapped: state.measurement.points[1].snapped,
      distance: haversineDistance(state.measurement.points[0].coord, state.measurement.points[1].coord),
      oneDegreeDistance: haversineDistance([0, 0], [1, 0]),
      hudText: document.getElementById("measurementHud").textContent,
      pointCount: state.measurement.points.length
    }));
    if (process.env.ZONE_PLANNING_SCREENSHOT) await page.screenshot({ path: process.env.ZONE_PLANNING_SCREENSHOT, fullPage: true });
    await page.locator("#clearMeasurement").click();
    const cleared = await page.evaluate(() => state.measurement.points.length === 0);

    const report = {
      existingNamesPresent: roomData.existing.length > 0 && roomData.existing.every(Boolean),
      newRoomNamesPresent: roomData.newlyBuilt.length > 0 && roomData.newlyBuilt.every(Boolean),
      labelCount: roomData.wideLabelCount,
      narrowLabelCount,
      adaptiveLabelCount: narrowLabelCount <= roomData.wideLabelCount,
      labelsHidden,
      freePointClearance: freeLocal.distance,
      firstRoomName: first.name,
      measurement,
      cleared,
      browserErrors,
      externalRequests
    };
    console.log(JSON.stringify(report, null, 2));
    const passed = report.existingNamesPresent && report.newRoomNamesPresent && report.labelCount > 0 && report.adaptiveLabelCount && labelsHidden
      && measurement.firstSnapped && measurement.firstObjectName === first.name && !measurement.secondSnapped
      && measurement.distance > 0 && Math.abs(measurement.oneDegreeDistance - 111195) < 100
      && /m|km/.test(measurement.hudText) && cleared && browserErrors.length === 0 && externalRequests.length === 0;
    if (!passed) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

run().catch((error) => { console.error(error); process.exit(1); });
