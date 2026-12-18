import { CopyButton, DocsLink, Icon } from '@galacean/docs-site';
import siteConfig from '../../../../site.config';
import type { HomeContent } from '../home-content';
import './installation.css';

const install = `git clone ${siteConfig.githubHref}.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci`;

export function Installation({ t, manual }: HomeContent) {
  return (
    <section className="start-band">
      <div>
        <h2>{t.install}</h2>
        <p dir="ltr">Python 3.9+ &nbsp; / &nbsp; Node.js 20.19+</p>
        <DocsLink to={manual('generation')}>Agent Skill <Icon name="arrow" /></DocsLink>
        <DocsLink to={manual('layers')}>{t.layers} <Icon name="arrow" /></DocsLink>
      </div>
      <div className="terminal">
        <div className="home-row">
          <span>Shell</span>
          <CopyButton value={install} label={t.copy} success={t.copied} failure={t.copyFailed} />
        </div>
        <pre dir="ltr">{install}</pre>
      </div>
    </section>
  );
}
