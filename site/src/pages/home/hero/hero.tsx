import { DocsLink, Icon } from '@galacean/docs-site';
import Agent from '../../../assets/hero/agent.svg?react';
import Terminal from '../../../assets/icons/terminal.svg?react';
import type { HomeContent } from '../home-content';
import { HeroArtwork } from './hero-artwork';
import './hero.css';

export function Hero({ t, manual }: HomeContent) {
  return (
    <section className="hero">
      <div className="hero-content">
        <p className="eyebrow" dir="ltr"><Agent aria-hidden="true" /> AI Motion Agent</p>
        <h1>{t.heroTitle}</h1>
        <p className="hero-description">{t.heroDescription}</p>
        <div className="hero-actions">
          <DocsLink to={manual('getting-started')}>{t.getStarted} <Icon name="arrow" /></DocsLink>
          <DocsLink to={manual('cli')}><Terminal aria-hidden="true" /> {t.cli}</DocsLink>
        </div>
      </div>
      <HeroArtwork t={t} />
    </section>
  );
}
