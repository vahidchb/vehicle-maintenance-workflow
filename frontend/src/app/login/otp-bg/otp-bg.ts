// پس‌زمینه لاگین — صحنه زنده «OTP Blue Glass» از dev3.tech (ریل DggsAzGJYt8):
// WebGL با Three.js (در package.json هست؛ کارویو هم همین‌طور لودش
// می‌کند): صدها خط باریک که از نقطه محو پشت کارت به بیرون می‌روند،
// روبان‌های نورانی S-شکل با هاله آبی، یک الماس/بلور چرخان وسط، و
// هاله‌های نرم آبی. بلوم واقعی (پردازش پس‌زمینه) نیست — هاله با
// لایه‌های شفاف و ترکیب افزایشی (additive) شبیه‌سازی شده است.
// اگر WebGL لود نشد یا خطا داد، لایه CSS زیرین (خط‌های مخروطی +
// کمان‌های نورانی + الماس CSS) همان صحنه را تقریبی نشان می‌دهد.
// حالت موفقیت: سیل سبز (~۱ ثانیه) روی صحنه — هم لایه CSS و هم
// تغییر رنگ متریال‌های صحنه به سبز.
import {
  AfterViewInit,
  Component,
  ElementRef,
  Input,
  NgZone,
  OnDestroy,
  ViewChild,
} from '@angular/core';
import type * as THREE from 'three';

// تعداد خط‌های باریک شعاعی + روبان‌های نورانی + شعاعی که خط‌ها
// در آن دوباره از مرکز شروع می‌شوند (واحد صحنه)
const STREAK_COUNT = 340;
const RIBBON_COUNT = 7;
const STREAK_R_MAX = 13;

interface Streak {
  angle: number;
  r: number;
  len: number;
  speed: number;
}

interface RibbonAnim {
  group: THREE.Group;
  baseRotZ: number;
  phase: number;
}

interface GlowAnim {
  sprite: THREE.Sprite;
  baseX: number;
  baseY: number;
  phase: number;
}

@Component({
  selector: 'app-otp-bg',
  templateUrl: './otp-bg.html',
  styleUrl: './otp-bg.css',
})
export class OtpBgComponent implements AfterViewInit, OnDestroy {
  // سیل سبز موفقیت — والد (لاگین) موقع زدن دکمه true می‌کند؛ بعد از
  // ~۱ ثانیه لاگین رویداد ورود را می‌فرستد و این کامپوننت نابود می‌شود
  private _success = false;
  @Input()
  set success(v: boolean) {
    this._success = v;
    if (v) {
      this.wantSuccess = true;
      this.applySuccess();
    }
  }
  get success(): boolean {
    return this._success;
  }

  @ViewChild('gl', { static: true })
  private canvasRef!: ElementRef<HTMLCanvasElement>;

  // کانوس فقط وقتی WebGL واقعاً بالا آمد نشان داده می‌شود؛ وگرنه
  // لایه CSS زیرین دیده می‌شود
  webglOk = false;

  private three: typeof import('three') | null = null;
  private renderer: THREE.WebGLRenderer | null = null;
  private scene: THREE.Scene | null = null;
  private camera: THREE.PerspectiveCamera | null = null;
  private raf = 0;
  private destroyed = false;
  private resizeObserver: ResizeObserver | null = null;
  private t0 = 0;
  private lastNow = 0;
  private reduced = false;

  private streaks: Streak[] = [];
  private streakGeo: THREE.BufferGeometry | null = null;
  private streakPos: Float32Array | null = null;
  private streakCol: Float32Array | null = null;
  private streakMat: THREE.LineBasicMaterial | null = null;

  private ribbons: RibbonAnim[] = [];
  private ribbonCoreMats: THREE.MeshBasicMaterial[] = [];
  private ribbonHaloMats: THREE.MeshBasicMaterial[] = [];

  private diamond: THREE.Group | null = null;
  private diamondMat: THREE.MeshStandardMaterial | null = null;
  private diamondWireMat: THREE.MeshBasicMaterial | null = null;

  private glows: GlowAnim[] = [];
  private glowMats: THREE.SpriteMaterial[] = [];

  private wantSuccess = false;
  private successApplied = false;

  constructor(private ngZone: NgZone) {}

  ngAfterViewInit(): void {
    this.reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    void this.init();
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.resizeObserver?.disconnect();
    if (this.scene) {
      this.scene.traverse((obj) => {
        const mesh = obj as THREE.Mesh;
        const geo = (mesh as { geometry?: THREE.BufferGeometry }).geometry;
        geo?.dispose();
        const mat = (mesh as { material?: THREE.Material | THREE.Material[] }).material;
        if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
        else mat?.dispose();
      });
    }
    this.renderer?.dispose();
    this.renderer = null;
    this.scene = null;
    this.camera = null;
  }

  // ساخت صحنه — خطا در هر قدم یعنی سقوط به لایه CSS
  private async init(): Promise<void> {
    try {
      const THREE = await import('three');
      if (this.destroyed) return;
      this.three = THREE;

      const canvas = this.canvasRef.nativeElement;
      const renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: false,
        powerPreference: 'high-performance',
      });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      renderer.setClearColor(0x020617, 1);
      this.renderer = renderer;

      const scene = new THREE.Scene();
      this.scene = scene;
      const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 100);
      camera.position.set(0, 0, 8);
      camera.lookAt(0, 0, 0);
      this.camera = camera;

      this.buildStreaks(THREE);
      this.buildRibbons(THREE);
      this.buildDiamond(THREE);
      this.buildGlows(THREE);
      this.applySuccess();

      this.resize();
      this.resizeObserver = new ResizeObserver(() => this.resize());
      const parent = canvas.parentElement;
      if (parent) this.resizeObserver.observe(parent);

      this.webglOk = true;
      if (this.reduced) {
        // حرکت کمتر: فقط یک فریم ثابت
        renderer.render(scene, camera);
      } else {
        this.t0 = performance.now();
        this.lastNow = this.t0;
        this.ngZone.runOutsideAngular(() => {
          this.raf = requestAnimationFrame(this.loop);
        });
      }
    } catch {
      // WebGL نشد — کانوس مخفی می‌ماند و لایه CSS صحنه را می‌سازد
      this.webglOk = false;
    }
  }

  // خط‌های باریک شعاعی — LineSegments با رنگ هر رأس؛ هر خط از مرکز
  // بیرون می‌رود و موقع رسیدن به لبه دوباره از مرکز شروع می‌شود
  private buildStreaks(THREE: typeof import('three')): void {
    const pos = new Float32Array(STREAK_COUNT * 6);
    const col = new Float32Array(STREAK_COUNT * 6);
    for (let i = 0; i < STREAK_COUNT; i++) {
      this.streaks.push({
        angle: Math.random() * Math.PI * 2,
        r: 0.3 + Math.random() * 2.5,
        len: 0.35 + Math.random() * 1.3,
        speed: 0.6 + Math.random() * 1.6,
      });
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    const mat = new THREE.LineBasicMaterial({
      vertexColors: true,
      transparent: true,
      opacity: 0.6,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const lines = new THREE.LineSegments(geo, mat);
    lines.frustumCulled = false;
    this.scene!.add(lines);
    this.streakGeo = geo;
    this.streakPos = pos;
    this.streakCol = col;
    this.streakMat = mat;
  }

  // روبان‌های نورانی S-شکل — هر روبان یک لوله نازک با هسته سفید-آبی
  // و یک لوله ضخیم‌تر کم‌رنگ برای هاله (بلوم تقلبی)
  private buildRibbons(THREE: typeof import('three')): void {
    for (let k = 0; k < RIBBON_COUNT; k++) {
      const phase = (k / RIBBON_COUNT) * Math.PI * 2;
      const amp = 2.2 + Math.random() * 1.8;
      const freq = 0.35 + Math.random() * 0.25;
      const points: THREE.Vector3[] = [];
      for (let i = 0; i <= 6; i++) {
        const x = -13 + (26 * i) / 6;
        points.push(
          new THREE.Vector3(
            x,
            Math.sin(x * freq + phase) * amp + (Math.random() - 0.5) * 0.8,
            (Math.random() - 0.5) * 1.6,
          ),
        );
      }
      const curve = new THREE.CatmullRomCurve3(points);
      const group = new THREE.Group();
      const coreMat = new THREE.MeshBasicMaterial({
        color: 0xdbeafe,
        transparent: true,
        opacity: 0.95,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const haloMat = new THREE.MeshBasicMaterial({
        color: 0x3b82f6,
        transparent: true,
        opacity: 0.1,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const core = new THREE.Mesh(new THREE.TubeGeometry(curve, 96, 0.045, 6), coreMat);
      const halo = new THREE.Mesh(new THREE.TubeGeometry(curve, 96, 0.22, 6), haloMat);
      group.add(core, halo);
      group.rotation.z = (Math.random() - 0.5) * 0.5;
      this.scene!.add(group);
      this.ribbons.push({ group, baseRotZ: group.rotation.z, phase });
      this.ribbonCoreMats.push(coreMat);
      this.ribbonHaloMats.push(haloMat);
    }
  }

  // الماس/بلور وسط — هشت‌وجهی با رویه فلزی + وایرفریم آبی + دو نور
  private buildDiamond(THREE: typeof import('three')): void {
    const group = new THREE.Group();
    const mat = new THREE.MeshStandardMaterial({
      color: 0xe6eeff,
      metalness: 0.85,
      roughness: 0.18,
      flatShading: true,
      emissive: 0x1d4ed8,
      emissiveIntensity: 0.25,
    });
    const solid = new THREE.Mesh(new THREE.OctahedronGeometry(1.05, 0), mat);
    const wireMat = new THREE.MeshBasicMaterial({
      color: 0x93c5fd,
      wireframe: true,
      transparent: true,
      opacity: 0.55,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const wire = new THREE.Mesh(new THREE.OctahedronGeometry(1.08, 0), wireMat);
    group.add(solid, wire);
    group.position.set(0, 0, 0.5);
    group.rotation.set(0.5, 0.4, 0.15);
    this.scene!.add(group);
    this.diamond = group;
    this.diamondMat = mat;
    this.diamondWireMat = wireMat;

    this.scene!.add(new THREE.AmbientLight(0x93c5fd, 0.5));
    const key = new THREE.PointLight(0xffffff, 90, 25, 1.6);
    key.position.set(3, 4, 5);
    this.scene!.add(key);
    const rim = new THREE.PointLight(0x3b82f6, 60, 25, 1.6);
    rim.position.set(-4, -2, 3);
    this.scene!.add(rim);
  }

  // هاله‌های نرم آبی — اسپرایت با بافت گرادیان شعاعی (ساخته‌شده در کد)
  private buildGlows(THREE: typeof import('three')): void {
    const tex = this.makeGlowTexture(THREE);
    const defs = [
      { x: -6, y: 3, z: -1, s: 10, c: 0x1d4ed8, o: 0.3 },
      { x: 6, y: -3.5, z: -1.5, s: 9, c: 0x2563eb, o: 0.26 },
      { x: 0, y: 4.5, z: -2, s: 8, c: 0x3b82f6, o: 0.22 },
      { x: -3, y: -4.5, z: -1, s: 7, c: 0x1d4ed8, o: 0.24 },
    ];
    defs.forEach((d, i) => {
      const mat = new THREE.SpriteMaterial({
        map: tex,
        color: d.c,
        transparent: true,
        opacity: d.o,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const sprite = new THREE.Sprite(mat);
      sprite.position.set(d.x, d.y, d.z);
      sprite.scale.set(d.s, d.s, 1);
      this.scene!.add(sprite);
      this.glows.push({ sprite, baseX: d.x, baseY: d.y, phase: i * 1.7 });
      this.glowMats.push(mat);
    });
  }

  private makeGlowTexture(THREE: typeof import('three')): THREE.CanvasTexture {
    const c = document.createElement('canvas');
    c.width = 128;
    c.height = 128;
    const ctx = c.getContext('2d');
    if (ctx) {
      const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
      g.addColorStop(0, 'rgba(255,255,255,1)');
      g.addColorStop(0.35, 'rgba(255,255,255,0.45)');
      g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 128, 128);
    }
    return new THREE.CanvasTexture(c);
  }

  // حالت موفقیت — رنگ متریال‌ها سبز می‌شود؛ سیل سبز CSS روی آن
  // می‌آید و تعویض ناگهانی رنگ را می‌پوشاند
  private applySuccess(): void {
    if (this.successApplied || !this.wantSuccess || !this.three) return;
    this.successApplied = true;
    this.ribbonCoreMats.forEach((m) => m.color.set(0xa7f3d0));
    this.ribbonHaloMats.forEach((m) => m.color.set(0x10b981));
    this.diamondMat?.color.set(0xd1fae5);
    this.diamondMat?.emissive.set(0x10b981);
    this.diamondWireMat?.color.set(0x34d399);
    this.glowMats.forEach((m) => m.color.set(0x10b981));
  }

  private resize(): void {
    if (!this.renderer || !this.camera) return;
    const canvas = this.canvasRef.nativeElement;
    const parent = canvas.parentElement;
    const w = parent?.clientWidth ?? window.innerWidth;
    const h = parent?.clientHeight ?? window.innerHeight;
    if (w === 0 || h === 0) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  private loop = (): void => {
    if (this.destroyed || !this.renderer || !this.scene || !this.camera) return;
    this.raf = requestAnimationFrame(this.loop);
    const now = performance.now();
    const dt = Math.min(0.05, Math.max(0.001, (now - this.lastNow) / 1000));
    this.lastNow = now;
    const t = (now - this.t0) / 1000;
    this.update(dt, t);
    this.renderer.render(this.scene, this.camera);
  };

  private update(dt: number, t: number): void {
    // خط‌ها: به بیرون می‌روند و از مرکز شروع دوباره می‌کنند
    if (this.streakGeo && this.streakPos && this.streakCol) {
      const pos = this.streakPos;
      const col = this.streakCol;
      for (let i = 0; i < STREAK_COUNT; i++) {
        const s = this.streaks[i];
        s.r += s.speed * dt;
        if (s.r > STREAK_R_MAX) {
          s.r = 0.2 + Math.random() * 0.6;
          s.angle = Math.random() * Math.PI * 2;
        }
        const c = Math.cos(s.angle);
        const sn = Math.sin(s.angle);
        const r1 = s.r;
        const r2 = s.r + s.len;
        pos[i * 6] = c * r1;
        pos[i * 6 + 1] = sn * r1;
        pos[i * 6 + 2] = 0;
        pos[i * 6 + 3] = c * r2;
        pos[i * 6 + 4] = sn * r2;
        pos[i * 6 + 5] = 0;
        // هرچه دورتر، کم‌نورتر (سفید یک‌پنجم خط‌ها)
        const b = Math.max(0.12, 1 - s.r / (STREAK_R_MAX + 2));
        const white = i % 5 === 0;
        const cr = white ? 1 : 0.58;
        const cg = white ? 1 : 0.77;
        col[i * 6] = cr * b;
        col[i * 6 + 1] = cg * b;
        col[i * 6 + 2] = b;
        col[i * 6 + 3] = cr * b * 0.9;
        col[i * 6 + 4] = cg * b * 0.9;
        col[i * 6 + 5] = b * 0.9;
      }
      this.streakGeo.attributes['position'].needsUpdate = true;
      this.streakGeo.attributes['color'].needsUpdate = true;
    }

    // روبان‌ها: تاب آرام و چرخش خفیف
    for (const r of this.ribbons) {
      r.group.position.y = Math.sin(t * 0.1 + r.phase) * 0.3;
      r.group.rotation.z = r.baseRotZ + Math.sin(t * 0.07 + r.phase) * 0.03;
    }

    // الماس: چرخش آرام + تاب خوردن خفیف
    if (this.diamond) {
      this.diamond.rotation.y += dt * 0.22;
      this.diamond.rotation.x = 0.5 + Math.sin(t * 0.3) * 0.12;
      this.diamond.position.y = Math.sin(t * 0.5) * 0.15;
    }

    // هاله‌ها: رانش آرام
    for (const g of this.glows) {
      g.sprite.position.x = g.baseX + Math.sin(t * 0.05 + g.phase) * 0.6;
      g.sprite.position.y = g.baseY + Math.cos(t * 0.04 + g.phase) * 0.4;
    }
  }
}
