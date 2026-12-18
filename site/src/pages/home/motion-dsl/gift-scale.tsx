import { useState } from 'react';
import segment from '../../../assets/examples/gift-scale.json';
import type { HomeContent } from '../home-content';
import './gift-scale.css';

// The third scale segment of "gift" in examples/particles/celebration-gift/make_raw.py.
const initialSquash = Math.round((segment.end[0] - 1) * 100);

export function GiftScale({ t }: Pick<HomeContent, 't'>) {
  const [squash, setSquash] = useState(initialSquash);
  const x = (100 + squash) / 100;
  const y = (100 - squash) / 100;

  return (
    <figure className="gift-scale">
      <figcaption>
        <code dir="ltr">gift.scale.animation[2]</code>
        <span dir="ltr">{segment.t[1]} s</span>
      </figcaption>
      <div className="scale-example" dir="ltr">
        <div className="scale-stage">
          <img src="https://mdn.alipayobjects.com/rms/uri/file/as/d6adce48/examples/gift.webp" width="377" height="392"
            alt={t.gift} loading="lazy" style={{ transform: `scale(${x}, ${y})` }} />
        </div>
        <pre><code>{`{
  "t": [${segment.t.join(', ')}],
  "start": [${segment.start.join(', ')}],
`}<strong>{`  "end": [${x.toFixed(2)}, ${y.toFixed(2)}, ${segment.end[2]}],`}</strong>{`
  "easing": [${segment.easing.join(', ')}]
}`}</code></pre>
      </div>
      <div className="scale-controls">
        <label htmlFor="gift-squash">{t.squash}</label>
        <output htmlFor="gift-squash" dir="ltr">{squash}%</output>
        <input id="gift-squash" type="range" min="0" max="30" value={squash}
          aria-valuetext={`${squash}%`} onChange={event => setSquash(event.currentTarget.valueAsNumber)} />
        <button type="button" onClick={() => setSquash(initialSquash)} disabled={squash === initialSquash}>
          {t.resetSquash}
        </button>
      </div>
    </figure>
  );
}
