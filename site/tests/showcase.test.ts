import { ThemeProvider } from '@galacean/docs-site';
import { readdirSync, readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import siteConfig from '../site.config';
import { messages, type SiteLocale } from '../src/i18n/message-catalog';
import HomePage from '../src/pages/home/home-page';
import { dropDuration, dropKeyframes } from '../src/pages/home/motion-dsl/drop';
import {
  autoPreviewDefault, cardLayout, examples, galleryRows, narrowRows, previewMedia, showcaseDomains, showcaseFilters, stepExample,
  visibleExamples, type ExampleId, type ShowcaseFilter,
} from '../src/pages/home/showcase/examples';

beforeAll(() => {
  vi.stubGlobal('window', { matchMedia: () => ({ matches: true }) });
});

afterAll(() => {
  vi.unstubAllGlobals();
});

function renderShowcase(locale: SiteLocale) {
  const page = createElement(HomePage, { locale });
  const html = renderToStaticMarkup(createElement(ThemeProvider, { themeStorageKey: 'test', children: page }));

  return html.slice(html.indexOf('class="showcase"'), html.indexOf('id="motion-dsl"'));
}

/** Pixel size from a JPEG SOF segment. */
function imageSize(file: Buffer): [number, number] {
  for (let offset = 2; offset + 9 < file.length;) {
    const marker = file[offset + 1];
    if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
      return [file.readUInt16BE(offset + 7), file.readUInt16BE(offset + 5)];
    }
    offset += 2 + file.readUInt16BE(offset + 2);
  }
  throw new Error('Unsupported image');
}

/** The child boxes of an ISO base media (MP4) box, as [type, payload] pairs in file order. */
function boxes(data: Buffer): [string, Buffer][] {
  const found: [string, Buffer][] = [];

  for (let offset = 0; offset + 8 <= data.length;) {
    // A size of 1 is followed by a 64-bit size (large media data); 0 means "to the end of the file".
    const short = data.readUInt32BE(offset);
    const header = short === 1 ? 16 : 8;
    const size = short === 1 ? Number(data.readBigUInt64BE(offset + 8)) : short === 0 ? data.length - offset : short;
    if (size < header) {
      break;
    }
    found.push([data.toString('latin1', offset + 4, offset + 8), data.subarray(offset + header, offset + size)]);
    offset += size;
  }
  return found;
}

function box(data: Buffer, type: string) {
  const payload = boxes(data).find(([name]) => name === type)?.[1];
  if (!payload) {
    throw new Error(`Missing ${type} box`);
  }
  return payload;
}

/** What a browser needs to know about a recording, read from the MP4 header boxes. */
function videoInfo(file: Buffer) {
  const top = boxes(file).map(([name]) => name);
  const moov = box(file, 'moov');
  const mvhd = box(moov, 'mvhd');
  const tracks = boxes(moov).filter(([name]) => name === 'trak').map(([, payload]) => payload);
  const tkhd = box(tracks[0], 'tkhd');
  const mdia = box(tracks[0], 'mdia');
  const stbl = box(box(box(mdia, 'minf'), 'stbl'), 'stsd');
  const mdhd = box(mdia, 'mdhd');
  const stts = box(box(box(mdia, 'minf'), 'stbl'), 'stts');

  return {
    fastStart: top.indexOf('moov') < top.indexOf('mdat'),
    tracks: tracks.length,
    size: [tkhd.readUInt32BE(tkhd.length - 8) / 65536, tkhd.readUInt32BE(tkhd.length - 4) / 65536],
    seconds: mvhd.readUInt32BE(16) / mvhd.readUInt32BE(12),
    codec: stbl.toString('latin1', 12, 16),
    // One stts entry: every frame lasts the same time.
    frames: stts.readUInt32BE(4) === 1 ? stts.readUInt32BE(8) : 0,
    fps: stts.readUInt32BE(4) === 1 ? mdhd.readUInt32BE(12) / stts.readUInt32BE(12) : 0,
  };
}

function publicFile(url: string) {
  expect(url.startsWith(`${siteConfig.baseURL}showcase/`), url).toBe(true);
  return readFileSync(new URL(`../public/${url.slice(siteConfig.baseURL.length)}`, import.meta.url));
}

describe('showcase media', () => {
  it.each(examples.map(example => [example.id, example] as const))('ships an uncropped cover for %s', (_, example) => {
    expect(imageSize(publicFile(example.poster))).toEqual(example.size);
  });

  it.each(examples.map(example => [example.id, example] as const))('loops %s as a 30 fps H.264 recording of the same size', (_, example) => {
    const video = publicFile(example.video);
    const info = videoInfo(video);

    expect(info.size).toEqual(example.size);
    expect(example.size.every(side => side % 2 === 0)).toBe(true);
    expect(info.codec).toBe('avc1');
    expect(info.tracks).toBe(1);
    expect(info.fastStart).toBe(true);
    expect(info.seconds).toBeCloseTo(example.duration, 3);
    expect(info.fps).toBe(30);
    expect(info.frames).toBe(example.duration * 30);
    expect(video.length).toBeLessThan(2.5 * 1024 * 1024);
  });

  it('ships exactly one cover and one recording per example, and no animated images', () => {
    const files = readdirSync(new URL('../public/showcase/', import.meta.url)).filter(name => !name.startsWith('.')).sort();

    expect(examples).toHaveLength(16);
    expect(examples.every(example => Number.isInteger(example.layers) && example.layers >= 5)).toBe(true);
    expect(files).toEqual(examples.flatMap(example => [`${example.id}.jpg`, `${example.id}.mp4`]).sort());
    // File names are the public example ids: lowercase words joined by hyphens, nothing else.
    expect(examples.every(example => /^[a-z]+(?:-[a-z]+)+$/u.test(example.id))).toBe(true);
  });
});

/** Text as React writes it into static markup. */
function escaped(text: string) {
  return text.replace(/&/gu, '&amp;').replace(/</gu, '&lt;').replace(/>/gu, '&gt;').replace(/"/gu, '&quot;').replace(/'/gu, '&#x27;');
}

const featured = ['heartbeat-sale-banner', 'arcane-grimoire-summon', 'weekly-spend-donut', 'checkin-reward-popup'] as const;
const domainLabels = { game: 'domainGame', ad: 'domainAd', product: 'domainProduct', illustration: 'domainIllustration' } as const;

describe('showcase particles', () => {
  const builtIn = readdirSync(new URL('../../kiwibeat/presets/particles/', import.meta.url)).filter(name => !name.startsWith('.'));
  it('names only built-in presets and tags particles exactly where an example has them', () => {
    expect(builtIn).toHaveLength(9);
    for (const example of examples) {
      expect(example.presets.every(preset => builtIn.includes(preset)), example.id).toBe(true);
      expect(example.tags.includes('particles'), example.id).toBe(example.presets.length > 0);
    }
  });

  it('gives each case the effect that suits it', () => {
    expect(Object.fromEntries(examples.map(example => [example.id, example.presets]))).toEqual({
      'single-image-split': ['sparkle_burst'],
      'versus-battle-arena': ['fire_embers'],
      'creative-studio-island': ['confetti'],
      'oss-cosmic-balloon-voyage': ['bubbles'],
      'oss-cozy-kitchen-morning': ['ambient_dust'],
      'oss-neon-arcade-cabinet': ['neon_pixels'],
      'oss-memory-snowglobe': ['snow_drift'],
      'zero-gravity-astronaut': ['ambient_dust'],
      'arcane-grimoire-summon': ['ambient_dust', 'bubbles'],
      'star-card-stage': ['sparkle_burst'],
      'heartbeat-sale-banner': [],
      'weekly-spend-donut': [],
      'checkin-reward-popup': ['sparkle_burst'],
      'champions-arena-stage': ['confetti'],
      'isometric-board-quest': ['snow_drift'],
      'autumn-travel-banner': ['ambient_dust'],
    });
  });

  it('describes the effects an example really has in every locale', async () => {
    const { locales } = await import('../src/i18n/message-catalog');
    const identifiers = ['sparkle_burst', 'fire_embers', 'golden_rain', 'bubbles', 'confetti', 'ambient_dust', 'petal_breeze', 'neon_pixels', 'snow_drift'];

    for (const locale of locales) {
      const t = messages(locale);

      for (const example of examples) {
        const named = identifiers.filter(identifier => t[example.blurb].includes(identifier));
        expect(named.sort(), `${locale} ${example.id}`).toEqual([...example.presets].sort());
      }
    }
  });
});

describe('showcase layout', () => {
  it('opens with four featured examples that also lead the full list of sixteen', () => {
    expect(showcaseFilters).toEqual(['featured', 'all', 'ad', 'product', 'illustration', 'game']);
    expect(visibleExamples('featured').map(example => example.id)).toEqual(featured);
    expect(visibleExamples('all').slice(0, 4).map(example => example.id)).toEqual(featured);
    expect(visibleExamples('all').map(example => example.id).sort()).toEqual(examples.map(example => example.id).sort());
    expect(visibleExamples('all')).toHaveLength(16);
  });

  it('files every example under one of the four domains', () => {
    const counts = { game: 4, ad: 4, product: 4, illustration: 4 };

    for (const domain of showcaseDomains) {
      const shown = visibleExamples(domain);

      expect(shown, domain).toHaveLength(counts[domain]);
      expect(shown.every(example => example.domain === domain), domain).toBe(true);
      expect(shown.map(example => example.id).sort(), domain)
        .toEqual(examples.filter(example => example.domain === domain).map(example => example.id).sort());
    }
    expect(new Set(examples.map(example => example.scene)).size).toBe(examples.length);
  });

  it.each(showcaseFilters)('splits the rows of the %s view by aspect ratio or into equal side-by-side cards', filter => {
    for (const row of galleryRows[filter]) {
      const ids: readonly ExampleId[] = row.ids;
      const layouts = ids.map(id => cardLayout(filter, id));
      const side = 'side' in row;

      expect(layouts.reduce((sum, item) => sum + item.wide.share, 0)).toBeCloseTo(1, 10);
      expect(layouts.every(item => item.side === side && item.wide.cards === ids.length)).toBe(true);
      if (side) {
        // Text sits beside the picture only where two portrait or square frames share a row.
        expect(ids).toHaveLength(2);
        expect(layouts.every(item => item.wide.share === 0.5)).toBe(true);
        expect(ids.every(id => (examples.find(example => example.id === id)?.ratio ?? 2) <= 1)).toBe(true);
      } else {
        const ratios = ids.map(id => examples.find(example => example.id === id)?.ratio ?? 0);
        layouts.forEach((item, index) => expect(item.wide.share).toBeCloseTo(ratios[index] / ratios.reduce((a, b) => a + b), 10));
      }
    }
  });

  it('lays every view out as rows of two cards', () => {
    for (const filter of showcaseFilters) {
      for (const row of galleryRows[filter]) {
        expect(row.ids.length, `${filter}: ${row.ids.join(', ')}`).toBe(2);
      }
    }
    expect(galleryRows.all).toHaveLength(8);
    expect(galleryRows.all.map(row => 'side' in row)).toEqual([false, true, false, false, true, true, true, false]);
    expect(galleryRows.ad).toEqual([
      { ids: ['single-image-split', 'autumn-travel-banner'] },
      { ids: ['heartbeat-sale-banner', 'star-card-stage'] },
    ]);
    expect(galleryRows.game).toEqual([
      { ids: ['champions-arena-stage', 'isometric-board-quest'], side: true },
      { ids: ['versus-battle-arena', 'arcane-grimoire-summon'] },
    ]);
  });

  it('gives the cards of a domain one frame wherever they sit side by side', () => {
    const sizes = (filter: ShowcaseFilter) => visibleExamples(filter).map(example => example.size.join('x'));

    // Four identical banners: both ad rows split exactly in half, so the gutter runs straight down.
    expect(new Set(sizes('ad'))).toEqual(new Set(['1080x570']));
    for (const example of visibleExamples('ad')) {
      expect(cardLayout('ad', example.id).wide).toEqual({ share: 0.5, cards: 2 });
    }
    // Four identical portrait frames: the pictures of the illustration cards are all the same size.
    expect(new Set(sizes('illustration'))).toEqual(new Set(['810x1080']));
    // The full list pairs frames of one orientation in every row; rows three to seven pair identical frames.
    const rows = galleryRows.all.map(row => row.ids.map(id => examples.find(example => example.id === id)?.size.join('x')));
    expect(rows.slice(2, 7).every(([left, right]) => left === right)).toBe(true);
    expect(rows[0]).toEqual(['1080x570', '1152x648']);
    expect(rows[1]).toEqual(['810x1050', '720x962']);
    expect(rows[7]).toEqual(['1152x648', '1080x570']);
  });

  it('keeps the gallery gaps equal in both directions', () => {
    const css = readFileSync(new URL('../src/pages/home/showcase/showcase.css', import.meta.url), 'utf8');
    const gallery = css.slice(css.indexOf('.examples {'), css.indexOf('}', css.indexOf('.examples {')));

    expect(gallery).toContain('gap: var(--tile-gap);');
    expect(gallery).not.toMatch(/row-gap|column-gap/u);
  });

  it('previews automatically under every filter and keeps the switch when the filter changes', () => {
    const source = readFileSync(new URL('../src/pages/home/showcase/showcase.tsx', import.meta.url), 'utf8');

    expect(autoPreviewDefault).toBe(true);
    // One boolean for all views: nothing is keyed by the filter, and choosing a filter does not touch it.
    expect(source).toContain('const [autoPreview, setAutoPreview] = useState(autoPreviewDefault);');
    expect(source).toContain('onClick={() => setAutoPreview(value => !value)}');
    expect(source.match(/setAutoPreview\(/gu)).toHaveLength(1);
    expect(source).toContain('aria-checked={motion && autoPreview} disabled={!motion}');
    expect(source).toContain('auto={autoPreview}');
  });

  it('never leaves a portrait or square card alone in a narrow row', () => {
    for (const filter of showcaseFilters) {
      for (const example of visibleExamples(filter)) {
        const layout = cardLayout(filter, example.id);
        expect(layout.solo, `${filter} ${example.id}`).toBe(false);
        expect(layout.narrow.cards === 1, `${filter} ${example.id}`).toBe(example.ratio >= 1.25);
      }
    }
  });

  it.each(showcaseFilters)('keeps the reading order of the %s view on narrow screens', filter => {
    const narrow = galleryRows[filter].flatMap(row => narrowRows(row.ids));

    expect(narrow.flat()).toEqual(visibleExamples(filter).map(example => example.id));
    for (const row of narrow) {
      const layouts = row.map(id => cardLayout(filter, id).narrow);

      expect(row.length).toBeLessThanOrEqual(2);
      expect(layouts.reduce((sum, item) => sum + item.share, 0)).toBeCloseTo(1, 10);
      expect(layouts.every(item => item.cards === row.length)).toBe(true);
    }
    expect(() => cardLayout('game', 'star-card-stage')).toThrow(/not shown/u);
  });

  it('steps through the filtered examples in the preview dialog and wraps around', () => {
    for (const filter of showcaseFilters) {
      const ids = visibleExamples(filter).map(example => example.id);

      expect(stepExample(filter, ids[0], 1)).toBe(ids[1]);
      expect(stepExample(filter, ids[0], -1)).toBe(ids.at(-1));
      expect(stepExample(filter, ids.at(-1) ?? ids[0], 1)).toBe(ids[0]);
    }
  });

  it('plays the recording over its cover in the dialog, and only on request without motion', () => {
    for (const example of examples) {
      expect(example.poster).toBe(`${siteConfig.baseURL}showcase/${example.id}.jpg`);
      expect(example.video).toBe(`${siteConfig.baseURL}showcase/${example.id}.mp4`);
      expect(previewMedia(example, false)).toEqual({ src: example.video, poster: example.poster, autoplay: false });
      expect(previewMedia(example, true)).toEqual({ src: example.video, poster: example.poster, autoplay: true });
    }
  });
});

describe.each(['zh-CN', 'en', 'ar', 'de'] as const)('showcase markup in %s', locale => {
  const t = messages(locale);
  const html = renderShowcase(locale);

  it('renders six filters with the featured view active and a disabled auto-preview switch before hydration', () => {
    const filters = html.slice(html.indexOf('class="showcase-filters"'), html.indexOf('class="showcase-auto"'));
    const labels: Record<ShowcaseFilter, string> = {
      featured: t.featured, all: t.all, game: t.domainGame, ad: t.domainAd, product: t.domainProduct,
      illustration: t.domainIllustration,
    };

    expect(filters).toContain(`aria-label="${t.showcaseFilters}"`);
    expect(Array.from(filters.matchAll(/aria-pressed="(true|false)">([^<]+)<span[^>]*>(\d+)</gu),
      ([, pressed, label, count]) => [pressed, label, Number(count)])).toEqual([
      ['true', labels.featured, 4], ['false', labels.all, 16], ['false', labels.ad, 4], ['false', labels.product, 4],
      ['false', labels.illustration, 4], ['false', labels.game, 4],
    ]);
    expect(html).toContain('data-filter="featured"');
    expect(html).toMatch(/role="switch" class="showcase-auto" aria-checked="false" disabled=""/u);
    expect(html).toContain(`${escaped(t.showcaseViewAll.replace('{count}', '16'))} <svg`);
    expect(html).not.toContain('{count}');
  });

  it('shows only the still covers of the featured four, whole and unanimated', () => {
    const covers = Array.from(html.matchAll(/<img src="([^"]+)"/gu), match => match[1]);

    expect(covers).toEqual(featured.map(id => `${siteConfig.baseURL}showcase/${id}.jpg`));
    for (const example of visibleExamples('featured')) {
      expect(html).toContain(`style="aspect-ratio:${example.size[0]} / ${example.size[1]}"`);
      expect(html).toContain(`<img src="${example.poster}" alt="" width="${example.size[0]}" height="${example.size[1]}"`);
    }
    expect(html).not.toMatch(/\.(?:webp|mp4)"/u);
    expect(html).not.toContain('<video');
    expect(html).not.toContain('<dialog');
  });

  it('labels each card with its domain, scene, title, blurb and capabilities', () => {
    const cards = html.slice(html.indexOf('class="examples"')).split('<li ').slice(1);

    expect(cards.map(card => /class="example( is-side)?"/u.exec(card)?.[1] ?? '')).toEqual(['', '', ' is-side', ' is-side']);
    visibleExamples('featured').forEach((example, index) => {
      const card = cards[index];
      const order = [
        `class="example-domain" data-domain="${example.domain}">${escaped(t[domainLabels[example.domain]])}<`,
        `class="example-scene">${escaped(t[example.scene])}<`,
        `class="example-title">${escaped(t[example.title])}<`,
        `class="example-blurb">${escaped(t[example.blurb])}<`,
        t.layerCount.replace('{count}', String(example.layers)),
      ].map(part => card.indexOf(part));

      expect(order.every(position => position >= 0), example.id).toBe(true);
      expect(order, example.id).toEqual([...order].sort((a, b) => a - b));
    });
    expect(html).toContain(t.tagParticles);
  });

  it('offers a replay of the landing next to the squash slider', () => {
    const page = createElement(HomePage, { locale });
    const pageHtml = renderToStaticMarkup(createElement(ThemeProvider, { themeStorageKey: 'test', children: page }));

    expect(pageHtml).toContain(t.replayDrop);
    expect(pageHtml).toContain('style="transform:scale(1.08, 0.92)"');
  });
});

describe('showcase copy', () => {
  it('names every domain and scene in all locales without leftover keys', async () => {
    const { locales } = await import('../src/i18n/message-catalog');

    for (const locale of locales) {
      const t = messages(locale);

      for (const example of examples) {
        expect(t[example.scene].trim().length, `${locale} ${example.scene}`).toBeGreaterThan(3);
      }
      expect(new Set(showcaseDomains.map(domain => t[domainLabels[domain]])).size, locale).toBe(4);
      expect(t.showcaseViewAll, locale).toContain('{count}');
      expect('filterCases' in t || 'watchPreview' in t || 'filterRunnable' in t || 'treasureBlurb' in t || 'bonusSource' in t, locale).toBe(false);
      expect(t.gift.trim().length, locale).toBeGreaterThan(1);
    }
  });
});

describe('landing replay keyframes', () => {
  it('falls, squashes by the slider value about the base, overshoots and rests at 1', () => {
    const frames = dropKeyframes(22);
    const offsets = frames.map(frame => frame.offset);

    expect(dropDuration).toBe(800);
    expect(offsets).toEqual([...offsets].sort((a, b) => Number(a) - Number(b)));
    expect(offsets[0]).toBe(0);
    expect(offsets.at(-1)).toBe(1);
    expect(frames[0].transform).toMatch(/^translateY\(-\d+%\) scale\(0\.960, 1\.060\)$/u);
    expect(frames.find(frame => frame.transform === 'translateY(0) scale(1.220, 0.780)')).toBeDefined();
    expect(frames.at(-1)?.transform).toBe('translateY(0) scale(1, 1)');
    expect(dropKeyframes(0).some(frame => String(frame.transform).includes('scale(1.000, 1.000)'))).toBe(true);
  });
});
