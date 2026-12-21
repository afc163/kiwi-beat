import { ThemeProvider } from '@galacean/docs-site';
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { messages } from '../src/i18n/message-catalog';
import HomePage from '../src/pages/home/home-page';
import { gizmoOpacity, gizmoWindow, heroTracks, keyframeTracks, loopSeconds } from '../src/pages/home/hero/keyframe-tracks';

const kiwi = readFileSync(new URL('../src/assets/hero/kiwi.svg', import.meta.url), 'utf8');
const heroCss = readFileSync(new URL('../src/pages/home/hero/hero.css', import.meta.url), 'utf8');
const heroArtwork = readFileSync(new URL('../src/pages/home/hero/hero-artwork.tsx', import.meta.url), 'utf8');

beforeAll(() => {
  vi.stubGlobal('window', { matchMedia: () => ({ matches: true }) });
});

afterAll(() => {
  vi.unstubAllGlobals();
});

describe('hero keyframe tracks', () => {
  it('reads the keyframes of the tagged SMIL animations in the drawing', () => {
    expect(heroTracks.map(track => track.id)).toEqual(['kiwi.transform', 'wing.rotate', 'spark.burst']);
    for (const { id, times } of heroTracks) {
      expect(times.length, id).toBeGreaterThan(3);
      expect(times[0], id).toBe(0);
      expect(times.every((time, index) => index === 0 || time > times[index - 1]), id).toBe(true);
      expect(Math.max(...times), id).toBeLessThan(loopSeconds);
    }
  });

  it('repeats shorter animations across the loop and rejects durations that do not divide it', () => {
    const svg = (dur: string) => `<svg><animate data-track="a" dur="${dur}" values="0;1;0" keyTimes="0;.25;1"/></svg>`;

    expect(keyframeTracks(svg('2s'))).toEqual([{ id: 'a', times: [0, 0.5, 2, 2.5] }]);
    expect(keyframeTracks(svg('4000ms'))).toEqual([{ id: 'a', times: [0, 1] }]);
    expect(() => keyframeTracks(svg('3s'))).toThrow(/does not divide/u);
  });

  it('keeps every SMIL loop on the shared four-second cycle', () => {
    const durations = Array.from(kiwi.matchAll(/\sdur="([\d.]+)s"/gu), match => Number(match[1]));

    expect(durations.length).toBeGreaterThan(10);
    for (const duration of durations) {
      expect(Number.isInteger(loopSeconds / duration), `dur ${duration}s`).toBe(true);
    }
    expect(kiwi).not.toMatch(/<style|@keyframes|animation:/u);
  });
});

describe('hero gizmos', () => {
  it('stay hidden for the first hop, show for the second and fade out before the loop restarts', () => {
    expect(gizmoWindow).toEqual({ fadeIn: [1.75, 2], fadeOut: [3.6, 3.92] });
    for (const seconds of [0, 0.5, 1, 1.75, 3.92, 3.99]) {
      expect(gizmoOpacity(seconds), `${seconds}s`).toBe(0);
    }
    for (const seconds of [2, 2.5, 3, 3.6]) {
      expect(gizmoOpacity(seconds), `${seconds}s`).toBe(1);
    }
    expect(gizmoOpacity(1.875)).toBeCloseTo(0.5, 10);
    expect(gizmoOpacity(3.76)).toBeCloseTo(0.5, 10);
    // Seamless: the loop ends and starts hidden, and later loops repeat the first.
    expect(gizmoOpacity(loopSeconds)).toBe(0);
    expect(gizmoOpacity(loopSeconds + 2.5)).toBe(1);
  });

  it('are visible for about half of the loop and never jump', () => {
    const samples = Array.from({ length: 4001 }, (_, index) => gizmoOpacity(index / 1000));
    const shown = samples.filter(value => value > 0.5).length / 1000;

    expect(shown).toBeGreaterThan(1.7);
    expect(shown).toBeLessThan(2.1);
    samples.forEach((value, index) => {
      expect(Math.abs(value - samples[(index + 1) % samples.length]), `${index} ms`).toBeLessThan(0.005);
    });
  });

  it('follow the loop through a custom property, stay whole when paused and vanish when switched off', () => {
    const base = heroCss.indexOf('.artwork .kiwi-gizmo {');
    const off = heroCss.indexOf(".artwork[data-gizmos='off'] .kiwi-gizmo {");

    expect(heroCss.slice(base, heroCss.indexOf('}', base))).toContain('opacity: var(--gizmo-opacity, 1);');
    expect(off).toBeGreaterThan(base);
    expect(heroCss.slice(off, heroCss.indexOf('}', off))).toContain('opacity: 0;');
    expect(heroArtwork).toContain("setProperty('--gizmo-opacity', inMotion ? gizmoOpacity(seconds).toFixed(3) : '1')");
  });

  it('stops painting the HUD while the drawing is off screen', () => {
    expect(heroArtwork).toMatch(/new IntersectionObserver\(\(\[entry\]\) => setVisible\(entry\.isIntersecting\)\)/u);
    expect(heroArtwork).toMatch(/if \(visible\) \{\s+update\(\);/u);
    expect(heroArtwork).toContain('}, [playing, visible]);');
  });
});

describe.each(['zh-CN', 'en', 'ar'] as const)('hero timeline HUD in %s', locale => {
  it('renders the tracks, the gizmo toggle and a paused, left-to-right timeline before hydration', () => {
    const page = createElement(HomePage, { locale });
    const html = renderToStaticMarkup(createElement(ThemeProvider, { themeStorageKey: 'test', children: page }));
    const t = messages(locale);
    const artwork = html.slice(html.indexOf('class="artwork"'), html.indexOf('id="workflow"'));

    expect(artwork).toMatch(/^class="artwork" dir="ltr" data-gizmos="on" data-playing="false"/u);
    expect(artwork).toContain(`aria-label="${t.playAnimation}"`);
    expect(artwork).toContain(`aria-pressed="true" aria-label="${t.gizmos}"`);
    expect(artwork).toContain(`aria-label="${t.keyframeTracks}"`);
    expect(artwork).toContain(`aria-label="${t.seek}"`);
    for (const { id, times } of heroTracks) {
      expect(artwork).toContain(`<code>${id}</code>`);
      expect(artwork.match(new RegExp(`data-lane="${heroTracks.findIndex(track => track.id === id)}"[^>]*>((?:<i[^>]*></i>)*)`, 'u'))?.[1]
        .match(/<i /gu)).toHaveLength(times.length);
    }
  });
});
