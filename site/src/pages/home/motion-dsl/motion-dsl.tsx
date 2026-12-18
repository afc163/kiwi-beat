import { DocsLink, Icon } from '@galacean/docs-site';
import siteConfig from '../../../../site.config';
import Download from '../../../assets/icons/download.svg?react';
import type { HomeContent } from '../home-content';
import { GiftScale } from './gift-scale';
import './motion-dsl.css';

export function MotionDSL({ t, manual }: HomeContent) {
  return (
    <section id="motion-dsl" className="motion-dsl">
      <div>
        <h2>{t.motionSource}</h2>
        <ul>
          <li>
            <div className="dsl-links">
              <h3><DocsLink to={manual('motion-dsl')}>{t.dslSpec} <Icon name="arrow" /></DocsLink></h3>
              <a href={`${siteConfig.baseURL}schemas/motion-dsl.schema.json`} download dir="ltr">
                JSON Schema <Download aria-hidden="true" />
              </a>
            </div>
            <p>{t.dslIntro}</p>
          </li>
          <li>
            <h3><DocsLink to={manual('edit-motion')}>{t.dslLab} <Icon name="arrow" /></DocsLink></h3>
            <p>{t.dslPipeline}</p>
          </li>
          <li>
            <h3><a href={siteConfig.githubHref} target="_blank" rel="noreferrer">{t.dslOpen} <Icon name="external" /></a></h3>
            <p>{t.dslReuse}</p>
          </li>
        </ul>
      </div>
      <GiftScale t={t} />
    </section>
  );
}
