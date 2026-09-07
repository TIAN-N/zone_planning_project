"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require("playwright");

const BASE_URL = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8765";
const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

async function run() {
  const temporaryRoot = fs.mkdtempSync(path.join(os.tmpdir(), "zpv-ui-config-"));
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage({ viewport: { width: 1366, height: 700 } });
  const browserErrors = [];
  const externalRequests = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") browserErrors.push(message.text()); });
  page.on("request", (request) => { if (!request.url().startsWith(BASE_URL)) externalRequests.push(request.url()); });
  try {
    await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#kpiStrip .kpi-card");

    const polygonGrouping = await page.evaluate(() => {
      const polygons = currentDataset().districts;
      const groups = [...new Set(polygons.map((polygon) => polygon.solutionGroup))];
      const groupColors = Object.fromEntries(groups.map((group) => [group, solutionGroupColor(group)]));
      const luminance = (color) => {
        const channels = color.slice(1).match(/.{2}/g).map((value) => parseInt(value, 16) / 255);
        return channels.reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
      };
      return {
        groupCount: groups.length,
        groupColors,
        sameGroupSameColor: polygons.every((polygon) => solutionGroupColor(polygon.solutionGroup) === groupColors[polygon.solutionGroup]),
        repeatedGroups: groups.filter((group) => polygons.filter((polygon) => polygon.solutionGroup === group).length > 1).length,
        allColorsLight: Object.values(groupColors).every((color) => luminance(color) > 0.68),
        legendGroups: [...document.querySelectorAll("#legendContent .legend-row span")].filter((item) => item.textContent.startsWith("综区分组")).map((item) => item.textContent)
      };
    });

    const firstName = page.locator("[data-layer-name='business']");
    await firstName.fill("客户业务点");
    await firstName.press("Tab");
    const renamed = await firstName.inputValue() === "客户业务点";

    await page.locator(".panel-tab[data-tab='style']").click();
    await page.locator("[data-style-type='line']").click();
    const defaultLongLinkRule = page.locator("#styleRuleList .style-rule").filter({ hasText: "超长收敛链路" });
    await defaultLongLinkRule.locator("[data-edit-style-layer]").click();
    await page.locator("#ruleConditions [data-condition-value]").fill("8000");
    await page.locator("#ruleColor").fill("#e11d48");
    await page.locator("#ruleLinePattern").selectOption("dashed");
    await page.locator("#saveStyleRule").click();
    const longLinkConfiguration = await page.evaluate(() => {
      const layer = state.derivedLayers.find((item) => item.id === "derived-default-long-links");
      return { threshold: layer.conditions[0].value, color: layer.style.color, pattern: layer.style.pattern, quickFilter: document.getElementById("longLinkQuickSummary").textContent, legend: document.getElementById("legendContent").textContent };
    });
    const v4Deletion = await page.evaluate(() => {
      const original = saveLayerConfiguration();
      const withoutDefault = { ...original, derivedLayers: original.derivedLayers.filter((layer) => layer.id !== "derived-default-long-links") };
      applyLayerConfiguration(withoutDefault);
      const result = { recreated: state.derivedLayers.some((layer) => layer.id === "derived-default-long-links"), quickFilterDisabled: document.querySelector("[data-filter='long']").disabled, quickFilterText: document.getElementById("longLinkQuickSummary").textContent };
      applyLayerConfiguration(original);
      return result;
    });
    await page.locator("[data-style-type='point']").click();
    await page.locator("#openStyleModal").click();
    const initialConditions = await page.locator("#ruleConditions .condition-row").count();
    await page.locator("#ruleConditions .condition-row").first().locator("button").click();
    const afterDelete = await page.locator("#ruleConditions .condition-row").count();
    await page.locator("#addRuleCondition").click();
    const afterAdd = await page.locator("#ruleConditions .condition-row").count();
    await page.locator("#ruleLogic").selectOption("or");
    await page.locator("#ruleConditions .condition-row").last().locator("[data-condition-value]").fill("home");
    await page.locator("#ruleName").fill("E2E 高价值或家庭业务");
    await page.locator("#ruleColor").fill("#00ffcc");
    await page.locator("#saveStyleRule").click();
    await page.locator("#styleModal").waitFor({ state: "hidden" });
    const derivedInStyle = await page.locator("#styleRuleList").getByText("E2E 高价值或家庭业务", { exact: true }).isVisible();

    await page.locator("[data-edit-style-layer]").click();
    const editPreloaded = await page.locator("#styleModalTitle").textContent() === "编辑派生数据图层" && await page.locator("#ruleConditions .condition-row").count() === 2;
    await page.locator("#ruleName").fill("E2E 已编辑派生图层");
    await page.locator("#ruleColor").fill("#ff3366");
    await page.locator("#ruleOpacity").fill("35");
    await page.locator("#saveStyleRule").click();
    await page.locator("#styleModal").waitFor({ state: "hidden" });
    const editSaved = await page.locator("#styleRuleList").getByText("E2E 已编辑派生图层", { exact: true }).isVisible() && await page.locator("#styleRuleList .style-rule").count() === 1;

    const sliderLayout = await page.locator(".base-style-row").first().evaluate((row) => { const slider = row.querySelector("input[type='range']").getBoundingClientRect(); const bounds = row.getBoundingClientRect(); return { sliderRight: slider.right, rowRight: bounds.right, inside: slider.right <= bounds.right + 0.5 }; });
    const zoomRange = await page.evaluate(() => { mainMap.zoom = 1; mainMap.zoomBy(1000); const maximum = mainMap.zoom; mainMap.zoomBy(0.000001); const minimum = mainMap.zoom; mainMap.fit(); return { minimum, maximum }; });

    await page.locator(".panel-tab[data-tab='layers']").click();
    let derivedLayer = page.locator(".derived-layer").last();
    const derivedInLayers = await derivedLayer.count() === 1;
    const derivedCountText = await derivedLayer.locator(".layer-name span").textContent();
    await derivedLayer.locator("[data-opacity]").fill("80");
    const derivedTransparency = await page.evaluate(() => ({ slider: Number(document.querySelector('.derived-layer:last-child [data-opacity]').value), internalOpacity: state.derivedLayers.find((layer) => layer.name === "E2E 已编辑派生图层").opacity }));
    await page.locator("[data-opacity='business']").fill("70");
    const baseTransparency = await page.evaluate(() => ({ slider: Number(document.querySelector("[data-opacity='business']").value), internalOpacity: state.opacity.business }));

    const downloadPromise = page.waitForEvent("download");
    await page.locator(".export-layer-config").first().click();
    const download = await downloadPromise;
    const downloadedPath = path.join(temporaryRoot, "layer-config.json");
    await download.saveAs(downloadedPath);
    const downloadedConfig = JSON.parse(fs.readFileSync(downloadedPath, "utf8"));

    await derivedLayer.locator(".layer-name-input").fill("临时重命名");
    await derivedLayer.locator(".layer-name-input").press("Tab");
    await page.locator("#layerConfigInput").setInputFiles(downloadedPath);
    await page.waitForFunction(() => [...document.querySelectorAll(".layer-name-input")].some((item) => item.value === "E2E 已编辑派生图层"));
    derivedLayer = page.locator(".derived-layer").last();
    const importRestored = await derivedLayer.locator(".layer-name-input").inputValue() === "E2E 已编辑派生图层";
    const v2Migration = await page.evaluate(() => {
      const current = JSON.parse(localStorage.getItem("zone-planning-layer-config-v2"));
      const legacyLayers = current.derivedLayers.filter((layer) => layer.id !== "derived-default-long-links").map(({ transparency, ...layer }) => ({ ...layer, opacity: 0.66 }));
      const legacy = { schemaVersion: 2, layerNames: current.layerNames, layers: current.layers, opacity: { business: 0.42 }, baseStyles: current.baseStyles, derivedLayers: legacyLayers };
      applyLayerConfiguration(legacy);
      return { businessOpacity: state.opacity.business, derivedOpacity: state.derivedLayers.find((layer) => layer.name === "E2E 已编辑派生图层").opacity, hasDefaultLongLinkRule: state.derivedLayers.some((layer) => layer.id === "derived-default-long-links"), savedSchema: JSON.parse(localStorage.getItem("zone-planning-layer-config-v2")).schemaVersion };
    });

    await page.locator(".panel-tab[data-tab='search']").click();
    await page.locator("#searchInput").fill("天河区");
    await page.locator("#searchResults .search-result").first().click();
    const glowActive = await page.evaluate(() => Boolean(mainMap.glowObject) && mainMap.glowUntil > performance.now());

    await page.locator("#searchInput").fill("LINK-");
    await page.locator("#searchResults .search-result").first().click();
    const linkSearch = await page.locator("#detailType").textContent() === "收敛链路";

    await page.locator(".panel-tab[data-tab='style']").click();
    const scroll = await page.locator(".panel-content").evaluate((element) => { element.scrollTop = element.scrollHeight; return { top: element.scrollTop, height: element.clientHeight, scrollHeight: element.scrollHeight }; });
    const bodyText = await page.locator("body").textContent();
    const terminologyOk = !bodyText.includes("已有机房") && !bodyText.includes("新增机房") && bodyText.includes("现网机房") && bodyText.includes("新建机房");
    const editedConfigLayer = downloadedConfig.derivedLayers.find((layer) => layer.name === "E2E 已编辑派生图层");
    const result = { polygonGrouping, renamed, longLinkConfiguration, v4Deletion, initialConditions, afterDelete, afterAdd, derivedInStyle, editPreloaded, editSaved, sliderLayout, zoomRange, derivedInLayers, derivedCountText, derivedTransparency, baseTransparency, configSchema: downloadedConfig.schemaVersion, configTransparency: editedConfigLayer?.transparency, configDerivedLayers: downloadedConfig.derivedLayers.length, importRestored, v2Migration, glowActive, linkSearch, scroll, terminologyOk, browserErrors, externalRequests };
    const passed = polygonGrouping.groupCount === 4 && Object.keys(polygonGrouping.groupColors).length === 4 && polygonGrouping.sameGroupSameColor && polygonGrouping.repeatedGroups === 4 && polygonGrouping.allColorsLight && polygonGrouping.legendGroups.length === 4 && renamed && longLinkConfiguration.threshold === "8000" && longLinkConfiguration.color === "#e11d48" && longLinkConfiguration.pattern === "dashed" && longLinkConfiguration.quickFilter.includes("8000") && longLinkConfiguration.legend.includes("8000") && !v4Deletion.recreated && v4Deletion.quickFilterDisabled && v4Deletion.quickFilterText === "未配置" && initialConditions === 2 && afterDelete === 1 && afterAdd === 2 && derivedInStyle && editPreloaded && editSaved && sliderLayout.inside && zoomRange.minimum === 0.15 && zoomRange.maximum === 80 && derivedInLayers && Math.abs(derivedTransparency.internalOpacity - 0.2) < 0.001 && Math.abs(baseTransparency.internalOpacity - 0.3) < 0.001 && downloadedConfig.schemaVersion === 4 && Math.abs(editedConfigLayer.transparency - 0.8) < 0.001 && downloadedConfig.derivedLayers.length === 2 && importRestored && Math.abs(v2Migration.businessOpacity - 0.42) < 0.001 && Math.abs(v2Migration.derivedOpacity - 0.66) < 0.001 && v2Migration.hasDefaultLongLinkRule && v2Migration.savedSchema === 4 && glowActive && linkSearch && scroll.top > 0 && terminologyOk && browserErrors.length === 0 && externalRequests.length === 0;
    console.log(JSON.stringify({ passed, result }, null, 2));
    if (!passed) process.exitCode = 1;
  } finally {
    await browser.close();
    fs.rmSync(temporaryRoot, { recursive: true, force: true });
  }
}

run().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
