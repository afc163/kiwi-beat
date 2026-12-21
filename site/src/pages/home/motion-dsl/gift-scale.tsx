import { Icon } from '@galacean/docs-site';
import { useEffect, useRef, useState } from 'react';
import segment from '../../../assets/examples/gift-scale.json';
import type { HomeContent } from '../home-content';
import { dropDuration, dropKeyframes } from './drop';
import './gift-scale.css';

// The third scale segment of "gift" in examples/particles/celebration-gift/make_raw.py.
const initialSquash = Math.round((segment.end[0] - 1) * 100);

export function GiftScale({ t }: Pick<HomeContent, 't'>) {
  const [squash, setSquash] = useState(initialSquash);
  // The still image shows the landing pose being edited; after a replay it rests at 1.0 until the slider moves.
  const [resting, setResting] = useState(false);
  const gift = useRef<HTMLImageElement>(null);
  const shadow = useRef<HTMLSpanElement>(null);
  const value = useRef<HTMLElement>(null);
  const playback = useRef<Animation[]>([]);
  const x = (100 + squash) / 100;
  const y = (100 - squash) / 100;

  useEffect(() => () => playback.current.forEach(animation => animation.cancel()), []);

  function replay() {
    playback.current.forEach(animation => animation.cancel());
    setResting(true);
    if (!gift.current?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      return;
    }
    const s = squash / 100;
    const timing = { duration: dropDuration, fill: 'none' } as const;

    playback.current = [
      gift.current.animate(dropKeyframes(squash), timing),
      ...(shadow.current ? [shadow.current.animate([
        { offset: 0, transform: 'scaleX(.45)', opacity: 0.25 },
        { offset: 0.38, transform: 'scaleX(1)', opacity: 0.9 },
        { offset: 0.52, transform: `scaleX(${(1 + s * 1.2).toFixed(3)})`, opacity: 1 },
        { offset: 1, transform: 'scaleX(1)', opacity: 0.75 },
      ], timing)] : []),
      ...(value.current ? [value.current.animate([
        { offset: 0, boxShadow: '0 0 0 0 transparent' },
        { offset: 0.42, boxShadow: '0 0 0 0 transparent' },
        { offset: 0.52, boxShadow: '0 0 0 3px var(--kiwi)' },
        { offset: 1, boxShadow: '0 0 0 0 transparent' },
      ], timing)] : []),
    ];
  }

  return (
    <figure className="gift-scale">
      <figcaption>
        <code dir="ltr">gift.scale.animation[2]</code>
        <span dir="ltr">{segment.t[1]} s</span>
      </figcaption>
      <div className="scale-example" dir="ltr">
        <div className="scale-stage">
          <span className="scale-shadow" ref={shadow} aria-hidden="true" />
          <img ref={gift} src="https://mdn.alipayobjects.com/rms/uri/file/as/d6adce48/examples/gift.webp" width="377" height="392"
            alt={t.gift} loading="lazy" style={{ transform: resting ? 'scale(1, 1)' : `scale(${x}, ${y})` }} />
        </div>
        <pre><code>{`{
  "t": [${segment.t.join(', ')}],
  "start": [${segment.start.join(', ')}],
`}<strong ref={value}>{`  "end": [${x.toFixed(2)}, ${y.toFixed(2)}, ${segment.end[2]}],`}</strong>{`
  "easing": [${segment.easing.join(', ')}]
}`}</code></pre>
      </div>
      <div className="scale-controls">
        <label htmlFor="gift-squash">{t.squash}</label>
        <output htmlFor="gift-squash" dir="ltr">{squash}%</output>
        <input id="gift-squash" type="range" min="0" max="30" value={squash}
          aria-valuetext={`${squash}%`}
          onChange={event => {
            setSquash(event.currentTarget.valueAsNumber);
            setResting(false);
          }}
          onPointerUp={replay}
          onKeyUp={event => {
            if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'].includes(event.key)) {
              replay();
            }
          }} />
        <div className="scale-actions">
          <button type="button" className="scale-replay" onClick={replay}>
            <Icon name="refresh" aria-hidden="true" />{t.replayDrop}
          </button>
          <button type="button" onClick={() => {
            setSquash(initialSquash);
            setResting(false);
          }} disabled={squash === initialSquash}>
            {t.resetSquash}
          </button>
        </div>
      </div>
    </figure>
  );
}
