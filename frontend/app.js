'use strict';

const element = id => document.getElementById(id);
const canvas = element('map');
const ctx = canvas.getContext('2d');
const policy = element('policy');
const labels = {nearest: '路网最近', optimized: '逐车估算最短停运', batch: '批量协调', expanded: '批量协调＋候选站'};
const solverLabels = {optimal: '候选集内最优', feasible: '限时可行解', baseline_fallback: '采用逐车结果',
  baseline_selected: '逐车结果更优', no_reachable_vehicles: '无可达车辆'};
const replay = element('replay-time');
let data;
let experiment;
let selected;
let roadLayer;
let project;
let focus = false;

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
  let [xMin, yMin, xMax, yMax] = data.bounds;
  if (focus && selected?.route?.length) {
    const xs = selected.route.map(p => p[0]), ys = selected.route.map(p => p[1]);
    const station = data.stations.find(s => s.id === selected.station_id) ?? data.candidate;
    if (station) { xs.push(station.xy[0]); ys.push(station.xy[1]); }
    [xMin, yMin, xMax, yMax] = [Math.min(...xs)-350, Math.min(...ys)-350, Math.max(...xs)+350, Math.max(...ys)+350];
  }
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
  const meters = focus ? 500 : 5000;
  const bar = meters * scale;
  roads.fillRect(15, height - 22, bar, 2);
  roads.fillText(focus ? '500 m' : '5 km', 15, height - 28);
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
      experiment?.closed_stations.includes(station.id) ? '#fb8288' :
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
    ? `${row.id} · ${row.station} · 枪位 ${row.plug} · ${row.km} km · 预约第 ${row.start_min} 至 ${row.end_min} 分钟`
    : `${row.id} · 初始电量 ${row.soc}% · 没有符合 10% 到站电量保留值的可达站`;
  const focusButton = element('map-focus');
  focusButton.disabled = !row.route?.length && !focus;
  if (focus) resizeMap();
  else drawMap();
}

function render() {
  const current = policy.value;
  const metrics = element('metrics');
  metrics.replaceChildren();
  for (const [key, result] of Object.entries(experiment.results)) {
    const m = result.metrics;
    const card = item('div', undefined, `metric${key === current ? ' active' : ''}`);
    card.append(item('div', labels[key]), item('strong', number(m.mean_downtime_min, ' min')),
      item('small', `平均停运 · P95 等候 ${number(m.p95_wait_min, ' min')} · 未派 ${m.unreachable} 辆`));
    if (result.solver_status) card.append(item('small', solverLabels[result.solver_status], 'solver-state'));
    metrics.append(card);
  }
  const rows = element('rows');
  const assignments = experiment.results[current].assignments;
  rows.replaceChildren();
  let first;
  for (const row of assignments) {
    const tr = item('tr');
    const cell = item('td');
    const button = item('button', row.id);
    button.type = 'button';
    button.addEventListener('click', () => selectVehicle(row, button));
    cell.append(button);
    tr.append(cell);
    for (const value of [number(row.arrival_soc, '%'), row.station ?? '无可达站', number(row.drive_min, ' min'),
      number(row.wait_min, ' min'), number(row.charge_min, ' min'), number(row.downtime_min, ' min')]) {
      tr.append(item('td', value));
    }
    rows.append(tr);
    first ??= {row, button};
  }
  replay.max = Math.ceil(Math.max(...assignments.map(row => row.end_min ?? row.requested_at)));
  replay.value = 0;
  element('replay').hidden = false;
  renderReplay();
  selectVehicle(first.row, first.button);
}

function renderReplay() {
  const minute = Number(replay.value);
  const counts = {待请求: 0, 前往: 0, 排队: 0, 充电: 0, 已恢复: 0, 无可达站: 0};
  for (const row of experiment.results[policy.value].assignments) {
    if (minute < row.requested_at) counts.待请求++;
    else if (row.status !== 'assigned') counts.无可达站++;
    else if (minute < row.requested_at + row.drive_min) counts.前往++;
    else if (minute < row.start_min) counts.排队++;
    else if (minute < row.end_min) counts.充电++;
    else counts.已恢复++;
  }
  element('replay-label').textContent = `第 ${minute} 分钟`;
  element('replay-summary').textContent = Object.entries(counts).filter(([, n]) => n)
    .map(([state, n]) => `${state} ${n}`).join(' · ');
}

async function run() {
  const form = element('settings');
  const submit = form.querySelector('button[type=submit]');
  const status = element('status');
  submit.disabled = true;
  status.textContent = '计算中';
  try {
    experiment = await request('/api/v1/dispatch', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scenario: element('scenario').value, vehicles: Number(element('vehicles').value),
        seed: Number(element('seed').value), include_candidate: element('candidate').checked})
    });
    policy.querySelector('option[value=expanded]')?.remove();
    if (experiment.include_candidate) policy.append(new Option(labels.expanded, 'expanded'));
    policy.value = experiment.include_candidate ? 'expanded' : 'batch';
    policy.disabled = false;
    render();
    status.textContent = `${experiment.vehicles} 辆 · 种子 ${experiment.seed} · ${experiment.closed_stations.length} 站停运`;
  } catch (error) {
    status.textContent = `模拟失败（${error.message}）`;
  } finally {
    submit.disabled = false;
  }
}

element('vehicles').addEventListener('input', event => {
  element('vehicle-count').textContent = `${event.target.value} 辆`;
});
policy.addEventListener('change', render);
replay.addEventListener('input', renderReplay);
element('map-focus').addEventListener('click', event => {
  focus = !focus;
  event.currentTarget.textContent = focus ? '返回全港' : '聚焦路线';
  resizeMap();
});

async function initialize() {
  try {
    data = await request('/api/v1/network');
    element('coverage').textContent = `${data.roads.length.toLocaleString()} 路段 · ${data.stations.length} 个 CCS 站`;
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
    element('status').textContent = `载入失败（${error.message}）`;
    element('settings').querySelector('button').disabled = true;
  }
}

initialize();
