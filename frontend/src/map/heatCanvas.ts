import { HEAT_LUT, heatLutIndex } from "../risk";
import type { HeatLayer, HeatmapResponse } from "../types";

/**
 * Draws one forecast frame of the corridor grid onto a canvas that MapLibre
 * shows as a canvas source.
 *
 * Every hour 0..48 is already in memory, so a frame is just: blend the two
 * neighbouring hours for each cell, write cols x rows pixels, and let the
 * browser's bilinear scaling smooth them onto a larger canvas. That is a
 * few hundred array reads per frame, cheap enough for every slider event.
 */
export class HeatCanvas {
  readonly canvas: HTMLCanvasElement;
  private small: HTMLCanvasElement;
  private smallCtx: CanvasRenderingContext2D;
  private ctx: CanvasRenderingContext2D;
  private image: ImageData | null = null;
  private grid: HeatmapResponse | null = null;
  private layer: HeatLayer = "risk";
  private hour = 0;

  constructor() {
    this.canvas = document.createElement("canvas");
    this.small = document.createElement("canvas");
    this.ctx = this.canvas.getContext("2d")!;
    this.smallCtx = this.small.getContext("2d")!;
  }

  setGrid(grid: HeatmapResponse) {
    this.grid = grid;
    this.small.width = grid.cols;
    this.small.height = grid.rows;
    // Upscale so each cell spans ~32 px; plenty for smooth bilinear blending.
    const scale = Math.max(8, Math.floor(640 / Math.max(grid.cols, grid.rows)));
    this.canvas.width = grid.cols * scale;
    this.canvas.height = grid.rows * scale;
    this.image = this.smallCtx.createImageData(grid.cols, grid.rows);
    this.draw();
  }

  setLayer(layer: HeatLayer) {
    this.layer = layer;
    this.draw();
  }

  setHour(hour: number) {
    this.hour = hour;
    this.draw();
  }

  /** Interpolated raw readings at a cell for the current hour (for hover). */
  valuesAt(col: number, row: number) {
    const g = this.grid;
    if (!g) return null;
    const k = row * g.cols + col;
    const { i0, i1, f } = this.frames();
    const lerp = (a: number[][]) => a[i0][k] * (1 - f) + a[i1][k] * f;
    return {
      wind: lerp(g.values.wind_mph),
      rain: lerp(g.values.rain_in_hr),
      snow: lerp(g.values.snow_in_hr),
      index: lerp(g.layers[this.layer]),
    };
  }

  private frames() {
    const last = (this.grid?.hours ?? 0);
    const h = Math.min(Math.max(this.hour, 0), last);
    const i0 = Math.floor(h);
    const i1 = Math.min(i0 + 1, last);
    return { i0, i1, f: h - i0 };
  }

  private draw() {
    const g = this.grid;
    const img = this.image;
    if (!g || !img) return;
    const frames = g.layers[this.layer];
    const { i0, i1, f } = this.frames();
    const a = frames[i0];
    const b = frames[i1];
    const px = img.data;
    for (let k = 0; k < a.length; k++) {
      const li = heatLutIndex(a[k] + (b[k] - a[k]) * f);
      const o = k * 4;
      px[o] = HEAT_LUT[li];
      px[o + 1] = HEAT_LUT[li + 1];
      px[o + 2] = HEAT_LUT[li + 2];
      px[o + 3] = HEAT_LUT[li + 3];
    }
    this.smallCtx.putImageData(img, 0, 0);
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.imageSmoothingQuality = "high";
    this.ctx.drawImage(this.small, 0, 0, this.canvas.width, this.canvas.height);
  }
}
