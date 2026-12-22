import { ThemeProvider } from '@galacean/docs-site';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeAll, expect, it, vi } from 'vitest';
import { homeContent } from '../src/pages/home/home-content';
import HomePage from '../src/pages/home/home-page';
import { workflowSteps } from '../src/pages/home/workflow/steps';
import { locales, messages, type SiteLocale } from '../src/i18n/message-catalog';
import siteConfig from '../site.config';

beforeAll(() => {
  vi.stubGlobal('window', { matchMedia: () => ({ matches: true }) });
});

afterAll(() => {
  vi.unstubAllGlobals();
});

function renderHome(locale: SiteLocale) {
  const content = createElement(HomePage, { locale });
  return renderToStaticMarkup(createElement(ThemeProvider, { themeStorageKey: 'test', children: content }));
}

it.each(locales)('shows who performs each step and keeps guide navigation separate in %s', locale => {
  const html = renderHome(locale);
  const t = messages(locale);
  const workflow = html.slice(html.indexOf('class="workflow"'), html.indexOf('class="showcase"'));
  const frames = workflow.slice(workflow.indexOf('class="workflow-frames"'));
  expect(workflow).toContain(t.workflowTitle);
  const actors = Array.from(frames.matchAll(/data-role="([^"]+)">.*?<\/svg>([^<]+)<\/span>/gu),
    ([, role, name]) => [role, name]);
  expect(actors).toEqual([
    ['user', t.workflowUser],
    ['tool', siteConfig.brandLabel],
    ['agent', t.workflowAgent],
    ['tool', siteConfig.brandLabel],
    ['tool', siteConfig.brandLabel],
  ]);
  expect(frames.match(/class="workflow-art"/gu)).toHaveLength(5);
  expect(frames.match(/aria-pressed="true"/gu)).toHaveLength(1);
  expect(frames.match(/aria-pressed="false"/gu)).toHaveLength(4);
  expect(frames).not.toContain('<a ');
  expect(workflow).toContain(`<h3>${t.promptTitle}</h3>`);
  expect(workflow.match(/<a /gu)).toHaveLength(1);
  expect(workflow).toContain(`class="workflow-actions"><a href="/${locale}/manual/generation/"`);
  expect(workflow).toContain(t.promptGuide);
  for (const [, id] of workflow.matchAll(/<use href="#([^"]+)"/gu)) {
    expect(workflow).toContain(`id="${id}"`);
  }
  const steps = workflowSteps(homeContent(locale));
  expect(steps.map(step => step.href)).toEqual([
    'generation', 'layers', 'dsl-guide', 'edit-motion', 'getting-started',
  ].map(slug => `/${locale}/manual/${slug}/`));
});

it.each(['zh-CN', 'en', 'ar'] as const)('links to guides and respects reduced motion in %s', locale => {
  const html = renderHome(locale);

  for (const slug of ['getting-started', 'cli', 'examples', 'generation', 'layers', 'motion-dsl', 'edit-motion']) {
    expect(html).toContain(`href="/${locale}/manual/${slug}/"`);
  }
  expect(html).toContain(`<h1>${messages(locale).heroTitle}</h1>`);
  expect(html).toContain(messages(locale).dslSpec);
  expect(html).toContain('href="/schemas/motion-dsl.schema.json" download');
  expect(html).toContain(`for="gift-squash">${messages(locale).squash}`);
  expect(html).toContain('[1.08, 0.92, 1]');
  expect(html).toContain(`aria-label="${messages(locale).mascot}"`);
  expect(html).toContain('<animateTransform');
  expect(html).toContain(`aria-label="${messages(locale).playAnimation}"`);
  expect(html).not.toContain('<video');
  // The gallery opens on the featured four as still covers; animations mount after hydration, never under reduced motion.
  const showcase = html.slice(html.indexOf('class="showcase"'), html.indexOf('id="motion-dsl"'));
  const posters = Array.from(showcase.matchAll(/<img src="([^"]+)"/gu), match => match[1]);

  expect(posters).toEqual(['heartbeat-sale-banner', 'arcane-grimoire-summon', 'weekly-spend-donut', 'checkin-reward-popup']
    .map(id => `https://mdn.alipayobjects.com/rms/uri/file/as/8b330f5f/showcase/${id}.jpg`));
  expect(showcase).toContain('data-filter="featured"');
  expect(showcase).not.toMatch(/\.(?:webp|mp4)"/u);
  expect(html).toContain('src="https://mdn.alipayobjects.com/rms/uri/file/as/d6adce48/examples/gift.webp"');
});
