import { DocsLink, Icon } from '@galacean/docs-site';
import { useEffect, useRef, useState } from 'react';
import type { HomeContent } from '../home-content';
import { examples, type Example } from './examples';
import './showcase.css';

export function Showcase({ t, manual }: HomeContent) {
  const [selected, setSelected] = useState<Example>();
  const guide = <DocsLink to={manual('examples')}>{t.runExamples} <Icon name="arrow" /></DocsLink>;

  return (
    <section className="showcase">
      <div className="showcase-heading home-row">
        <h2>{t.showcase}</h2>
        {guide}
      </div>
      <div className="examples">
        {examples.map(example => (
          <button type="button" key={example.id} aria-haspopup="dialog" onClick={() => setSelected(example)}>
            <span className="example-cover">
              <img src={example.poster} alt="" />
              <span className="example-play"><Icon name="play" /></span>
            </span>
            <span className="example-details home-row">
              {t[example.title]}
              <span dir="ltr">{example.duration.toFixed(1)}s</span>
            </span>
          </button>
        ))}
      </div>
      {selected && (
        <ExamplePreview example={selected} t={t} onClose={() => setSelected(undefined)}>
          {guide}
        </ExamplePreview>
      )}
    </section>
  );
}

type PreviewProps = {
  example: Example;
  t: HomeContent['t'];
  children: React.ReactNode;
  onClose: () => void;
};

function ExamplePreview({ example, t, children, onClose }: PreviewProps) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  return (
    <dialog ref={dialog} aria-labelledby="preview-title" onClose={onClose} onClick={event => {
      if (event.target === event.currentTarget) {
        dialog.current?.close();
      }
    }}>
      <div>
        <header className="home-row">
          <h3 id="preview-title">{t[example.title]}</h3>
          <button className="home-icon-button" type="button" aria-label={t.close} onClick={() => dialog.current?.close()}>
            <Icon name="close" />
          </button>
        </header>
        <video controls autoPlay loop muted playsInline poster={example.poster} src={example.video} />
        <footer className="home-row">
          <a href={example.source} target="_blank" rel="noreferrer">{t.source} <Icon name="external" /></a>
          {children}
        </footer>
      </div>
    </dialog>
  );
}
