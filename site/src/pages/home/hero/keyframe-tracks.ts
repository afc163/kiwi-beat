import kiwiSource from '../../../assets/hero/kiwi.svg?raw';

/** Length of the shared loop the hero drawing and its timeline HUD are built on, in seconds. */
export const loopSeconds = 4;

export interface KeyframeTrack {
  /** Identifier shown in the HUD, taken from the `data-track` attribute in the drawing. */
  id: string;
  /** Keyframe times within one loop, ascending, in seconds (the loop end is the next loop's start). */
  times: readonly number[];
}

const animationTag = /<animate(?:Transform)?\s[^>]*>/gu;

function attribute(tag: string, name: string) {
  return new RegExp(`\\s${name}="([^"]*)"`, 'u').exec(tag)?.[1];
}

function seconds(value: string) {
  const match = /^(\d+(?:\.\d+)?|\.\d+)(ms|s)$/u.exec(value.trim());

  if (!match) {
    throw new Error(`Unsupported SMIL duration "${value}"`);
  }
  return Number(match[1]) / (match[2] === 'ms' ? 1000 : 1);
}

/**
 * Reads the keyframe times of every SMIL animation tagged with `data-track` straight from the SVG source,
 * so the HUD shows the keyframes the drawing really uses: each animation repeats `loop / dur` times per loop
 * and contributes `(repeat + keyTime) * dur` for every key time.
 */
export function keyframeTracks(svg: string, loop = loopSeconds): KeyframeTrack[] {
  const tracks = new Map<string, Set<number>>();

  for (const [tag] of svg.matchAll(animationTag)) {
    const id = attribute(tag, 'data-track');

    if (!id) {
      continue;
    }
    const duration = seconds(attribute(tag, 'dur') ?? '');
    const repeats = Math.round(loop / duration);

    if (repeats < 1 || Math.abs(repeats * duration - loop) > 1e-6) {
      throw new Error(`${id}: dur ${duration}s does not divide the ${loop}s loop`);
    }
    const values = (attribute(tag, 'values') ?? '').split(';');
    const keyTimes = attribute(tag, 'keyTimes')?.split(';').map(Number)
      ?? values.map((_, index) => index / Math.max(values.length - 1, 1));
    const times = tracks.get(id) ?? new Set<number>();

    tracks.set(id, times);
    for (let repeat = 0; repeat < repeats; repeat++) {
      for (const keyTime of keyTimes) {
        const time = Math.round((repeat + keyTime) * duration * 1000) / 1000;

        if (time < loop) {
          times.add(time);
        }
      }
    }
  }
  return Array.from(tracks, ([id, times]) => ({ id, times: Array.from(times).sort((a, b) => a - b) }));
}

export const heroTracks = keyframeTracks(kiwiSource);

/**
 * How visible the layer bounds, anchor and motion path are while the loop plays: hidden during the first
 * hop so the drawing reads on its own, faded in for the second hop, and faded out again before the loop
 * restarts, so the cycle joins without a jump.
 */
export const gizmoWindow = { fadeIn: [1.75, 2], fadeOut: [3.6, 3.92] } as const;

export function gizmoOpacity(seconds: number) {
  const { fadeIn, fadeOut } = gizmoWindow;
  const time = ((seconds % loopSeconds) + loopSeconds) % loopSeconds;

  if (time <= fadeIn[0] || time >= fadeOut[1]) {
    return 0;
  }
  if (time < fadeIn[1]) {
    return (time - fadeIn[0]) / (fadeIn[1] - fadeIn[0]);
  }
  return time <= fadeOut[0] ? 1 : (fadeOut[1] - time) / (fadeOut[1] - fadeOut[0]);
}
