import { Icon } from '@galacean/docs-site';
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import Kiwi from '../../../assets/hero/kiwi.svg?react';
import type { HomeContent } from '../home-content';
import { gizmoOpacity, heroTracks, loopSeconds as duration } from './keyframe-tracks';

const ticks = Array.from({ length: duration * 4 + 1 }, (_, index) => index / 4);
const at = (seconds: number) => ({ '--at': seconds / duration }) as CSSProperties;

export function HeroArtwork({ t }: Pick<HomeContent, 't'>) {
  const artwork = useRef<HTMLDivElement>(null);
  const timeline = useRef<SVGSVGElement>(null);
  const hud = useRef<HTMLDivElement>(null);
  const progress = useRef<HTMLInputElement>(null);
  const clock = useRef<HTMLOutputElement>(null);
  const passed = useRef<number[]>([]);
  const [playing, setPlaying] = useState(false);
  const [gizmos, setGizmos] = useState(true);
  const [visible, setVisible] = useState(true);

  // Paints the playhead, time readout, keyframe states and gizmo opacity straight into the DOM (called every
  // frame while playing). The gizmos follow the loop only in motion; a paused or scrubbed frame shows them whole.
  function paint(seconds: number, { moveSlider = true, inMotion = false } = {}) {
    const root = hud.current;

    if (!root) {
      return;
    }
    root.style.setProperty('--time', (seconds / duration).toFixed(5));
    artwork.current?.style.setProperty('--gizmo-opacity', inMotion ? gizmoOpacity(seconds).toFixed(3) : '1');
    if (clock.current) {
      clock.current.value = seconds.toFixed(2) + 's';
    }
    if (moveSlider && progress.current) {
      progress.current.value = String(seconds);
    }
    heroTracks.forEach(({ times }, index) => {
      let count = 0;

      while (count < times.length && times[count] <= seconds + 1e-3) {
        count++;
      }
      if (passed.current[index] === count) {
        return;
      }
      passed.current[index] = count;
      root.querySelectorAll<HTMLElement>(`[data-lane="${index}"] > i`).forEach((key, keyIndex) => {
        key.dataset.state = keyIndex < count - 1 ? 'passed' : keyIndex === count - 1 ? 'active' : 'ahead';
      });
    });
  }

  // Starts paused (also the server markup); plays on mount unless the visitor prefers reduced motion.
  useLayoutEffect(() => {
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setPlaying(true);
    }
  }, []);

  // Off screen the drawing keeps its own clock, but nothing is painted into the HUD.
  useEffect(() => {
    const element = artwork.current;

    if (!element || typeof IntersectionObserver === 'undefined') {
      return;
    }
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));

    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const svg = timeline.current;

    if (!svg) {
      return;
    }
    let frame = 0;
    const update = () => {
      paint(svg.getCurrentTime() % duration, { inMotion: true });
      frame = requestAnimationFrame(update);
    };

    if (playing) {
      svg.unpauseAnimations();
      if (visible) {
        update();
      }
    } else {
      const seconds = svg.getCurrentTime();

      svg.pauseAnimations();
      paint(seconds > duration ? seconds % duration : seconds);
    }
    return () => cancelAnimationFrame(frame);
  }, [playing, visible]);

  return (
    <div className="artwork" ref={artwork} dir="ltr" data-gizmos={gizmos ? 'on' : 'off'}
      data-playing={playing ? 'true' : 'false'}>
      <Kiwi ref={timeline} role="img" aria-label={t.mascot} />
      <div className="hud" ref={hud}>
        <div className="hud-transport">
          <button className="hud-button" type="button" aria-label={playing ? t.pauseAnimation : t.playAnimation}
            onClick={() => setPlaying(value => !value)}>
            <Icon name={playing ? 'pause' : 'play'} />
          </button>
          <output ref={clock} aria-live="off">0.00s</output>
          <button className="hud-button hud-gizmos" type="button" aria-pressed={gizmos} aria-label={t.gizmos}
            title={t.gizmos} onClick={() => setGizmos(value => !value)}>
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path className="hud-gizmos-bounds" d="M5 2.5h6M5 13.5h6M2.5 5v6M13.5 5v6" />
              <path d="M1.5 1.5h2v2h-2zM12.5 1.5h2v2h-2zM1.5 12.5h2v2h-2zM12.5 12.5h2v2h-2z" />
              <path d="M5.5 10.5C6.5 6.5 9.5 9.5 10.5 5.5" />
            </svg>
          </button>
        </div>
        <div className="hud-ruler" aria-hidden="true">
          {ticks.map(tick => Number.isInteger(tick)
            ? <b key={tick} style={at(tick)}>{tick}s</b>
            : <i key={tick} style={at(tick)} />)}
        </div>
        <ul className="hud-tracks" role="list" aria-label={t.keyframeTracks}>
          {heroTracks.map(({ id, times }, index) => (
            <li key={id}>
              <code>{id}</code>
              <span className="hud-lane" data-lane={index} aria-hidden="true">
                {times.map(time => <i key={time} style={at(time)} />)}
              </span>
            </li>
          ))}
        </ul>
        <div className="hud-scrub">
          <input type="range" ref={progress} aria-label={t.seek} min="0" max={duration} step="0.01"
            defaultValue="0" onChange={event => {
              const seconds = event.currentTarget.valueAsNumber;

              setPlaying(false);
              timeline.current?.setCurrentTime(seconds);
              paint(seconds, { moveSlider: false });
            }} />
          <span className="hud-playhead" aria-hidden="true" />
        </div>
      </div>
    </div>
  );
}
