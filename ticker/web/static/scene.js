/* Scene -> canvas.
 *
 * A direct port of ticker/render_pygame/renderer.py. Both walk the same op
 * list in 1920x1080 space and apply one scale factor, which is why the
 * browser preview is a usable proxy for what the Pi actually draws.
 *
 * The one deliberate difference: the tape's scroll offset is recomputed
 * locally every frame instead of using the server's value, so the strip stays
 * smooth between scene fetches.
 */

const DESIGN_W = 1920, DESIGN_H = 1080;

const FONTS = {
  mono: '"DejaVu Sans Mono","Cascadia Mono",Consolas,"Liberation Mono",monospace',
  sans: '"DejaVu Sans","Segoe UI",system-ui,"Liberation Sans",Arial,sans-serif',
};

export class SceneCanvas {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d", { alpha: false });
    this.scene = null;
    this.scale = 1;
    this.offX = 0;
    this.offY = 0;
    this.tapeSpeed = 90;
    this.started = performance.now();
    this._tapeCache = new Map();
    this._resize();
    window.addEventListener("resize", () => this._resize());
  }

  _resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = this.canvas.getBoundingClientRect();
    const w = Math.max(1, Math.round(rect.width * dpr));
    const h = Math.max(1, Math.round(rect.height * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
      this._tapeCache.clear();
    }
    this.scale = Math.min(w / DESIGN_W, h / DESIGN_H);
    this.offX = (w - DESIGN_W * this.scale) / 2;
    this.offY = (h - DESIGN_H * this.scale) / 2;
  }

  setScene(scene) {
    this.scene = scene;
    if (scene && scene.meta && scene.meta.tape_speed) {
      this.tapeSpeed = scene.meta.tape_speed;
    }
  }

  sx(v) { return this.offX + v * this.scale; }
  sy(v) { return this.offY + v * this.scale; }
  sl(v) { return Math.max(1, v * this.scale); }
  sf(v) { return Math.max(6, v * this.scale); }

  draw() {
    const sc = this.scene;
    if (!sc) return;
    const ctx = this.ctx;
    this._resize();

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = sc.background || "#000";
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);

    for (const op of sc.ops) {
      switch (op.op) {
        case "rect":   this._rect(op); break;
        case "line":   this._line(op); break;
        case "text":   this._text(op); break;
        case "path":   this._path(op); break;
        case "dot":    this._dot(op); break;
        case "tape":   this._tape(op); break;
        case "clip":   this._clip(op); break;
        case "unclip": this._unclip(); break;
      }
    }
    ctx.restore?.();
    this._clipDepth = 0;
  }

  // ---- primitives --------------------------------------------------------

  _roundRect(x, y, w, h, r) {
    const ctx = this.ctx;
    ctx.beginPath();
    if (r > 0 && ctx.roundRect) ctx.roundRect(x, y, w, h, r);
    else ctx.rect(x, y, w, h);
  }

  _rect(op) {
    const ctx = this.ctx;
    const x = this.sx(op.x), y = this.sy(op.y);
    const w = this.sl(op.w), h = this.sl(op.h);
    const r = (op.radius || 0) * this.scale;
    if (op.fill) {
      this._roundRect(x, y, w, h, r);
      ctx.fillStyle = op.fill;
      ctx.fill();
    }
    if (op.stroke) {
      const sw = this.sl(op.sw || 1);
      // Canvas strokes straddle the path; pygame draws inside. Inset by half
      // a stroke so borders land on the same pixels in both renderers.
      this._roundRect(x + sw / 2, y + sw / 2, Math.max(0, w - sw), Math.max(0, h - sw), Math.max(0, r - sw / 2));
      ctx.strokeStyle = op.stroke;
      ctx.lineWidth = sw;
      ctx.stroke();
    }
  }

  _line(op) {
    const ctx = this.ctx;
    ctx.beginPath();
    ctx.moveTo(this.sx(op.x1), this.sy(op.y1));
    ctx.lineTo(this.sx(op.x2), this.sy(op.y2));
    ctx.strokeStyle = op.stroke;
    ctx.lineWidth = this.sl(op.sw || 1);
    ctx.stroke();
  }

  _dot(op) {
    const ctx = this.ctx;
    ctx.beginPath();
    ctx.arc(this.sx(op.x), this.sy(op.y), Math.max(1, this.sl(op.r)), 0, Math.PI * 2);
    ctx.fillStyle = op.fill;
    ctx.fill();
  }

  _font(op, px) {
    const family = FONTS[op.font || "mono"];
    return `${op.bold ? "700" : "400"} ${px}px ${family}`;
  }

  _text(op) {
    const ctx = this.ctx;
    const px = this.sf(op.size);
    ctx.font = this._font(op, px);
    ctx.letterSpacing = op.spacing ? `${op.spacing * px}px` : "0px";
    ctx.fillStyle = op.fill;
    ctx.globalAlpha = op.alpha != null ? op.alpha / 255 : 1;

    const m = ctx.measureText(op.t);
    // pygame blits a tightly-cropped glyph surface, so y is the top of the
    // ink, not the top of the em box. Match that by drawing on the alphabetic
    // baseline offset by the measured ascent.
    const ascent = m.actualBoundingBoxAscent || px * 0.75;
    const descent = m.actualBoundingBoxDescent || px * 0.25;
    const height = ascent + descent;
    const width = m.width;

    let x = this.sx(op.x);
    if (op.align === "center") x -= width / 2;
    else if (op.align === "right") x -= width;

    let top = this.sy(op.y);
    if (op.valign === "middle") top -= height / 2;
    else if (op.valign === "bottom") top -= height;

    ctx.textBaseline = "alphabetic";
    ctx.textAlign = "left";
    ctx.fillText(op.t, x, top + ascent);
    ctx.globalAlpha = 1;
    ctx.letterSpacing = "0px";
  }

  _path(op) {
    const ctx = this.ctx;
    const pts = op.pts;
    if (!pts || pts.length < 2) return;

    if (op.fill && op.fill_to_y != null) {
      const base = this.sy(op.fill_to_y);
      ctx.beginPath();
      ctx.moveTo(this.sx(pts[0][0]), this.sy(pts[0][1]));
      for (let i = 1; i < pts.length; i++) ctx.lineTo(this.sx(pts[i][0]), this.sy(pts[i][1]));
      ctx.lineTo(this.sx(pts[pts.length - 1][0]), base);
      ctx.lineTo(this.sx(pts[0][0]), base);
      ctx.closePath();
      ctx.globalAlpha = (op.fill_alpha != null ? op.fill_alpha : 60) / 255;
      ctx.fillStyle = op.fill;
      ctx.fill();
      ctx.globalAlpha = 1;
    }

    if (op.stroke) {
      ctx.beginPath();
      ctx.moveTo(this.sx(pts[0][0]), this.sy(pts[0][1]));
      for (let i = 1; i < pts.length; i++) ctx.lineTo(this.sx(pts[i][0]), this.sy(pts[i][1]));
      ctx.strokeStyle = op.stroke;
      ctx.lineWidth = this.sl(op.sw || 2);
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.stroke();
    }
  }

  _clip(op) {
    const ctx = this.ctx;
    ctx.save();
    ctx.beginPath();
    ctx.rect(this.sx(op.x), this.sy(op.y), this.sl(op.w), this.sl(op.h));
    ctx.clip();
    this._clipDepth = (this._clipDepth || 0) + 1;
  }

  _unclip() {
    if (this._clipDepth > 0) {
      this.ctx.restore();
      this._clipDepth--;
    }
  }

  // ---- tape --------------------------------------------------------------

  _tapeMetrics(op) {
    const key = JSON.stringify([
      op.items.map(i => [i.label, i.value, i.move, i.color]),
      op.size, op.font, op.bold, op.gap, op.label_gap, Math.round(this.scale * 1000),
    ]);
    let hit = this._tapeCache.get(key);
    if (hit) return hit;

    const ctx = this.ctx;
    const px = this.sf(op.size);
    ctx.font = this._font(op, px);
    const gap = this.sl(op.gap || 58);
    const labelGap = this.sl(op.label_gap || 12);

    const parts = op.items.map(it => {
      const lw = ctx.measureText(String(it.label || "")).width;
      const vw = ctx.measureText(String(it.value || "")).width;
      const mw = it.move ? ctx.measureText(String(it.move)).width : 0;
      const w = lw + labelGap + vw + (it.move ? labelGap + mw : 0);
      return { it, lw, vw, w };
    });
    const unit = parts.reduce((a, p) => a + p.w + gap, 0);
    hit = { parts, unit, gap, labelGap, px };
    if (this._tapeCache.size > 8) this._tapeCache.clear();
    this._tapeCache.set(key, hit);
    return hit;
  }

  _tape(op) {
    const ctx = this.ctx;
    const x = this.sx(op.x), y = this.sy(op.y);
    const w = this.sl(op.w), h = this.sl(op.h);
    if (op.bg) { ctx.fillStyle = op.bg; ctx.fillRect(x, y, w, h); }
    if (!op.items || !op.items.length) return;

    const { parts, unit, gap, labelGap, px } = this._tapeMetrics(op);
    if (unit <= 0) return;

    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, w, h);
    ctx.clip();

    // Local clock, so the strip scrolls smoothly regardless of fetch cadence.
    const elapsed = (performance.now() - this.started) / 1000;
    const offset = ((elapsed * this.tapeSpeed * this.scale) % unit + unit) % unit;

    ctx.font = this._font(op, px);
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    const cy = y + h / 2;

    let cursor = x - offset;
    while (cursor < x + w) {
      for (const p of parts) {
        if (cursor + p.w > x && cursor < x + w) {
          let cx = cursor;
          ctx.fillStyle = op.label_color || "#888";
          ctx.fillText(String(p.it.label || ""), cx, cy);
          cx += p.lw + labelGap;
          ctx.fillStyle = op.value_color || "#fff";
          ctx.fillText(String(p.it.value || ""), cx, cy);
          if (p.it.move) {
            cx += p.vw + labelGap;
            ctx.fillStyle = p.it.color || "#888";
            ctx.fillText(String(p.it.move), cx, cy);
          }
        }
        cursor += p.w + gap;
      }
    }
    ctx.restore();
  }
}
