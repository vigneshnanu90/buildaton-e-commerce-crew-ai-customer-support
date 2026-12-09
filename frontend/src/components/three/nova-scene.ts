import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';

export type HeroScene = { setScroll: (p: number) => void; dispose: () => void };

const BG = '#0a0920';

function starShape(r = 0.56, inner = 0.13) {
  // a four-point sparkle with curved sides, NovaShop's mark
  const s = new THREE.Shape();
  for (let i = 0; i < 4; i++) {
    const a = (i * Math.PI) / 2 + Math.PI / 2;
    const tip = new THREE.Vector2(Math.cos(a) * r, Math.sin(a) * r);
    const mid = a + Math.PI / 4;
    const ctrl = new THREE.Vector2(Math.cos(mid) * inner, Math.sin(mid) * inner);
    const next = new THREE.Vector2(Math.cos(a + Math.PI / 2) * r, Math.sin(a + Math.PI / 2) * r);
    if (i === 0) s.moveTo(tip.x, tip.y);
    s.quadraticCurveTo(ctrl.x, ctrl.y, next.x, next.y);
  }
  return s;
}

function glowTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const x = c.getContext('2d')!;
  const g = x.createRadialGradient(128, 128, 0, 128, 128, 128);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.25, 'rgba(255,255,255,.45)');
  g.addColorStop(1, 'rgba(255,255,255,0)');
  x.fillStyle = g;
  x.fillRect(0, 0, 256, 256);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** `onTooSlow` is called (once) when frames stay slow even at the lowest resolution: the caller should
 * dispose the scene and show the static background, so the chat stays responsive. */
export function mountHeroScene(canvas: HTMLCanvasElement, onTooSlow?: () => void): HeroScene {
  // Performance (this full-screen scene is the heaviest thing on the page):
  // - antialias off: the EffectComposer renders into its own buffer, so canvas MSAA only cost GPU time
  // - pixel ratio 1 for a soft, bloomed background; lowered further below if frames run slow
  // - no `transmission` on the parcel: it renders the whole scene a second time every frame
  // - at most 60 frames per second, also on 120/144 Hz screens
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, powerPreference: 'high-performance' });
  const MAX_RATIO = Math.min(devicePixelRatio, 1);
  let ratio = MAX_RATIO;
  renderer.setPixelRatio(ratio);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.9;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(BG);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  camera.position.set(0, 0.3, 12);

  const rig = new THREE.Group();
  scene.add(rig);

  // ---- the parcel ----
  const parcel = new THREE.Group();
  rig.add(parcel);
  const boxMat = new THREE.MeshPhysicalMaterial({
    color: '#7c5cff', roughness: 0.16, metalness: 0.05,
    clearcoat: 1, clearcoatRoughness: 0.08, iridescence: 0.9, iridescenceIOR: 1.35,
    emissive: '#2b1470', emissiveIntensity: 0.2,
  });
  parcel.add(new THREE.Mesh(new RoundedBoxGeometry(2, 2, 2, 8, 0.32), boxMat));
  const tapeMat = new THREE.MeshStandardMaterial({ color: '#e5dcff', emissive: '#b79cff', emissiveIntensity: 0.2, roughness: 0.35 });
  parcel.add(new THREE.Mesh(new RoundedBoxGeometry(0.34, 2.06, 2.06, 2, 0.06), tapeMat));
  const lidTape = new THREE.Mesh(new RoundedBoxGeometry(2.06, 0.06, 0.34, 2, 0.03), tapeMat);
  lidTape.position.y = 1.0;
  parcel.add(lidTape);

  const starGeo = new THREE.ExtrudeGeometry(starShape(), { depth: 0.08, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03, bevelSegments: 4 });
  starGeo.center();
  const starMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(2.2, 2.2, 2.4) });
  const star = new THREE.Mesh(starGeo, starMat);
  star.position.set(0, 0, 1.05);
  parcel.add(star);
  const starBack = star.clone();
  starBack.position.z = -1.05;
  parcel.add(starBack);

  const glowTex = glowTexture();
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color: '#7c5cff', transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false }));
  glow.scale.setScalar(8);
  glow.material.opacity = 0.4;
  glow.position.z = -1.5;
  rig.add(glow);

  // ---- orbit rings with products riding on them ----
  type Orbiter = { mesh: THREE.Mesh; r: number; a: number; speed: number; spin: THREE.Vector3 };
  const orbiters: Orbiter[] = [];
  const ringGroups: THREE.Group[] = [];
  const palette = ['#5ee7ff', '#ff6bd6', '#ffc46b', '#b79cff', '#7cffb2'];
  const shapes = [
    () => new RoundedBoxGeometry(0.42, 0.42, 0.42, 4, 0.08),
    () => new THREE.SphereGeometry(0.22, 32, 16),
    () => new THREE.TorusGeometry(0.2, 0.08, 16, 40),
    () => new THREE.OctahedronGeometry(0.26),
    () => new THREE.CapsuleGeometry(0.12, 0.28, 8, 16),
    () => new THREE.ConeGeometry(0.22, 0.42, 24),
  ];
  [
    { r: 2.75, tilt: [1.25, 0.25], count: 4, speed: 0.32 },
    { r: 3.55, tilt: [1.05, -0.45], count: 5, speed: -0.22 },
  ].forEach((cfg, ri) => {
    const g = new THREE.Group();
    g.rotation.set(cfg.tilt[0], cfg.tilt[1], 0);
    rig.add(g);
    ringGroups.push(g);
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(cfg.r, 0.01, 8, 256),
      new THREE.MeshBasicMaterial({ color: '#b79cff', transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    g.add(ring);
    for (let i = 0; i < cfg.count; i++) {
      const col = new THREE.Color(palette[(i + ri * 2) % palette.length]);
      const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.22, metalness: 0.1, emissive: col, emissiveIntensity: 0.18 });
      const mesh = new THREE.Mesh(shapes[(i + ri * 3) % shapes.length](), mat);
      g.add(mesh);
      orbiters.push({ mesh, r: cfg.r, a: (i / cfg.count) * Math.PI * 2 + ri, speed: cfg.speed, spin: new THREE.Vector3(Math.random(), Math.random(), Math.random()).multiplyScalar(1.4) });
    }
  });

  // ---- delivery route: a glowing loop with parcels in transit ----
  const routePts: THREE.Vector3[] = [];
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2;
    routePts.push(new THREE.Vector3(Math.cos(a) * 4.6, -2.1 + Math.sin(a * 2) * 0.25, Math.sin(a) * 2.4));
  }
  const route = new THREE.CatmullRomCurve3(routePts, true, 'catmullrom', 0.5);
  rig.add(new THREE.Mesh(
    new THREE.TubeGeometry(route, 400, 0.014, 8, true),
    new THREE.MeshBasicMaterial({ color: '#5ee7ff', transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending, depthWrite: false }),
  ));
  const travelers: { m: THREE.Mesh; t: number }[] = [];
  for (let i = 0; i < 6; i++) {
    const m = new THREE.Mesh(new RoundedBoxGeometry(0.14, 0.14, 0.14, 2, 0.03), new THREE.MeshBasicMaterial({ color: new THREE.Color(0.8, 2.2, 2.6) }));
    rig.add(m);
    travelers.push({ m, t: i / 6 });
  }

  // ---- stars ----
  const N = 1400, pos = new Float32Array(N * 3);
  for (let i = 0; i < N; i++) {
    const r = 5 + Math.random() * 16, th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
    pos.set([r * Math.sin(ph) * Math.cos(th), r * Math.cos(ph) * 0.7, r * Math.sin(ph) * Math.sin(th) - 6], i * 3);
  }
  const starsGeo = new THREE.BufferGeometry();
  starsGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const dust = new THREE.Points(starsGeo, new THREE.PointsMaterial({ size: 0.05, map: glowTex, color: '#d8ccff', transparent: true, opacity: 0.85, depthWrite: false, blending: THREE.AdditiveBlending }));
  scene.add(dust);

  // ---- lights (the environment does most of the work) ----
  const pink = new THREE.PointLight('#ff6bd6', 40, 30); pink.position.set(-4, 2.5, 4); scene.add(pink);
  const aqua = new THREE.PointLight('#5ee7ff', 30, 30); aqua.position.set(4.5, -1.5, 3.5); scene.add(aqua);
  const key = new THREE.DirectionalLight('#ffffff', 1.2); key.position.set(2, 4, 5); scene.add(key);

  // ---- post ----
  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  // only colours brighter than 1 (the star, the parcels in transit) bloom
  const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.6, 0.5, 1.0);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  // ---- interaction ----
  const mouse = new THREE.Vector2(), mouseS = new THREE.Vector2();
  let spinVel = 0, scroll = 0, scrollS = 0, hovered = false;
  const ray = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let pointerDirty = false;
  const onMove = (e: PointerEvent) => {
    mouse.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
    const r = canvas.getBoundingClientRect();
    pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    pointerDirty = true; // hit-tested in the next frame, not on every pointer event
  };
  const hitTest = () => {
    pointerDirty = false;
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObject(parcel, true).length > 0;
    if (hit !== hovered) { hovered = hit; canvas.style.cursor = hovered ? 'pointer' : ''; }
  };
  const onClick = () => { if (hovered) spinVel += 9; };
  addEventListener('pointermove', onMove);
  canvas.addEventListener('click', onClick);

  const resize = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setPixelRatio(ratio);
    composer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    composer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    const wide = camera.aspect > 1.15;
    // keep the whole orbit inside the frame, to the right of the copy
    const halfW = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.position.z * camera.aspect;
    const s = wide ? Math.min(1, (halfW * 0.5) / 4) : 0.62;
    rig.scale.setScalar(s);
    rig.position.x = wide ? halfW - 4.1 * s : 0;
    baseY = wide ? 0.1 : -1.9;
  };
  let baseY = 0;
  const ro = new ResizeObserver(resize);
  ro.observe(canvas);
  resize();

  let running = true;
  const io = new IntersectionObserver(([e]) => { running = e.isIntersecting; }, { threshold: 0 });
  io.observe(canvas);

  const clock = new THREE.Clock();
  let raf = 0;
  const tmp = new THREE.Vector3();
  let lastFrame = 0, slowFrames = 0, fastFrames = 0;
  const loop = (now: number) => {
    raf = requestAnimationFrame(loop);
    if (!running) { clock.getDelta(); return; }
    if (now - lastFrame < 15) return; // 60 fps cap (a 144 Hz screen would otherwise draw this 144 times a second)
    const gap = lastFrame ? now - lastFrame : 16.7;
    lastFrame = now;
    // adaptive quality: lower the resolution when frames keep running long, raise it again when there's room
    // a gap over 250 ms is a throttled or covered window (the browser paused us), not a slow frame
    if (gap > 250) { /* ignore */ } else if (gap > 28) { slowFrames++; fastFrames = 0; } else if (gap < 18) { fastFrames++; slowFrames = 0; }
    if (slowFrames > 20 && ratio > 0.6) { ratio = Math.max(0.6, ratio - 0.15); slowFrames = 0; resize(); }
    else if (slowFrames > 40 && onTooSlow) { const give = onTooSlow; onTooSlow = undefined; give(); return; } // still slow at the lowest resolution
    else if (fastFrames > 240 && ratio < MAX_RATIO) { ratio = Math.min(MAX_RATIO, ratio + 0.1); fastFrames = 0; resize(); }
    if (pointerDirty) hitTest();
    const dt = Math.min(clock.getDelta(), 0.05), t = clock.elapsedTime;
    mouseS.lerp(mouse, 1 - Math.exp(-dt * 3));
    scrollS += (scroll - scrollS) * (1 - Math.exp(-dt * 6));

    rig.rotation.y = mouseS.x * 0.35;
    rig.rotation.x = -mouseS.y * 0.18 + scrollS * 0.5;
    rig.position.y = baseY + Math.sin(t * 0.8) * 0.06 + scrollS * 2.2;

    spinVel *= Math.exp(-dt * 2.2);
    parcel.rotation.y += dt * (0.35 + spinVel);
    parcel.rotation.x = Math.sin(t * 0.6) * 0.12 + scrollS * 1.4;
    parcel.position.y = Math.sin(t * 1.1) * 0.14;
    const pop = hovered ? 1.06 : 1;
    parcel.scale.lerp(tmp.set(pop, pop, pop), 1 - Math.exp(-dt * 8));
    starMat.color.setScalar(2 + Math.sin(t * 2.4) * 0.5 + (hovered ? 0.8 : 0));
    glow.material.opacity = 0.32 + Math.sin(t * 1.3) * 0.06 + (hovered ? 0.12 : 0);

    ringGroups[0].rotation.z += dt * 0.05;
    ringGroups[1].rotation.z -= dt * 0.04;
    for (const o of orbiters) {
      o.a += dt * o.speed;
      o.mesh.position.set(Math.cos(o.a) * o.r, Math.sin(o.a) * o.r, 0);
      o.mesh.rotation.x += dt * o.spin.x;
      o.mesh.rotation.y += dt * o.spin.y;
    }
    for (const tr of travelers) {
      tr.t = (tr.t + dt * 0.045) % 1;
      route.getPointAt(tr.t, tr.m.position);
      tr.m.rotation.y += dt * 2;
    }
    dust.rotation.y += dt * 0.01;
    camera.position.z = 12 + scrollS * 3;

    composer.render();
  };
  raf = requestAnimationFrame(loop);

  return {
    setScroll: (p) => { scroll = p; },
    dispose: () => {
      cancelAnimationFrame(raf);
      removeEventListener('pointermove', onMove);
      canvas.removeEventListener('click', onClick);
      ro.disconnect();
      io.disconnect();
      composer.dispose();
      pmrem.dispose();
      renderer.dispose();
    },
  };
}
