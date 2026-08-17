"use strict";

const path = require("path");
const { chromium } = require("playwright");

async function run() {
  const browser = await chromium.launch({
    headless: true,
    executablePath: "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
  });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
  const errors = [];
  const externalRequests = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (!request.url().startsWith("http://127.0.0.1:8765")) externalRequests.push(request.url());
  });

  await page.goto("http://127.0.0.1:8765/", { waitUntil: "networkidle" });
  await page.waitForSelector("#kpiStrip .kpi-card");
  await page.waitForFunction(() => document.querySelector("#mapCanvas").width > 500);

  const initial = {
    title: await page.title(),
    kpis: await page.locator("#kpiStrip .kpi-card").count(),
    layers: await page.locator("#layerList .layer-item").count(),
    polygons: await page.locator("#legendContent .legend-row").count(),
    containsNaN: (await page.locator("#kpiStrip").textContent()).includes("NaN")
  };
  await page.screenshot({ path: path.resolve(__dirname, "../artifacts/workspace.png"), fullPage: true });

  await page.locator(".panel-tab[data-tab='search']").click();
  await page.locator("#searchInput").fill("天河区");
  await page.waitForSelector("#searchResults .search-result");
  const results = await page.locator("#searchResults .search-result").count();
  await page.locator("#searchResults .search-result").first().click();
  await page.waitForFunction(() => !document.querySelector("#detailDrawer").classList.contains("closed"));
  const detailTitle = await page.locator("#detailTitle").textContent();
  await page.locator("#closeDrawer").click();

  await page.locator(".panel-tab[data-tab='style']").click();
  const pointDefaultEditors = await page.locator("#baseStyleEditor .base-style-row").count();
  await page.locator("[data-base-shape='business']").selectOption("square");
  await page.locator("[data-base-size='business']").fill("4");
  await page.locator("#openStyleModal").click();
  await page.locator("#saveStyleRule").click();
  const customRuleVisible = await page.getByText("高价值企业业务点", { exact: true }).isVisible();
  await page.locator("[data-style-type='line']").click();
  await page.locator("[data-line-pattern]").selectOption("dashdot");
  await page.locator("[data-line-width]").fill("2");
  const linePattern = await page.locator("[data-line-pattern]").inputValue();
  await page.screenshot({ path: path.resolve(__dirname, "../artifacts/style-controls.png"), fullPage: true });

  await page.locator("#compareToggle").click();
  await page.waitForFunction(() => !document.querySelector("#comparePanel").classList.contains("hidden"));
  await page.screenshot({ path: path.resolve(__dirname, "../artifacts/compare.png"), fullPage: true });
  const compareMetrics = await page.locator("#compareMetrics .compare-metric").count();
  const compareSelectors = await page.locator(".compare-select-group select").count();

  await page.locator(".mode-btn[data-view='datasets']").click();
  await page.waitForSelector("#datasetCards .dataset-card");
  const fileTrees = await page.locator("#datasetCards .file-tree").count();
  await page.locator(".add-output[data-version='gz-baseline']").click();
  await page.waitForFunction(() => !document.querySelector("#dataUpdateModal").classList.contains("hidden"));
  const outputHelp = await page.locator("#updateModeHelp").textContent();
  await page.screenshot({ path: path.resolve(__dirname, "../artifacts/add-output.png"), fullPage: true });
  await page.locator("#confirmDataUpdate").click();
  await page.waitForFunction(() => document.querySelector("#dataUpdateModal").classList.contains("hidden"));
  const output3Visible = await page.locator("#datasetCards .snapshot-row b", { hasText: "output3" }).first().isVisible();
  await page.locator(".update-input[data-version='gz-baseline']").click();
  const updateInputTitle = await page.locator("#dataUpdateTitle").textContent();
  await page.locator(".data-update-close").first().click();
  await page.screenshot({ path: path.resolve(__dirname, "../artifacts/datasets.png"), fullPage: true });
  const datasetCards = await page.locator("#datasetCards .dataset-card").count();

  console.log(JSON.stringify({ initial, results, detailTitle, pointDefaultEditors, customRuleVisible, linePattern, compareMetrics, compareSelectors, datasetCards, fileTrees, outputHelp, output3Visible, updateInputTitle, externalRequests, errors }, null, 2));
  await browser.close();
  if (errors.length || externalRequests.length || initial.containsNaN || compareSelectors !== 6 || pointDefaultEditors !== 3 || linePattern !== "dashdot" || fileTrees !== 2 || !output3Visible || updateInputTitle !== "更新输入数据") process.exitCode = 1;
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
