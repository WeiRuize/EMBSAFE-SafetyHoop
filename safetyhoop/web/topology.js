import {
  Box3,
  CanvasTexture,
  DirectionalLight,
  Group,
  HemisphereLight,
  Mesh,
  MeshBasicMaterial,
  OrthographicCamera,
  PlaneGeometry,
  Scene,
  Vector3,
  WebGLRenderer,
} from "./vendor/three.module.js";
import { GLTFLoader } from "./vendor/gltf-loader.js";

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

// Both live traces terminate at the same stations as the visible status labels.
function mountSignals(panel, stage) {
  const canvas = document.createElement("canvas");
  canvas.className = "line-field";
  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};
  stage.prepend(canvas);
  let timer;
  function draw() {
    clearTimeout(timer);
    if (document.hidden) return;
    const w = stage.clientWidth,
      h = stage.clientHeight,
      dpr = Math.min(devicePixelRatio, 2);
    if (!w || !h) return;
    if (
      canvas.width !== Math.round(w * dpr) ||
      canvas.height !== Math.round(h * dpr)
    ) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const { camera, control, robot } = panel.dataset;
    const modes = [
      camera === "live" && control !== "idle" ? "live" : "idle",
      robot,
    ];
    const stationWidth = stage.querySelector(".station").offsetWidth;
    const terminals = [w * 0.14, w * 0.43, w * 0.79];
    let moving = false;
    modes.forEach((mode, i) => {
      const live = mode === "live" || mode === "pending";
      moving ||= live;
      const color =
        mode === "pending"
          ? "#f4bf79"
          : mode === "alarm"
            ? "#fda4af"
            : "#70d0ff";
      const x0 = terminals[i] + stationWidth / 2 + 7;
      const x1 =
        terminals[i + 1] -
        (i === 0 ? stationWidth / 2 + 7 : Math.min(w * 0.115, h * 0.63));
      const length = Math.max(1, x1 - x0),
        y = h * 0.5;
      const phase = reducedMotion.matches
        ? 0.56
        : (performance.now() / 2350 + i * 0.34) % 1;
      for (let rail = -1; rail <= 1; rail++) {
        ctx.beginPath();
        ctx.moveTo(x0, y + rail * 3);
        ctx.bezierCurveTo(
          x0 + length * 0.28,
          y + rail * 3,
          x0 + length * 0.3,
          y + rail * 11,
          x0 + length * 0.47,
          y + rail * 11,
        );
        ctx.bezierCurveTo(
          x0 + length * 0.76,
          y + rail * 11,
          x1 - length * 0.11,
          y + rail * 3,
          x1,
          y + rail * 3,
        );
        ctx.strokeStyle = rail === 0 ? "#52718d" : "#344e67";
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      if (!live) return;
      const n = Math.max(5, Math.floor(length / 5));
      for (let k = 0; k <= n; k++) {
        const t = k / n,
          strength = Math.exp(-((t - phase) ** 2) / 0.01);
        const bw = 1 + Math.min(3, Math.floor(4 * strength));
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.13 + 0.87 * strength;
        ctx.fillRect(
          x0 + t * length - bw / 2,
          y - 1 - strength * 3,
          bw,
          2 + strength * 6,
        );
      }
      ctx.globalAlpha = 1;
      const px = x0 + phase * length,
        glow = ctx.createRadialGradient(px, y, 0, px, y, 12);
      glow.addColorStop(0, "#caefffd0");
      glow.addColorStop(1, "#38bdf800");
      ctx.fillStyle = glow;
      ctx.fillRect(px - 12, y - 12, 24, 24);
    });
    if (moving && !reducedMotion.matches) timer = setTimeout(draw, 40);
  }
  const size = new ResizeObserver(draw),
    state = new MutationObserver(draw);
  size.observe(stage);
  state.observe(panel, {
    attributeFilter: ["data-camera", "data-control", "data-robot"],
  });
  document.addEventListener("visibilitychange", draw);
  reducedMotion.addEventListener("change", draw);
  draw();
  return () => {
    clearTimeout(timer);
    size.disconnect();
    state.disconnect();
    canvas.remove();
    document.removeEventListener("visibilitychange", draw);
    reducedMotion.removeEventListener("change", draw);
  };
}

function disposeMesh(root) {
  root?.traverse((obj) => {
    obj.geometry?.dispose();
    if (obj.material) for (const mat of [].concat(obj.material)) mat.dispose();
  });
}

function mountModel(panel) {
  const host = panel.querySelector(".model-stage");
  let renderer;
  try {
    renderer = new WebGLRenderer({
      alpha: true,
      antialias: true,
      powerPreference: "low-power",
    });
  } catch {
    return () => {};
  }
  host.append(renderer.domElement);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const scene = new Scene(),
    camera = new OrthographicCamera(-1, 1, 1, -1, 0.01, 30);
  const display = new Group();
  scene.add(display);
  scene.add(new HemisphereLight(0xf4f9ff, 0x7f93b1, 1.85));
  for (const [color, power, position] of [
    [0xfff5e7, 2.6, [3, 5, 4]],
    [0x8bdcff, 2.3, [-4, 2, -2]],
  ]) {
    const light = new DirectionalLight(color, power);
    light.position.set(...position);
    scene.add(light);
  }
  const shadow = document.createElement("canvas");
  shadow.width = shadow.height = 96;
  const ctx = shadow.getContext("2d");
  const shade = ctx.createRadialGradient(48, 48, 0, 48, 48, 48);
  shade.addColorStop(0, "rgba(1,9,23,.85)");
  shade.addColorStop(0.58, "rgba(6,21,39,.40)");
  shade.addColorStop(1, "transparent");
  ctx.fillStyle = shade;
  ctx.fillRect(0, 0, 96, 96);
  const texture = new CanvasTexture(shadow);
  const floor = new Mesh(
    new PlaneGeometry(1, 1),
    new MeshBasicMaterial({
      map: texture,
      transparent: true,
      depthWrite: false,
    }),
  );
  floor.rotation.x = -Math.PI / 2;
  scene.add(floor);
  const loader = new GLTFLoader();
  let current,
    request,
    raf,
    entered = 0,
    stopped = false;
  let width = 1,
    height = 1;
  function draw(now = performance.now()) {
    cancelAnimationFrame(raf);
    if (stopped || !current || document.hidden) return;
    const t = reducedMotion.matches ? 1 : Math.min(1, (now - entered) / 700);
    display.rotation.y = -0.22 * (1 - t) ** 3;
    renderer.render(scene, camera);
    if (t < 1) raf = requestAnimationFrame(draw);
  }
  function resize() {
    const w = host.clientWidth,
      h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    const aspect = w / h,
      span = Math.max(height, width / aspect) * 1.12;
    camera.top = span / 2;
    camera.bottom = -span / 2;
    camera.right = (span * aspect) / 2;
    camera.left = -camera.right;
    camera.updateProjectionMatrix();
    draw();
  }
  async function load() {
    request?.abort();
    const loading = (request = new AbortController());
    delete panel.dataset.loadedModel;
    delete panel.dataset.renderer;
    if (current) {
      display.remove(current);
      disposeMesh(current);
      current = null;
    }
    renderer.clear();
    const model = panel.dataset.model;
    try {
      const reply = await fetch(
        "/models/" + encodeURIComponent(model) + ".glb",
        { signal: loading.signal },
      );
      if (!reply.ok) throw Error("model");
      const parsed = await loader.parseAsync(await reply.arrayBuffer(), "");
      const robot = parsed.scene;
      if (loading.signal.aborted || stopped) {
        disposeMesh(robot);
        return;
      }
      current = robot;
      const bounds = new Box3().setFromObject(robot),
        center = bounds.getCenter(new Vector3()),
        size = bounds.getSize(new Vector3());
      const scale = 2 / Math.max(size.x, size.y, size.z);
      robot.position.copy(center).multiplyScalar(-scale);
      robot.scale.setScalar(scale);
      display.add(robot);
      floor.position.y = (-size.y * scale) / 2 - 0.012;
      floor.scale.set(
        Math.max(size.x * scale * 1.3, 0.8),
        Math.max(size.z * scale * 1.4, 0.8),
        1,
      );
      camera.position.set(
        model === "g1d" ? 4.7 : 2.6,
        1.65,
        model === "g1d" ? 2.6 : 4.7,
      );
      camera.lookAt(0, 0, 0);
      camera.updateMatrixWorld();
      // Fit the orthographic camera to the actual projected silhouette at any viewport size.
      const ext = new Box3(),
        v = new Vector3();
      robot.updateMatrixWorld(true);
      robot.traverse((o) => {
        if (o.isMesh) {
          const pos = o.geometry.attributes.position;
          for (let i = 0; i < pos.count; i++)
            ext.expandByPoint(
              v
                .fromBufferAttribute(pos, i)
                .applyMatrix4(o.matrixWorld)
                .applyMatrix4(camera.matrixWorldInverse),
            );
        }
      });
      width = ext.max.x - ext.min.x;
      height = ext.max.y - ext.min.y;
      const offset = new Vector3(
        (ext.max.x + ext.min.x) / 2,
        (ext.max.y + ext.min.y) / 2,
        0,
      ).applyQuaternion(camera.quaternion);
      camera.position.add(offset);
      camera.updateMatrixWorld();
      entered = performance.now();
      resize();
      panel.dataset.loadedModel = model;
      panel.dataset.renderer = "webgl";
    } catch {
      // The local poster depicts this same model while loading or if WebGL is unavailable.
    }
  }
  const size = new ResizeObserver(resize),
    model = new MutationObserver(load);
  size.observe(host);
  model.observe(panel, { attributeFilter: ["data-model"] });
  const redraw = () => draw();
  document.addEventListener("visibilitychange", redraw);
  reducedMotion.addEventListener("change", redraw);
  function dispose() {
    if (stopped) return;
    stopped = true;
    request?.abort();
    cancelAnimationFrame(raf);
    size.disconnect();
    model.disconnect();
    document.removeEventListener("visibilitychange", redraw);
    reducedMotion.removeEventListener("change", redraw);
    delete panel.dataset.renderer;
    delete panel.dataset.loadedModel;
    disposeMesh(scene);
    texture.dispose();
    renderer.dispose();
    renderer.domElement.remove();
  }
  renderer.domElement.addEventListener("webglcontextlost", dispose, {
    once: true,
  });
  load();
  return dispose;
}

export function mount(panel) {
  const signals = mountSignals(panel, panel.querySelector(".topology-stage"));
  const model = mountModel(panel);
  return () => {
    signals();
    model();
  };
}
