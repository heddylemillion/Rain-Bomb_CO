import { expect, type Locator, type Page } from "@playwright/test";

import th from "../messages/th.json";

export { th };

/** WCAG relative luminance of an sRGB colour given as [r, g, b] in 0-255. */
function luminance([r, g, b]: readonly number[]): number {
  const channel = (value: number) => {
    const v = value / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** WCAG contrast ratio of two sRGB colours ([r, g, b] in 0-255, or "#rrggbb"). */
export function contrastRatio(a: readonly number[] | string, b: readonly number[] | string): number {
  const rgb = (color: readonly number[] | string) =>
    typeof color === "string" ? [1, 3, 5].map((start) => parseInt(color.slice(start, start + 2), 16)) : color;
  const [light, dark] = [luminance(rgb(a)), luminance(rgb(b))].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

/**
 * Stricter than toBeVisible(), which passes for a 1 px sliver, opacity 0, text the colour of
 * its background or an element hidden under an overlay. The element must be entirely on
 * screen (scrolled there first with `scroll`), be what a finger at its centre would touch,
 * be fully opaque, and its text must contrast at least 4.5:1 (WCAG AA) with its background.
 */
export async function expectClearlyVisible(locator: Locator, { scroll = false } = {}) {
  await expect(locator).toBeVisible();
  if (scroll) await locator.scrollIntoViewIfNeeded();
  await expect(locator).toBeInViewport({ ratio: 1 });
  const seen = await locator.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    let opacity = 1;
    for (let node: Element | null = element; node; node = node.parentElement) {
      opacity *= Number(getComputedStyle(node).opacity);
    }
    // Any CSS colour (Tailwind 4 uses oklch) to sRGB, through a canvas.
    const context = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const rgba = (color: string) => {
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = "#000";
      context.fillStyle = color;
      context.fillRect(0, 0, 1, 1);
      return [...context.getImageData(0, 0, 1, 1).data];
    };
    let background = [255, 255, 255, 255];
    for (let node: Element | null = element; node; node = node.parentElement) {
      const color = rgba(getComputedStyle(node).backgroundColor);
      if (color[3] === 255) {
        background = color;
        break;
      }
    }
    return {
      onTop: hit !== null && (hit === element || element.contains(hit)),
      opacity,
      visibility: getComputedStyle(element).visibility,
      text: rgba(getComputedStyle(element).color).slice(0, 3),
      background: background.slice(0, 3),
    };
  });
  expect(seen.onTop, "something covers it").toBe(true);
  expect(seen.opacity).toBe(1);
  expect(seen.visibility).toBe("visible");
  expect(contrastRatio(seen.text, seen.background)).toBeGreaterThanOrEqual(4.5);
}

/**
 * Scroll an element to mid-screen, clear of sticky bars and of the dev server's badge in the
 * bottom-left corner (which grows to a "Cache disabled" pill when a test uses page.route).
 */
export async function centre(locator: Locator) {
  await locator.evaluate((element) => element.scrollIntoView({ block: "center" }));
}

/** WCAG 2.5.5 / CLAUDE.md section 10: everything a finger taps is at least 44 x 44 CSS px. */
export const MIN_TAP_PX = 44;

const PAGE_TARGETS = "main a, main button, main summary, .maplibregl-ctrl button";

/**
 * Visible links, buttons and disclosure toggles in the page content and the map controls
 * (or those `selector` matches) that are smaller than MIN_TAP_PX. The map attribution's
 * links are inline text in a sentence, which the guideline exempts.
 */
export async function smallTapTargets(page: Page, selector = PAGE_TARGETS) {
  return page
    .locator(selector)
    .evaluateAll((elements, min) =>
      elements
        .filter((element) => !element.closest(".maplibregl-ctrl-attrib-inner"))
        .map((element) => {
          const box = element.getBoundingClientRect();
          return {
            text: (element.getAttribute("aria-label") ?? element.textContent ?? "").trim().slice(0, 40),
            width: Math.round(box.width),
            height: Math.round(box.height),
            visible: box.width > 0 && box.height > 0 && getComputedStyle(element).visibility !== "hidden",
          };
        })
        .filter((target) => target.visible && (target.width < min || target.height < min)),
      MIN_TAP_PX,
    );
}

export async function expectNoSmallTapTargets(page: Page, selector?: string) {
  expect(await smallTapTargets(page, selector)).toEqual([]);
}

/** Text that still has a {placeholder} in it: a message rendered without its value. */
export const UNFILLED = /\{\w+\}/;
