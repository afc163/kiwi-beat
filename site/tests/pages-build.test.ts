import { readFileSync, statSync } from 'node:fs';
import { expect, it } from 'vitest';
import navigation from '../content/manual/navigation.json';
import { siteRoutes } from '../site.config';
import { locales } from '../src/i18n/message-catalog';

const base = process.env.SITE_BASE_PATH;
const origin = process.env.VITE_SITE_ORIGIN;

function readOutput(path: string) {
  return readFileSync(new URL(`../dist/${path}`, import.meta.url), 'utf8');
}

// Pages builds set the mount path and run this suite against the artifact before upload.
it.runIf(base)('ships deep links, manuals, search indexes and fallback assets together', () => {
  expect(readOutput('404.html')).toContain(`href="${base}favicon.svg"`);
  expect(readOutput('favicon.svg')).toContain('<svg');
  const schema = JSON.parse(readOutput('schemas/motion-dsl.schema.json'));
  expect(schema.$schema).toBe('https://json-schema.org/draft/2020-12/schema');
  const sitemap = origin ? readOutput('sitemap.xml') : '';

  for (const locale of locales) {
    const search: unknown = JSON.parse(readOutput(`data/search/${locale}.json`));
    const routes = [siteRoutes.path(locale), siteRoutes.manual(locale)];

    expect(readOutput(`data/manual/${locale}/index.md`)).toContain('KiwiBeat');
    expect(readOutput(`data/manual/${locale}/motion-dsl.md`)).toContain(`](${schema.$id})`);
    expect(statSync(new URL(`../dist/data/manual/${locale}/edit-motion/gift-scale.webp`, import.meta.url)).size).toBeGreaterThan(0);
    expect(statSync(new URL(`../dist/data/manual/${locale}/getting-started/neon-drive.webp`, import.meta.url)).size).toBeGreaterThan(0);
    for (const { slug, title } of navigation) {
      routes.push(siteRoutes.manual(locale, slug));
      expect(readOutput(`data/manual/${locale}/${slug}.md`)).toContain(title[locale]);
      expect(search).toContainEqual(expect.objectContaining({
        sourceLocale: locale,
        target: { kind: 'manual', locale, slug },
      }));
    }
    for (const route of routes) {
      const path = route.slice(1);
      const html = readOutput(`${path}index.html`);

      expect(html).toContain(`src="${base}assets/`);
      if (origin) {
        expect(html).toContain(`rel="canonical" href="${origin}${base}${path}"`);
        expect(sitemap).toContain(`<loc>${origin}${base}${path}</loc>`);
      }
    }
  }
});
