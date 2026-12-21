/** Length of the "replay drop" preview in the gift lab, in milliseconds. */
export const dropDuration = 800;

/**
 * Keyframes for the gift lab's landing preview: fall while stretched, touch down, squash by `squash`
 * percent (the slider value), overshoot into a stretch, settle and rest at scale 1. The element scales
 * about its base (`transform-origin: 50% 100%`), so the squash spreads along the floor.
 */
export function dropKeyframes(squash: number): Keyframe[] {
  const s = squash / 100;
  const scale = (x: number, y: number) => `scale(${(1 + x).toFixed(3)}, ${(1 + y).toFixed(3)})`;

  return [
    { offset: 0, transform: `translateY(-24%) ${scale(-0.04, 0.06)}`, easing: 'cubic-bezier(.55, 0, .9, .45)' },
    { offset: 0.38, transform: `translateY(0) ${scale(-0.06, 0.08)}`, easing: 'cubic-bezier(.2, .7, .3, 1)' },
    { offset: 0.52, transform: `translateY(0) ${scale(s, -s)}`, easing: 'cubic-bezier(.3, 0, .3, 1)' },
    { offset: 0.7, transform: `translateY(0) ${scale(-s * 0.45, s * 0.5)}`, easing: 'cubic-bezier(.4, 0, .4, 1)' },
    { offset: 0.85, transform: `translateY(0) ${scale(s * 0.15, -s * 0.15)}`, easing: 'cubic-bezier(.4, 0, .4, 1)' },
    { offset: 1, transform: 'translateY(0) scale(1, 1)' },
  ];
}
