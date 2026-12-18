import { createDocsRoutes } from '@galacean/docs-site';
import type { DocsSiteOptions, DocsSitePageDeclaration } from '@galacean/docs-site';
import docsConfig from './docs.config.json';
import { isLocale, locales, messages } from './src/i18n/message-catalog';
import type { SiteLocale } from './src/i18n/message-catalog';

export const sitePages: readonly DocsSitePageDeclaration<SiteLocale>[] = docsConfig.pages;
export const siteRoutes = createDocsRoutes(docsConfig.routePaths);

const { defaultLocale } = docsConfig;
const baseURL = import.meta.env.BASE_URL;

if (!isLocale(defaultLocale)) {
  throw new Error(`Unsupported default site locale: ${defaultLocale}`);
}

const siteConfig = {
  baseURL,
  dataBaseURL: baseURL,
  routePaths: docsConfig.routePaths,
  locales,
  defaultLocale,
  brandLabel: docsConfig.siteName,
  brandMarkURLs: {
    light: `${baseURL}brand-mark.svg`,
    dark: `${baseURL}brand-mark-dark.svg`,
  },
  githubHref: 'https://github.com/galacean/kiwi-beat',
  messages,
  siteOrigin: import.meta.env.VITE_SITE_ORIGIN,
  manual: true,
} satisfies DocsSiteOptions<SiteLocale>;

export default siteConfig;
