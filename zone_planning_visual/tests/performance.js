"use strict";

const { chromium } = require("playwright");

const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8765";

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  try {
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#kpiStrip .kpi-card");
    const result = await page.evaluate(() => {
      const originalProvider = mainMap.dataProvider;
      const original = currentDataset();
      const districts = Array.from({ length: 110 }, (_, index) => ({ ...original.districts[index % original.districts.length], id: `PERF-POLYGON-${index}`, index }));
      const businesses = Array.from({ length: 10000 }, (_, index) => original.businesses[index % original.businesses.length]);
      const links = Array.from({ length: 300000 }, (_, index) => original.links[index % original.links.length]);
      const synthetic = { ...original, districts, businesses, links };
      mainMap.dataProvider = () => synthetic;
      state.layers.links = true;
      state.layers.business = true;
      state.filter = null;
      mainMap.selected = null;
      const renderStart = performance.now();
      mainMap.draw();
      const renderMilliseconds = performance.now() - renderStart;
      const hitStart = performance.now();
      mainMap.hitTest([mainMap.width / 2, mainMap.height / 2]);
      const hitTestMilliseconds = performance.now() - hitStart;
      mainMap.dataProvider = originalProvider;
      mainMap.draw();
      return {
        polygons: synthetic.districts.length,
        businesses: businesses.length,
        rooms: synthetic.rooms.length,
        links: links.length,
        renderMilliseconds,
        hitTestMilliseconds,
        canvasWidth: mainMap.width,
        canvasHeight: mainMap.height
      };
    });
    const passed = result.polygons === 110 && result.businesses === 10000 && result.links === 300000 && result.renderMilliseconds < 5000 && result.hitTestMilliseconds < 500 && errors.length === 0;
    console.log(JSON.stringify({ passed, thresholds: { renderMilliseconds: 5000, hitTestMilliseconds: 500 }, result, errors }, null, 2));
    if (!passed) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
