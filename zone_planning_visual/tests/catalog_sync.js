"use strict";

const { chromium } = require("playwright");

const EDGE_PATH = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

(async () => {
  const baseUrl = process.env.ZONE_PLANNING_BASE_URL || "http://127.0.0.1:8878";
  const browserErrors = [];
  const browser = await chromium.launch({ headless: true, executablePath: EDGE_PATH });
  const page = await browser.newPage();
  page.on("console", (message) => { if (message.type() === "error") browserErrors.push(message.text()); });
  page.on("pageerror", (error) => browserErrors.push(error.message));

  try {
    await page.goto(baseUrl, { waitUntil: "networkidle" });
    await page.locator(".mode-btn[data-view='datasets']").click();
    const versionName = `目录同步浏览器测试-${Date.now()}`;
    const version = await page.evaluate(async (name) => {
      const response = await fetch("/api/versions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, note: "刷新版本按钮自动化测试" })
      });
      return response.json();
    }, versionName);

    await page.locator("#refreshDatasets").click();
    await page.locator(".dataset-card").filter({ hasText: versionName }).waitFor();
    const refreshAddedCard = await page.locator(".dataset-card").filter({ hasText: versionName }).count();

    await page.evaluate(async (versionId) => fetch(`/api/versions/${versionId}`, { method: "DELETE" }), version.id);
    await page.locator("#refreshDatasets").click();
    await page.waitForFunction((name) => ![...document.querySelectorAll(".dataset-card")].some((card) => card.textContent.includes(name)), versionName);

    const report = {
      refreshButtonVisible: await page.locator("#refreshDatasets").isVisible(),
      refreshAddedCard,
      removedCardCount: await page.locator(".dataset-card").filter({ hasText: versionName }).count(),
      selectedVersion: await page.locator("#versionSelect").inputValue(),
      toast: await page.locator("#toast").textContent(),
      browserErrors
    };
    console.log(JSON.stringify(report, null, 2));
    if (!report.refreshButtonVisible || report.refreshAddedCard !== 1 || report.removedCardCount !== 0 || !report.selectedVersion || report.browserErrors.length) process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
