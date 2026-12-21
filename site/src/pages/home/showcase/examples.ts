import siteConfig from '../../../../site.config';
import type { HomeContent } from '../home-content';

type MessageKey = keyof HomeContent['t'];
export type ShowcaseDomain = 'game' | 'ad' | 'product' | 'illustration';
export type ShowcaseFilter = 'featured' | 'all' | ShowcaseDomain;
export type ShowcaseTag = 'autoSplit' | 'layers' | 'generated' | 'particles';

export const showcaseDomains = ['ad', 'product', 'illustration', 'game'] as const satisfies readonly ShowcaseDomain[];
export const showcaseFilters = ['featured', 'all', ...showcaseDomains] as const satisfies readonly ShowcaseFilter[];

type Clip = {
  id: string;
  /** The field the example belongs to, shown as a chip and used by the filters. */
  domain: ShowcaseDomain;
  /** A short phrase naming where such an animation is used. */
  scene: MessageKey;
  title: MessageKey;
  blurb: MessageKey;
  duration: number;
  /** Pixel size of the cover and the recording, so the card keeps the whole frame. */
  size: readonly [number, number];
  layers: number;
  tags: readonly ShowcaseTag[];
  presets: readonly string[];
  /** Manual chapter that explains how the example was made. */
  guide: string;
};

// Cases made with KiwiBeat. Each has a still cover and a looping H.264 recording of its Galacean Effects
// preview in public/showcase/, both at `size`; the cover is the first frame of the recording.
const cases = [
  {
    id: 'single-image-split', domain: 'ad', scene: 'sceneSplit', title: 'splitTitle', blurb: 'splitBlurb', duration: 4,
    size: [1080, 570], layers: 7, tags: ['autoSplit', 'particles'], presets: ['sparkle_burst'], guide: 'layers',
  },
  {
    id: 'versus-battle-arena', domain: 'game', scene: 'sceneVersus', title: 'versusTitle', blurb: 'versusBlurb', duration: 4,
    size: [1152, 648], layers: 6, tags: ['generated', 'autoSplit', 'particles'], presets: ['fire_embers'], guide: 'generation',
  },
  {
    id: 'creative-studio-island', domain: 'product', scene: 'sceneStudio', title: 'studioTitle', blurb: 'studioBlurb', duration: 4,
    size: [1152, 648], layers: 7, tags: ['generated', 'autoSplit', 'particles'], presets: ['confetti'], guide: 'generation',
  },
  {
    id: 'oss-cosmic-balloon-voyage', domain: 'illustration', scene: 'sceneBalloon', title: 'balloonTitle', blurb: 'balloonBlurb', duration: 4,
    size: [810, 1080], layers: 12, tags: ['layers', 'particles'], presets: ['bubbles'], guide: 'layers',
  },
  {
    id: 'oss-cozy-kitchen-morning', domain: 'illustration', scene: 'sceneKitchen', title: 'kitchenTitle', blurb: 'kitchenBlurb', duration: 4,
    size: [810, 1080], layers: 13, tags: ['layers', 'particles'], presets: ['ambient_dust'], guide: 'layers',
  },
  {
    id: 'oss-neon-arcade-cabinet', domain: 'illustration', scene: 'sceneArcade', title: 'arcadeTitle', blurb: 'arcadeBlurb', duration: 4,
    size: [810, 1080], layers: 10, tags: ['layers', 'particles'], presets: ['neon_pixels'], guide: 'layers',
  },
  {
    id: 'oss-memory-snowglobe', domain: 'illustration', scene: 'sceneSnowglobe', title: 'snowglobeTitle', blurb: 'snowglobeBlurb', duration: 4,
    size: [810, 1080], layers: 9, tags: ['layers', 'particles'], presets: ['snow_drift'], guide: 'generation',
  },
  {
    id: 'zero-gravity-astronaut', domain: 'product', scene: 'sceneAstronaut', title: 'astronautTitle', blurb: 'astronautBlurb', duration: 4,
    size: [1152, 648], layers: 6, tags: ['generated', 'autoSplit', 'particles'], presets: ['ambient_dust'], guide: 'layers',
  },
  {
    id: 'arcane-grimoire-summon', domain: 'game', scene: 'sceneGrimoire', title: 'grimoireTitle', blurb: 'grimoireBlurb', duration: 4,
    size: [1152, 648], layers: 5, tags: ['generated', 'autoSplit', 'particles'], presets: ['ambient_dust', 'bubbles'], guide: 'generation',
  },
  {
    id: 'star-card-stage', domain: 'ad', scene: 'sceneStarStage', title: 'starStageTitle', blurb: 'starStageBlurb', duration: 4,
    size: [1080, 570], layers: 9, tags: ['layers', 'particles'], presets: ['sparkle_burst'], guide: 'generation',
  },
  {
    id: 'heartbeat-sale-banner', domain: 'ad', scene: 'sceneHeartbeat', title: 'heartbeatTitle', blurb: 'heartbeatBlurb', duration: 4,
    size: [1080, 570], layers: 7, tags: ['layers'], presets: [], guide: 'generation',
  },
  {
    id: 'weekly-spend-donut', domain: 'product', scene: 'sceneWeeklyBill', title: 'weeklyBillTitle', blurb: 'weeklyBillBlurb', duration: 4,
    size: [810, 1050], layers: 10, tags: ['layers'], presets: [], guide: 'generation',
  },
  {
    id: 'checkin-reward-popup', domain: 'product', scene: 'scenePopup', title: 'popupTitle', blurb: 'popupBlurb', duration: 4,
    size: [720, 962], layers: 10, tags: ['layers', 'particles'], presets: ['sparkle_burst'], guide: 'generation',
  },
  {
    id: 'champions-arena-stage', domain: 'game', scene: 'sceneChampions', title: 'championsTitle', blurb: 'championsBlurb', duration: 4,
    size: [810, 1050], layers: 15, tags: ['layers', 'particles'], presets: ['confetti'], guide: 'layers',
  },
  {
    id: 'isometric-board-quest', domain: 'game', scene: 'sceneBoardQuest', title: 'boardQuestTitle', blurb: 'boardQuestBlurb', duration: 4,
    size: [810, 1050], layers: 19, tags: ['layers', 'particles'], presets: ['snow_drift'], guide: 'layers',
  },
  {
    id: 'autumn-travel-banner', domain: 'ad', scene: 'sceneAutumnTravel', title: 'autumnTravelTitle', blurb: 'autumnTravelBlurb', duration: 4,
    size: [1080, 570], layers: 18, tags: ['layers', 'particles'], presets: ['ambient_dust'], guide: 'generation',
  },
] as const satisfies readonly Clip[];

function showcaseURL(file: string) {
  return `${siteConfig.baseURL}showcase/${file}`;
}

export type ExampleId = (typeof cases)[number]['id'];

export type Example = Omit<Clip, 'id'> & {
  id: ExampleId;
  ratio: number;
  /** Still cover, the first frame of the recording. */
  poster: string;
  /** Looping MP4 recording, mounted only while the example plays. */
  video: string;
};

export const examples: readonly Example[] = cases.map((clip: Clip & { id: ExampleId }) => ({
  ...clip,
  ratio: clip.size[0] / clip.size[1],
  poster: showcaseURL(`${clip.id}.jpg`),
  video: showcaseURL(`${clip.id}.mp4`),
}));

type Row = {
  ids: readonly ExampleId[];
  /** Two portrait or square cards share the row, each with its text beside the picture. */
  side?: true;
};

/**
 * Gallery rows for every filter: two cards a row, paired by frame wherever possible so the gutters line up.
 * Cards in a regular row share a height and keep their full frame, so the row's width is split in
 * proportion to the aspect ratios. The four featured examples open the page and also lead the full list;
 * every domain shows four.
 */
export const galleryRows = {
  featured: [
    { ids: ['heartbeat-sale-banner', 'arcane-grimoire-summon'] },
    { ids: ['weekly-spend-donut', 'checkin-reward-popup'], side: true },
  ],
  all: [
    { ids: ['heartbeat-sale-banner', 'arcane-grimoire-summon'] },
    { ids: ['weekly-spend-donut', 'checkin-reward-popup'], side: true },
    { ids: ['single-image-split', 'autumn-travel-banner'] },
    { ids: ['creative-studio-island', 'zero-gravity-astronaut'] },
    { ids: ['oss-cosmic-balloon-voyage', 'oss-cozy-kitchen-morning'], side: true },
    { ids: ['oss-neon-arcade-cabinet', 'oss-memory-snowglobe'], side: true },
    { ids: ['champions-arena-stage', 'isometric-board-quest'], side: true },
    { ids: ['versus-battle-arena', 'star-card-stage'] },
  ],
  ad: [
    { ids: ['single-image-split', 'autumn-travel-banner'] },
    { ids: ['heartbeat-sale-banner', 'star-card-stage'] },
  ],
  product: [
    { ids: ['creative-studio-island', 'zero-gravity-astronaut'] },
    { ids: ['weekly-spend-donut', 'checkin-reward-popup'], side: true },
  ],
  illustration: [
    { ids: ['oss-cosmic-balloon-voyage', 'oss-cozy-kitchen-morning'], side: true },
    { ids: ['oss-neon-arcade-cabinet', 'oss-memory-snowglobe'], side: true },
  ],
  game: [
    { ids: ['champions-arena-stage', 'isometric-board-quest'], side: true },
    { ids: ['versus-battle-arena', 'arcane-grimoire-summon'] },
  ],
} as const satisfies Record<ShowcaseFilter, readonly Row[]>;

export function exampleById(id: ExampleId) {
  const example = examples.find(item => item.id === id);
  if (!example) {
    throw new Error(`Unknown showcase example: ${id}`);
  }
  return example;
}

/** Cards play as they scroll into view, under every filter, until the visitor switches the preview off. */
export const autoPreviewDefault = true;

/** The examples a filter shows, in reading order. */
export function visibleExamples(filter: ShowcaseFilter) {
  return galleryRows[filter].flatMap(row => row.ids).map(exampleById);
}

/** Landscape frames get a narrow-screen row of their own; portrait and square ones pair up. */
const landscapeRatio = 1.25;

/**
 * Regroups a row for narrow screens without changing the reading order: each landscape card fills a row,
 * and neighbouring portrait or square cards share one in pairs.
 */
export function narrowRows(ids: readonly ExampleId[]) {
  const rows: ExampleId[][] = [];
  let pair: ExampleId[] = [];

  for (const id of ids) {
    if (exampleById(id).ratio >= landscapeRatio) {
      if (pair.length > 0) {
        rows.push(pair);
        pair = [];
      }
      rows.push([id]);
    } else {
      pair.push(id);
      if (pair.length === 2) {
        rows.push(pair);
        pair = [];
      }
    }
  }
  if (pair.length > 0) {
    rows.push(pair);
  }
  return rows;
}

function ratioShare(row: readonly ExampleId[], id: ExampleId) {
  const total = row.reduce((sum, item) => sum + exampleById(item).ratio, 0);

  return { share: exampleById(id).ratio / total, cards: row.length };
}

/**
 * How a card sits in its row under a filter: the share of the row's width (after gaps) it takes on wide
 * and on narrow screens, and whether it is a side-by-side card with equal halves on wide screens.
 */
export function cardLayout(filter: ShowcaseFilter, id: ExampleId) {
  const row = galleryRows[filter].find(item => (item.ids as readonly ExampleId[]).includes(id));
  if (!row) {
    throw new Error(`${id} is not shown under the ${filter} filter`);
  }
  const side = 'side' in row;
  const narrow = narrowRows(row.ids).find(ids => ids.includes(id)) ?? [id];

  return {
    side,
    /** Alone in its narrow row without being a landscape frame: shown with the text beside the picture. */
    solo: narrow.length === 1 && exampleById(id).ratio < landscapeRatio,
    wide: side ? { share: 1 / row.ids.length, cards: row.ids.length } : ratioShare(row.ids, id),
    narrow: ratioShare(narrow, id),
  };
}

/** The example `step` places before or after `id` among those a filter shows, wrapping around. */
export function stepExample(filter: ShowcaseFilter, id: ExampleId, step: number) {
  const visible = visibleExamples(filter);
  const index = visible.findIndex(example => example.id === id);

  return visible[(index + step + visible.length * Math.abs(step)) % visible.length].id;
}

/**
 * What the preview dialog plays: the looping recording over its cover. Without motion (reduced motion, or
 * before hydration) it waits for the visitor to press play.
 */
export function previewMedia(example: Example, motion: boolean) {
  return { src: example.video, poster: example.poster, autoplay: motion } as const;
}
