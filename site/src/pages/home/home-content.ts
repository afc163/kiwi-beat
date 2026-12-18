import { siteRoutes } from '../../../site.config';
import { messages, type SiteLocale } from '../../i18n/message-catalog';

export function homeContent(locale: SiteLocale) {
  return {
    t: messages(locale),
    manual: (chapter: string) => siteRoutes.manual(locale, chapter),
  };
}

export type HomeContent = ReturnType<typeof homeContent>;
