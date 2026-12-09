// Draws the app icons as PNG files in public/icons/ with Node's standard library only (no
// image packages): a white raindrop with a red exclamation mark on the app's dark blue.
//
//   cd frontend && node scripts/generate-icons.mjs
//
// The PNGs are committed; run this again only to change the design. Shapes are computed in
// unit coordinates and anti-aliased by sampling each pixel 4 x 4 times.

import { mkdirSync, writeFileSync } from "node:fs";
import { crc32, deflateSync } from "node:zlib";

const OUT_DIR = new URL("../public/icons/", import.meta.url);

const NAVY = [15, 23, 42]; // #0f172a, the theme colour (app/layout.tsx, manifest.json)
const WHITE = [255, 255, 255];
const RED = [185, 28, 28]; // #b91c1c, the "high" tier colour (lib/tier.ts)

const SAMPLES = 4;

/**
 * The raindrop: a circle with a cone on top whose sides touch it. `scale` is its height as
 * a share of the icon (centred). Returns inside tests for the drop and the "!" in it.
 */
function dropShapes(scale) {
  const height = 0.62 * scale;
  const radius = 0.24 * scale;
  const tipY = 0.5 - height / 2;
  const centreY = tipY + (height - radius);
  const distance = centreY - tipY; // tip to circle centre
  const tangentY = tipY + (distance * distance - radius * radius) / distance;
  const slope = radius / Math.sqrt(distance * distance - radius * radius);

  const drop = (x, y) => {
    const dx = x - 0.5;
    const dy = y - centreY;
    if (dx * dx + dy * dy <= radius * radius) return true;
    return y >= tipY && y <= tangentY && Math.abs(dx) <= (y - tipY) * slope;
  };

  const barHalfWidth = 0.035 * scale;
  const barTop = centreY - 0.14 * scale;
  const barBottom = centreY + 0.025 * scale;
  const dotY = centreY + 0.125 * scale;
  const dotRadius = 0.042 * scale;
  const mark = (x, y) => {
    const dx = x - 0.5;
    // A bar with rounded ends, and a dot.
    const inBar =
      Math.abs(dx) <= barHalfWidth &&
      y >= barTop &&
      y <= barBottom;
    const roundTop = dx * dx + (y - barTop) ** 2 <= barHalfWidth ** 2;
    const roundBottom = dx * dx + (y - barBottom) ** 2 <= barHalfWidth ** 2;
    const dot = dx * dx + (y - dotY) ** 2 <= dotRadius ** 2;
    return inBar || roundTop || roundBottom || dot;
  };
  return { drop, mark };
}

/** Inside a square with rounded corners (radius as a share of the side). */
function roundedSquare(cornerRadius) {
  return (x, y) => {
    const cx = Math.min(Math.max(x, cornerRadius), 1 - cornerRadius);
    const cy = Math.min(Math.max(y, cornerRadius), 1 - cornerRadius);
    return (x - cx) ** 2 + (y - cy) ** 2 <= cornerRadius ** 2;
  };
}

/**
 * Render an icon. `background`: "full" (edge to edge, for maskable and Apple icons),
 * "rounded" (transparent corners), or "none" (monochrome badge: white drop, the "!" cut out).
 */
function render(size, { background, scale }) {
  const { drop, mark } = dropShapes(scale);
  const inBackground = background === "rounded" ? roundedSquare(0.2) : () => background === "full";
  const pixels = Buffer.alloc(size * size * 4);

  for (let py = 0; py < size; py++) {
    for (let px = 0; px < size; px++) {
      // Average premultiplied colour over the samples.
      let r = 0;
      let g = 0;
      let b = 0;
      let a = 0;
      for (let sy = 0; sy < SAMPLES; sy++) {
        for (let sx = 0; sx < SAMPLES; sx++) {
          const x = (px + (sx + 0.5) / SAMPLES) / size;
          const y = (py + (sy + 0.5) / SAMPLES) / size;
          let color = null;
          if (background === "none") {
            if (drop(x, y) && !mark(x, y)) color = WHITE;
          } else {
            if (inBackground(x, y)) color = NAVY;
            if (drop(x, y)) color = mark(x, y) ? RED : WHITE;
          }
          if (color) {
            r += color[0];
            g += color[1];
            b += color[2];
            a += 1;
          }
        }
      }
      const total = SAMPLES * SAMPLES;
      const offset = (py * size + px) * 4;
      if (a > 0) {
        pixels[offset] = Math.round(r / a);
        pixels[offset + 1] = Math.round(g / a);
        pixels[offset + 2] = Math.round(b / a);
      }
      pixels[offset + 3] = Math.round((255 * a) / total);
    }
  }
  return pixels;
}

function chunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/** An 8-bit RGBA PNG. */
function png(size, rgba) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8; // bit depth
  header[9] = 6; // colour type: RGBA
  // compression, filter and interlace methods: 0
  const rows = Buffer.alloc(size * (size * 4 + 1));
  for (let y = 0; y < size; y++) {
    rows[y * (size * 4 + 1)] = 0; // filter: none
    rgba.copy(rows, y * (size * 4 + 1) + 1, y * size * 4, (y + 1) * size * 4);
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

// Maskable icons keep the drop inside the central safe circle (80% of the side).
const ICONS = [
  { file: "icon-192.png", size: 192, background: "rounded", scale: 0.95 },
  { file: "icon-512.png", size: 512, background: "rounded", scale: 0.95 },
  { file: "icon-maskable-192.png", size: 192, background: "full", scale: 0.75 },
  { file: "icon-maskable-512.png", size: 512, background: "full", scale: 0.75 },
  // iOS rounds the corners itself and shows transparency as black.
  { file: "apple-touch-icon.png", size: 180, background: "full", scale: 0.9 },
  // Android's status bar shows only the alpha channel of the notification badge.
  { file: "badge-96.png", size: 96, background: "none", scale: 1.25 },
];

mkdirSync(OUT_DIR, { recursive: true });
for (const icon of ICONS) {
  const data = png(icon.size, render(icon.size, icon));
  writeFileSync(new URL(icon.file, OUT_DIR), data);
  console.log(`public/icons/${icon.file}: ${icon.size}x${icon.size}, ${data.length} bytes`);
}
