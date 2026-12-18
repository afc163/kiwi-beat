import { getLocaleDefinition } from '@galacean/docs-site';
import { describe, expect, it } from 'vitest';
import docsConfig from '../docs.config.json';
import siteConfig, { sitePages, siteRoutes } from '../site.config';
import { locales, messages } from '../src/i18n/message-catalog';

describe('standalone documentation site', () => {
  it('loads assets and data from the Vite mount path', () => {
    expect(siteConfig.baseURL).toBe(import.meta.env.BASE_URL);
    expect(siteConfig.dataBaseURL).toBe(siteConfig.baseURL);
    expect(siteConfig.routePaths).toEqual(docsConfig.routePaths);
    expect(siteConfig.githubHref).toBe('https://github.com/galacean/kiwi-beat');
    expect(siteConfig.locales).toContain(siteConfig.defaultLocale);
    expect(locales).toEqual(docsConfig.locales);
    expect(getLocaleDefinition('ar').direction).toBe('rtl');
    expect(sitePages.map(page => page.slug)).toEqual([null]);
  });

  it.each(locales)('provides translated labels and localized routes in %s', locale => {
    expect(Object.keys(messages(locale)).sort()).toEqual(Object.keys(messages('en')).sort());
    expect(Object.values(messages(locale)).every(value => value.trim().length > 0)).toBe(true);
    expect(sitePages[0]?.seo?.description?.[locale]).toBe(messages(locale).heroDescription);
    expect(siteRoutes.path(locale)).toBe(`/${locale}/`);
    expect(siteRoutes.manual(locale, 'cli')).toBe(`/${locale}/manual/cli/`);
  });
});
