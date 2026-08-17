"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require("playwright");

const PROJECT_ROOT = path.resolve(__dirname, "..");
const SAMPLE_ROOT = path.join(PROJECT_ROOT, "sample_data", "guangzhou_demo");
const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8765";

function collectFiles(root, prefix = path.basename(root)) {
  const files = [];
  const visit = (directory) => {
    for (const name of fs.readdirSync(directory)) {
      const absolute = path.join(directory, name);
      if (fs.statSync(absolute).isDirectory()) visit(absolute);
      else files.push({
        name,
        relativePath: path.posix.join(prefix, path.relative(root, absolute).split(path.sep).join("/")),
        base64: fs.readFileSync(absolute).toString("base64")
      });
    }
  };
  visit(root);
  return files;
}

async function chooseDirectory(page, selector, root, prefix = path.basename(root)) {
  const files = collectFiles(root, prefix);
  await page.locator(selector).evaluate((input, entries) => {
    const transfer = new DataTransfer();
    entries.forEach((entry) => {
      const binary = atob(entry.base64);
      const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
      const file = new File([bytes], entry.name, { type: "application/octet-stream" });
      Object.defineProperty(file, "webkitRelativePath", { value: entry.relativePath });
      transfer.items.add(file);
    });
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }, files);
}

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage({ viewport: { width: 1680, height: 1050 }, deviceScaleFactor: 1 });
  const browserErrors = [];
  const externalRequests = [];
  page.on("console", (message) => { if (message.type() === "error") browserErrors.push(message.text()); });
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("request", (request) => {
    if (!request.url().startsWith(BASE_URL)) externalRequests.push(request.url());
  });

  const report = {};
  const testVersionName = `E2E 全流程 ${Date.now()}`;
  let temporaryRoot;
  try {
    temporaryRoot = fs.mkdtempSync(path.join(os.tmpdir(), "zpv-e2e-"));
    const uploadProject = path.join(temporaryRoot, "project");
    fs.cpSync(SAMPLE_ROOT, uploadProject, { recursive: true });
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#kpiStrip .kpi-card");
    await page.waitForFunction(() => document.querySelector("#serviceState").textContent.includes("已连接"));
    report.initial = {
      title: await page.title(),
      kpis: await page.locator("#kpiStrip .kpi-card").count(),
      layers: await page.locator("#layerList .layer-item").count(),
      legendRows: await page.locator("#legendContent .legend-row").count(),
      canvasReady: await page.locator("#mapCanvas").evaluate((canvas) => canvas.width > 1000 && canvas.height > 400),
      containsNaN: (await page.locator("#kpiStrip").textContent()).includes("NaN")
    };

    await page.locator(".panel-tab[data-tab='search']").click();
    await page.locator("#searchInput").fill("天河区");
    await page.waitForSelector("#searchResults .search-result");
    await page.locator("#searchResults .search-result").first().click();
    report.search = {
      resultCount: await page.locator("#searchResults .search-result").count(),
      detailVisible: await page.locator("#detailDrawer").evaluate((element) => !element.classList.contains("closed")),
      detailTitle: await page.locator("#detailTitle").textContent()
    };
    await page.locator("#closeDrawer").click();

    await page.locator(".panel-tab[data-tab='style']").click();
    await page.locator("[data-base-shape='business']").selectOption("square");
    await page.locator("[data-base-size='business']").fill("6");
    await page.locator("[data-style-type='line']").click();
    await page.locator("[data-line-pattern]").selectOption("dashdot");
    await page.locator("[data-base-color='links']").fill("#ff3366");
    report.styles = await page.evaluate(() => ({
      pointShape: document.querySelector("[data-style-type='point']") ? "square" : "missing",
      linePattern: document.querySelector("[data-line-pattern]").value,
      lineColor: document.querySelector("[data-base-color='links']").value
    }));

    await page.locator("#snapshotSelect").selectOption("output2");
    await page.waitForFunction(() => document.querySelector("#singleMapLabel").textContent.includes("output2"));
    await page.locator("#solutionSelect").selectOption("solution2");
    await page.waitForFunction(() => document.querySelector("#singleMapLabel").textContent.includes("solution2"));
    report.switching = await page.locator("#singleMapLabel").textContent();

    await page.locator("#compareToggle").click();
    await page.waitForSelector("#comparePanel:not(.hidden) #compareMetrics .compare-metric");
    report.compare = {
      metrics: await page.locator("#compareMetrics .compare-metric").count(),
      leftCanvas: await page.locator("#leftCompareCanvas").evaluate((canvas) => canvas.width > 500),
      rightCanvas: await page.locator("#rightCompareCanvas").evaluate((canvas) => canvas.width > 500)
    };
    await page.locator("#compareToggle").click();

    await page.locator("#openUpload").click();
    await page.locator("#newVersionName").fill(testVersionName);
    await chooseDirectory(page, "#newVersionFolderInput", uploadProject, "project");
    await page.waitForFunction(() => document.querySelector("#newFolderTitle").textContent.includes("已选择"));
    await page.locator("#uploadNext").click();
    await page.waitForFunction(() => document.querySelector("#uploadNext").dataset.step === "3", null, { timeout: 120000 });
    report.newVersion = {
      parsed: (await page.locator("#parseStatus").textContent()).includes("解析") || (await page.locator("#parseBar").getAttribute("style")).includes("100%"),
      summary: await page.locator("#uploadStep3 .parse-summary").textContent()
    };
    await page.locator("#uploadNext").click();
    await page.waitForFunction((name) => document.querySelector("#singleMapLabel").textContent.includes(name), testVersionName, { timeout: 30000 });

    await page.locator(".mode-btn[data-view='datasets']").click();
    const card = page.locator(".dataset-card").filter({ hasText: testVersionName });
    await card.waitFor();
    report.directory = {
      inputVisible: (await card.textContent()).includes("input/"),
      outputVisible: (await card.textContent()).includes("output/"),
      output2Visible: (await card.textContent()).includes("output2/"),
      fileCount: await card.locator(".tree-file").count()
    };

    const output3 = path.join(temporaryRoot, "output3");
    fs.cpSync(path.join(uploadProject, "output2"), output3, { recursive: true });
    await card.locator(".add-output").click();
    await page.locator("#newSnapshotName").fill("output3");
    await chooseDirectory(page, "#dataUpdateFolderInput", output3, "output3");
    await page.locator("#confirmDataUpdate").click();
    await page.locator("#dataUpdateModal").waitFor({ state: "hidden", timeout: 120000 });
    const refreshedCard = page.locator(".dataset-card").filter({ hasText: testVersionName });
    await refreshedCard.waitFor();
    report.addOutput = {
      output3Visible: (await refreshedCard.textContent()).includes("output3"),
      snapshotRows: await refreshedCard.locator(".snapshot-row").count()
    };

    await refreshedCard.locator(".update-input").click();
    await chooseDirectory(page, "#dataUpdateFolderInput", path.join(uploadProject, "input"), "input");
    await page.locator("#confirmDataUpdate").click();
    await page.locator("#dataUpdateModal").waitFor({ state: "hidden", timeout: 120000 });
    report.updateInput = { success: true };

    const finalCard = page.locator(".dataset-card").filter({ hasText: testVersionName });
    await finalCard.locator(".show-report").first().click();
    await page.waitForSelector("#dataUpdateModal:not(.hidden)");
    report.parseReport = {
      title: await page.locator("#dataUpdateTitle").textContent(),
      statusText: await page.locator("#updateModeHelp").textContent()
    };
    await page.locator("#confirmDataUpdate").click();

    page.once("dialog", (dialog) => dialog.accept());
    await finalCard.locator(".delete-version").click();
    await page.waitForFunction((name) => ![...document.querySelectorAll(".dataset-card")].some((cardElement) => cardElement.textContent.includes(name)), testVersionName, { timeout: 30000 });
    report.deleteVersion = { removedFromCatalog: true };
    report.browserErrors = browserErrors;
    report.externalRequests = externalRequests;
  } finally {
    await browser.close();
    if (temporaryRoot) fs.rmSync(temporaryRoot, { recursive: true, force: true });
  }

  const passed = report.initial.kpis === 8 && report.initial.layers === 5 && report.initial.canvasReady && !report.initial.containsNaN &&
    report.search.detailVisible && report.styles.linePattern === "dashdot" && report.styles.lineColor === "#ff3366" &&
    report.compare.metrics === 3 && report.directory.inputVisible && report.directory.output2Visible &&
    report.addOutput.output3Visible && report.addOutput.snapshotRows === 3 && report.updateInput.success &&
    report.deleteVersion.removedFromCatalog && browserErrors.length === 0 && externalRequests.length === 0;
  console.log(JSON.stringify({ passed, report }, null, 2));
  if (!passed) process.exitCode = 1;
}

run().catch((error) => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
