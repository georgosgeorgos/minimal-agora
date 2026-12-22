"""Three.js 3D state-space explorer for minimal-agora simulation runs.

Generates a self-contained HTML file that visualizes trajectory paths
through state space with interactive axis selection, time scrubbing,
wildcard markers, and orbit controls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from minimal_agora.analysis import load_trajectories
from minimal_agora.models import Trajectory


def _flatten_state(state: dict, prefix: str = "") -> dict[str, float]:
    """Recursively flatten nested dicts, keeping only numeric values."""
    result: dict[str, float] = {}
    for key, value in state.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            result.update(_flatten_state(value, full_key))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            result[full_key] = float(value)
    return result


def _extract_wildcards(run_dir: Path, trajectories: list[Trajectory]) -> list[dict[str, Any]]:
    """Extract wildcard events from board directories."""
    wildcards: list[dict[str, Any]] = []
    for traj in trajectories:
        traj_dir = run_dir / f"trajectory_{traj.trajectory_id:03d}"
        board_dir = traj_dir / "board"
        if not board_dir.exists():
            continue
        for wc_file in sorted(board_dir.glob("wildcard_step_*.json")):
            stem = wc_file.stem  # e.g. wildcard_step_025
            try:
                step_num = int(stem.split("_")[-1])
            except (ValueError, IndexError):
                continue
            try:
                with open(wc_file) as f:
                    wc_data = json.load(f)
                wildcards.append(
                    {
                        "trajectory": traj.trajectory_id,
                        "step": step_num,
                        "name": wc_data.get("name", "unknown"),
                    }
                )
            except (json.JSONDecodeError, OSError):
                continue
    return wildcards


def extract_state_vectors(run_dir: Path) -> dict[str, Any]:
    """Extract state vectors from all trajectories in a run directory.

    Returns a dict with:
        fields: list of numeric field names found across all trajectories
        trajectories: list of trajectory dicts with id, outcome, and per-step values
        wildcards: list of wildcard event dicts with trajectory, step, and name
    """
    run_dir = Path(run_dir)
    trajectories = load_trajectories(run_dir)

    if not trajectories:
        return {"fields": [], "trajectories": [], "wildcards": []}

    # Collect all numeric fields across all steps of all trajectories
    all_fields: set[str] = set()
    traj_data: list[dict[str, Any]] = []

    for traj in trajectories:
        outcome = "unclassified"
        if traj.outcome:
            outcome = traj.outcome.classification

        steps_data: list[dict[str, Any]] = []
        for step in traj.steps:
            flat = _flatten_state(step.state_after)
            all_fields.update(flat.keys())
            narrative = step.resolution.narrative if step.resolution else ""
            steps_data.append(
                {
                    "step": step.step_number,
                    "values": flat,
                    "narrative": narrative[:240] if narrative else "",
                }
            )

        traj_data.append(
            {
                "id": traj.trajectory_id,
                "outcome": outcome,
                "steps": steps_data,
            }
        )

    wildcards = _extract_wildcards(run_dir, trajectories)

    return {
        "fields": sorted(all_fields),
        "trajectories": traj_data,
        "wildcards": wildcards,
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>State-Space Explorer</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #0d1117;
    color: #c9d1d9;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
    overflow: hidden;
    height: 100vh;
    width: 100vw;
  }
  #controls {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    z-index: 10;
    background: rgba(13, 17, 23, 0.92);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid #30363d;
    padding: 12px 20px;
    display: flex;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
  }
  #controls label {
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #8b949e;
  }
  #controls select, #controls input[type=range] {
    background: #161b22;
    color: #c9d1d9;
    border: 1px solid #30363d;
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 13px;
    outline: none;
  }
  #controls select:hover, #controls input[type=range]:hover {
    border-color: #58a6ff;
  }
  .axis-group {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .axis-label {
    display: inline-block;
    width: 16px;
    height: 16px;
    border-radius: 3px;
    text-align: center;
    line-height: 16px;
    font-size: 11px;
    font-weight: 700;
    color: #0d1117;
  }
  .axis-x { background: #f47067; }
  .axis-y { background: #57ab5a; }
  .axis-z { background: #6cb6ff; }
  #time-group {
    display: flex;
    align-items: center;
    gap: 8px;
    flex: 1;
    min-width: 200px;
  }
  #time-slider {
    flex: 1;
    min-width: 100px;
    accent-color: #58a6ff;
  }
  #play-btn {
    background: #21262d;
    color: #c9d1d9;
    border: 1px solid #30363d;
    border-radius: 4px;
    padding: 4px 10px;
    cursor: pointer;
    font-size: 14px;
  }
  #play-btn:hover { background: #30363d; }
  #step-display {
    font-size: 13px;
    font-variant-numeric: tabular-nums;
    min-width: 70px;
    text-align: right;
    color: #8b949e;
  }
  #legend {
    position: fixed;
    bottom: 16px;
    left: 16px;
    z-index: 10;
    background: rgba(13, 17, 23, 0.88);
    backdrop-filter: blur(8px);
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 10px 14px;
    font-size: 12px;
    max-height: 260px;
    overflow-y: auto;
  }
  #legend h3 {
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #8b949e;
    margin-bottom: 8px;
  }
  .legend-item {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 5px;
    cursor: pointer;
    padding: 3px 6px;
    border-radius: 5px;
    transition: background 0.15s ease, opacity 0.15s ease;
  }
  .legend-item:hover { background: rgba(255,255,255,0.06); }
  .legend-item.dimmed { opacity: 0.35; }
  .legend-swatch {
    width: 12px;
    height: 12px;
    border-radius: 3px;
    flex-shrink: 0;
  }
  .cam-group {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .cam-btn {
    background: #161b22;
    color: #c9d1d9;
    border: 1px solid #30363d;
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  .cam-btn:hover, .cam-btn.active {
    border-color: #e5b84b;
    color: #e5b84b;
    background: rgba(229, 184, 75, 0.12);
  }
  #chronicle-hud {
    position: fixed;
    bottom: 16px;
    right: 16px;
    z-index: 10;
    width: 320px;
    max-width: calc(100vw - 240px);
    background: rgba(13, 17, 23, 0.9);
    backdrop-filter: blur(10px);
    border: 1px solid #30363d;
    border-left: 3px solid #e5b84b;
    border-radius: 8px;
    padding: 12px 14px;
    font-size: 12px;
    display: none;
  }
  #chronicle-hud h3 {
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #e5b84b;
    margin-bottom: 6px;
  }
  #chronicle-body {
    color: #c9d1d9;
    line-height: 1.5;
    max-height: 120px;
    overflow-y: auto;
  }
  #tooltip {
    position: fixed;
    z-index: 20;
    background: rgba(22, 27, 34, 0.95);
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 12px;
    pointer-events: none;
    display: none;
    max-width: 300px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.4);
  }
  #tooltip .tt-title {
    font-weight: 600;
    color: #58a6ff;
    margin-bottom: 4px;
  }
  #tooltip .tt-row {
    color: #8b949e;
    white-space: nowrap;
  }
  #tooltip .tt-row span {
    color: #c9d1d9;
  }
  canvas { display: block; }
</style>
</head>
<body>

<div id="controls">
  <div class="axis-group">
    <span class="axis-label axis-x">X</span>
    <select id="sel-x"></select>
  </div>
  <div class="axis-group">
    <span class="axis-label axis-y">Y</span>
    <select id="sel-y"></select>
  </div>
  <div class="axis-group">
    <span class="axis-label axis-z">Z</span>
    <select id="sel-z"></select>
  </div>
  <div id="time-group">
    <label>Step</label>
    <input type="range" id="time-slider" min="0" max="1" value="1" step="1">
    <button id="play-btn" title="Play/Pause (Space)">&#9654;</button>
    <span id="step-display">0 / 0</span>
  </div>
  <div class="cam-group">
    <button class="cam-btn" id="cam-iso" title="Isometric view">Iso</button>
    <button class="cam-btn" id="cam-top" title="Top view">Top</button>
    <button class="cam-btn" id="cam-front" title="Front view">Front</button>
    <button class="cam-btn" id="cam-orbit" title="Toggle auto-orbit (O)">Orbit</button>
  </div>
</div>

<div id="legend"><h3>Trajectories</h3></div>
<div id="chronicle-hud">
  <h3 id="chronicle-title">Step Chronicle</h3>
  <div id="chronicle-body"></div>
</div>
<div id="tooltip">
  <div class="tt-title"></div>
  <div class="tt-body"></div>
</div>

<script type="importmap">
{
  "imports": {
    "three": "https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js",
    "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"
  }
}
</script>

<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

/* ---------- DATA ---------- */
const DATA = __DATA_PLACEHOLDER__;

const fields = DATA.fields;
const trajectories = DATA.trajectories;
const wildcardEvents = DATA.wildcards;

/* ---------- COLOR PALETTE ---------- */
const PALETTE = [
  '#58a6ff', '#f47067', '#57ab5a', '#d2a8ff', '#e3b341',
  '#f78166', '#a5d6ff', '#7ee787', '#d8b4fe', '#ffd33d',
  '#ff9bce', '#79c0ff', '#56d364', '#bc8cff', '#e6edf3',
];

function buildColorMap() {
  const outcomes = [...new Set(trajectories.map(t => t.outcome))];
  const allSame = outcomes.length <= 1;
  const map = {};
  if (allSame) {
    trajectories.forEach((t, i) => {
      map[t.id] = PALETTE[i % PALETTE.length];
    });
  } else {
    outcomes.forEach((o, i) => {
      map[o] = PALETTE[i % PALETTE.length];
    });
  }
  return { map, byOutcome: !allSame };
}

const colorInfo = buildColorMap();

function trajColor(traj) {
  if (colorInfo.byOutcome) return colorInfo.map[traj.outcome] || '#8b949e';
  return colorInfo.map[traj.id] || '#8b949e';
}

let focusedKey = null;

function isTrajectoryFocused(traj) {
  if (focusedKey === null) return true;
  if (colorInfo.byOutcome) return traj.outcome === focusedKey;
  return String(traj.id) === String(focusedKey);
}

/* ---------- LEGEND ---------- */
function buildLegend() {
  const el = document.getElementById('legend');
  let html = '<h3>Trajectories (click to focus)</h3>';
  if (colorInfo.byOutcome) {
    for (const [name, color] of Object.entries(colorInfo.map)) {
      const dim = focusedKey !== null && focusedKey !== name ? ' dimmed' : '';
      html += `<div class="legend-item${dim}" data-focus="${name}"><span class="legend-swatch" style="background:${color}"></span>${name.replaceAll('_', ' ')}</div>`;
    }
  } else {
    trajectories.forEach(t => {
      const c = trajColor(t);
      const dim = focusedKey !== null && String(focusedKey) !== String(t.id) ? ' dimmed' : '';
      html += `<div class="legend-item${dim}" data-focus="${t.id}"><span class="legend-swatch" style="background:${c}"></span>T${t.id} (${t.outcome.replaceAll('_', ' ')})</div>`;
    });
  }
  el.innerHTML = html;
  el.querySelectorAll('.legend-item').forEach(item => {
    item.addEventListener('click', () => {
      const key = item.dataset.focus;
      focusedKey = focusedKey === key ? null : key;
      buildLegend();
      updateScene();
    });
  });
}
buildLegend();

/* ---------- SCENE SETUP ---------- */
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x080a0f);
scene.fog = new THREE.FogExp2(0x080a0f, 0.013);

const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.1, 1000);
camera.position.set(14, 11, 14);

const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
document.body.appendChild(renderer.domElement);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.autoRotate = false;
controls.autoRotateSpeed = 0.7;
controls.minDistance = 2;
controls.maxDistance = 100;

document.getElementById('cam-iso').addEventListener('click', () => {
  camera.position.set(14, 11, 14);
  controls.target.set(0, 0, 0);
});
document.getElementById('cam-top').addEventListener('click', () => {
  camera.position.set(0.01, 24, 0.01);
  controls.target.set(0, 0, 0);
});
document.getElementById('cam-front').addEventListener('click', () => {
  camera.position.set(0, 2, 24);
  controls.target.set(0, 0, 0);
});
document.getElementById('cam-orbit').addEventListener('click', (e) => {
  controls.autoRotate = !controls.autoRotate;
  e.target.classList.toggle('active', controls.autoRotate);
});

/* Lighting */
scene.add(new THREE.AmbientLight(0x607090, 1.8));
const dl = new THREE.DirectionalLight(0xfff4dc, 1.3);
dl.position.set(12, 18, 12);
scene.add(dl);
const rim = new THREE.DirectionalLight(0x38bdf8, 0.5);
rim.position.set(-12, -8, -10);
scene.add(rim);

/* Grid */
const grid = new THREE.GridHelper(22, 22, 0x263143, 0x161c28);
grid.position.y = -10.2;
scene.add(grid);

/* ---------- AXIS LABELS (sprites) ---------- */
function makeTextSprite(text, color) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  canvas.width = 128;
  canvas.height = 48;
  ctx.fillStyle = color;
  ctx.font = 'bold 28px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, 64, 24);
  const tex = new THREE.CanvasTexture(canvas);
  const mat = new THREE.SpriteMaterial({ map: tex, depthTest: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(2, 0.75, 1);
  return sprite;
}

const axisLabelX = makeTextSprite('X', '#f47067');
const axisLabelY = makeTextSprite('Y', '#57ab5a');
const axisLabelZ = makeTextSprite('Z', '#6cb6ff');
scene.add(axisLabelX, axisLabelY, axisLabelZ);

/* ---------- AXIS SELECT POPULATION ---------- */
const selX = document.getElementById('sel-x');
const selY = document.getElementById('sel-y');
const selZ = document.getElementById('sel-z');

fields.forEach((f, i) => {
  [selX, selY, selZ].forEach((sel, si) => {
    const opt = document.createElement('option');
    opt.value = f;
    opt.textContent = f;
    if (i === Math.min(si, fields.length - 1)) opt.selected = true;
    sel.appendChild(opt);
  });
});

// Set smarter defaults: pick first three distinct fields
if (fields.length >= 3) {
  selX.value = fields[0];
  selY.value = fields[1];
  selZ.value = fields[2];
} else if (fields.length === 2) {
  selX.value = fields[0];
  selY.value = fields[1];
  selZ.value = fields[0];
} else if (fields.length === 1) {
  selX.value = fields[0];
  selY.value = fields[0];
  selZ.value = fields[0];
}

/* ---------- TIME SLIDER ---------- */
const timeSlider = document.getElementById('time-slider');
const stepDisplay = document.getElementById('step-display');
const playBtn = document.getElementById('play-btn');

const maxStep = Math.max(0, ...trajectories.flatMap(t => t.steps.map(s => s.step)));
timeSlider.max = maxStep;
timeSlider.value = maxStep;

let playing = false;
let playInterval = null;

playBtn.addEventListener('click', () => {
  playing = !playing;
  playBtn.textContent = playing ? '⏸' : '▶';
  if (playing) {
    if (parseInt(timeSlider.value) >= maxStep) timeSlider.value = 0;
    playInterval = setInterval(() => {
      let v = parseInt(timeSlider.value) + 1;
      if (v > maxStep) { v = maxStep; playing = false; playBtn.textContent = '▶'; clearInterval(playInterval); }
      timeSlider.value = v;
      updateScene();
    }, 200);
  } else {
    clearInterval(playInterval);
  }
});

/* ---------- TRAJECTORY MESHES ---------- */
const trajGroup = new THREE.Group();
scene.add(trajGroup);

// We store line objects and point objects per trajectory
let lineObjects = [];
let headObjects = [];
let wildcardMarkers = [];
let wildcardRings = [];
let pointCloud = null;  // for raycasting hover
let pointData = [];     // metadata per point

function disposeGroup(group) {
  while (group.children.length) {
    const child = group.children[0];
    group.remove(child);
    if (child.geometry) child.geometry.dispose();
    if (child.material) {
      if (Array.isArray(child.material)) child.material.forEach(m => m.dispose());
      else child.material.dispose();
    }
  }
}

function getFieldValue(stepValues, field) {
  return stepValues[field] !== undefined ? stepValues[field] : 0;
}

function computeExtents() {
  const fx = selX.value, fy = selY.value, fz = selZ.value;
  let minV = [Infinity, Infinity, Infinity];
  let maxV = [-Infinity, -Infinity, -Infinity];

  for (const t of trajectories) {
    for (const s of t.steps) {
      const vals = [getFieldValue(s.values, fx), getFieldValue(s.values, fy), getFieldValue(s.values, fz)];
      for (let i = 0; i < 3; i++) {
        if (vals[i] < minV[i]) minV[i] = vals[i];
        if (vals[i] > maxV[i]) maxV[i] = vals[i];
      }
    }
  }

  const ranges = maxV.map((mx, i) => mx - minV[i] || 1);
  const scale = 10;
  return { minV, ranges, scale };
}

function mapPosition(values, ext) {
  const fx = selX.value, fy = selY.value, fz = selZ.value;
  const x = ((getFieldValue(values, fx) - ext.minV[0]) / ext.ranges[0] - 0.5) * ext.scale * 2;
  const y = ((getFieldValue(values, fy) - ext.minV[1]) / ext.ranges[1] - 0.5) * ext.scale * 2;
  const z = ((getFieldValue(values, fz) - ext.minV[2]) / ext.ranges[2] - 0.5) * ext.scale * 2;
  return new THREE.Vector3(x, y, z);
}

function rebuildScene() {
  // Clear and dispose GPU buffers cleanly
  disposeGroup(trajGroup);
  lineObjects = [];
  headObjects = [];
  wildcardMarkers = [];
  wildcardRings = [];
  pointData = [];

  const currentStep = parseInt(timeSlider.value);
  const ext = computeExtents();

  // Axis labels
  axisLabelX.position.set(ext.scale + 1.5, 0, 0);
  axisLabelY.position.set(0, ext.scale + 1.5, 0);
  axisLabelZ.position.set(0, 0, ext.scale + 1.5);

  // Axis lines
  const axMat = [
    new THREE.LineBasicMaterial({ color: 0xf47067, transparent: true, opacity: 0.4 }),
    new THREE.LineBasicMaterial({ color: 0x57ab5a, transparent: true, opacity: 0.4 }),
    new THREE.LineBasicMaterial({ color: 0x6cb6ff, transparent: true, opacity: 0.4 }),
  ];
  const axDirs = [
    [new THREE.Vector3(-ext.scale - 0.5, 0, 0), new THREE.Vector3(ext.scale + 0.5, 0, 0)],
    [new THREE.Vector3(0, -ext.scale - 0.5, 0), new THREE.Vector3(0, ext.scale + 0.5, 0)],
    [new THREE.Vector3(0, 0, -ext.scale - 0.5), new THREE.Vector3(0, 0, ext.scale + 0.5)],
  ];
  for (let i = 0; i < 3; i++) {
    const g = new THREE.BufferGeometry().setFromPoints(axDirs[i]);
    trajGroup.add(new THREE.Line(g, axMat[i]));
  }

  const allPointPositions = [];
  const allPointColors = [];
  let hudSnippet = null;

  for (const traj of trajectories) {
    const focused = isTrajectoryFocused(traj);
    const color = new THREE.Color(trajColor(traj));
    const visibleSteps = traj.steps.filter(s => s.step <= currentStep);
    if (visibleSteps.length === 0) continue;

    const latestStep = visibleSteps[visibleSteps.length - 1];
    if (focused && !hudSnippet && latestStep.narrative) {
      hudSnippet = {
        title: `T${traj.id} · Step ${latestStep.step} (${traj.outcome.replaceAll('_', ' ')})`,
        text: latestStep.narrative,
      };
    }

    // Smooth ribbon tube (lightweight radialSegments=5 for CPU/integrated GPUs)
    const positions = visibleSteps.map(s => mapPosition(s.values, ext));
    const uniquePts = positions.filter((p, idx) => idx === 0 || p.distanceToSquared(positions[idx - 1]) > 1e-6);
    if (uniquePts.length >= 2) {
      const curve = new THREE.CatmullRomCurve3(uniquePts);
      const tubularSegments = Math.min(uniquePts.length * 4, 160);
      const radius = focused ? 0.065 : 0.025;
      const tubeGeo = new THREE.TubeGeometry(curve, tubularSegments, radius, 5, false);
      const tubeMat = new THREE.MeshStandardMaterial({
        color,
        emissive: color,
        emissiveIntensity: focused ? 0.35 : 0.1,
        transparent: true,
        opacity: focused ? 0.88 : 0.16,
        roughness: 0.4,
      });
      const tube = new THREE.Mesh(tubeGeo, tubeMat);
      trajGroup.add(tube);
      lineObjects.push(tube);
    }

    // Head sphere + halo at latest visible step
    const headPos = positions[positions.length - 1];
    const headGeo = new THREE.SphereGeometry(focused ? 0.18 : 0.09, 12, 12);
    const headMat = new THREE.MeshStandardMaterial({
      color,
      emissive: color,
      emissiveIntensity: focused ? 0.85 : 0.25,
      transparent: true,
      opacity: focused ? 0.98 : 0.25,
    });
    const headMesh = new THREE.Mesh(headGeo, headMat);
    headMesh.position.copy(headPos);
    trajGroup.add(headMesh);
    headObjects.push(headMesh);

    // Points for hover detection
    if (focused) {
      for (const s of visibleSteps) {
        const p = mapPosition(s.values, ext);
        allPointPositions.push(p.x, p.y, p.z);
        allPointColors.push(color.r, color.g, color.b);
        pointData.push({
          trajectoryId: traj.id,
          outcome: traj.outcome,
          step: s.step,
          values: s.values,
        });
      }
    }
  }

  // Update Chronicle HUD
  const hud = document.getElementById('chronicle-hud');
  if (hudSnippet) {
    hud.style.display = 'block';
    document.getElementById('chronicle-title').textContent = hudSnippet.title;
    document.getElementById('chronicle-body').textContent = hudSnippet.text;
  } else {
    hud.style.display = 'none';
  }

  // Point cloud for raycasting
  if (allPointPositions.length > 0) {
    const pcGeo = new THREE.BufferGeometry();
    pcGeo.setAttribute('position', new THREE.Float32BufferAttribute(allPointPositions, 3));
    pcGeo.setAttribute('color', new THREE.Float32BufferAttribute(allPointColors, 3));
    const pcMat = new THREE.PointsMaterial({ size: 0.08, vertexColors: true, transparent: true, opacity: 0.55, sizeAttenuation: true });
    pointCloud = new THREE.Points(pcGeo, pcMat);
    trajGroup.add(pointCloud);
  } else {
    pointCloud = null;
  }

  // Wildcard markers (golden-red spheres with animated shockwave ring)
  for (const wc of wildcardEvents) {
    if (wc.step > currentStep) continue;
    const traj = trajectories.find(t => t.id === wc.trajectory);
    if (!traj || !isTrajectoryFocused(traj)) continue;
    const stepData = traj.steps.find(s => s.step === wc.step);
    if (!stepData) continue;
    const pos = mapPosition(stepData.values, ext);
    const wcGeo = new THREE.SphereGeometry(0.22, 14, 14);
    const wcMat = new THREE.MeshStandardMaterial({
      color: 0xe5b84b,
      emissive: 0xff453a,
      emissiveIntensity: 0.9,
      transparent: true,
      opacity: 0.92,
    });
    const wcMesh = new THREE.Mesh(wcGeo, wcMat);
    wcMesh.position.copy(pos);
    trajGroup.add(wcMesh);
    wcMesh.userData = { wildcardName: wc.name, step: wc.step, trajectory: wc.trajectory };
    wildcardMarkers.push(wcMesh);

    const ringGeo = new THREE.TorusGeometry(0.38, 0.025, 8, 24);
    const ringMat = new THREE.MeshBasicMaterial({ color: 0xe5b84b, transparent: true, opacity: 0.65 });
    const ringMesh = new THREE.Mesh(ringGeo, ringMat);
    ringMesh.position.copy(pos);
    ringMesh.rotation.x = Math.PI / 2;
    trajGroup.add(ringMesh);
    wildcardRings.push(ringMesh);
  }

  stepDisplay.textContent = `${currentStep} / ${maxStep}`;
}

function updateScene() {
  rebuildScene();
}

selX.addEventListener('change', updateScene);
selY.addEventListener('change', updateScene);
selZ.addEventListener('change', updateScene);
timeSlider.addEventListener('input', updateScene);

/* ---------- TOOLTIP / HOVER ---------- */
const tooltip = document.getElementById('tooltip');
const raycaster = new THREE.Raycaster();
raycaster.params.Points.threshold = 0.3;
const mouse = new THREE.Vector2();

renderer.domElement.addEventListener('mousemove', (e) => {
  mouse.x = (e.clientX / window.innerWidth) * 2 - 1;
  mouse.y = -(e.clientY / window.innerHeight) * 2 + 1;

  raycaster.setFromCamera(mouse, camera);

  // Check wildcard markers first
  if (wildcardMarkers.length > 0) {
    const wcHits = raycaster.intersectObjects(wildcardMarkers);
    if (wcHits.length > 0) {
      const obj = wcHits[0].object;
      const d = obj.userData;
      tooltip.style.display = 'block';
      tooltip.style.left = (e.clientX + 12) + 'px';
      tooltip.style.top = (e.clientY - 8) + 'px';
      tooltip.querySelector('.tt-title').textContent = `Wildcard: ${d.wildcardName}`;
      tooltip.querySelector('.tt-body').innerHTML =
        `<div class="tt-row">Trajectory: <span>${d.trajectory}</span></div>` +
        `<div class="tt-row">Step: <span>${d.step}</span></div>`;
      return;
    }
  }

  // Check point cloud
  if (pointCloud) {
    const hits = raycaster.intersectObject(pointCloud);
    if (hits.length > 0) {
      const idx = hits[0].index;
      if (idx !== undefined && idx < pointData.length) {
        const d = pointData[idx];
        tooltip.style.display = 'block';
        tooltip.style.left = (e.clientX + 12) + 'px';
        tooltip.style.top = (e.clientY - 8) + 'px';
        tooltip.querySelector('.tt-title').textContent = `Trajectory ${d.trajectoryId} - Step ${d.step}`;

        const fx = selX.value, fy = selY.value, fz = selZ.value;
        let body = `<div class="tt-row">Outcome: <span>${d.outcome}</span></div>`;
        body += `<div class="tt-row">${fx}: <span>${(d.values[fx] ?? 0).toFixed(4)}</span></div>`;
        body += `<div class="tt-row">${fy}: <span>${(d.values[fy] ?? 0).toFixed(4)}</span></div>`;
        body += `<div class="tt-row">${fz}: <span>${(d.values[fz] ?? 0).toFixed(4)}</span></div>`;
        tooltip.querySelector('.tt-body').innerHTML = body;
        return;
      }
    }
  }

  tooltip.style.display = 'none';
});

/* ---------- RESIZE ---------- */
window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

/* ---------- KEYBOARD SHORTCUTS ---------- */
document.addEventListener('keydown', (e) => {
  if (e.target && (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT')) return;
  if (e.key === ' ') {
    e.preventDefault();
    playBtn.click();
  } else if (e.key === 'o' || e.key === 'O') {
    document.getElementById('cam-orbit').click();
  } else if (e.key === 'ArrowLeft') {
    timeSlider.value = Math.max(0, parseInt(timeSlider.value) - 1);
    updateScene();
  } else if (e.key === 'ArrowRight') {
    timeSlider.value = Math.min(maxStep, parseInt(timeSlider.value) + 1);
    updateScene();
  }
});

/* ---------- ANIMATE ---------- */
const clock = new THREE.Clock();
function animate() {
  requestAnimationFrame(animate);
  const t = clock.getElapsedTime();
  for (let i = 0; i < wildcardRings.length; i++) {
    const s = 1.0 + 0.25 * Math.sin(t * 2.5 + i);
    wildcardRings[i].scale.set(s, s, s);
    wildcardRings[i].rotation.z = t * 0.6;
  }
  controls.update();
  renderer.render(scene, camera);
}

rebuildScene();
animate();
</script>
</body>
</html>"""


def generate_explorer(run_dir: Path, output_path: Path | None = None) -> Path:
    """Generate interactive 3D explorer HTML. Returns path to output file."""
    run_dir = Path(run_dir)

    data = extract_state_vectors(run_dir)

    if not data["trajectories"]:
        raise ValueError(f"No trajectories found in {run_dir}")

    # Inject data into the HTML template
    data_json = json.dumps(data, indent=None, default=str)
    html = _HTML_TEMPLATE.replace("__DATA_PLACEHOLDER__", data_json)

    if output_path is None:
        output_path = run_dir / "explorer.html"

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w") as f:
        f.write(html)

    return output_path
