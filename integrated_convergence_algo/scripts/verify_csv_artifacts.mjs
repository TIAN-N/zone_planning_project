import fs from "node:fs/promises";
import path from "node:path";
import { Workbook } from "@oai/artifact-tool";

const datasetRoot = path.resolve(process.argv[2] ?? "dataset");
const directoryEntries = (await fs.readdir(datasetRoot, { withFileTypes: true }))
  .filter((entry) => entry.isDirectory());
const datasetNames = [];
for (const entry of directoryEntries) {
  const inputPath = path.join(datasetRoot, entry.name, "input");
  const outputPath = path.join(datasetRoot, entry.name, "output");
  try {
    const [inputStat, outputStat] = await Promise.all([
      fs.stat(inputPath),
      fs.stat(outputPath),
    ]);
    if (inputStat.isDirectory() && outputStat.isDirectory()) {
      datasetNames.push(entry.name);
    }
  } catch {
    // 回归容器等非平台数据集目录不参与正式CSV契约检查。
  }
}
datasetNames.sort();

const summaries = [];
for (const datasetName of datasetNames) {
  for (const relativePath of [
    "input/site_data.csv",
    "input/computer_lab_data.csv",
    "input/polygon.csv",
    "output/solution1/result.csv",
    "output/solution1/equipment_room_bearing_rate.csv",
    "output/solution2/result.csv",
    "output/solution2/equipment_room_bearing_rate.csv",
    "output/benchmark/solver_comparison.csv",
  ]) {
    const filePath = path.join(datasetRoot, datasetName, relativePath);
    const csvText = await fs.readFile(filePath, "utf8");
    const workbook = await Workbook.fromCSV(csvText, { sheetName: "数据" });
    const overview = await workbook.inspect({
      kind: "sheet",
      include: "id,name",
      maxChars: 500,
    });
    const sample = await workbook.inspect({
      kind: "region",
      sheetId: "数据",
      range: "A1:F3",
      maxChars: 1200,
    });
    summaries.push({ datasetName, relativePath, overview, sample });
  }
}
console.log(JSON.stringify({
  verifiedFiles: summaries.length,
  datasets: datasetNames,
  firstSample: summaries[0],
  lastSample: summaries[summaries.length - 1],
}, null, 2));
