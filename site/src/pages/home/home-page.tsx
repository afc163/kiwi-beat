import { useEffect } from 'react';
import type { SiteLocale } from '../../i18n/message-catalog';
import './home-style.css';
import { Hero } from './hero/hero';
import { homeContent } from './home-content';
import { Installation } from './installation/installation';
import { MotionDSL } from './motion-dsl/motion-dsl';
import { Showcase } from './showcase/showcase';
import { Workflow } from './workflow/workflow';

export default function HomePage({ locale }: { locale: SiteLocale }) {
  const content = homeContent(locale);

  // The browser may try to follow a fragment before React mounts the sections.
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id === 'workflow' || id === 'showcase' || id === 'motion-dsl') {
      document.getElementById(id)?.scrollIntoView();
    }
  }, []);

  return (
    <main className="home-page">
      <Hero {...content} />
      <Workflow {...content} />
      <Showcase {...content} />
      <MotionDSL {...content} />
      <Installation {...content} />
    </main>
  );
}
