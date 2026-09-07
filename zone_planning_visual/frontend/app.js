"use strict";

const POPULATION_2024 = {
  "荔湾区": { area: 59.10, population: 113.50, density: 19205 },
  "越秀区": { area: 33.80, population: 98.00, density: 28994 },
  "海珠区": { area: 90.40, population: 176.99, density: 19579 },
  "天河区": { area: 96.33, population: 224.31, density: 23286 },
  "白云区": { area: 795.79, population: 369.56, density: 4644 },
  "黄埔区": { area: 484.17, population: 123.52, density: 2551 },
  "番禺区": { area: 529.94, population: 284.53, density: 5369 },
  "花都区": { area: 970.04, population: 175.06, density: 1805 },
  "南沙区": { area: 783.86, population: 98.39, density: 1255 },
  "从化区": { area: 1974.50, population: 73.97, density: 375 },
  "增城区": { area: 1616.47, population: 159.97, density: 990 }
};

const SOLUTION_GROUP_COLORS = ["#8fd3c7", "#a9c7ec", "#c8b5e8", "#f2c6a8", "#acd9b8", "#eadb98", "#efb7c5", "#add8e6", "#d4c4e8", "#c8d6a2", "#f0d3ac", "#b9cee3"];
const UNGROUPED_POLYGON_COLOR = "#cbd5df";

function createDefaultBaseStyles() {
  return {
    business: { color: "#42d1ca", shape: "circle", size: 2.2, colorOverride: false },
    existingRooms: { color: "#b092ff", shape: "diamond", size: 5 },
    newRooms: { color: "#ffad66", shape: "star", size: 6 },
    links: { color: "#519ab9", width: 0.6, pattern: "solid" },
    polygons: { strokeWidth: 0.8, fillOpacity: 0.48 }
  };
}

const DEFAULT_LONG_LINK_LAYER_ID = "derived-default-long-links";

function createDefaultDerivedLayers() {
  return [{
    id: DEFAULT_LONG_LINK_LAYER_ID,
    name: "超长收敛链路",
    source: "links",
    geometry: "line",
    logic: "and",
    conditions: [{ field: "distance", operator: "gt", value: "5000" }],
    enabled: true,
    opacity: 0.24,
    style: { color: "#ff6b7d", size: 0.9, shape: "circle", pattern: "solid" }
  }];
}

function migrateDefaultDerivedLayers(layers) {
  const hasLongLinkRule = layers.some((layer) => layer.id === DEFAULT_LONG_LINK_LAYER_ID || (
    layer.source === "links" && layer.conditions?.some((condition) => condition.field === "distance" && condition.operator === "gt" && Number(condition.value) === 5000)
  ));
  return hasLongLinkRule ? layers : [...createDefaultDerivedLayers(), ...layers];
}

function defaultLongLinkLayer() {
  return state.derivedLayers.find((layer) => layer.id === DEFAULT_LONG_LINK_LAYER_ID) || null;
}

const state = {
  geojson: null,
  current: { version: "gz-baseline", snapshot: "output", solution: "solution1" },
  layers: { business: true, existingRooms: true, newRooms: true, links: true, polygons: true },
  opacity: { business: 0.84, existingRooms: 1, newRooms: 1, links: 0.24, polygons: 0.48 },
  filter: null,
  selected: null,
  styleType: "point",
  derivedLayers: createDefaultDerivedLayers(),
  layerNames: { business: "业务点", existingRooms: "现网机房", newRooms: "新建机房", links: "收敛链路", polygons: "行政区 Polygon" },
  remoteDataCache: new Map(),
  selectedNewVersionFiles: [],
  serviceReady: false,
  baseStyles: createDefaultBaseStyles(),
  roomLabels: { enabled: true, fontSize: 10, density: 100, color: "#dcecf4" },
  measurement: { active: false, points: [], hover: null },
  compare: false,
  dataCache: new Map()
};

let catalog = [];
let editingDerivedLayerId = null;

const EMPTY_DATASET = {
  key: "empty", context: {}, districts: [], businesses: [], existingRooms: [], newRooms: [], rooms: [], links: [],
  metrics: { rooms: 0, existingRooms: 0, newRooms: 0, businesses: 0, converged: 0, unconverged: 0, abnormal: 0, averageDistance: 0, siteSelectCost: null }
};

const LAYER_CONFIG_STORAGE_KEY = "zone-planning-layer-config-v2";
const CONDITION_FIELDS = {
  business: [["businessType","业务类型"],["users","用户数量"],["status","收敛状态"],["district","行政区"],["cluster","Cluster"],["id","业务点 ID"],["name","业务点名称"]],
  existingRooms: [["level","机房级别"],["propertyRight","产权"],["relatedCount","收敛业务数"],["district","行政区"],["cluster","Cluster"],["id","机房 ID"],["name","机房名称"]],
  newRooms: [["level","机房级别"],["cost","建设成本"],["relatedCount","收敛业务数"],["district","行政区"],["cluster","Cluster"],["id","机房 ID"],["name","机房名称"]],
  links: [["distance","收敛距离（米）"],["businessType","业务类型"],["district","行政区"],["cluster","Cluster"],["sourceId","源业务点 ID"],["sinkId","目标机房 ID"]],
    polygons: [["solutionGroup","综区分组编号"],["clusterName","Cluster 名称"],["density","人口密度"],["population","常住人口"],["area","面积"],["category","区域类别"],["id","Polygon ID"],["name","行政区名称"]]
};
const CONDITION_OPERATORS = [["eq","等于"],["neq","不等于"],["gt","大于"],["gte","大于等于"],["lt","小于"],["lte","小于等于"],["contains","包含"],["in","属于（逗号分隔）"]];

function sourceGeometry(source) {
  return source === "links" ? "line" : source === "polygons" ? "polygon" : "point";
}

function sourceObjects(source, dataset = currentDataset()) {
  return source === "business" ? dataset.businesses : source === "existingRooms" ? dataset.existingRooms : source === "newRooms" ? dataset.newRooms : source === "links" ? dataset.links : dataset.districts;
}

function matchesCondition(object, condition) {
  const actual = object?.[condition.field];
  const expected = condition.value;
  const actualNumber = Number(actual);
  const expectedNumber = Number(expected);
  if (condition.operator === "eq") return String(actual ?? "").toLowerCase() === String(expected).toLowerCase();
  if (condition.operator === "neq") return String(actual ?? "").toLowerCase() !== String(expected).toLowerCase();
  if (condition.operator === "contains") return String(actual ?? "").toLowerCase().includes(String(expected).toLowerCase());
  if (condition.operator === "in") return String(expected).split(",").map((item) => item.trim().toLowerCase()).includes(String(actual ?? "").toLowerCase());
  if (!Number.isFinite(actualNumber) || !Number.isFinite(expectedNumber)) return false;
  if (condition.operator === "gt") return actualNumber > expectedNumber;
  if (condition.operator === "gte") return actualNumber >= expectedNumber;
  if (condition.operator === "lt") return actualNumber < expectedNumber;
  if (condition.operator === "lte") return actualNumber <= expectedNumber;
  return false;
}

function matchesDerivedLayer(object, layer) {
  if (!layer.conditions?.length) return true;
  const matches = layer.conditions.map((condition) => matchesCondition(object, condition));
  return layer.logic === "or" ? matches.some(Boolean) : matches.every(Boolean);
}

function derivedStyle(object, source) {
  const layer = state.derivedLayers.filter((candidate) => candidate.enabled && candidate.source === source && matchesDerivedLayer(object, candidate)).at(-1);
  return layer ? { ...layer.style, opacity: layer.opacity } : null;
}

function hasVisibleDerivedLayer(source) {
  return state.derivedLayers.some((layer) => layer.enabled && layer.source === source);
}

function derivedCount(layer, dataset = currentDataset()) {
  return sourceObjects(layer.source, dataset).filter((object) => matchesDerivedLayer(object, layer)).length;
}

function conditionSummary(layer) {
  const labels = Object.fromEntries(CONDITION_FIELDS[layer.source] || []);
  const operators = Object.fromEntries(CONDITION_OPERATORS);
  const joiner = layer.logic === "or" ? " 或 " : " 且 ";
  return (layer.conditions || []).map((condition) => `${labels[condition.field] || condition.field} ${operators[condition.operator] || condition.operator} ${condition.value}`).join(joiner) || "全部对象";
}

function saveLayerConfiguration(showMessage = false) {
  const transparency = Object.fromEntries(Object.entries(state.opacity).map(([key, opacity]) => [key, 1 - opacity]));
  const derivedLayers = state.derivedLayers.map((layer) => { const { opacity, ...rest } = layer; return { ...rest, transparency: 1 - opacity }; });
  const payload = { schemaVersion: 4, layerNames: state.layerNames, layers: state.layers, transparency, baseStyles: state.baseStyles, roomLabels: state.roomLabels, derivedLayers };
  localStorage.setItem(LAYER_CONFIG_STORAGE_KEY, JSON.stringify(payload));
  if (showMessage) showToast("图层与样式配置已保存到当前浏览器");
  return payload;
}

function applyLayerConfiguration(payload) {
  if (!payload || ![2, 3, 4].includes(payload.schemaVersion) || !payload.layerNames || !payload.baseStyles || !Array.isArray(payload.derivedLayers)) throw new Error("配置文件格式不正确或版本不受支持");
  state.layerNames = { ...state.layerNames, ...payload.layerNames };
  state.layers = { ...state.layers, ...payload.layers };
  const importedOpacity = payload.schemaVersion >= 3 ? Object.fromEntries(Object.entries(payload.transparency || {}).map(([key, transparency]) => [key, 1 - Number(transparency)])) : payload.opacity;
  state.opacity = { ...state.opacity, ...importedOpacity };
  state.baseStyles = { ...createDefaultBaseStyles(), ...payload.baseStyles };
  state.roomLabels = { ...state.roomLabels, ...(payload.roomLabels || {}) };
  const importedLayers = payload.derivedLayers.map((layer) => ({ ...layer, enabled: layer.enabled !== false, opacity: payload.schemaVersion >= 3 ? 1 - Number(layer.transparency ?? 0.1) : (Number.isFinite(layer.opacity) ? layer.opacity : 0.9) }));
  state.derivedLayers = payload.schemaVersion < 4 ? migrateDefaultDerivedLayers(importedLayers) : importedLayers;
  saveLayerConfiguration();
  renderLayers(); renderStyleRules(); renderLegend(); syncRoomLabelControls(); redrawMaps();
}

function loadSavedLayerConfiguration() {
  const raw = localStorage.getItem(LAYER_CONFIG_STORAGE_KEY);
  if (!raw) return;
  try { applyLayerConfiguration(JSON.parse(raw)); } catch (error) { localStorage.removeItem(LAYER_CONFIG_STORAGE_KEY); }
}

function exportLayerConfiguration() {
  const payload = saveLayerConfiguration();
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = `zone-planning-layer-config-${new Date().toISOString().slice(0, 10)}.json`; anchor.click();
  URL.revokeObjectURL(url); showToast("图层与样式配置已下载");
}

function hashString(value) {
  let hash = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

function createRandom(seedText) {
  let seed = hashString(seedText) || 1;
  return () => {
    seed ^= seed << 13;
    seed ^= seed >>> 17;
    seed ^= seed << 5;
    return (seed >>> 0) / 4294967296;
  };
}

function getRings(feature) {
  const geometry = feature.geometry;
  if (geometry.type === "Polygon") return [geometry.coordinates];
  if (geometry.type === "MultiPolygon") return geometry.coordinates;
  return [];
}

function ringBounds(ring) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  ring.forEach(([x, y]) => { minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y); });
  return [minX, minY, maxX, maxY];
}

function pointInRing(point, ring) {
  const [x, y] = point;
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const intersect = ((yi > y) !== (yj > y)) && (x < ((xj - xi) * (y - yi)) / ((yj - yi) || Number.EPSILON) + xi);
    if (intersect) inside = !inside;
  }
  return inside;
}

function pointInFeature(point, feature) {
  return getRings(feature).some((polygon) => pointInRing(point, polygon[0]) && !polygon.slice(1).some((hole) => pointInRing(point, hole)));
}

function samplePoint(feature, random) {
  const polygons = getRings(feature);
  const weighted = polygons.map((polygon) => {
    const bounds = ringBounds(polygon[0]);
    return { polygon, bounds, weight: Math.max(0.000001, (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])) };
  });
  const sum = weighted.reduce((acc, item) => acc + item.weight, 0);
  for (let attempt = 0; attempt < 700; attempt += 1) {
    let target = random() * sum;
    const selected = weighted.find((item) => (target -= item.weight) <= 0) || weighted[0];
    const [minX, minY, maxX, maxY] = selected.bounds;
    const point = [minX + random() * (maxX - minX), minY + random() * (maxY - minY)];
    if (pointInRing(point, selected.polygon[0]) && !selected.polygon.slice(1).some((hole) => pointInRing(point, hole))) return point;
  }
  const center = feature.properties.center || feature.properties.centroid;
  return center ? center.map(Number) : weighted[0].polygon[0][0];
}

function haversine(a, b) {
  const rad = Math.PI / 180;
  const dLat = (b[1] - a[1]) * rad;
  const dLon = (b[0] - a[0]) * rad;
  const lat1 = a[1] * rad;
  const lat2 = b[1] * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return 6371000 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

function getClusterName(district, solution) {
  const central = ["荔湾区", "越秀区", "海珠区", "天河区", "白云区"];
  if (solution === "solution1") {
    if (central.includes(district)) return "中心城区";
    if (["黄埔区", "增城区"].includes(district)) return "东部增长极";
    if (["花都区", "从化区"].includes(district)) return "北部生态带";
    return "南部湾区";
  }
  if (solution === "solution2") {
    if (["荔湾区", "越秀区", "白云区"].includes(district)) return "中心西片";
    if (["海珠区", "天河区"].includes(district)) return "中心东片";
    if (["黄埔区", "增城区"].includes(district)) return "东部产业带";
    if (["花都区", "从化区"].includes(district)) return "北部发展带";
    return "南部创新带";
  }
  if (["荔湾区", "越秀区", "海珠区"].includes(district)) return "中心西片";
  if (["天河区", "黄埔区", "增城区"].includes(district)) return "东部增长极";
  if (["白云区", "花都区", "从化区"].includes(district)) return "北部发展带";
  return "南部湾区";
}

function getSolutionGroup(district, solution) {
  const groupNames = {
    solution1: ["中心城区", "东部增长极", "北部生态带", "南部湾区"],
    solution2: ["中心西片", "中心东片", "东部产业带", "北部发展带", "南部创新带"],
    solution3: ["中心西片", "东部增长极", "北部发展带", "南部湾区"]
  };
  const names = groupNames[solution] || groupNames.solution3;
  return String(names.indexOf(getClusterName(district, solution)));
}

function solutionGroupColor(group) {
  const value = String(group ?? "").trim();
  if (!value) return UNGROUPED_POLYGON_COLOR;
  const numeric = Number(value);
  if (Number.isInteger(numeric) && numeric >= 0) return SOLUTION_GROUP_COLORS[numeric % SOLUTION_GROUP_COLORS.length];
  let hash = 0;
  for (const character of value) hash = (hash * 31 + character.codePointAt(0)) >>> 0;
  return SOLUTION_GROUP_COLORS[hash % SOLUTION_GROUP_COLORS.length];
}

function solutionGroupLabel(group) {
  const value = String(group ?? "").trim();
  return value ? `综区分组 ${value}` : "未分组 Polygon";
}

function generateDataset(context) {
  const key = `${context.version}|${context.snapshot}|${context.solution}`;
  if (state.dataCache.has(key)) return state.dataCache.get(key);
  const random = createRandom(key);
  const versionBoost = context.version === "gz-expansion" ? 1.04 : 1;
  const snapshotBoost = context.snapshot === "output2" ? 1.018 : 1;
  const solutionIndex = Number(context.solution.replace("solution", "")) || 1;
  const districts = state.geojson.features.map((feature, index) => {
    const name = feature.properties.name;
    return {
      id: String(feature.properties.adcode), type: "polygon", name, feature, index,
      ...POPULATION_2024[name], cluster: getClusterName(name, context.solution), clusterName: getClusterName(name, context.solution), solutionGroup: getSolutionGroup(name, context.solution),
      category: POPULATION_2024[name].density > 15000 ? "dense_urban" : POPULATION_2024[name].density > 4000 ? "urban" : POPULATION_2024[name].density > 1200 ? "suburban" : "rural"
    };
  });

  const businesses = [];
  const existingRooms = [];
  const newRooms = [];
  districts.forEach((district) => {
    const feature = district.feature;
    const businessCount = Math.max(22, Math.round(district.population * versionBoost * snapshotBoost));
    const roomCount = Math.max(2, Math.round(district.population / 38 + Math.sqrt(district.density) / 55));
    const densityFactor = Math.min(1, district.density / 30000);
    for (let i = 0; i < businessCount; i += 1) {
      const coord = samplePoint(feature, random);
      const typeRoll = random();
      const type = typeRoll < 0.72 ? "home" : typeRoll < 0.94 ? "enterprises" : "base_station";
      const users = type === "home" ? Math.round(6 + random() * (90 + densityFactor * 280)) : type === "enterprises" ? Math.round(1 + random() * 180) : Math.round(1 + random() * 16);
      businesses.push({
        id: `SAP-${district.id}-${String(i + 1).padStart(4, "0")}`, type: "business", name: `${district.name}${type === "home" ? "家庭" : type === "enterprises" ? "企业" : "基站"}业务-${i + 1}`,
        coord, district: district.name, cluster: district.cluster, businessType: type, users, zoneId: district.id
      });
    }
    for (let i = 0; i < roomCount; i += 1) {
      existingRooms.push({
        id: `CO-${district.id}-${String(i + 1).padStart(3, "0")}`, type: "room", roomKind: "existing", name: `${district.name}汇聚机房-${i + 1}`,
        coord: samplePoint(feature, random), district: district.name, cluster: district.cluster, level: i % 4 === 0 ? "Common Agg" : "Service Agg",
        propertyRight: random() > 0.32 ? "self_owned" : "rented", baseCapacity: 108 + (i % 3) * 36, homeCapacity: 25000 + (i % 3) * 7500, enterCapacity: 48 + (i % 2) * 48,
        loads: { TOB: 0.28 + random() * 0.68, TOH: 0.34 + random() * 0.61, TOC: 0.3 + random() * 0.65 }
      });
    }
    const newCountBase = district.density > 15000 ? 2 : district.population > 180 ? 2 : 1;
    const newCount = Math.max(0, newCountBase + (solutionIndex === 1 ? 1 : solutionIndex === 3 ? -1 : 0) + (context.version === "gz-expansion" ? 1 : 0));
    for (let i = 0; i < newCount; i += 1) {
      newRooms.push({
        id: `NEW-CO-${district.id}-${solutionIndex}-${i + 1}`, type: "room", roomKind: "new", name: `${district.name}新增综合机房-${i + 1}`,
        coord: samplePoint(feature, random), district: district.name, cluster: district.cluster, level: i % 2 ? "Common Agg" : "Service Agg", propertyRight: "self_owned",
        cost: i % 2 ? 105000 : 60000, baseCapacity: 144, homeCapacity: 40000, enterCapacity: 96,
        loads: { TOB: 0.22 + random() * 0.55, TOH: 0.25 + random() * 0.58, TOC: 0.2 + random() * 0.6 }
      });
    }
  });

  const rooms = existingRooms.concat(newRooms);
  const roomByDistrict = Object.groupBy ? Object.groupBy(rooms, (room) => room.district) : rooms.reduce((acc, room) => ((acc[room.district] ||= []).push(room), acc), {});
  const links = [];
  let unconverged = 0;
  let abnormal = 0;
  businesses.forEach((business, index) => {
    const candidates = roomByDistrict[business.district] || rooms;
    let sink = candidates.reduce((best, room) => {
      const distance = haversine(business.coord, room.coord);
      return !best || distance < best.distance ? { room, distance } : best;
    }, null);
    if (random() < 0.07 && candidates.length > 2) {
      const alternative = candidates[Math.floor(random() * candidates.length)];
      sink = { room: alternative, distance: haversine(business.coord, alternative.coord) };
    }
    const unconvRate = 0.062 - solutionIndex * 0.009 + (context.snapshot === "output2" ? -0.007 : 0) + (context.version === "gz-expansion" ? -0.006 : 0);
    if (random() < unconvRate) {
      business.status = "unconverged";
      business.reason = random() > 0.5 ? "超过最大收敛距离" : "目标机房容量不足";
      unconverged += 1;
      return;
    }
    if (index % 397 === 0) {
      business.status = "abnormal";
      business.reason = "演示：目标机房坐标关联异常";
      abnormal += 1;
      return;
    }
    business.status = "converged";
    business.sinkId = sink.room.id;
    business.distance = sink.distance;
    links.push({ id: `LINK-${business.id}`, type: "link", source: business, sink: sink.room, distance: sink.distance, district: business.district, cluster: business.cluster, businessType: business.businessType });
  });

  rooms.forEach((room) => {
    const related = links.filter((link) => link.sink.id === room.id);
    room.relatedCount = related.length;
    room.avgDistance = related.length ? related.reduce((sum, item) => sum + item.distance, 0) / related.length : 0;
    room.maxDistance = related.length ? Math.max(...related.map((item) => item.distance)) : 0;
  });

  const averageDistance = links.length ? links.reduce((sum, link) => sum + link.distance, 0) / links.length : 0;
  const baseCost = newRooms.reduce((sum, room) => sum + room.cost, 0) + links.reduce((sum, link) => sum + link.distance * 4.8, 0);
  const siteSelectCost = Math.round(baseCost * (1 + (3 - solutionIndex) * 0.035));
  const dataset = {
    key, context: { ...context }, districts, businesses, existingRooms, newRooms, rooms, links,
    metrics: { rooms: rooms.length, existingRooms: existingRooms.length, newRooms: newRooms.length, businesses: businesses.length, converged: links.length, unconverged, abnormal, averageDistance, siteSelectCost }
  };
  state.dataCache.set(key, dataset);
  return dataset;
}

function formatNumber(value, digits = 0) {
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value);
}

function formatDistance(meters) {
  if (!Number.isFinite(meters)) return "无数据";
  return meters >= 1000 ? `${formatNumber(meters / 1000, 2)} km` : `${formatNumber(meters, 0)} m`;
}

function validMetricNumber(value) {
  return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
}

function formatMetricNumber(value) {
  if (!validMetricNumber(value)) return "无数据";
  const number = Number(value);
  return formatNumber(number, Number.isInteger(number) ? 0 : 2);
}

function renderRoomLoadMetrics(room) {
  const dimensions = ["TOB", "TOH", "TOC"];
  const metricsByDimension = room.loadMetrics || Object.fromEntries(dimensions.map((dimension) => [dimension, {
    capacity: null,
    currentLoad: null,
    currentRate: room.loads?.[dimension],
  }]));
  const hasData = dimensions.some((dimension) => {
    const metrics = metricsByDimension[dimension] || {};
    return validMetricNumber(metrics.capacity) || validMetricNumber(metrics.currentLoad) || validMetricNumber(metrics.currentRate);
  });
  if (!hasData) return '<section class="detail-section"><h3>业务承载</h3><div class="load-empty">承载率报表无对应机房数据</div></section>';
  const cards = dimensions.map((dimension) => {
    const metrics = metricsByDimension[dimension] || {};
    const rateText = validMetricNumber(metrics.currentRate) ? `${formatNumber(Number(metrics.currentRate) * 100, 1)}%` : "无数据";
    const rateWidth = validMetricNumber(metrics.currentRate) ? Math.max(0, Math.min(100, Number(metrics.currentRate) * 100)) : 0;
    return `<article class="load-dimension" data-load-dimension="${dimension}"><div class="load-dimension-head"><b>${dimension}</b><span>当前承载率 ${rateText}</span></div><div class="load-metric-grid"><div><span>总容量</span><b>${formatMetricNumber(metrics.capacity)}</b></div><div><span>当前承载量</span><b>${formatMetricNumber(metrics.currentLoad)}</b></div><div><span>当前承载率</span><b>${rateText}</b></div></div><div class="load-bar"><i style="width:${rateWidth}%"></i></div></article>`;
  }).join("");
  return `<section class="detail-section"><h3>业务承载</h3><div class="load-dimensions">${cards}</div></section>`;
}

async function apiRequest(path, options = {}) {
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(payload?.error || payload?.report?.errors?.[0]?.message || `请求失败：HTTP ${response.status}`);
  return payload;
}

function solutionsFor(item, snapshotName) {
  const snapshot = item?.snapshotDetails?.find((entry) => entry.name === snapshotName);
  return snapshot ? snapshot.solutions.map((solution) => solution.name) : [];
}

function mapCacheKey(context) {
  return `${context.version}|${context.snapshot}|${context.solution}`;
}

function normalizeRemoteDataset(payload, context) {
  const businesses = payload.businesses || [];
  const rooms = payload.rooms || [];
  const businessById = new Map(businesses.map((item) => [item.id, item]));
  const roomById = new Map(rooms.map((item) => [item.id, item]));
  const links = (payload.links || []).map((link) => ({ ...link, source: businessById.get(link.sourceId), sink: roomById.get(link.sinkId) })).filter((link) => link.source && link.sink);
  return {
    ...payload,
    context: { ...context },
    key: mapCacheKey(context),
    districts: (payload.districts || []).map((item, index) => ({ ...item, index })),
    businesses,
    rooms,
    existingRooms: payload.existingRooms || rooms.filter((item) => item.roomKind === "existing"),
    newRooms: payload.newRooms || rooms.filter((item) => item.roomKind === "new"),
    links
  };
}

async function ensureDataset(context) {
  const key = mapCacheKey(context);
  if (state.remoteDataCache.has(key)) return state.remoteDataCache.get(key);
  const payload = await apiRequest(`/api/versions/${encodeURIComponent(context.version)}/snapshots/${encodeURIComponent(context.snapshot)}/solutions/${encodeURIComponent(context.solution)}/map`);
  const normalized = normalizeRemoteDataset(payload, context);
  state.remoteDataCache.set(key, normalized);
  return normalized;
}

function currentDataset() { return state.remoteDataCache.get(mapCacheKey(state.current)) || EMPTY_DATASET; }

async function loadCatalog() {
  const payload = await apiRequest("/api/versions");
  catalog = payload.versions.map((version) => {
    const snapshotDetails = version.snapshots || [];
    return {
      id: version.id,
      name: version.name,
      note: version.note || "",
      status: version.status,
      created: version.createdAt,
      updated: version.updatedAt,
      size: formatBytes(version.sizeBytes || 0),
      sizeBytes: version.sizeBytes || 0,
      snapshots: snapshotDetails.map((item) => item.name),
      snapshotDetails,
      solutions: [...new Set(snapshotDetails.flatMap((item) => item.solutions.map((solution) => solution.name)))],
      stats: version.stats || {},
      warnings: version.warnings || 0,
      errors: version.errors || 0,
      tree: version.tree || { children: [] }
    };
  });
  renderDatasetCards();
  return payload.synchronization || { added: [], updated: [], removed: [], reparsed: [] };
}

async function synchronizeCatalog(showMessage = true) {
  const button = document.getElementById("refreshDatasets");
  if (button) { button.disabled = true; button.textContent = "正在同步..."; }
  try {
    const synchronization = await loadCatalog();
    const changedCount = synchronization.added.length + synchronization.updated.length + synchronization.removed.length;
    if (changedCount) state.remoteDataCache.clear();
    populateSelectors();
    const selectable = catalog.filter((item) => item.snapshots.length > 0);
    if (selectable.length) {
      await refreshContext();
    } else {
      state.remoteDataCache.clear();
      renderKpis(EMPTY_DATASET); renderLayers(); renderStyleRules(); renderLegend(); redrawMaps();
      switchView("datasets");
    }
    if (showMessage) showToast(`版本同步完成：新增 ${synchronization.added.length}，更新 ${synchronization.updated.length}，移除 ${synchronization.removed.length}`);
    return synchronization;
  } catch (error) {
    showToast(`版本同步失败：${error.message}`);
    return null;
  } finally {
    if (button) { button.disabled = false; button.textContent = "↻ 刷新版本"; }
  }
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${formatNumber(bytes / (1024 ** index), index ? 1 : 0)} ${units[index]}`;
}

function haversineDistance(start, end) {
  const radians = (degrees) => degrees * Math.PI / 180;
  const latitudeDelta = radians(end[1] - start[1]);
  const longitudeDelta = radians(end[0] - start[0]);
  const startLatitude = radians(start[1]);
  const endLatitude = radians(end[1]);
  const haversine = Math.sin(latitudeDelta / 2) ** 2 + Math.cos(startLatitude) * Math.cos(endLatitude) * Math.sin(longitudeDelta / 2) ** 2;
  return 6371008.8 * 2 * Math.atan2(Math.sqrt(haversine), Math.sqrt(Math.max(0, 1 - haversine)));
}

function measurementPointLabel(point, index) {
  if (point?.object) return point.object.name || point.object.id;
  return `自由点 ${index + 1}`;
}

function updateMeasurementHud() {
  const hud = document.getElementById("measurementHud");
  if (!hud) return;
  const points = state.measurement.points;
  hud.classList.toggle("hidden", !state.measurement.active && !points.length);
  document.getElementById("measurementModeText").textContent = state.measurement.active ? (points.length === 0 ? "点击地图选择起点" : points.length === 1 ? "点击地图选择终点" : "测量完成，可点击地图重新测量") : "测距已暂停";
  const result = document.getElementById("measurementResult");
  if (points.length === 2) {
    const distance = haversineDistance(points[0].coord, points[1].coord);
    result.innerHTML = `<b>${formatDistance(distance)}</b><span>${escapeHtml(measurementPointLabel(points[0], 0))} → ${escapeHtml(measurementPointLabel(points[1], 1))}</span>`;
  } else if (points.length === 1) {
    result.innerHTML = `<b>起点已选择</b><span>${escapeHtml(measurementPointLabel(points[0], 0))}</span>`;
  } else {
    result.innerHTML = "";
  }
}

class MapView {
  constructor(canvas, dataProvider, tooltip = null) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d", { alpha: true });
    this.dataProvider = dataProvider;
    this.tooltip = tooltip;
    this.center = [113.45, 23.22];
    this.zoom = 1;
    this.baseSpan = [1.32, 1.52];
    this.dragging = false;
    this.dragStart = null;
    this.centerStart = null;
    this.hovered = null;
    this.selected = null;
    this.measurementClickStart = null;
    this.lastRoomLabelCount = 0;
    this.glowObject = null;
    this.glowUntil = 0;
    this.glowFrame = null;
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas);
    this.bindEvents();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.max(1, Math.round(rect.width * ratio));
    this.canvas.height = Math.max(1, Math.round(rect.height * ratio));
    this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    this.width = rect.width;
    this.height = rect.height;
    this.draw();
  }

  bindEvents() {
    this.canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      const oldZoom = this.zoom;
      this.zoom = Math.max(0.15, Math.min(80, this.zoom * (event.deltaY < 0 ? 1.22 : 0.82)));
      const rect = this.canvas.getBoundingClientRect();
      const cursor = [event.clientX - rect.left, event.clientY - rect.top];
      const before = this.screenToWorld(cursor, oldZoom);
      const after = this.screenToWorld(cursor, this.zoom);
      this.center[0] += before[0] - after[0];
      this.center[1] += before[1] - after[1];
      this.draw();
      this.syncPeer();
    }, { passive: false });
    this.canvas.addEventListener("pointerdown", (event) => {
      if (state.measurement.active) {
        this.measurementClickStart = [event.clientX, event.clientY];
        this.canvas.setPointerCapture(event.pointerId);
        return;
      }
      this.dragging = true;
      this.dragStart = [event.clientX, event.clientY];
      this.centerStart = [...this.center];
      this.canvas.setPointerCapture(event.pointerId);
    });
    this.canvas.addEventListener("pointermove", (event) => {
      const rect = this.canvas.getBoundingClientRect();
      const local = [event.clientX - rect.left, event.clientY - rect.top];
      const world = this.screenToWorld(local);
      const coords = document.getElementById("cursorCoords");
      if (coords) coords.textContent = `${world[0].toFixed(4)}°E, ${world[1].toFixed(4)}°N`;
      if (state.measurement.active) {
        state.measurement.hover = this.measurementPoint(local);
        this.hovered = state.measurement.hover.object || null;
        this.canvas.style.cursor = this.hovered ? "pointer" : "crosshair";
        this.showTooltip(event, this.hovered);
        this.draw();
        return;
      }
      if (this.dragging) {
        const scale = this.getScale();
        this.center = [this.centerStart[0] - (event.clientX - this.dragStart[0]) / scale, this.centerStart[1] + (event.clientY - this.dragStart[1]) / scale];
        this.draw();
        this.syncPeer();
        return;
      }
      this.hovered = this.hitTest(local);
      this.canvas.style.cursor = this.hovered ? "pointer" : "grab";
      this.showTooltip(event, this.hovered);
      this.draw();
    });
    this.canvas.addEventListener("pointerup", (event) => {
      if (state.measurement.active) {
        const moved = this.measurementClickStart ? Math.hypot(event.clientX - this.measurementClickStart[0], event.clientY - this.measurementClickStart[1]) : 99;
        this.measurementClickStart = null;
        if (moved < 4) {
          const rect = this.canvas.getBoundingClientRect();
          this.addMeasurementPoint(this.measurementPoint([event.clientX - rect.left, event.clientY - rect.top]));
        }
        return;
      }
      const moved = this.dragStart ? Math.hypot(event.clientX - this.dragStart[0], event.clientY - this.dragStart[1]) : 99;
      this.dragging = false;
      if (moved < 4) {
        const rect = this.canvas.getBoundingClientRect();
        const hit = this.hitTest([event.clientX - rect.left, event.clientY - rect.top]);
        if (hit) selectObject(hit, this);
      }
      this.draw();
    });
    this.canvas.addEventListener("pointerleave", () => { this.dragging = false; this.measurementClickStart = null; state.measurement.hover = null; this.hovered = null; this.showTooltip(null, null); this.draw(); });
  }

  measurementPoint(local) {
    const data = this.dataProvider();
    const candidates = [];
    if (state.layers.business) candidates.push(...data.businesses);
    if (state.layers.existingRooms) candidates.push(...data.existingRooms);
    if (state.layers.newRooms) candidates.push(...data.newRooms);
    let nearest = null;
    let nearestDistance = 13;
    candidates.forEach((object) => {
      const [x, y] = this.worldToScreen(object.coord);
      const distance = Math.hypot(local[0] - x, local[1] - y);
      if (distance < nearestDistance) { nearest = object; nearestDistance = distance; }
    });
    return nearest ? { coord: [...nearest.coord], object: nearest, snapped: true } : { coord: this.screenToWorld(local), object: null, snapped: false };
  }

  addMeasurementPoint(point) {
    state.measurement.points = state.measurement.points.length >= 2 ? [point] : [...state.measurement.points, point];
    state.measurement.hover = null;
    updateMeasurementHud();
    redrawMaps();
  }

  showTooltip(event, object) {
    if (!this.tooltip) return;
    if (!object || !event) { this.tooltip.classList.add("hidden"); return; }
    const rect = this.canvas.getBoundingClientRect();
    this.tooltip.style.left = `${Math.min(this.width - 180, event.clientX - rect.left + 12)}px`;
    this.tooltip.style.top = `${Math.max(10, event.clientY - rect.top - 12)}px`;
    this.tooltip.innerHTML = `<b>${object.name}</b><span>${object.type === "business" ? `${object.businessType} · ${object.users} 用户` : object.type === "room" ? `${object.roomKind === "new" ? "新建" : "现网"}机房 · 下挂 ${object.relatedCount || 0}` : `${solutionGroupLabel(object.solutionGroup)} · ${formatNumber(object.density)} 人/km²`}</span>`;
    this.tooltip.classList.remove("hidden");
  }

  syncPeer() {
    if (!this.peer || !state.compare) return;
    this.peer.center = [...this.center];
    this.peer.zoom = this.zoom;
    this.peer.draw();
  }

  getScale(zoom = this.zoom) {
    return Math.min(this.width / Math.max(this.baseSpan[0], 1e-6), this.height / Math.max(this.baseSpan[1], 1e-6)) * 0.9 * zoom;
  }

  worldToScreen(coord) {
    const scale = this.getScale();
    return [(coord[0] - this.center[0]) * scale + this.width / 2, (this.center[1] - coord[1]) * scale + this.height / 2];
  }

  screenToWorld(point, zoom = this.zoom) {
    const scale = this.getScale(zoom);
    return [(point[0] - this.width / 2) / scale + this.center[0], this.center[1] - (point[1] - this.height / 2) / scale];
  }

  fit() {
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    this.dataProvider().districts.forEach((district) => {
      getRings(district.feature).forEach((polygon) => polygon.forEach((ring) => ring.forEach((point) => {
        minX = Math.min(minX, point[0]); maxX = Math.max(maxX, point[0]); minY = Math.min(minY, point[1]); maxY = Math.max(maxY, point[1]);
      })));
    });
    if (Number.isFinite(minX)) {
      this.center = [(minX + maxX) / 2, (minY + maxY) / 2];
      this.baseSpan = [Math.max(maxX - minX, 0.01), Math.max(maxY - minY, 0.01)];
    }
    this.zoom = 1; this.draw(); this.syncPeer();
  }
  zoomBy(factor) { this.zoom = Math.max(0.15, Math.min(80, this.zoom * factor)); this.draw(); this.syncPeer(); }
  focus(coord, zoom = 5.5) { this.center = [...coord]; this.zoom = Math.min(80, Math.max(this.zoom, zoom)); this.draw(); this.syncPeer(); }

  highlight(object, duration = 4200) {
    this.glowObject = object;
    this.glowUntil = performance.now() + duration;
    if (this.glowFrame) cancelAnimationFrame(this.glowFrame);
    const animate = () => {
      this.draw();
      if (performance.now() < this.glowUntil) this.glowFrame = requestAnimationFrame(animate);
      else { this.glowObject = null; this.glowFrame = null; this.draw(); }
    };
    animate();
  }

  drawFeature(feature) {
    const ctx = this.ctx;
    getRings(feature).forEach((polygon) => {
      ctx.beginPath();
      polygon.forEach((ring) => {
        ring.forEach((coord, index) => {
          const [x, y] = this.worldToScreen(coord);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.closePath();
      });
      ctx.fill("evenodd");
      ctx.stroke();
    });
  }

  isHighlighted(object) {
    if (!state.filter) return true;
    if (state.filter === "unconverged") return object.type === "business" && object.status === "unconverged";
    if (state.filter === "long") {
      const layer = defaultLongLinkLayer();
      return Boolean(layer) && ["link", "business"].includes(object.type) && matchesDerivedLayer(object, layer);
    }
    if (state.filter === "enterprise") return object.businessType === "enterprises";
    if (state.filter === "newroom") return object.type === "room" && object.roomKind === "new";
    if (state.filter === "highvalue") return object.type === "business" && object.users >= 100;
    return true;
  }

  draw() {
    if (!this.width || !this.height) return;
    const ctx = this.ctx;
    const data = this.dataProvider();
    ctx.clearRect(0, 0, this.width, this.height);
    this.drawGrid();

    if (state.layers.polygons || hasVisibleDerivedLayer("polygons")) {
      data.districts.forEach((district) => {
        const active = this.isHighlighted(district);
        const customPolygonStyle = derivedStyle(district, "polygons");
        if (!state.layers.polygons && !customPolygonStyle) return;
        const color = customPolygonStyle?.color || solutionGroupColor(district.solutionGroup);
        const polygonOpacity = customPolygonStyle?.opacity ?? state.opacity.polygons;
        ctx.fillStyle = hexToRgba(color, polygonOpacity * (active ? 0.48 : 0.08));
        ctx.strokeStyle = hexToRgba(color, polygonOpacity * (active ? 0.9 : 0.2));
        ctx.lineWidth = this.hovered === district || this.selected === district ? 2.2 : 0.8;
        this.drawFeature(district.feature);
        const center = district.feature.properties.center;
        if (center && this.zoom > 0.75) {
          const [x, y] = this.worldToScreen(center);
          ctx.textAlign = "center";
          ctx.fillStyle = `rgba(224,240,245,${polygonOpacity * 0.8})`;
          ctx.font = `${this.zoom > 2 ? 11 : 9}px Microsoft YaHei UI`;
          ctx.fillText(district.name, x, y);
          if (this.zoom > 1.35) {
            ctx.fillStyle = `rgba(149,178,192,${polygonOpacity * 0.62})`;
            ctx.font = "8px Microsoft YaHei UI";
            ctx.fillText(`${formatNumber(district.density)} 人/km²`, x, y + 12);
          }
        }
      });
    }

    if ((state.layers.links || hasVisibleDerivedLayer("links")) && this.zoom > 0.78) {
      ctx.lineCap = "round";
      const linkBase = state.baseStyles.links;
      const pathGroups = new Map();
      const selectedLinks = [];
      data.links.forEach((link) => {
        const active = this.isHighlighted(link);
        const related = this.selected && (this.selected === link || this.selected === link.source || this.selected === link.sink);
        const [x1, y1] = this.worldToScreen(link.source.coord);
        const [x2, y2] = this.worldToScreen(link.sink.coord);
        if ((x1 < -50 && x2 < -50) || (x1 > this.width + 50 && x2 > this.width + 50) || (y1 < -50 && y2 < -50) || (y1 > this.height + 50 && y2 > this.height + 50)) return;
        const customLinkStyle = derivedStyle(link, "links");
        if (!state.layers.links && !customLinkStyle) return;
        const linkColor = customLinkStyle?.color || linkBase.color;
        const pattern = customLinkStyle?.pattern || linkBase.pattern;
        const width = customLinkStyle?.size || linkBase.width;
        const configuredOpacity = customLinkStyle?.opacity ?? state.opacity.links;
        const alpha = active ? configuredOpacity : .025 * configuredOpacity;
        const styleKey = `${linkColor}|${pattern}|${width}|${alpha}`;
        if (!pathGroups.has(styleKey)) pathGroups.set(styleKey, { path: new Path2D(), color: linkColor, pattern, width, alpha });
        const group = pathGroups.get(styleKey);
        group.path.moveTo(x1, y1); group.path.lineTo(x2, y2);
        if (related) selectedLinks.push({ x1, y1, x2, y2, color: linkColor });
      });
      pathGroups.forEach((group) => {
        ctx.setLineDash(lineDash(group.pattern, group.width));
        ctx.strokeStyle = hexToRgba(group.color, group.alpha);
        ctx.lineWidth = group.width;
        ctx.stroke(group.path);
      });
      selectedLinks.forEach((link) => {
        ctx.setLineDash([]); ctx.strokeStyle = hexToRgba(link.color, .96); ctx.lineWidth = Math.max(2.2, linkBase.width * 1.8);
        ctx.beginPath(); ctx.moveTo(link.x1, link.y1); ctx.lineTo(link.x2, link.y2); ctx.stroke();
      });
      ctx.setLineDash([]);
    }

    if (state.layers.business || hasVisibleDerivedLayer("business")) {
      data.businesses.forEach((point) => {
        const [x, y] = this.worldToScreen(point.coord);
        if (x < -8 || y < -8 || x > this.width + 8 || y > this.height + 8) return;
        const active = this.isHighlighted(point);
        const selected = this.selected === point || this.hovered === point;
        const pointBase = state.baseStyles.business;
        const customPointStyle = derivedStyle(point, "business");
        if (!state.layers.business && !customPointStyle) return;
        let color = pointBase.colorOverride ? pointBase.color : point.businessType === "home" ? "#42d1ca" : point.businessType === "enterprises" ? "#ffac66" : "#ac8afa";
        let shape = pointBase.shape;
        let size = selected ? pointBase.size * 1.8 : pointBase.size * (this.zoom > 3 ? 1.35 : 1);
        if (point.status === "unconverged") color = "#ff7385";
        if (point.status === "abnormal") color = "#f1d363";
        if (customPointStyle) { color = customPointStyle.color; shape = customPointStyle.shape || shape; size = customPointStyle.size || size; }
        ctx.globalAlpha = (customPointStyle?.opacity ?? state.opacity.business) * (active ? 1 : 0.08);
        ctx.fillStyle = color;
        drawSymbolPath(ctx, x, y, shape, size); ctx.fill();
        if (selected) { ctx.strokeStyle = "#f4fbff"; ctx.lineWidth = 1.2; ctx.stroke(); }
      });
      ctx.globalAlpha = 1;
    }

    const visibleRooms = [];
    const drawRoom = (room, isNew) => {
      const [x, y] = this.worldToScreen(room.coord);
      if (x < -10 || y < -10 || x > this.width + 10 || y > this.height + 10) return;
      const active = this.isHighlighted(room);
      const selected = this.selected === room || this.hovered === room;
      const roomStyle = isNew ? state.baseStyles.newRooms : state.baseStyles.existingRooms;
      const source = isNew ? "newRooms" : "existingRooms";
      const customRoomStyle = derivedStyle(room, source);
      if (!state.layers[source] && !customRoomStyle) return;
      const sizeBase = customRoomStyle?.size || roomStyle.size;
      const size = selected ? sizeBase * 1.35 : sizeBase;
      ctx.globalAlpha = (customRoomStyle?.opacity ?? (isNew ? state.opacity.newRooms : state.opacity.existingRooms)) * (active ? 1 : 0.1);
      ctx.fillStyle = customRoomStyle?.color || roomStyle.color;
      ctx.strokeStyle = isNew ? "#ffe0c2" : "#eee7ff";
      ctx.lineWidth = selected ? 1.7 : 0.8;
      drawSymbolPath(ctx, x, y, customRoomStyle?.shape || roomStyle.shape, size); ctx.fill(); ctx.stroke(); ctx.globalAlpha = 1;
      visibleRooms.push({ room, x, y, size, isNew, selected });
    };
    if (state.layers.existingRooms || hasVisibleDerivedLayer("existingRooms")) data.existingRooms.forEach((room) => drawRoom(room, false));
    if (state.layers.newRooms || hasVisibleDerivedLayer("newRooms")) data.newRooms.forEach((room) => drawRoom(room, true));
    this.drawRoomLabels(visibleRooms);
    this.drawSearchGlow();
    this.drawMeasurement();
  }

  drawRoomLabels(items) {
    this.lastRoomLabelCount = 0;
    if (!state.roomLabels.enabled || !items.length) return;
    const ctx = this.ctx;
    const densityFactor = Math.max(0.4, Math.min(1.6, state.roomLabels.density / 100));
    const zoomFactor = Math.max(0.45, Math.min(1.8, Math.sqrt(this.zoom)));
    const maxLabels = Math.max(6, Math.floor(this.width * this.height / 4600 * densityFactor * zoomFactor));
    const fontSize = Math.max(8, Math.min(14, state.roomLabels.fontSize + Math.log2(Math.max(this.zoom, 0.5)) * 0.65 + (this.width < 700 ? -1 : 0)));
    const occupied = [];
    const ordered = [...items].sort((left, right) => Number(right.selected) - Number(left.selected) || Number(right.isNew) - Number(left.isNew) || (right.room.relatedCount || 0) - (left.room.relatedCount || 0));
    ctx.save();
    ctx.font = `${fontSize}px Microsoft YaHei UI`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const item of ordered) {
      const force = item.selected || this.selected === item.room || this.hovered === item.room;
      if (!force && this.lastRoomLabelCount >= maxLabels) continue;
      const rawName = String(item.room.name || item.room.id || "未命名机房");
      const maxCharacters = this.width < 700 ? 12 : this.zoom < 1 ? 14 : 22;
      const text = rawName.length > maxCharacters ? `${rawName.slice(0, maxCharacters - 1)}…` : rawName;
      const textWidth = Math.ceil(ctx.measureText(text).width);
      const labelWidth = textWidth + 8;
      const labelHeight = Math.ceil(fontSize + 6);
      const centerY = item.y + item.size + 6 + labelHeight / 2;
      const rectangle = { left: item.x - labelWidth / 2, right: item.x + labelWidth / 2, top: centerY - labelHeight / 2, bottom: centerY + labelHeight / 2 };
      if (rectangle.right < 0 || rectangle.left > this.width || rectangle.bottom < 0 || rectangle.top > this.height) continue;
      const collides = occupied.some((other) => rectangle.left < other.right + 3 && rectangle.right > other.left - 3 && rectangle.top < other.bottom + 2 && rectangle.bottom > other.top - 2);
      if (collides && !force) continue;
      ctx.fillStyle = "rgba(5,15,22,.78)";
      ctx.fillRect(rectangle.left, rectangle.top, labelWidth, labelHeight);
      ctx.strokeStyle = item.isNew ? "rgba(255,173,102,.52)" : "rgba(176,146,255,.46)";
      ctx.lineWidth = 0.7;
      ctx.strokeRect(rectangle.left, rectangle.top, labelWidth, labelHeight);
      ctx.fillStyle = state.roomLabels.color;
      ctx.fillText(text, item.x, centerY + 0.5);
      occupied.push(rectangle);
      this.lastRoomLabelCount += 1;
    }
    ctx.restore();
  }

  drawMeasurement() {
    const points = state.measurement.points;
    const preview = state.measurement.active && points.length === 1 ? state.measurement.hover : null;
    if (!points.length && !preview) return;
    const renderedPoints = preview ? [points[0], preview] : points;
    const ctx = this.ctx;
    ctx.save();
    ctx.lineCap = "round";
    ctx.strokeStyle = "rgba(255,218,112,.96)";
    ctx.fillStyle = "#ffda70";
    ctx.lineWidth = 2;
    ctx.shadowColor = "rgba(255,218,112,.65)";
    ctx.shadowBlur = 8;
    if (renderedPoints.length === 2) {
      const [x1, y1] = this.worldToScreen(renderedPoints[0].coord);
      const [x2, y2] = this.worldToScreen(renderedPoints[1].coord);
      ctx.setLineDash(preview ? [7, 5] : []);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
      ctx.setLineDash([]);
      const distanceText = formatDistance(haversineDistance(renderedPoints[0].coord, renderedPoints[1].coord));
      ctx.font = "600 11px Microsoft YaHei UI";
      const width = ctx.measureText(distanceText).width + 14;
      const centerX = (x1 + x2) / 2;
      const centerY = (y1 + y2) / 2;
      ctx.shadowBlur = 0;
      ctx.fillStyle = "rgba(7,18,26,.94)";
      ctx.fillRect(centerX - width / 2, centerY - 11, width, 22);
      ctx.strokeStyle = "rgba(255,218,112,.75)";
      ctx.strokeRect(centerX - width / 2, centerY - 11, width, 22);
      ctx.fillStyle = "#ffda70";
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(distanceText, centerX, centerY + 0.5);
    }
    renderedPoints.forEach((point, index) => {
      const [x, y] = this.worldToScreen(point.coord);
      ctx.shadowBlur = 8;
      ctx.fillStyle = point.snapped ? "#34d6d0" : "#ffda70";
      ctx.strokeStyle = "#f7ffff";
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(x, y, index ? 5 : 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    });
    ctx.restore();
  }

  drawSearchGlow() {
    const object = this.glowObject;
    if (!object || performance.now() >= this.glowUntil) return;
    const ctx = this.ctx;
    const pulse = 0.5 + 0.5 * Math.sin(performance.now() / 150);
    ctx.save();
    ctx.globalAlpha = 0.72 + pulse * 0.28;
    ctx.strokeStyle = "#ecffff";
    ctx.fillStyle = "rgba(52,214,208,.16)";
    ctx.shadowColor = "#35fff5";
    ctx.shadowBlur = 18 + pulse * 18;
    ctx.lineWidth = 3 + pulse * 2;
    if (object.type === "link" && object.source && object.sink) {
      const [x1, y1] = this.worldToScreen(object.source.coord);
      const [x2, y2] = this.worldToScreen(object.sink.coord);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    } else if (object.type === "polygon") {
      getRings(object.feature).forEach((polygon) => polygon.forEach((ring) => {
        ctx.beginPath();
        ring.forEach((coord, index) => { const [x, y] = this.worldToScreen(coord); if (index) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
        ctx.closePath(); ctx.stroke();
      }));
    } else {
      const coord = objectCoord(object);
      if (coord) { const [x, y] = this.worldToScreen(coord); ctx.beginPath(); ctx.arc(x, y, 11 + pulse * 7, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); }
    }
    ctx.restore();
  }

  drawGrid() {
    const ctx = this.ctx;
    ctx.save();
    ctx.strokeStyle = "rgba(83,127,148,.055)";
    ctx.lineWidth = 1;
    const visibleLeft = this.screenToWorld([0, this.height / 2])[0];
    const visibleRight = this.screenToWorld([this.width, this.height / 2])[0];
    const visibleTop = this.screenToWorld([this.width / 2, 0])[1];
    const visibleBottom = this.screenToWorld([this.width / 2, this.height])[1];
    const rawStep = Math.max((visibleRight - visibleLeft) / 8, 0.0001);
    const magnitude = 10 ** Math.floor(Math.log10(rawStep));
    const step = Math.ceil(rawStep / magnitude) * magnitude;
    for (let lon = Math.floor(visibleLeft / step) * step; lon <= visibleRight; lon += step) {
      const [x] = this.worldToScreen([lon, this.center[1]]);
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, this.height); ctx.stroke();
    }
    for (let lat = Math.floor(visibleBottom / step) * step; lat <= visibleTop; lat += step) {
      const [, y] = this.worldToScreen([this.center[0], lat]);
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(this.width, y); ctx.stroke();
    }
    ctx.restore();
  }

  hitTest(point) {
    const data = this.dataProvider();
    const threshold = 9;
    const points = [];
    if (state.layers.newRooms) points.push(...data.newRooms);
    if (state.layers.existingRooms) points.push(...data.existingRooms);
    if (state.layers.business && this.zoom > 1.1) points.push(...data.businesses);
    let closest = null;
    let closestDistance = threshold;
    points.forEach((object) => {
      const [x, y] = this.worldToScreen(object.coord);
      const distance = Math.hypot(point[0] - x, point[1] - y);
      if (distance < closestDistance) { closest = object; closestDistance = distance; }
    });
    if (closest) return closest;
    if (state.layers.polygons) {
      const world = this.screenToWorld(point);
      return data.districts.find((district) => pointInFeature(world, district.feature)) || null;
    }
    return null;
  }
}

function hexToRgba(hex, alpha) {
  const normalized = hex.replace("#", "");
  const number = parseInt(normalized.length === 3 ? normalized.split("").map((char) => char + char).join("") : normalized, 16);
  return `rgba(${(number >> 16) & 255},${(number >> 8) & 255},${number & 255},${alpha})`;
}

function lineDash(pattern, width) {
  const scale = Math.max(1, width);
  if (pattern === "dashed") return [7 * scale, 5 * scale];
  if (pattern === "dotted") return [1 * scale, 4 * scale];
  if (pattern === "dashdot") return [8 * scale, 4 * scale, 1 * scale, 4 * scale];
  return [];
}

function drawSymbolPath(ctx, x, y, shape, size) {
  ctx.beginPath();
  if (shape === "square") {
    ctx.rect(x - size, y - size, size * 2, size * 2);
  } else if (shape === "diamond") {
    ctx.moveTo(x, y - size); ctx.lineTo(x + size, y); ctx.lineTo(x, y + size); ctx.lineTo(x - size, y); ctx.closePath();
  } else if (shape === "triangle") {
    ctx.moveTo(x, y - size); ctx.lineTo(x + size * 0.9, y + size * 0.75); ctx.lineTo(x - size * 0.9, y + size * 0.75); ctx.closePath();
  } else if (shape === "star") {
    for (let i = 0; i < 10; i += 1) {
      const radius = i % 2 === 0 ? size : size * 0.42;
      const angle = -Math.PI / 2 + i * Math.PI / 5;
      const px = x + Math.cos(angle) * radius;
      const py = y + Math.sin(angle) * radius;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.closePath();
  } else {
    ctx.arc(x, y, size, 0, Math.PI * 2);
  }
}

let mainMap;
let leftCompareMap;
let rightCompareMap;

function populateSelectors() {
  const versionSelect = document.getElementById("versionSelect");
  const selectable = catalog.filter((item) => item.snapshots.length > 0);
  versionSelect.innerHTML = selectable.map((item) => `<option value="${item.id}">${item.name}</option>`).join("");
  if (!selectable.length) {
    state.current = { version: "", snapshot: "", solution: "" };
    document.getElementById("snapshotSelect").innerHTML = "";
    document.getElementById("solutionSelect").innerHTML = "";
    populateCompareSelectors();
    return;
  }
  if (!selectable.some((item) => item.id === state.current.version)) state.current.version = selectable[0].id;
  versionSelect.value = state.current.version;
  updateSnapshotAndSolutionOptions();
}

function updateSnapshotAndSolutionOptions() {
  const item = catalog.find((entry) => entry.id === state.current.version);
  const snapshot = document.getElementById("snapshotSelect");
  const solution = document.getElementById("solutionSelect");
  snapshot.innerHTML = item.snapshots.map((name) => `<option value="${name}">${name === "output" ? "输出快照 · 首次计算" : `输出快照 · ${name}`}</option>`).join("");
  if (!item.snapshots.includes(state.current.snapshot)) state.current.snapshot = item.snapshots[0];
  snapshot.value = state.current.snapshot;
  const availableSolutions = solutionsFor(item, state.current.snapshot);
  solution.innerHTML = availableSolutions.map((name, index) => `<option value="${name}">方案 ${index + 1} · ${["覆盖优先", "成本平衡", "负载均衡"][index] || name}</option>`).join("");
  if (!availableSolutions.includes(state.current.solution)) state.current.solution = availableSolutions[0];
  solution.value = state.current.solution;
  populateCompareSelectors();
}

function populateCompareSelectors() {
  const selectable = catalog.filter((item) => item.snapshots.length > 0);
  if (!selectable.length) {
    ["Left", "Right"].forEach((side) => {
      document.getElementById(`compare${side}Version`).innerHTML = "";
      document.getElementById(`compare${side}Snapshot`).innerHTML = "";
      document.getElementById(`compare${side}Solution`).innerHTML = "";
    });
    return;
  }
  ["Left", "Right"].forEach((side) => {
    const versionElement = document.getElementById(`compare${side}Version`);
    const snapshotElement = document.getElementById(`compare${side}Snapshot`);
    const solutionElement = document.getElementById(`compare${side}Solution`);
    versionElement.innerHTML = selectable.map((item) => `<option value="${item.id}">${item.name.replace("广州综区规划", "")}</option>`).join("");
    const version = side === "Left" ? state.current.version : (versionElement.value || state.current.version);
    versionElement.value = version;
    const item = catalog.find((entry) => entry.id === version);
    snapshotElement.innerHTML = item.snapshots.map((name) => `<option value="${name}">${name}</option>`).join("");
    snapshotElement.value = side === "Left" && item.snapshots.includes(state.current.snapshot) ? state.current.snapshot : item.snapshots[0];
    const compareSolutions = solutionsFor(item, snapshotElement.value || item.snapshots[0]);
    solutionElement.innerHTML = compareSolutions.map((name, index) => `<option value="${name}">方案 ${index + 1}</option>`).join("");
    solutionElement.value = side === "Left" && compareSolutions.includes(state.current.solution) ? state.current.solution : compareSolutions[Math.min(1, compareSolutions.length - 1)];
  });
}

function renderKpis(dataset = currentDataset()) {
  const metrics = dataset.metrics;
  const cards = [
    ["机房总数", formatNumber(metrics.rooms), "个", ""], ["新建机房", formatNumber(metrics.newRooms), "个", ""], ["业务点总数", formatNumber(metrics.businesses), "个", ""],
    ["已收敛", formatNumber(metrics.converged), "个", ""], ["未收敛", formatNumber(metrics.unconverged), "个", "warn"], ["数据异常", formatNumber(metrics.abnormal), "条", "danger"],
    ["平均收敛距离", formatNumber(metrics.averageDistance / 1000, 2), "km", ""], ["方案总成本", metrics.siteSelectCost == null ? "无数据" : `¥${formatNumber(metrics.siteSelectCost / 10000, 1)}`, metrics.siteSelectCost == null ? "" : "万", "cost"]
  ];
  document.getElementById("kpiStrip").innerHTML = cards.map(([label, value, unit, cls]) => `<article class="kpi-card ${cls}"><span>${label}</span><b>${value}</b><em>${unit}</em></article>`).join("");
  document.getElementById("unconvergedQuick").textContent = `${metrics.unconverged} 个`;
}

function layerConfiguration(dataset) {
  const base = [
    { id: "business", name: state.layerNames.business, count: dataset.businesses.length, symbol: "point" },
    { id: "existingRooms", name: state.layerNames.existingRooms, count: dataset.existingRooms.length, symbol: "room" },
    { id: "newRooms", name: state.layerNames.newRooms, count: dataset.newRooms.length, symbol: "newroom" },
    { id: "links", name: state.layerNames.links, count: dataset.links.length, symbol: "link" },
    { id: "polygons", name: state.layerNames.polygons, count: dataset.districts.length, symbol: "polygon" }
  ].map((layer) => ({ ...layer, enabled: state.layers[layer.id], opacity: state.opacity[layer.id], derived: false }));
  const symbolMap = { business: "point", existingRooms: "room", newRooms: "newroom", links: "link", polygons: "polygon" };
  return base.concat(state.derivedLayers.map((layer) => ({ ...layer, count: derivedCount(layer, dataset), symbol: symbolMap[layer.source], derived: true })));
}

function syncRoomLabelControls() {
  const toggle = document.getElementById("toggleRoomLabels");
  if (!toggle) return;
  toggle.classList.toggle("on", state.roomLabels.enabled);
  document.getElementById("roomLabelFontSize").value = state.roomLabels.fontSize;
  document.getElementById("roomLabelFontSizeValue").textContent = `${state.roomLabels.fontSize}px`;
  document.getElementById("roomLabelDensity").value = state.roomLabels.density;
  document.getElementById("roomLabelDensityValue").textContent = `${state.roomLabels.density}%`;
  document.getElementById("roomLabelColor").value = state.roomLabels.color;
}

function toggleMeasurement() {
  state.measurement.active = !state.measurement.active;
  if (state.measurement.active && state.measurement.points.length >= 2) state.measurement.points = [];
  state.measurement.hover = null;
  document.getElementById("measureDistance").classList.toggle("active", state.measurement.active);
  [mainMap, leftCompareMap, rightCompareMap].forEach((map) => { if (map) map.canvas.style.cursor = state.measurement.active ? "crosshair" : "grab"; });
  updateMeasurementHud();
  redrawMaps();
}

function clearMeasurement() {
  state.measurement.points = [];
  state.measurement.hover = null;
  updateMeasurementHud();
  redrawMaps();
}

function renderLayers() {
  const dataset = currentDataset();
  document.getElementById("layerList").innerHTML = layerConfiguration(dataset).map((layer) => `
    <div class="layer-item ${layer.derived ? "derived-layer" : ""}">
      <div class="layer-main"><span class="layer-symbol ${layer.symbol}"></span><div class="layer-name"><input class="layer-name-input" value="${escapeHtml(layer.name)}" data-layer-name="${layer.id}" data-derived="${layer.derived}"><span>${formatNumber(layer.count)} 个对象${layer.derived ? " · 条件图层" : ""}</span></div><div class="layer-actions">${layer.derived ? `<button class="layer-delete" data-delete-layer="${layer.id}" title="删除图层">×</button>` : ""}<button class="toggle ${layer.enabled ? "on" : ""}" data-layer="${layer.id}" data-derived="${layer.derived}"></button></div></div>
      <div class="opacity-control"><span>透明度</span><input type="range" min="0" max="100" value="${Math.round((1 - (layer.opacity ?? 1)) * 100)}" data-opacity="${layer.id}" data-derived="${layer.derived}"><em>${Math.round((1 - (layer.opacity ?? 1)) * 100)}%</em></div>
    </div>`).join("");
  document.querySelectorAll("[data-layer]").forEach((button) => button.addEventListener("click", () => {
    const key = button.dataset.layer;
    if (button.dataset.derived === "true") { const layer = state.derivedLayers.find((item) => item.id === key); layer.enabled = !layer.enabled; button.classList.toggle("on", layer.enabled); }
    else { state.layers[key] = !state.layers[key]; button.classList.toggle("on", state.layers[key]); }
    saveLayerConfiguration(); redrawMaps(); renderLegend(); renderStyleRules();
  }));
  document.querySelectorAll("[data-opacity]").forEach((input) => input.addEventListener("input", () => {
    if (input.dataset.derived === "true") state.derivedLayers.find((item) => item.id === input.dataset.opacity).opacity = 1 - Number(input.value) / 100;
    else { state.opacity[input.dataset.opacity] = 1 - Number(input.value) / 100; if (input.dataset.opacity === "polygons") state.baseStyles.polygons.fillOpacity = state.opacity.polygons; }
    input.nextElementSibling.textContent = `${input.value}%`; saveLayerConfiguration(); redrawMaps(); renderLegend();
  }));
  document.querySelectorAll("[data-layer-name]").forEach((input) => input.addEventListener("change", () => {
    const name = input.value.trim() || "未命名图层"; input.value = name;
    if (input.dataset.derived === "true") state.derivedLayers.find((item) => item.id === input.dataset.layerName).name = name;
    else state.layerNames[input.dataset.layerName] = name;
    saveLayerConfiguration(); renderStyleRules(); renderLegend();
  }));
  document.querySelectorAll("[data-delete-layer]").forEach((button) => button.addEventListener("click", () => {
    state.derivedLayers = state.derivedLayers.filter((layer) => layer.id !== button.dataset.deleteLayer); saveLayerConfiguration(); renderLayers(); renderStyleRules(); redrawMaps(); showToast("派生图层已删除");
  }));
  renderLegend();
}

function renderLegend() {
  const data = currentDataset();
  const rows = [];
  if (state.layers.business) rows.push([state.baseStyles.business.colorOverride ? state.baseStyles.business.color : "#42d1ca", "家庭业务", data.businesses.filter((item) => item.businessType === "home").length], [state.baseStyles.business.colorOverride ? state.baseStyles.business.color : "#ffac66", "企业业务", data.businesses.filter((item) => item.businessType === "enterprises").length], [state.baseStyles.business.colorOverride ? state.baseStyles.business.color : "#ac8afa", "基站业务", data.businesses.filter((item) => item.businessType === "base_station").length], ["#ff7385", "未收敛", data.metrics.unconverged]);
  if (state.layers.existingRooms) rows.push([state.baseStyles.existingRooms.color, state.layerNames.existingRooms, data.existingRooms.length]);
  if (state.layers.newRooms) rows.push([state.baseStyles.newRooms.color, state.layerNames.newRooms, data.newRooms.length]);
  if (state.layers.links) rows.push([state.baseStyles.links.color, `${state.layerNames.links} · ${{solid:"实线",dashed:"虚线",dotted:"点线",dashdot:"点划线"}[state.baseStyles.links.pattern]}`, data.links.length]);
  if (state.layers.polygons) [...new Set(data.districts.map((item) => String(item.solutionGroup ?? "")))].sort((left, right) => left.localeCompare(right, "zh-CN", { numeric: true })).forEach((group) => rows.push([solutionGroupColor(group), solutionGroupLabel(group), data.districts.filter((item) => String(item.solutionGroup ?? "") === group).length]));
  state.derivedLayers.filter((layer) => layer.enabled).forEach((layer) => rows.push([layer.style.color, `${layer.name} · ${conditionSummary(layer)}`, derivedCount(layer, data)]));
  document.getElementById("legendContent").innerHTML = rows.map(([color, name, count]) => `<div class="legend-row"><i style="background:${color}"></i><span>${name}</span><small>${count}</small></div>`).join("");
  const longLayer = defaultLongLinkLayer();
  const longButton = document.querySelector("[data-filter='long']");
  document.getElementById("longLinkQuickSummary").textContent = longLayer ? conditionSummary(longLayer) : "未配置";
  longButton.disabled = !longLayer;
  if (!longLayer && state.filter === "long") setFilter(null);
}

function renderStyleRules() {
  renderBaseStyleEditor();
  const rules = state.derivedLayers.filter((layer) => layer.geometry === state.styleType);
  document.getElementById("styleRuleList").innerHTML = rules.length ? rules.map((rule) => `<div class="style-rule"><div class="style-rule-head"><span class="style-swatch" style="background:${rule.style.color}"></span><b>${escapeHtml(rule.name)}</b><div class="style-rule-actions"><button class="toggle ${rule.enabled ? "on" : ""}" data-style-layer="${rule.id}" title="启用/停用"></button><button data-edit-style-layer="${rule.id}" title="编辑条件与样式">✎</button><button data-delete-style-layer="${rule.id}" title="删除">×</button></div></div><p>${escapeHtml(conditionSummary(rule))} · 命中 ${formatNumber(derivedCount(rule))}</p></div>`).join("") : '<div class="filter-summary">暂无派生图层，点击“新建”按复合条件创建。</div>';
  document.querySelectorAll("[data-style-layer]").forEach((button) => button.addEventListener("click", () => { const layer = state.derivedLayers.find((item) => item.id === button.dataset.styleLayer); layer.enabled = !layer.enabled; saveLayerConfiguration(); renderLayers(); renderStyleRules(); redrawMaps(); }));
  document.querySelectorAll("[data-edit-style-layer]").forEach((button) => button.addEventListener("click", () => openDerivedLayerEditor(button.dataset.editStyleLayer)));
  document.querySelectorAll("[data-delete-style-layer]").forEach((button) => button.addEventListener("click", () => { state.derivedLayers = state.derivedLayers.filter((layer) => layer.id !== button.dataset.deleteStyleLayer); saveLayerConfiguration(); renderLayers(); renderStyleRules(); redrawMaps(); }));
}

function renderBaseStyleEditor() {
  const editor = document.getElementById("baseStyleEditor");
  const shapeOptions = (selected) => [["circle","圆形"],["square","方形"],["diamond","菱形"],["triangle","三角形"],["star","星形"]].map(([value,label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`).join("");
  if (state.styleType === "point") {
    const rows = [["business","业务点"],["existingRooms","现网机房"],["newRooms","新建机房"]];
    editor.innerHTML = rows.map(([key,label]) => { const style = state.baseStyles[key]; return `<div class="base-style-row"><b>${label}</b><input type="color" value="${style.color}" data-base-color="${key}" title="默认颜色"><select data-base-shape="${key}">${shapeOptions(style.shape)}</select><div><input type="range" min="1" max="12" step="0.5" value="${style.size}" data-base-size="${key}"><output>${style.size}px</output></div></div>`; }).join("");
  } else if (state.styleType === "line") {
    const style = state.baseStyles.links;
    const options = [["solid","实线"],["dashed","虚线"],["dotted","点线"],["dashdot","点划线"]].map(([value,label]) => `<option value="${value}" ${style.pattern === value ? "selected" : ""}>${label}</option>`).join("");
    editor.innerHTML = `<div class="base-style-row line-style-row"><b>收敛链路</b><input type="color" value="${style.color}" data-base-color="links"><select data-line-pattern>${options}</select><div><input type="range" min="0.5" max="5" step="0.5" value="${style.width}" data-line-width><output>${style.width}px</output></div></div>`;
  } else {
    const style = state.baseStyles.polygons;
    editor.innerHTML = `<div class="base-style-row line-style-row"><b>Polygon</b><span style="color:var(--cyan);font-size:8px">按综区分组</span><select disabled><option>分类填色</option></select><div><input type="range" min="0" max="100" value="${Math.round((1 - style.fillOpacity) * 100)}" data-polygon-opacity><output>${Math.round((1 - style.fillOpacity) * 100)}%</output></div></div>`;
  }
  editor.querySelectorAll("[data-base-color]").forEach((input) => input.addEventListener("input", () => { const key = input.dataset.baseColor; state.baseStyles[key].color = input.value; if (key === "business") state.baseStyles[key].colorOverride = true; saveLayerConfiguration(); redrawMaps(); renderLegend(); }));
  editor.querySelectorAll("[data-base-shape]").forEach((select) => select.addEventListener("change", () => { state.baseStyles[select.dataset.baseShape].shape = select.value; saveLayerConfiguration(); redrawMaps(); }));
  editor.querySelectorAll("[data-base-size]").forEach((input) => input.addEventListener("input", () => { state.baseStyles[input.dataset.baseSize].size = Number(input.value); input.nextElementSibling.value = `${input.value}px`; saveLayerConfiguration(); redrawMaps(); }));
  editor.querySelectorAll("[data-line-pattern]").forEach((select) => select.addEventListener("change", () => { state.baseStyles.links.pattern = select.value; saveLayerConfiguration(); redrawMaps(); }));
  editor.querySelectorAll("[data-line-width]").forEach((input) => input.addEventListener("input", () => { state.baseStyles.links.width = Number(input.value); input.nextElementSibling.value = `${input.value}px`; saveLayerConfiguration(); redrawMaps(); }));
  editor.querySelectorAll("[data-polygon-opacity]").forEach((input) => input.addEventListener("input", () => { state.baseStyles.polygons.fillOpacity = 1 - Number(input.value) / 100; state.opacity.polygons = state.baseStyles.polygons.fillOpacity; input.nextElementSibling.value = `${input.value}%`; saveLayerConfiguration(); redrawMaps(); }));
}

function defaultConditions(source) {
  if (source === "business") return [{ field: "businessType", operator: "eq", value: "enterprises" }, { field: "users", operator: "gte", value: "100" }];
  if (source === "links") return [{ field: "distance", operator: "gt", value: "5000" }];
  if (source === "polygons") return [{ field: "density", operator: "gt", value: "15000" }];
  if (source === "newRooms") return [{ field: "cost", operator: "gte", value: "100000" }];
  return [{ field: "relatedCount", operator: "gte", value: "30" }];
}

function readRuleConditions() {
  return [...document.querySelectorAll("#ruleConditions .condition-row")].map((row) => ({ field: row.querySelector("[data-condition-field]").value, operator: row.querySelector("[data-condition-operator]").value, value: row.querySelector("[data-condition-value]").value.trim() }));
}

function renderRuleConditions(conditions) {
  const source = document.getElementById("ruleLayer").value;
  const fields = CONDITION_FIELDS[source] || [];
  document.getElementById("ruleConditions").innerHTML = conditions.map((condition, index) => `<div class="condition-row"><b>${index ? (document.getElementById("ruleLogic").value === "or" ? "或" : "且") : "当"}</b><select data-condition-field>${fields.map(([value,label]) => `<option value="${value}" ${value === condition.field ? "selected" : ""}>${label}</option>`).join("")}</select><select data-condition-operator>${CONDITION_OPERATORS.map(([value,label]) => `<option value="${value}" ${value === condition.operator ? "selected" : ""}>${label}</option>`).join("")}</select><input data-condition-value value="${escapeHtml(condition.value)}" placeholder="条件值"><button type="button" data-remove-condition="${index}" title="删除条件">×</button></div>`).join("");
  document.querySelectorAll("#ruleConditions select,#ruleConditions input").forEach((element) => element.addEventListener("input", updateRuleHitCount));
  document.querySelectorAll("[data-remove-condition]").forEach((button) => button.addEventListener("click", () => { const next = readRuleConditions(); next.splice(Number(button.dataset.removeCondition), 1); renderRuleConditions(next); updateRuleHitCount(); }));
}

function updateRuleHitCount() {
  const source = document.getElementById("ruleLayer").value;
  const draft = { source, logic: document.getElementById("ruleLogic").value, conditions: readRuleConditions() };
  const count = sourceObjects(source).filter((object) => matchesDerivedLayer(object, draft)).length;
  document.getElementById("ruleHitCount").textContent = `${formatNumber(count)} 个对象`;
}

function prepareStyleLayerModal(resetConditions = true) {
  const source = document.getElementById("ruleLayer").value;
  const geometry = sourceGeometry(source);
  state.styleType = geometry;
  document.querySelectorAll(".style-type-switch button").forEach((button) => button.classList.toggle("active", button.dataset.styleType === geometry));
  document.getElementById("pointShapeField").classList.toggle("hidden", geometry !== "point");
  document.getElementById("linePatternField").classList.toggle("hidden", geometry !== "line");
  if (resetConditions) renderRuleConditions(defaultConditions(source));
  updateRuleHitCount();
}

function openDerivedLayerEditor(layerId) {
  const layer = state.derivedLayers.find((item) => item.id === layerId);
  if (!layer) return;
  editingDerivedLayerId = layerId;
  document.getElementById("styleModalTitle").textContent = "编辑派生数据图层";
  document.getElementById("saveStyleRule").textContent = "保存修改";
  document.getElementById("ruleLayer").value = layer.source;
  document.getElementById("ruleName").value = layer.name;
  document.getElementById("ruleLogic").value = layer.logic || "and";
  document.getElementById("ruleColor").value = layer.style.color;
  document.getElementById("pointPreview").style.background = layer.style.color;
  document.getElementById("ruleSize").value = layer.style.size;
  document.getElementById("ruleOpacity").value = Math.round((1 - layer.opacity) * 100);
  document.getElementById("ruleShape").value = layer.style.shape || "circle";
  document.getElementById("ruleLinePattern").value = layer.style.pattern || "solid";
  renderRuleConditions(layer.conditions.map((condition) => ({ ...condition })));
  prepareStyleLayerModal(false);
  document.getElementById("styleModal").classList.remove("hidden");
}

function renderTreeNode(node, depth = 0) {
  if (!node) return "";
  if (node.type === "file") return `<div class="tree-file" style="padding-left:${Math.min(depth * 9, 45)}px"><span>└─ ${escapeHtml(node.name)}</span><em>${formatBytes(node.sizeBytes || 0)}</em></div>`;
  const children = (node.children || []).map((child) => renderTreeNode(child, depth + 1)).join("");
  return `<div class="tree-output"><div class="tree-folder" style="padding-left:${Math.min(depth * 9, 45)}px"><i>▾</i><b>${escapeHtml(node.name)}/</b></div>${children}</div>`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[character]);
}

function renderDatasetCards() {
  const usableCount = catalog.filter((item) => item.status === "ready").length;
  const snapshotCount = catalog.reduce((sum, item) => sum + item.snapshots.length, 0);
  const solutionCount = catalog.reduce((sum, item) => sum + item.snapshotDetails.reduce((subtotal, snapshot) => subtotal + snapshot.solutions.length, 0), 0);
  const totalSize = catalog.reduce((sum, item) => sum + item.sizeBytes, 0);
  const stats = document.querySelectorAll(".dataset-stats b");
  if (stats.length === 4) [usableCount, snapshotCount, solutionCount, formatBytes(totalSize)].forEach((value, index) => { stats[index].textContent = value; });
  document.getElementById("datasetCards").innerHTML = catalog.length ? catalog.map((item) => {
    const snapshotRows = item.snapshotDetails.map((snapshot) => `<div class="snapshot-row"><div><b>${escapeHtml(snapshot.name)}</b><span>${snapshot.solutions.length} 个方案 · ${snapshot.solutions.reduce((sum, solution) => sum + (solution.warnings || 0), 0)} 条警告</span></div><div class="snapshot-actions"><button class="mini-btn replace-output" data-version="${item.id}" data-snapshot="${snapshot.name}">替换</button><button class="mini-btn show-report" data-version="${item.id}">报告</button></div></div>`).join("");
    const statusText = item.status === "ready" ? "可用" : item.status === "uploading" ? "上传中" : "解析失败";
    return `<article class="dataset-card"><div class="dataset-card-head"><div><h3>${escapeHtml(item.name)}</h3><p>${escapeHtml(item.note)}</p></div><span class="state-pill ${item.warnings || item.errors ? "warn" : ""}">${statusText}${item.warnings ? ` · ${item.warnings} 警告` : ""}</span></div><div class="dataset-card-metrics"><div><span>Polygon</span><b>${formatNumber(item.stats.polygons || 0)}</b></div><div><span>业务点</span><b>${formatNumber(item.stats.businesses || 0)}</b></div><div><span>快照</span><b>${item.snapshots.length}</b></div><div><span>方案</span><b>${item.stats.solutions || 0}</b></div></div><div class="dataset-directory"><div class="file-tree">${renderTreeNode(item.tree)}</div><div><div class="section-label">输出快照</div><div class="snapshot-list">${snapshotRows || '<div class="filter-summary">尚无可用输出快照</div>'}</div><button class="btn btn-ghost full-width add-output" data-version="${item.id}">＋ 添加 output 结果</button></div></div><div class="dataset-card-foot"><small>${escapeHtml(item.updated || item.created)} · datasets/${item.id}/ · ${item.size}</small><div class="dataset-maintenance"><button class="mini-btn full-replace" data-version="${item.id}">替换完整数据集</button><button class="mini-btn update-input" data-version="${item.id}">更新输入数据</button><button class="mini-btn show-report" data-version="${item.id}">完整解析报告</button><button class="mini-btn delete-version" data-version="${item.id}">删除</button><button class="btn btn-primary enter-dataset" data-version="${item.id}" ${item.status !== "ready" ? "disabled" : ""}>进入地图</button></div></div></article>`;
  }).join("") : '<div class="empty-state-small"><div class="empty-icon">▱</div><p>尚未上传数据版本</p><span>点击右上角“新建版本”开始导入完整项目文件夹</span></div>';
  document.querySelectorAll(".enter-dataset").forEach((button) => button.addEventListener("click", () => {
    state.current.version = button.dataset.version; document.getElementById("versionSelect").value = state.current.version; updateSnapshotAndSolutionOptions(); switchView("workspace"); refreshContext();
  }));
  document.querySelectorAll(".add-output").forEach((button) => button.addEventListener("click", () => openDataUpdateModal("add-output", button.dataset.version)));
  document.querySelectorAll(".replace-output").forEach((button) => button.addEventListener("click", () => openDataUpdateModal("replace-output", button.dataset.version, button.dataset.snapshot)));
  document.querySelectorAll(".full-replace").forEach((button) => button.addEventListener("click", () => openDataUpdateModal("full-replace", button.dataset.version)));
  document.querySelectorAll(".update-input").forEach((button) => button.addEventListener("click", () => openDataUpdateModal("update-input", button.dataset.version)));
  document.querySelectorAll(".show-report").forEach((button) => button.addEventListener("click", async () => {
    try { const report = await apiRequest(`/api/versions/${button.dataset.version}/report`); showReportModal(report); } catch (error) { showToast(error.message); }
  }));
  document.querySelectorAll(".delete-version").forEach((button) => button.addEventListener("click", async () => {
    const item = catalog.find((entry) => entry.id === button.dataset.version);
    if (!window.confirm(`确认删除数据版本“${item.name}”？文件将移入应用回收区。`)) return;
    try { await apiRequest(`/api/versions/${item.id}`, { method: "DELETE" }); state.remoteDataCache.clear(); await synchronizeCatalog(false); showToast("数据版本已移入回收区，版本清单已同步"); } catch (error) { showToast(error.message); }
  }));
}

async function refreshContext() {
  if (!state.current.version || !state.current.snapshot || !state.current.solution) return;
  const renderState = document.getElementById("renderState");
  renderState.innerHTML = "<i></i>正在加载方案数据";
  try {
    const dataset = await ensureDataset(state.current);
    state.measurement.points = [];
    state.measurement.hover = null;
    updateMeasurementHud();
    renderKpis(dataset); renderLayers(); renderStyleRules();
    const catalogItem = catalog.find((item) => item.id === state.current.version);
    document.getElementById("singleMapLabel").textContent = `${catalogItem.name} · ${state.current.snapshot} · ${state.current.solution}`;
    document.getElementById("dataFreshness").textContent = `本地离线数据 · ${catalogItem.updated || catalogItem.created}`;
    state.selected = null;
    if (mainMap) { mainMap.selected = null; mainMap.fit(); }
    document.getElementById("detailDrawer").classList.add("closed");
    await updateCompare();
    renderState.innerHTML = "<i></i>方案数据就绪";
  } catch (error) {
    renderState.textContent = `加载失败：${error.message}`;
    showToast(error.message);
  }
}

function redrawMaps() {
  [mainMap, leftCompareMap, rightCompareMap].forEach((map) => map && map.draw());
}

function objectCoord(object) {
  if (object.coord) return object.coord;
  if (object.feature?.properties?.center) return object.feature.properties.center;
  if (object.source && object.sink) return [(object.source.coord[0] + object.sink.coord[0]) / 2, (object.source.coord[1] + object.sink.coord[1]) / 2];
  return null;
}

function selectObject(object, map = mainMap) {
  state.selected = object;
  map.selected = object;
  renderDetail(object);
  redrawMaps();
}

function renderDetail(object) {
  const drawer = document.getElementById("detailDrawer");
  drawer.classList.remove("closed");
  const labels = { business: "业务点", room: object.roomKind === "new" ? "新建机房" : "现网机房", polygon: "Polygon", link: "收敛链路" };
  document.getElementById("detailType").textContent = labels[object.type] || "对象";
  document.getElementById("detailTitle").textContent = object.name || object.id;
  document.getElementById("detailSubtitle").textContent = `${object.id} · ${object.district || object.name}`;
  let body = "";
  if (object.type === "business") {
    body = detailSection("基础属性", [["业务类型", object.businessType], ["用户数量", object.users], ["所属行政区", object.district], ["规划 Cluster", object.cluster], ["经度", object.coord[0].toFixed(6)], ["纬度", object.coord[1].toFixed(6)]]) +
      detailSection("收敛结果", [["状态", object.status === "converged" ? "已收敛" : object.status === "unconverged" ? "未收敛" : "数据异常"], ["目标机房", object.sinkId || "无"], ["收敛距离", formatDistance(object.distance)], ["原因", object.reason || "—"]]);
  } else if (object.type === "room") {
    body = detailSection("机房概览", [["机房类型", object.roomKind === "new" ? "新建机房" : "现网机房"], ["机房级别", object.level], ["产权", object.propertyRight], ["下挂业务", object.relatedCount || 0], ["平均距离", formatDistance(object.avgDistance)], ["最大距离", formatDistance(object.maxDistance)]]) +
      renderRoomLoadMetrics(object) +
      detailSection("容量属性", [["基础容量", object.baseCapacity], ["家庭容量", formatNumber(object.homeCapacity)], ["企业容量", object.enterCapacity], ["建设成本", object.cost ? `¥${formatNumber(object.cost)}` : "已有资源"]]);
  } else if (object.type === "polygon") {
    body = detailSection("区域属性", [["行政区", object.name], ["行政代码", object.id], ["综区分组编号", object.solutionGroup || "未分组"], ["Cluster 名称", object.clusterName || object.cluster || "—"], ["区域类别", object.category], ["面积", `${formatNumber(object.area, 2)} km²`], ["常住人口", `${formatNumber(object.population, 2)} 万`], ["人口密度", `${formatNumber(object.density)} 人/km²`], ["数据口径", "2024 年"]]);
  } else if (object.type === "link") {
    body = detailSection("分配关系", [["源业务点", object.source.id], ["目标机房", object.sink.id], ["收敛距离", formatDistance(object.distance)], ["业务类型", object.businessType], ["行政区", object.district], ["规划 Cluster", object.cluster]]);
  }
  document.getElementById("detailBody").innerHTML = body;
}

function detailSection(title, cells) {
  return `<section class="detail-section"><h3>${title}</h3><div class="detail-grid">${cells.map(([label, value]) => `<div class="detail-cell"><span>${label}</span><b>${value ?? "无数据"}</b></div>`).join("")}</div></section>`;
}

function performSearch(query) {
  const container = document.getElementById("searchResults");
  const normalized = query.trim().toLowerCase();
  if (!normalized) { container.className = "search-results empty-state-small"; container.innerHTML = '<div class="empty-icon">⌕</div><p>输入关键词开始搜索</p><span>支持模糊匹配对象名称与 ID</span>'; return; }
  const data = currentDataset();
  let objects = [...data.rooms, ...data.businesses, ...data.districts, ...data.links];
  if (normalized === "未收敛") objects = data.businesses.filter((item) => item.status === "unconverged");
  else objects = objects.filter((item) => `${item.name || ""} ${item.id} ${item.cluster || ""} ${item.sourceId || ""} ${item.sinkId || ""}`.toLowerCase().includes(normalized));
  const results = objects.slice(0, 30);
  container.className = "search-results";
  container.innerHTML = results.length ? results.map((item, index) => `<button class="search-result" data-result="${index}"><b>${item.name || item.id}</b><span>${item.type === "room" ? (item.roomKind === "new" ? "新建机房" : "现网机房") : item.type === "business" ? "业务点" : item.type === "link" ? "收敛链路" : "Polygon"} · ${item.id}</span></button>`).join("") : '<div class="empty-state-small"><p>未找到匹配对象</p><span>尝试更短的名称或 ID</span></div>';
  container.querySelectorAll("[data-result]").forEach((button) => button.addEventListener("click", () => {
    const item = results[Number(button.dataset.result)]; const coord = objectCoord(item); selectObject(item); if (coord) mainMap.focus(coord, item.type === "polygon" ? 2.6 : item.type === "link" ? 5 : 7); mainMap.highlight(item);
  }));
}

function setFilter(filter) {
  if (filter === "long" && !defaultLongLinkLayer()) return;
  state.filter = state.filter === filter ? null : filter;
  document.querySelectorAll(".quick-filter").forEach((button) => button.classList.toggle("active", button.dataset.filter === state.filter));
  const labels = { unconverged: "未收敛业务点", long: defaultLongLinkLayer() ? conditionSummary(defaultLongLinkLayer()) : "超长链路未配置", enterprise: "企业业务", newroom: "新建机房", highvalue: "USER_NUMBER ≥ 100" };
  document.getElementById("activeFilterSummary").textContent = state.filter ? `当前筛选：${labels[state.filter]}` : "当前未启用筛选";
  redrawMaps();
}

async function updateCompare() {
  if (!state.compare || !leftCompareMap || !rightCompareMap) return;
  const contextFor = (side) => ({
    version: document.getElementById(`compare${side}Version`).value,
    snapshot: document.getElementById(`compare${side}Snapshot`).value,
    solution: document.getElementById(`compare${side}Solution`).value
  });
  const leftContext = contextFor("Left");
  const rightContext = contextFor("Right");
  await Promise.all([ensureDataset(leftContext), ensureDataset(rightContext)]);
  leftCompareMap.dataProvider = () => state.remoteDataCache.get(mapCacheKey(leftContext)) || EMPTY_DATASET;
  rightCompareMap.dataProvider = () => state.remoteDataCache.get(mapCacheKey(rightContext)) || EMPTY_DATASET;
  leftCompareMap.fit(); rightCompareMap.fit();
  const left = leftCompareMap.dataProvider().metrics;
  const right = rightCompareMap.dataProvider().metrics;
  const metrics = [
    ["未收敛", left.unconverged, right.unconverged, right.unconverged - left.unconverged, true],
    ["平均距离", left.averageDistance / 1000, right.averageDistance / 1000, (right.averageDistance - left.averageDistance) / 1000, true],
    ["总成本（万）", left.siteSelectCost / 10000, right.siteSelectCost / 10000, (right.siteSelectCost - left.siteSelectCost) / 10000, true]
  ];
  document.getElementById("compareMetrics").innerHTML = metrics.map(([label, a, b, delta, lower]) => `<div class="compare-metric"><span>${label}</span><b>${formatNumber(a, 1)} → ${formatNumber(b, 1)} <em class="${lower && delta > 0 ? "bad" : ""}">${delta > 0 ? "+" : ""}${formatNumber(delta, 1)}</em></b></div>`).join("");
}

function toggleCompare() {
  state.compare = !state.compare;
  document.getElementById("singleMapPanel").classList.toggle("hidden", state.compare);
  document.getElementById("comparePanel").classList.toggle("hidden", !state.compare);
  document.getElementById("compareToggle").classList.toggle("btn-primary", state.compare);
  document.getElementById("compareToggle").classList.toggle("btn-ghost", !state.compare);
  requestAnimationFrame(() => { if (state.compare) { leftCompareMap.resize(); rightCompareMap.resize(); updateCompare(); } else mainMap.resize(); });
}

function switchView(view) {
  document.getElementById("workspaceView").classList.toggle("hidden", view !== "workspace");
  document.getElementById("datasetsView").classList.toggle("hidden", view !== "datasets");
  document.querySelectorAll(".mode-btn").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  if (view === "workspace") requestAnimationFrame(() => mainMap.resize());
}

function showToast(message) {
  const toast = document.getElementById("toast"); toast.textContent = message; toast.classList.remove("hidden"); clearTimeout(showToast.timer); showToast.timer = setTimeout(() => toast.classList.add("hidden"), 2400);
}

function bindUI() {
  document.querySelectorAll(".mode-btn").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));
  document.getElementById("refreshDatasets").addEventListener("click", () => synchronizeCatalog(true));
  document.getElementById("versionSelect").addEventListener("change", (event) => { state.current.version = event.target.value; updateSnapshotAndSolutionOptions(); refreshContext(); });
  document.getElementById("snapshotSelect").addEventListener("change", (event) => { state.current.snapshot = event.target.value; const item = catalog.find((entry) => entry.id === state.current.version); const solutions = solutionsFor(item, state.current.snapshot); document.getElementById("solutionSelect").innerHTML = solutions.map((name, index) => `<option value="${name}">方案 ${index + 1}</option>`).join(""); state.current.solution = solutions[0]; refreshContext(); });
  document.getElementById("solutionSelect").addEventListener("change", (event) => { state.current.solution = event.target.value; refreshContext(); });
  document.getElementById("compareToggle").addEventListener("click", toggleCompare);
  ["Left", "Right"].forEach((side) => {
    document.getElementById(`compare${side}Version`).addEventListener("change", () => {
      const item = catalog.find((entry) => entry.id === document.getElementById(`compare${side}Version`).value);
      document.getElementById(`compare${side}Snapshot`).innerHTML = item.snapshots.map((name) => `<option value="${name}">${name}</option>`).join("");
      const solutions = solutionsFor(item, item.snapshots[0]);
      document.getElementById(`compare${side}Solution`).innerHTML = solutions.map((name, index) => `<option value="${name}">方案 ${index + 1}</option>`).join("");
      updateCompare();
    });
    document.getElementById(`compare${side}Snapshot`).addEventListener("change", () => {
      const item = catalog.find((entry) => entry.id === document.getElementById(`compare${side}Version`).value);
      const solutions = solutionsFor(item, document.getElementById(`compare${side}Snapshot`).value);
      document.getElementById(`compare${side}Solution`).innerHTML = solutions.map((name, index) => `<option value="${name}">方案 ${index + 1}</option>`).join("");
      updateCompare();
    });
    document.getElementById(`compare${side}Solution`).addEventListener("change", updateCompare);
  });
  document.querySelectorAll(".panel-tab").forEach((button) => button.addEventListener("click", () => {
    document.querySelectorAll(".panel-tab").forEach((item) => item.classList.toggle("active", item === button));
    document.querySelectorAll(".tab-pane").forEach((pane) => pane.classList.toggle("active", pane.id === `tab-${button.dataset.tab}`));
  }));
  document.querySelectorAll(".style-type-switch button").forEach((button) => button.addEventListener("click", () => {
    state.styleType = button.dataset.styleType; document.querySelectorAll(".style-type-switch button").forEach((item) => item.classList.toggle("active", item === button)); renderStyleRules();
  }));
  document.getElementById("searchInput").addEventListener("input", (event) => performSearch(event.target.value));
  document.querySelectorAll("[data-search]").forEach((button) => button.addEventListener("click", () => { document.getElementById("searchInput").value = button.dataset.search; performSearch(button.dataset.search); }));
  document.querySelectorAll(".quick-filter").forEach((button) => button.addEventListener("click", () => setFilter(button.dataset.filter)));
  document.getElementById("clearFilters").addEventListener("click", () => setFilter(null));
  document.getElementById("applyDemoFilter").addEventListener("click", () => setFilter("highvalue"));
  document.getElementById("zoomIn").addEventListener("click", () => (state.compare ? [leftCompareMap, rightCompareMap] : [mainMap]).forEach((map) => map.zoomBy(1.25)));
  document.getElementById("zoomOut").addEventListener("click", () => (state.compare ? [leftCompareMap, rightCompareMap] : [mainMap]).forEach((map) => map.zoomBy(0.8)));
  ["fitBounds", "resetView"].forEach((id) => document.getElementById(id).addEventListener("click", () => (state.compare ? [leftCompareMap, rightCompareMap] : [mainMap]).forEach((map) => map.fit())));
  document.getElementById("toggleLines").addEventListener("click", (event) => { state.layers.links = !state.layers.links; event.currentTarget.classList.toggle("active", state.layers.links); renderLayers(); redrawMaps(); });
  document.getElementById("toggleRoomLabels").addEventListener("click", () => { state.roomLabels.enabled = !state.roomLabels.enabled; syncRoomLabelControls(); saveLayerConfiguration(); redrawMaps(); });
  document.getElementById("roomLabelFontSize").addEventListener("input", (event) => { state.roomLabels.fontSize = Number(event.target.value); syncRoomLabelControls(); saveLayerConfiguration(); redrawMaps(); });
  document.getElementById("roomLabelDensity").addEventListener("input", (event) => { state.roomLabels.density = Number(event.target.value); syncRoomLabelControls(); saveLayerConfiguration(); redrawMaps(); });
  document.getElementById("roomLabelColor").addEventListener("input", (event) => { state.roomLabels.color = event.target.value; saveLayerConfiguration(); redrawMaps(); });
  document.getElementById("measureDistance").addEventListener("click", toggleMeasurement);
  document.getElementById("clearMeasurement").addEventListener("click", clearMeasurement);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && state.measurement.active) toggleMeasurement(); });
  document.getElementById("closeDrawer").addEventListener("click", () => { document.getElementById("detailDrawer").classList.add("closed"); state.selected = null; [mainMap,leftCompareMap,rightCompareMap].forEach((map) => { if (map) map.selected = null; }); redrawMaps(); });
  document.getElementById("focusObject").addEventListener("click", () => { const coord = objectCoord(state.selected); if (coord) mainMap.focus(coord, state.selected.type === "polygon" ? 2.8 : 7); });
  document.getElementById("collapseLegend").addEventListener("click", (event) => { const content = document.getElementById("legendContent"); content.classList.toggle("hidden"); event.target.textContent = content.classList.contains("hidden") ? "展开" : "收起"; });

  const uploadModal = document.getElementById("uploadModal");
  document.querySelectorAll("#openUpload,.open-upload-secondary").forEach((button) => button.addEventListener("click", () => { uploadModal.classList.remove("hidden"); resetUploadModal(); }));
  document.querySelectorAll(".modal-close").forEach((button) => button.addEventListener("click", () => uploadModal.classList.add("hidden")));
  document.getElementById("folderDrop").addEventListener("click", () => document.getElementById("newVersionFolderInput").click());
  document.getElementById("newVersionFolderInput").addEventListener("change", (event) => {
    state.selectedNewVersionFiles = [...event.target.files];
    document.getElementById("newFolderTitle").textContent = state.selectedNewVersionFiles.length ? `已选择 ${state.selectedNewVersionFiles.length} 个文件` : "拖入完整项目文件夹";
    document.getElementById("newFolderHint").textContent = state.selectedNewVersionFiles.length ? `总大小 ${formatBytes(state.selectedNewVersionFiles.reduce((sum, file) => sum + file.size, 0))}` : "自动识别 input / outputX / solutionX";
  });
  document.getElementById("uploadNext").addEventListener("click", runUploadSimulation);

  const styleModal = document.getElementById("styleModal");
  document.getElementById("openStyleModal").addEventListener("click", () => {
    editingDerivedLayerId = null;
    document.getElementById("styleModalTitle").textContent = "新建复合条件数据图层";
    document.getElementById("saveStyleRule").textContent = "创建数据图层";
    document.getElementById("ruleLayer").value = state.styleType === "line" ? "links" : state.styleType === "polygon" ? "polygons" : "business";
    document.getElementById("ruleName").value = state.styleType === "line" ? "超长链路警示" : state.styleType === "polygon" ? "高密度行政区" : "高价值企业业务点";
    document.getElementById("ruleLogic").value = "and";
    prepareStyleLayerModal(true);
    styleModal.classList.remove("hidden");
  });
  document.querySelectorAll(".style-close").forEach((button) => button.addEventListener("click", () => styleModal.classList.add("hidden")));
  document.getElementById("ruleColor").addEventListener("input", (event) => document.getElementById("pointPreview").style.background = event.target.value);
  document.getElementById("ruleLayer").addEventListener("change", () => prepareStyleLayerModal(true));
  document.getElementById("ruleLogic").addEventListener("change", () => { renderRuleConditions(readRuleConditions()); updateRuleHitCount(); });
  document.getElementById("addRuleCondition").addEventListener("click", () => { const conditions = readRuleConditions(); conditions.push({ field: CONDITION_FIELDS[document.getElementById("ruleLayer").value][0][0], operator: "eq", value: "" }); renderRuleConditions(conditions); updateRuleHitCount(); });
  document.getElementById("saveStyleRule").addEventListener("click", () => {
    const source = document.getElementById("ruleLayer").value;
    const name = document.getElementById("ruleName").value.trim();
    const conditions = readRuleConditions();
    if (!name) { showToast("请输入新图层名称"); return; }
    if (conditions.some((condition) => !condition.value)) { showToast("请填写全部条件值，或删除不需要的条件"); return; }
    const existing = state.derivedLayers.find((layer) => layer.id === editingDerivedLayerId);
    const updatedLayer = { id: existing?.id || `derived-${Date.now()}-${Math.random().toString(16).slice(2, 7)}`, name, source, geometry: sourceGeometry(source), logic: document.getElementById("ruleLogic").value, conditions, enabled: existing?.enabled !== false, opacity: 1 - Number(document.getElementById("ruleOpacity").value) / 100, style: { color: document.getElementById("ruleColor").value, size: Number(document.getElementById("ruleSize").value), shape: document.getElementById("ruleShape").value, pattern: document.getElementById("ruleLinePattern").value } };
    if (existing) state.derivedLayers[state.derivedLayers.indexOf(existing)] = updatedLayer; else state.derivedLayers.push(updatedLayer);
    const actionText = existing ? "已更新" : "已创建";
    editingDerivedLayerId = null; saveLayerConfiguration(); styleModal.classList.add("hidden"); renderLayers(); renderStyleRules(); renderLegend(); redrawMaps(); showToast(`数据图层“${name}”${actionText}`);
  });
  document.getElementById("resetStyles").addEventListener("click", () => { state.derivedLayers = createDefaultDerivedLayers(); state.baseStyles = createDefaultBaseStyles(); state.opacity.polygons = state.baseStyles.polygons.fillOpacity; saveLayerConfiguration(); renderLayers(); renderStyleRules(); renderLegend(); redrawMaps(); showToast("已恢复默认样式和超长收敛链路规则"); });

  document.querySelectorAll(".export-layer-config").forEach((button) => button.addEventListener("click", exportLayerConfiguration));
  document.querySelectorAll(".import-layer-config").forEach((button) => button.addEventListener("click", () => document.getElementById("layerConfigInput").click()));
  document.getElementById("layerConfigInput").addEventListener("change", async (event) => {
    const file = event.target.files[0]; if (!file) return;
    try { applyLayerConfiguration(JSON.parse(await file.text())); showToast("图层与样式配置已上传并应用"); }
    catch (error) { showToast(`配置上传失败：${error.message}`); }
    event.target.value = "";
  });

  document.querySelectorAll(".data-update-close").forEach((button) => button.addEventListener("click", () => document.getElementById("dataUpdateModal").classList.add("hidden")));
  document.getElementById("dataUpdateDrop").addEventListener("click", () => document.getElementById("dataUpdateFolderInput").click());
  document.getElementById("dataUpdateFolderInput").addEventListener("change", (event) => {
    if (!pendingDataUpdate) return;
    pendingDataUpdate.files = [...event.target.files];
    document.getElementById("dataUpdateDropTitle").textContent = `已选择 ${pendingDataUpdate.files.length} 个文件`;
    document.getElementById("dataUpdateDropHint").textContent = `总大小 ${formatBytes(pendingDataUpdate.files.reduce((sum, file) => sum + file.size, 0))}`;
  });
  document.getElementById("confirmDataUpdate").addEventListener("click", confirmDataUpdate);
}

let pendingDataUpdate = null;

function openDataUpdateModal(mode, versionId, snapshot = null) {
  const item = catalog.find((entry) => entry.id === versionId);
  pendingDataUpdate = { mode, versionId, snapshot, files: [] };
  document.getElementById("dataUpdateFolderInput").value = "";
  const isInput = mode === "update-input";
  const isReplace = mode === "replace-output";
  const isFullReplace = mode === "full-replace";
  document.getElementById("dataUpdateTitle").textContent = isFullReplace ? "替换完整数据集" : isInput ? "更新输入数据" : isReplace ? `替换 ${snapshot}` : "添加输出快照";
  document.getElementById("dataUpdateSubtitle").textContent = isFullReplace ? "使用新项目文件夹全量覆盖当前版本的 input 与全部 outputX" : isInput ? "更新核心输入后重新校验所有输出快照" : isReplace ? "使用新计算结果替换既有输出快照" : "向既有输入版本追加一次算法输出";
  document.getElementById("dataUpdateVersionName").textContent = item.name;
  document.getElementById("dataUpdatePath").textContent = `datasets/${item.id}/`;
  document.getElementById("snapshotNameField").classList.toggle("hidden", isInput || isReplace || isFullReplace);
  document.getElementById("dataUpdateDrop").classList.remove("hidden");
  document.getElementById("confirmDataUpdate").classList.remove("hidden");
  const nextName = `output${Math.max(2, ...item.snapshots.map((name) => Number(name.replace("output", "")) || 1)) + 1}`;
  document.getElementById("newSnapshotName").value = nextName;
  document.getElementById("dataUpdateDropTitle").textContent = isFullReplace ? "拖入新的完整项目文件夹" : isInput ? "拖入新的 input 文件夹或核心 CSV" : `拖入 ${isReplace ? snapshot : nextName} 文件夹`;
  document.getElementById("dataUpdateDropHint").textContent = isFullReplace ? "自动识别 input、output、output2…及其全部 solutionX；校验成功后全量覆盖" : isInput ? "支持替换 polygon.csv、site_data.csv、computer_lab_data.csv；更新后重新解析" : "自动扫描 solutionX/result.csv、algo_result.json 与机房报表";
  document.getElementById("updateModeHelp").innerHTML = isFullReplace ? "新数据会先在临时目录校验。校验通过后，当前版本的旧 input、全部 outputX、缓存和历史备份将被直接删除且不可恢复。" : isInput ? "输入更新不会静默覆盖：系统先保存上一版文件快照，再重新校验所有 output 与业务点/机房关联；存在阻断错误时不生效。" : isReplace ? `替换前保留 ${snapshot} 的可恢复备份，解析通过后原子切换。` : "这是同一数据版本追加不同计算结果的入口。input 保持不变，新目录与现有 output/outputX 并列保存。";
  document.getElementById("impactRows").innerHTML = isFullReplace ? '<div class="impact-row"><span>当前 input 与全部 outputX</span><b>永久删除</b></div><div class="impact-row"><span>新项目文件夹</span><b>全量写入</b></div><div class="impact-row"><span>地图与搜索缓存</span><b>全部重建</b></div>' : isInput ? '<div class="impact-row"><span>核心输入</span><b>更新并保留备份</b></div><div class="impact-row"><span>既有输出快照</span><b>全部重新校验</b></div><div class="impact-row"><span>空间与搜索缓存</span><b>重新生成</b></div>' : `<div class="impact-row"><span>input</span><b>保持不变</b></div><div class="impact-row"><span>${isReplace ? snapshot : nextName}</span><b>${isReplace ? "替换并备份" : "新增快照"}</b></div><div class="impact-row"><span>三级选择器</span><b>自动更新</b></div>`;
  document.getElementById("confirmDataUpdate").textContent = isFullReplace ? "校验并全量替换" : isInput ? "校验并更新" : isReplace ? "校验并替换" : "校验并添加";
  document.getElementById("dataUpdateModal").classList.remove("hidden");
}

function relativeUploadPath(file) {
  const rawPath = (file.webkitRelativePath || file.name).replaceAll("\\", "/");
  const parts = rawPath.split("/").filter(Boolean);
  return parts.length > 1 ? parts.slice(1).join("/") : parts[0];
}

async function uploadFiles(sessionId, files, onProgress = () => {}) {
  for (let index = 0; index < files.length; index += 1) {
    const file = files[index];
    await apiRequest(`/api/upload-sessions/${sessionId}/files?path=${encodeURIComponent(relativeUploadPath(file))}`, { method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: file });
    onProgress(index + 1, files.length, file.name);
  }
}

function showReportModal(report) {
  pendingDataUpdate = { mode: "report" };
  document.getElementById("dataUpdateTitle").textContent = report.status === "ready" ? "解析报告 · 可用" : "解析报告 · 存在错误";
  document.getElementById("dataUpdateSubtitle").textContent = `${report.errors?.length || 0} 个错误 · ${report.warnings?.length || 0} 个警告`;
  document.getElementById("dataUpdateVersionName").textContent = "数据质量与方案解析结果";
  document.getElementById("dataUpdatePath").textContent = `${report.stats?.snapshots || 0} 个快照 · ${report.stats?.solutions || 0} 个方案`;
  document.getElementById("snapshotNameField").classList.add("hidden");
  document.getElementById("dataUpdateDrop").classList.add("hidden");
  document.getElementById("updateModeHelp").textContent = report.status === "ready" ? "核心输入及至少一个方案解析成功。" : "存在阻断错误，请更新对应文件后重新解析。";
  const issues = [...(report.errors || []), ...(report.warnings || [])].slice(0, 8);
  document.getElementById("impactRows").innerHTML = issues.length ? issues.map((issue) => `<div class="impact-row"><span>${escapeHtml(issue.file || issue.code)}</span><b style="color:${issue.level === "error" ? "var(--red)" : "var(--yellow)"}">${escapeHtml(issue.message)}</b></div>`).join("") : '<div class="impact-row"><span>核心文件与关联关系</span><b>全部通过</b></div>';
  document.getElementById("confirmDataUpdate").textContent = "关闭";
  document.getElementById("dataUpdateModal").classList.remove("hidden");
}

async function confirmDataUpdate() {
  if (!pendingDataUpdate) return;
  if (pendingDataUpdate.mode === "report") { document.getElementById("dataUpdateModal").classList.add("hidden"); return; }
  const item = catalog.find((entry) => entry.id === pendingDataUpdate.versionId);
  if (!pendingDataUpdate.files?.length) { showToast("请先选择需要上传的文件夹"); return; }
  if (pendingDataUpdate.mode === "full-replace" && !window.confirm(`确认全量替换“${item.name}”？旧 input、全部 outputX 和历史备份将被永久删除。`)) return;
  const target = pendingDataUpdate.mode === "add-output" ? document.getElementById("newSnapshotName").value.trim() : pendingDataUpdate.snapshot;
  if (pendingDataUpdate.mode === "add-output" && (!/^output\d*$/.test(target) || item.snapshots.includes(target))) { showToast("输出目录名无效或已经存在"); return; }
  const confirmButton = document.getElementById("confirmDataUpdate");
  confirmButton.disabled = true;
  confirmButton.textContent = "正在上传...";
  try {
    const session = await apiRequest(`/api/versions/${item.id}/upload-sessions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: pendingDataUpdate.mode, target }) });
    await uploadFiles(session.id, pendingDataUpdate.files, (done, total) => { confirmButton.textContent = `上传 ${done}/${total}`; });
    confirmButton.textContent = "解析并提交...";
    await apiRequest(`/api/upload-sessions/${session.id}/commit`, { method: "POST" });
    state.remoteDataCache.clear();
    await loadCatalog();
    populateSelectors();
    document.getElementById("dataUpdateModal").classList.add("hidden");
    showToast(pendingDataUpdate.mode === "full-replace" ? `${item.name} 已完成完整数据集替换` : pendingDataUpdate.mode === "add-output" ? `${target} 已添加到 ${item.name}` : pendingDataUpdate.mode === "replace-output" ? `${target} 已完成替换` : "输入数据已更新并重新校验全部输出");
  } catch (error) {
    showToast(error.message);
  } finally {
    confirmButton.disabled = false;
    confirmButton.textContent = pendingDataUpdate.mode === "full-replace" ? "校验并全量替换" : pendingDataUpdate.mode === "add-output" ? "校验并添加" : pendingDataUpdate.mode === "replace-output" ? "校验并替换" : "校验并更新";
  }
}

function resetUploadModal() {
  document.querySelectorAll("#uploadModal .modal-step").forEach((step, index) => step.classList.toggle("active", index === 0));
  document.querySelectorAll("#uploadModal .stepper div").forEach((step, index) => step.classList.toggle("active", index === 0));
  document.getElementById("uploadNext").textContent = "开始解析";
  document.getElementById("uploadNext").dataset.step = "1";
  document.getElementById("parseBar").style.width = "0";
  document.getElementById("uploadNext").classList.remove("hidden");
  document.getElementById("newVersionFolderInput").value = "";
  state.selectedNewVersionFiles = [];
  document.getElementById("newFolderTitle").textContent = "拖入完整项目文件夹";
  document.getElementById("newFolderHint").textContent = "自动识别 input / outputX / solutionX";
}

async function runUploadSimulation() {
  const button = document.getElementById("uploadNext");
  if (button.dataset.step === "3") { document.getElementById("uploadModal").classList.add("hidden"); switchView("workspace"); await refreshContext(); showToast("数据版本已创建，进入 GIS 工作台"); return; }
  if (!state.selectedNewVersionFiles.length) { showToast("请先选择完整项目文件夹"); return; }
  const versionName = document.getElementById("newVersionName").value.trim();
  if (!versionName) { showToast("请输入版本名称"); return; }
  document.querySelectorAll("#uploadModal .modal-step").forEach((step, index) => step.classList.toggle("active", index === 1));
  document.querySelectorAll("#uploadModal .stepper div").forEach((step, index) => step.classList.toggle("active", index <= 1));
  button.classList.add("hidden");
  try {
    const version = await apiRequest("/api/versions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: versionName, note: document.querySelector("#uploadStep1 textarea").value }) });
    const session = await apiRequest(`/api/versions/${version.id}/upload-sessions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: "new-version" }) });
    await uploadFiles(session.id, state.selectedNewVersionFiles, (done, total, fileName) => {
      document.getElementById("parseBar").style.width = `${Math.round(done / total * 82)}%`;
      document.getElementById("parseStatus").textContent = `上传 ${done}/${total} · ${fileName}`;
    });
    document.getElementById("parseBar").style.width = "90%";
    document.getElementById("parseStatus").textContent = "解析核心文件并生成地图缓存...";
    const result = await apiRequest(`/api/upload-sessions/${session.id}/commit`, { method: "POST" });
    document.getElementById("parseBar").style.width = "100%";
    await loadCatalog();
    state.current.version = version.id;
    populateSelectors();
    const stats = result.report.stats || {};
    const summaryValues = [stats.polygons || 0, stats.businesses || 0, stats.existingRooms || 0, result.report.snapshots?.reduce((sum, snapshot) => sum + snapshot.solutions.reduce((count, solution) => count + (solution.metrics?.converged || 0), 0), 0) || 0];
    document.querySelectorAll("#uploadStep3 .parse-summary b").forEach((element, index) => { element.textContent = formatNumber(summaryValues[index]); });
    document.querySelectorAll("#uploadModal .modal-step").forEach((step, index) => step.classList.toggle("active", index === 2));
    document.querySelectorAll("#uploadModal .stepper div").forEach((step) => step.classList.add("active"));
    button.classList.remove("hidden"); button.textContent = "进入工作台"; button.dataset.step = "3";
  } catch (error) {
    document.getElementById("parseStatus").textContent = `导入失败：${error.message}`;
    button.classList.remove("hidden"); button.textContent = "返回修改"; button.dataset.step = "1";
    showToast(error.message);
  }
}

async function initialize() {
  try {
    await apiRequest("/api/health");
    const serviceState = document.getElementById("serviceState");
    serviceState.innerHTML = "<i></i>本地服务已连接";
    state.serviceReady = true;
    await loadCatalog();
    const selectable = catalog.filter((item) => item.snapshots.length > 0);
    if (selectable.length) state.current.version = selectable[0].id;
    populateSelectors();
    mainMap = new MapView(document.getElementById("mapCanvas"), () => currentDataset(), document.getElementById("mapTooltip"));
    leftCompareMap = new MapView(document.getElementById("leftCompareCanvas"), () => currentDataset());
    rightCompareMap = new MapView(document.getElementById("rightCompareCanvas"), () => currentDataset());
    leftCompareMap.peer = rightCompareMap;
    rightCompareMap.peer = leftCompareMap;
    bindUI();
    loadSavedLayerConfiguration();
    renderDatasetCards();
    if (selectable.length) await refreshContext();
    else switchView("datasets");
  } catch (error) {
    document.body.innerHTML = `<div style="padding:40px;color:#fff;font-family:sans-serif"><h2>本地服务连接失败</h2><p>${error.message}</p><p>请先运行 start.ps1，再通过浏览器访问页面。</p></div>`;
  }
}

initialize();
