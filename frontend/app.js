'use strict';

const element = id => document.getElementById(id);
const canvas = element('map');
const ctx = canvas.getContext('2d');
const policy = element('policy');
const labels = {nearest: '路網最近', optimized: '預估停運最短', expanded: '加入候選站'};
let data;
let experiment;
let selected;
let roadLayer;
let project;

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function drawPath(points, context = ctx) {
  if (points.length < 2) return;
  context.moveTo(...project(points[0]));
  for (const point of points.slice(1)) context.lineTo(...project(point));
}

function dot(point, outer, color) {
  ctx.beginPath();
  ctx.arc(...project(point), outer, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.strokeStyle = '#0b181c';
  ctx.lineWidth = 1.3;
  ctx.stroke();
}

function resizeMap() {
  if (!data) return;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width || !height) return;
  const [xMin, yMin, xMax, yMax] = data.bounds;
  const scale = Math.min((width - 36) / (xMax - xMin), (height - 36) / (yMax - yMin));
  const left = (width - (xMax - xMin) * scale) / 2;
  const top = (height - (yMax - yMin) * scale) / 2;
  project = ([x, y]) => [left + (x - xMin) * scale, top + (yMax - y) * scale];
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  roadLayer = document.createElement('canvas');
  roadLayer.width = canvas.width;
  roadLayer.height = canvas.height;
  const roads = roadLayer.getContext('2d');
  roads.setTransform(ratio, 0, 0, ratio, 0, 0);
  roads.strokeStyle = '#20363c';
  roads.lineWidth = 1;
  roads.strokeRect(left, top, (xMax - xMin) * scale, (yMax - yMin) * scale);
  roads.beginPath();
  for (const road of data.roads) drawPath(road[4], roads);
  roads.strokeStyle = '#45636a';
  roads.stroke();
  roads.fillStyle = '#aec7c7';
  roads.font = '12px system-ui';
  roads.fillText('↑ 北', 14, 24);
  const bar = 500 * scale;
  roads.fillRect(15, height - 22, bar, 2);
  roads.fillText('500 m', 15, height - 28);
  drawMap();
}

function drawMap() {
  if (!roadLayer) return;
  const {clientWidth: width, clientHeight: height} = canvas;
  ctx.clearRect(0, 0, width, height);
  ctx.drawImage(roadLayer, 0, 0, width, height);
  if (selected?.route) {
    ctx.beginPath();
    drawPath(selected.route);
    ctx.strokeStyle = '#94affe';
    ctx.lineWidth = 3.5;
    ctx.lineJoin = 'round';
    ctx.stroke();
  }
  const stations = [...data.stations];
  if (experiment?.include_candidate && data.candidate) stations.push(data.candidate);
  for (const station of stations) {
    dot(station.xy, station.id === selected?.station_id ? 7.5 : 4,
      station.id === data.candidate?.id ? '#ffc778' : '#63edc8');
  }
  if (selected) dot(selected.xy, 6.5, '#94affe');
}

function number(value, suffix = '') {
  return value == null ? '—' : `${value}${suffix}`;
}

function item(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function selectVehicle(row, button) {
  selected = row;
  for (const control of element('rows').querySelectorAll('button')) {
    const active = control === button;
    control.setAttribute('aria-pressed', String(active));
    control.closest('tr').classList.toggle('selected', active);
  }
  element('detail').textContent = row.status === 'assigned'
    ? `${row.id} · ${row.station} · 槍位 ${row.plug} · ${row.km} km · 預約第 ${row.start_min} 至 ${row.end_min} 分鐘 · ${row.alternatives.length} 個可達站`
    : `${row.id} · 初始電量 ${row.soc}% · 沒有符合 10% 到站電量保留值的可達站`;
  drawMap();
}

function render() {
  const current = policy.value;
  const metrics = element('metrics');
  metrics.replaceChildren();
  for (const [key, result] of Object.entries(experiment.results)) {
    const m = result.metrics;
    const card = item('div', undefined, `metric${key === current ? ' active' : ''}`);
    card.append(item('div', labels[key]), item('strong', number(m.mean_downtime_min, ' min')),
      item('small', `平均停運 · P95 等候 ${number(m.p95_wait_min, ' min')} · 未派 ${m.unreachable} 輛`));
    metrics.append(card);
  }
  const rows = element('rows');
  rows.replaceChildren();
  let first;
  for (const row of experiment.results[current].assignments) {
    const tr = item('tr');
    const cell = item('td');
    const button = item('button', row.id);
    button.type = 'button';
    button.addEventListener('click', () => selectVehicle(row, button));
    cell.append(button);
    tr.append(cell);
    for (const value of [number(row.arrival_soc, '%'), row.station ?? '無可達站', number(row.drive_min, ' min'),
      number(row.wait_min, ' min'), number(row.charge_min, ' min'), number(row.downtime_min, ' min')]) {
      tr.append(item('td', value));
    }
    rows.append(tr);
    first ??= {row, button};
  }
  selectVehicle(first.row, first.button);
}

async function run() {
  const form = element('settings');
  const submit = form.querySelector('button[type=submit]');
  const status = element('status');
  submit.disabled = true;
  status.textContent = '計算中';
  try {
    experiment = await request('/api/v1/dispatch', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scenario: element('scenario').value, vehicles: Number(element('vehicles').value),
        seed: Number(element('seed').value), include_candidate: element('candidate').checked})
    });
    policy.querySelector('option[value=expanded]')?.remove();
    if (experiment.include_candidate) policy.append(new Option(labels.expanded, 'expanded'));
    policy.value = experiment.include_candidate ? 'expanded' : 'optimized';
    policy.disabled = false;
    render();
    status.textContent = `${experiment.vehicles} 輛 · 種子 ${experiment.seed}`;
  } catch (error) {
    status.textContent = `模擬失敗（${error.message}）`;
  } finally {
    submit.disabled = false;
  }
}

element('vehicles').addEventListener('input', event => {
  element('vehicle-count').textContent = `${event.target.value} 輛`;
});
policy.addEventListener('change', render);

async function initialize() {
  try {
    data = await request('/api/v1/network');
    element('coverage').textContent = `${data.roads.length.toLocaleString()} 路段 · ${data.stations.length} 個 CCS 站`;
    element('candidate-control').hidden = !data.candidate;
    if (data.candidate) {
      element('candidate-control').append(document.createTextNode(` · GIS ${data.candidate.score} 分`));
    }
    new ResizeObserver(resizeMap).observe(canvas);
    element('settings').addEventListener('submit', event => {
      event.preventDefault();
      run();
    });
    await run();
  } catch (error) {
    element('status').textContent = `載入失敗（${error.message}）`;
    element('settings').querySelector('button').disabled = true;
  }
}

initialize();
