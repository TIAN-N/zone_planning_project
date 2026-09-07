"use strict";

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const PROJECT_ROOT = path.resolve(__dirname, "..");
const SAMPLE_ROOT = path.join(PROJECT_ROOT, "sample_data", "guangzhou_demo");
const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8765";

function collectFiles(root, prefix = path.basename(root), include = () => true) {
  const files = [];
  const visit = (directory) => {
    for (const name of fs.readdirSync(directory)) {
      const absolute = path.join(directory, name);
      if (fs.statSync(absolute).isDirectory()) visit(absolute);
      else {
        const relative = path.relative(root, absolute).split(path.sep).join("/");
        if (include(relative)) files.push({
          name,
          relativePath: path.posix.join(prefix, relative),
          base64: fs.readFileSync(absolute).toString("base64")
        });
      }
    }
  };
  visit(root);
  return files;
}

async function chooseDirectory(page, selector, root, prefix = path.basename(root), include = () => true) {
  const files = collectFiles(root, prefix, include);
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

async function waitForDataUpdate(page, label) {
  await page.waitForFunction(() => {
    const modal = document.querySelector("#dataUpdateModal");
    const toast = document.querySelector("#toast");
    return modal.classList.contains("hidden") || (!toast.classList.contains("hidden") && /失败|错误|不一致/.test(toast.textContent));
  }, null, { timeout: 120000 });
  if (!await page.locator("#dataUpdateModal").evaluate((element) => element.classList.contains("hidden"))) {
    throw new Error(`${label}未完成：${await page.locator("#toast").textContent()}`);
  }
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
  try {
    const uploadProject = SAMPLE_ROOT;
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#kpiStrip .kpi-card");
    await page.waitForFunction(() => document.querySelector("#serviceState").textContent.includes("已连接"));
    report.initial = {
      title: await page.title(),
      kpis: await page.locator("#kpiStrip .kpi-card").count(),
      layers: await page.locator("#layerList .layer-item").count(),
      legendRows: await page.locator("#legendContent .legend-row").count(),
      canvasReady: await page.locator("#mapCanvas").evaluate((canvas) => canvas.width > 1000 && canvas.height > 400),
      containsNaN: (await page.locator("#kpiStrip").textContent()).includes("NaN"),
      polygonGrouping: await page.evaluate(() => {
        const polygons = currentDataset().districts;
        const groups = [...new Set(polygons.map((polygon) => polygon.solutionGroup))];
        const colors = new Map(groups.map((group) => [group, solutionGroupColor(group)]));
        return {
          groupCount: groups.length,
          uniqueColorCount: new Set(colors.values()).size,
          repeatedGroupCount: groups.filter((group) => polygons.filter((polygon) => polygon.solutionGroup === group).length > 1).length,
          sameGroupSameColor: polygons.every((polygon) => solutionGroupColor(polygon.solutionGroup) === colors.get(polygon.solutionGroup)),
          lightPalette: [...colors.values()].every((color) => /^#[89a-f][0-9a-f]{5}$/i.test(color))
        };
      })
    };
    report.configMigration = await page.evaluate(() => {
      const legacy = saveLayerConfiguration();
      legacy.schemaVersion = 3;
      legacy.derivedLayers = [];
      applyLayerConfiguration(legacy);
      const migrated = JSON.parse(localStorage.getItem("zone-planning-layer-config-v2"));
      return {
        schemaVersion: migrated.schemaVersion,
        hasDefaultLongLinkRule: migrated.derivedLayers.some((layer) => layer.id === "derived-default-long-links")
      };
    });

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
    const longLinkRule = page.locator("#styleRuleList .style-rule").filter({ hasText: "超长收敛链路" });
    await longLinkRule.locator("[data-edit-style-layer]").click();
    await page.locator("#ruleConditions [data-condition-value]").fill("8000");
    await page.locator("#ruleColor").fill("#e11d48");
    await page.locator("#ruleLinePattern").selectOption("dashed");
    await page.locator("#saveStyleRule").click();
    await page.locator("[data-line-pattern]").selectOption("dashdot");
    await page.locator("[data-base-color='links']").fill("#ff3366");
    report.styles = await page.evaluate(() => ({
      pointShape: document.querySelector("[data-style-type='point']") ? "square" : "missing",
      linePattern: document.querySelector("[data-line-pattern]").value,
      lineColor: document.querySelector("[data-base-color='links']").value,
      longLinkRule: JSON.parse(localStorage.getItem("zone-planning-layer-config-v2")).derivedLayers.find((layer) => layer.id === "derived-default-long-links"),
      longLinkLegend: [...document.querySelectorAll("#legendContent .legend-row")].some((row) => row.textContent.includes("超长收敛链路") && row.textContent.includes("8000")),
      longLinkQuickFilter: document.getElementById("longLinkQuickSummary").textContent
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

    await card.locator(".add-output").click();
    await page.locator("#newSnapshotName").fill("output3");
    await chooseDirectory(page, "#dataUpdateFolderInput", path.join(uploadProject, "output2"), "output3");
    await page.locator("#confirmDataUpdate").click();
    await waitForDataUpdate(page, "添加 output3");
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

    const beforeReplacementCard = page.locator(".dataset-card").filter({ hasText: testVersionName });
    await beforeReplacementCard.locator(".full-replace").click();
    await page.waitForSelector("#dataUpdateModal:not(.hidden)");
    const replacementTitle = await page.locator("#dataUpdateTitle").textContent();
    await chooseDirectory(page, "#dataUpdateFolderInput", SAMPLE_ROOT, "replacement-project", (relative) => !relative.startsWith("output2/"));
    page.once("dialog", (dialog) => dialog.accept());
    await page.locator("#confirmDataUpdate").click();
    await page.locator("#dataUpdateModal").waitFor({ state: "hidden", timeout: 120000 });
    const replacedCard = page.locator(".dataset-card").filter({ hasText: testVersionName });
    await replacedCard.waitFor();
    report.fullReplace = {
      title: replacementTitle,
      snapshotRows: await replacedCard.locator(".snapshot-row").count(),
      output2Removed: !(await replacedCard.textContent()).includes("output2/"),
      output3Removed: !(await replacedCard.textContent()).includes("output3/")
    };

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
  }

  const passed = report.initial.kpis === 8 && report.initial.layers === 6 && report.initial.canvasReady && !report.initial.containsNaN &&
    report.initial.polygonGrouping.groupCount === 4 && report.initial.polygonGrouping.uniqueColorCount === 4 && report.initial.polygonGrouping.repeatedGroupCount === 4 && report.initial.polygonGrouping.sameGroupSameColor && report.initial.polygonGrouping.lightPalette &&
    report.configMigration.schemaVersion === 4 && report.configMigration.hasDefaultLongLinkRule &&
    report.search.detailVisible && report.styles.linePattern === "dashdot" && report.styles.lineColor === "#ff3366" &&
    report.styles.longLinkRule?.conditions?.[0]?.value === "8000" && report.styles.longLinkRule?.style?.color === "#e11d48" &&
    report.styles.longLinkRule?.style?.pattern === "dashed" && report.styles.longLinkLegend && report.styles.longLinkQuickFilter.includes("8000") &&
    report.compare.metrics === 3 && report.directory.inputVisible && report.directory.output2Visible &&
    report.addOutput.output3Visible && report.addOutput.snapshotRows === 3 && report.updateInput.success &&
    report.fullReplace.title.includes("替换完整数据集") && report.fullReplace.snapshotRows === 1 && report.fullReplace.output2Removed && report.fullReplace.output3Removed &&
    report.deleteVersion.removedFromCatalog && browserErrors.length === 0 && externalRequests.length === 0;
  console.log(JSON.stringify({ passed, report }, null, 2));
  if (!passed) process.exitCode = 1;
}

run().catch((error) => {
  console.error(error?.stack || String(error));
  process.exitCode = 1;
});
