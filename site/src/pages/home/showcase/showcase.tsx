import { DocsLink, Icon } from '@galacean/docs-site';
import { useEffect, useRef, useState, type CSSProperties, type RefObject } from 'react';
import type { HomeContent } from '../home-content';
import {
  autoPreviewDefault, cardLayout, examples, previewMedia, showcaseFilters, stepExample, visibleExamples,
  type Example, type ExampleId, type ShowcaseDomain, type ShowcaseFilter, type ShowcaseTag,
} from './examples';
import './showcase.css';

type Messages = HomeContent['t'];

const domainLabels = {
  game: 'domainGame', ad: 'domainAd', product: 'domainProduct', illustration: 'domainIllustration',
} as const satisfies Record<ShowcaseDomain, keyof Messages>;
const filterLabels = { featured: 'featured', all: 'all', ...domainLabels } as const satisfies
  Record<ShowcaseFilter, keyof Messages>;
const tagLabels = {
  autoSplit: 'tagAutoSplit', layers: 'tagLayers', generated: 'tagGenerated', particles: 'tagParticles',
} as const satisfies Record<ShowcaseTag, keyof Messages>;

/** False during server rendering and under `prefers-reduced-motion: reduce`: only static covers are shown. */
function useMotionAllowed() {
  const [allowed, setAllowed] = useState(false);

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: no-preference)');
    const update = () => setAllowed(media.matches);

    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  return allowed;
}

function useInView(target: RefObject<Element | null>, enabled: boolean) {
  const [inView, setInView] = useState(false);

  useEffect(() => {
    const element = target.current;
    if (!enabled || !element || typeof IntersectionObserver === 'undefined') {
      setInView(false);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting), { threshold: 0.4 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [target, enabled]);
  return inView;
}

/** Plays a card while the pointer rests on it or it has keyboard focus. */
function usePreviewTrigger() {
  const [active, setActive] = useState(false);

  return {
    active,
    handlers: {
      onPointerEnter: (event: React.PointerEvent) => event.pointerType === 'mouse' && setActive(true),
      onPointerLeave: () => setActive(false),
      onFocus: () => setActive(true),
      onBlur: () => setActive(false),
    },
  };
}

/** The field an example belongs to and the concrete place such an animation is used. */
function Context({ example, t }: { example: Example; t: Messages }) {
  return (
    <span className="example-context">
      <span className="example-domain" data-domain={example.domain}>{t[domainLabels[example.domain]]}</span>
      <span className="example-scene">{t[example.scene]}</span>
    </span>
  );
}

function Tags({ example, t }: { example: Example; t: Messages }) {
  return (
    <span className="example-tags">
      <span className="example-tag is-count">{t.layerCount.replace('{count}', String(example.layers))}</span>
      {example.tags.map(tag => <span className="example-tag" key={tag}>{t[tagLabels[tag]]}</span>)}
    </span>
  );
}

/**
 * The looping recording of a card, mounted only while the card plays. React does not write `muted` as an
 * attribute, so playback is started explicitly.
 */
function LoopVideo({ example, onPlaying }: { example: Example; onPlaying: () => void }) {
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const element = video.current;
    if (element) {
      element.muted = true;
      element.play().catch(() => undefined);
    }
  }, []);

  return (
    <video ref={video} className="example-motion" src={example.video} poster={example.poster}
      width={example.size[0]} height={example.size[1]} muted loop playsInline preload="auto" onPlaying={onPlaying} />
  );
}

/** The full frame of an example: a static cover, plus its recording while it plays. */
function Stage({ example, playing }: { example: Example; playing: boolean }) {
  const [ready, setReady] = useState(false);
  const [width, height] = example.size;

  useEffect(() => {
    if (!playing) {
      setReady(false);
    }
  }, [playing]);

  return (
    <span className="example-frame" style={{ aspectRatio: `${width} / ${height}` }}>
      <span className="example-glow" aria-hidden="true" style={{ backgroundImage: `url(${example.poster})` }} />
      <span className={`example-stage${playing ? ' is-playing' : ''}${ready ? ' is-ready' : ''}`}
        style={{ '--duration': `${example.duration}s` } as CSSProperties}>
        <img src={example.poster} alt="" width={width} height={height} loading="lazy" decoding="async" />
        {playing && <LoopVideo example={example} onPlaying={() => setReady(true)} />}
        <span className="example-play" aria-hidden="true"><Icon name="play" /></span>
        <span className="example-duration" dir="ltr">{example.duration.toFixed(1)}s</span>
        <span className="example-progress" aria-hidden="true" />
      </span>
    </span>
  );
}

type CardProps = {
  example: Example;
  filter: ShowcaseFilter;
  t: Messages;
  motion: boolean;
  /** Play while the card is on screen instead of waiting for hover or focus. */
  auto: boolean;
  onOpen: (id: ExampleId) => void;
};

function Card({ example, filter, t, motion, auto, onOpen }: CardProps) {
  const item = useRef<HTMLLIElement>(null);
  const { active, handlers } = usePreviewTrigger();
  const inView = useInView(item, motion && auto);
  const { side, solo, wide, narrow } = cardLayout(filter, example.id);
  const layout = {
    '--share': wide.share, '--cards': wide.cards,
    '--share-narrow': narrow.share, '--cards-narrow': narrow.cards,
  } as CSSProperties;

  return (
    <li ref={item} className={`example${side ? ' is-side' : ''}${solo ? ' is-solo' : ''}`}
      style={layout}>
      <button type="button" aria-haspopup="dialog" onClick={() => onOpen(example.id)} {...handlers}>
        <Stage example={example} playing={motion && (active || inView)} />
        <span className="example-details">
          <Context example={example} t={t} />
          <span className="example-title">{t[example.title]}</span>
          <span className="example-blurb">{t[example.blurb]}</span>
          <Tags example={example} t={t} />
        </span>
      </button>
    </li>
  );
}

export function Showcase({ t, manual }: HomeContent) {
  const [filter, setFilter] = useState<ShowcaseFilter>('featured');
  // One switch for every view: cards play as they scroll in, and changing the filter keeps the choice.
  const [autoPreview, setAutoPreview] = useState(autoPreviewDefault);
  const [selected, setSelected] = useState<ExampleId>();
  const allFilter = useRef<HTMLButtonElement>(null);
  const motion = useMotionAllowed();
  const guide = <DocsLink to={manual('examples')}>{t.runExamples} <Icon name="arrow" /></DocsLink>;

  return (
    <section id="showcase" className="showcase" aria-labelledby="showcase-title">
      <div className="showcase-heading home-row">
        <h2 id="showcase-title">{t.showcase}</h2>
        {guide}
      </div>
      <p className="showcase-intro">{t.showcaseIntro}</p>
      <div className="showcase-toolbar">
        <div className="showcase-filters" role="group" aria-label={t.showcaseFilters}>
          {showcaseFilters.map(value => (
            <button type="button" key={value} ref={value === 'all' ? allFilter : undefined}
              aria-pressed={filter === value} onClick={() => setFilter(value)}>
              {t[filterLabels[value]]}
              <span className="showcase-count" dir="ltr">{visibleExamples(value).length}</span>
            </button>
          ))}
        </div>
        <button type="button" role="switch" className="showcase-auto" aria-checked={motion && autoPreview} disabled={!motion}
          onClick={() => setAutoPreview(value => !value)}>
          <span className="showcase-switch" aria-hidden="true" />
          {t.autoPreview}
        </button>
      </div>
      <ul className="examples" data-filter={filter}>
        {visibleExamples(filter).map(example => (
          <Card key={example.id} example={example} filter={filter} t={t} motion={motion} auto={autoPreview}
            onOpen={setSelected} />
        ))}
      </ul>
      {filter === 'featured' && (
        <p className="showcase-more">
          <button type="button" onClick={() => {
            setFilter('all');
            allFilter.current?.focus({ preventScroll: true });
          }}>
            {t.showcaseViewAll.replace('{count}', String(examples.length))} <Icon name="arrow" />
          </button>
        </p>
      )}
      {selected && (
        <ExamplePreview example={examples.find(example => example.id === selected) ?? examples[0]} t={t}
          manual={manual} motion={motion}
          onClose={() => setSelected(undefined)}
          onStep={step => setSelected(stepExample(filter, selected, step))} />
      )}
    </section>
  );
}

type PreviewProps = Pick<HomeContent, 't' | 'manual'> & {
  example: Example;
  motion: boolean;
  onClose: () => void;
  onStep: (step: number) => void;
};

function ExamplePreview({ example, t, manual, motion, onClose, onStep }: PreviewProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [width, height] = example.size;
  const title = t[example.title];
  const media = {
    '--poster': `url(${example.poster})`, '--ratio': example.ratio, '--native-width': `${width}px`,
  } as CSSProperties;

  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const shown = previewMedia(example, motion);

  useEffect(() => {
    const element = video.current;
    if (element && shown.autoplay) {
      element.muted = true;
      element.play().catch(() => undefined);
    }
  }, [example.id, shown.autoplay]);

  return (
    <dialog ref={dialog} className={`example-preview${example.ratio >= 1.25 ? ' is-wide' : ''}`}
      aria-labelledby="preview-title" onClose={onClose} onClick={event => {
        if (event.target === event.currentTarget) {
          dialog.current?.close();
        }
      }}>
      <div className="preview-card">
        <header className="home-row">
          <h3 id="preview-title">{title}</h3>
          <div className="preview-nav">
            <button className="home-icon-button" type="button" aria-label={t.previous} onClick={() => onStep(-1)}>
              <Icon name="chevronLeft" />
            </button>
            <button className="home-icon-button" type="button" aria-label={t.next} onClick={() => onStep(1)}>
              <Icon name="chevronRight" />
            </button>
            <button className="home-icon-button" type="button" aria-label={t.close} onClick={() => dialog.current?.close()}>
              <Icon name="close" />
            </button>
          </div>
        </header>
        <div className="preview-body">
          <div className="preview-media" style={media}>
            <video ref={video} key={example.id} autoPlay={shown.autoplay} controls loop muted playsInline
              poster={shown.poster} src={shown.src} width={width} height={height} aria-label={title} />
          </div>
          <div className="preview-info">
            <Context example={example} t={t} />
            <p>{t[example.blurb]}</p>
            <div className="preview-facts">
              <span className="example-tag is-time" dir="ltr"><Icon name="clock" aria-hidden="true" />{example.duration.toFixed(1)}s</span>
              <Tags example={example} t={t} />
              {example.presets.length > 0 && (
                <span className="preview-presets" dir="ltr">
                  {example.presets.map(preset => <code key={preset}>{preset}</code>)}
                </span>
              )}
            </div>
            <div className="preview-links">
              <DocsLink to={manual(example.guide)}>{t.previewGuide} <Icon name="arrow" /></DocsLink>
            </div>
          </div>
        </div>
      </div>
    </dialog>
  );
}
