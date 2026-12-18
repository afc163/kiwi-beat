import { isManualAssetPath } from '@galacean/docs-site';
import { readFile, readdir } from 'node:fs/promises';
import { expect, it } from 'vitest';
import navigation from '../content/manual/navigation.json';
import giftScale from '../src/assets/examples/gift-scale.json';
import { siteRoutes } from '../site.config';
import { locales } from '../src/i18n/message-catalog';

it.each(locales)('has a complete manual and valid internal links in %s', async locale => {
  const directory = new URL(`../content/manual/${locale}/`, import.meta.url);
  const files = (await readdir(directory)).filter(name => name.endsWith('.md'));
  const slugs = navigation.map(item => item.slug);
  const routes = [siteRoutes.manual(locale), ...slugs.map(slug => siteRoutes.manual(locale, slug))];

  expect(files.sort()).toEqual(['index.md', ...slugs.map(slug => `${slug}.md`)].sort());
  for (const item of navigation) {
    expect(item.group[locale]).toMatch(/\S/u);
    expect(item.title[locale]).toMatch(/\S/u);
  }
  for (const filename of files) {
    const content = await readFile(new URL(filename, directory), 'utf8');
    const item = navigation.find(entry => filename === `${entry.slug}.md`);
    const route = siteRoutes.manual(locale, item?.slug);

    expect(content.split('\n')[0]).toBe(item ? `# ${item.title[locale]}` : '## KiwiBeat');
    if (item?.slug === 'dsl-guide') {
      const snippets = Array.from(content.matchAll(/```json\n([\s\S]*?)\n```/gu), match => JSON.parse(match[1]));
      expect(snippets).toContainEqual(giftScale);
    }
    for (const [, image, link] of content.matchAll(/(!?)\[[^\]]*\]\((\.[^)]*)\)/gu)) {
      const path = new URL(link, `https://example.org${route}`).pathname;

      if (image) {
        expect(path.startsWith(siteRoutes.manual(locale)) && isManualAssetPath(path), `${filename} → ${link}`).toBe(true);
      } else {
        expect(routes, `${filename} → ${link}`).toContain(path);
      }
    }
  }
});
