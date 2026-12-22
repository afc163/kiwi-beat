import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

function css(path: string) {
  return readFileSync(new URL(`../src/pages/home/${path}`, import.meta.url), 'utf8');
}

/** Character ranges of the `@media (prefers-reduced-motion: no-preference)` blocks. */
function motionBlocks(source: string) {
  const blocks: [number, number][] = [];

  for (const match of source.matchAll(/@media \(prefers-reduced-motion: no-preference\)\s*\{/gu)) {
    let depth = 1;
    let index = (match.index ?? 0) + match[0].length;

    while (depth > 0 && index < source.length) {
      depth += source[index] === '{' ? 1 : source[index] === '}' ? -1 : 0;
      index++;
    }
    blocks.push([match.index ?? 0, index]);
  }
  return blocks;
}

it.each(['workflow/workflow.css', 'showcase/showcase.css'])('loops every animation in %s and only runs it without reduced motion', path => {
  const source = css(path);
  const blocks = motionBlocks(source);
  const animations = Array.from(source.matchAll(/animation:\s*([^;]+);/gu));

  expect(animations.length).toBeGreaterThan(0);
  for (const animation of animations) {
    const at = animation.index ?? 0;

    expect(animation[1], `${path}: ${animation[1]}`).toMatch(/\binfinite\b/u);
    expect(blocks.some(([start, end]) => at > start && at < end), `${path}: ${animation[1]}`).toBe(true);
  }
});
