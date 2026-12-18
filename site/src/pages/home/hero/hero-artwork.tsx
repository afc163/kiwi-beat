import { Icon } from '@galacean/docs-site';
import { useEffect, useRef, useState } from 'react';
import Kiwi from '../../../assets/hero/kiwi.svg?react';
import type { HomeContent } from '../home-content';

const duration = 4;

export function HeroArtwork({ t }: Pick<HomeContent, 't'>) {
  const timeline = useRef<SVGSVGElement>(null);
  const progress = useRef<HTMLInputElement>(null);
  const clock = useRef<HTMLOutputElement>(null);
  const [playing, setPlaying] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  useEffect(() => {
    const svg = timeline.current;
    const slider = progress.current;
    const time = clock.current;

    if (!svg || !slider || !time) {
      return;
    }

    let frame: number;
    const update = () => {
      const seconds = svg.getCurrentTime() % duration;

      slider.value = String(seconds);
      time.value = seconds.toFixed(2) + 's';
      frame = requestAnimationFrame(update);
    };

    if (playing) {
      svg.unpauseAnimations();
      update();
    } else {
      svg.pauseAnimations();
    }

    return () => cancelAnimationFrame(frame);
  }, [playing]);

  return (
    <div className="artwork" dir="ltr">
      <Kiwi ref={timeline} role="img" aria-label={t.mascot} />
      <div className="timeline">
        <button className="home-icon-button" type="button" aria-label={playing ? t.pauseAnimation : t.playAnimation}
          onClick={() => setPlaying(value => !value)}>
          <Icon name={playing ? 'pause' : 'play'} />
        </button>
        <div className="track">
          <input type="range" ref={progress} aria-label={t.seek} min="0" max={duration} step="0.01"
            defaultValue="0" onChange={event => {
              const seconds = event.currentTarget.valueAsNumber;

              setPlaying(false);
              timeline.current?.setCurrentTime(seconds);
              if (clock.current) {
                clock.current.value = seconds.toFixed(2) + 's';
              }
            }} />
        </div>
        <output ref={clock} aria-live="off">0.00s</output>
      </div>
    </div>
  );
}
