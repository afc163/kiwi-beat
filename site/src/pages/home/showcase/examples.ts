import siteConfig from '../../../../site.config';
import type { HomeContent } from '../home-content';

const clips = [
  { id: 'celebration-gift', title: 'gift', duration: 4 },
  { id: 'fresh-beverage', title: 'beverage', duration: 5 },
  { id: 'flash-sale-banner', title: 'sale', duration: 4 },
  { id: 'lucky-treasure', title: 'treasure', duration: 4.5 },
] as const satisfies readonly { id: string; title: keyof HomeContent['t']; duration: number }[];

export const examples = clips.map(({ id, title, duration }) => {
  const base = `https://mdn.alipayobjects.com/rms/uri/file/as/d6adce48/examples/${id}`;

  return {
    id, title, duration,
    poster: `${base}.jpg`,
    video: `${base}.mp4`,
    source: `${siteConfig.githubHref}/tree/main/examples/particles/${id}`,
  };
});

export type Example = typeof examples[number];
