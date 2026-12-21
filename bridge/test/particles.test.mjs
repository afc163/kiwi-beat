// Particle Layers in convert.mjs and validate.mjs. Run with `npm test` (needs `npm install`).
// The GE scenes are written here by hand after @galacean/effects-specification (invented ids,
// sizes and timings) and the texture is a 16x16 PNG built without any image library; the last
// test converts the built-in presets of the Python package (kiwibeat/presets/particles).
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import zlib from 'node:zlib';

const BRIDGE = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const require = createRequire(path.join(BRIDGE, 'package.json'));

function run(script, args) {
  const done = spawnSync(process.execPath, [path.join(BRIDGE, script), ...args], { encoding: 'utf8' });
  const line = done.stdout.trim().split('\n').pop();
  return { status: done.status, result: line ? JSON.parse(line) : null, stderr: done.stderr };
}

function workspace(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kiwibeat-particles-test-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function write(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, typeof value === 'string' || Buffer.isBuffer(value) ? value : JSON.stringify(value));
  return file;
}

// A 16x16 RGBA PNG: a soft white dot on a transparent background.
function dotPng() {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type, 'latin1'), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(zlib.crc32(body) >>> 0, body.length + 4);
    return out;
  };
  const size = 16;
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0); header.writeUInt32BE(size, 4); header[8] = 8; header[9] = 6;
  const rows = [];
  for (let y = 0; y < size; y += 1) {
    rows.push(0);  // filter: none
    for (let x = 0; x < size; x += 1) {
      const d = Math.hypot(x - 7.5, y - 7.5) / 7.5;
      rows.push(255, 255, 255, Math.round(255 * Math.max(0, 1 - d)));
    }
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', zlib.deflateSync(Buffer.from(rows))), chunk('IEND', Buffer.alloc(0)),
  ]);
}

const ref = (id) => ({ id });

// A GE 3.6 scene with one particle system ("sparks", item "spark-item") using textures/dot.png.
function particleScene() {
  return {
    version: '3.6', playerVersion: { web: '2.11.0', native: '' }, type: 'ge', compositionId: 'spark-comp',
    compositions: [{
      id: 'spark-comp', name: 'sparks', duration: 2, startTime: 0, endBehavior: 5, previewSize: [400, 300],
      camera: { fov: 60, far: 40, near: 0.1, clipMode: 1, position: [0, 0, 8], rotation: [0, 0, 0] },
      items: [ref('spark-item')], components: [ref('spark-comp-component')],
    }],
    images: [{ id: 'spark-image', url: 'textures/dot.png' }],
    textures: [{ id: 'spark-texture', dataType: 'Texture', source: ref('spark-image'), flipY: true }],
    items: [{
      id: 'spark-item', name: 'sparks', duration: 2, type: '2', visible: true, endBehavior: 0, delay: 0,
      transform: { position: { x: 0, y: 0, z: 0 }, eulerHint: { x: 0, y: 0, z: 0 }, scale: { x: 1, y: 1, z: 1 } },
      components: [ref('spark-system')], dataType: 'VFXItemData',
    }],
    components: [
      {
        id: 'spark-system', dataType: 'ParticleSystem', item: ref('spark-item'),
        shape: { type: 2, angle: 25, radius: 0.4, arc: 360, arcMode: 0 },
        options: {
          maxCount: 30, startLifetime: [4, [1, 1.5]], startSize: [4, [0.1, 0.2]], sizeAspect: [0, 1],
          startColor: [8, [1, 0.9, 0.4, 1]],
        },
        renderer: { renderMode: 1, texture: ref('spark-texture') },
        emission: { rateOverTime: [0, 0], bursts: [{ time: 0, count: 20, cycles: 1, interval: 0 }] },
        positionOverLifetime: { startSpeed: [4, [1, 2]], gravity: [0, -1, 0], gravityOverLifetime: [0, 1] },
      },
      {
        id: 'spark-comp-component', dataType: 'CompositionComponent', item: ref('spark-comp'),
        items: [ref('spark-item')], timelineAsset: ref('spark-timeline'),
        sceneBindings: [{ key: ref('spark-binding-track'), value: ref('spark-item') }],
      },
    ],
    materials: [], shaders: [], geometries: [], animations: [], plugins: [],
    miscs: [
      { id: 'spark-timeline', dataType: 'TimelineAsset', tracks: [ref('spark-binding-track')] },
      { id: 'spark-binding-track', dataType: 'ObjectBindingTrack', children: [ref('spark-activation-track')], clips: [] },
      { id: 'spark-activation-track', dataType: 'ActivationTrack', children: [], clips: [ref('spark-activation')] },
      { id: 'spark-activation', dataType: 'ActivationPlayableAsset', start: 0, duration: 2, endBehavior: 0 },
    ],
  };
}

// The same system in the pre-3.0 layout (items inside the composition, numeric item id "7").
function legacyScene(withParticle = true) {
  return {
    version: '2.2', playerVersion: { web: '1.6.0', native: '' }, type: 'ge', compositionId: '1',
    compositions: [{
      id: '1', name: 'sparks', duration: 2, startTime: 0, endBehavior: 1, previewSize: [400, 300],
      camera: { fov: 60, far: 40, near: 0.1, clipMode: 1, position: [0, 0, 8], rotation: [0, 0, 0] },
      items: withParticle ? [{
        id: '7', name: 'sparks', duration: 2, type: '2', visible: true, endBehavior: 4, delay: 0,
        transform: { position: [0, 0, 0], rotation: [0, 0, 0], scale: [1, 1, 1] },
        content: {
          shape: { type: 1, radius: 0.5, arc: 360, arcMode: 0 },
          options: { maxCount: 30, startLifetime: [4, [1, 1.5]], startSize: [4, [0.1, 0.2]], sizeAspect: [0, 1], startColor: [8, [1, 1, 1, 1]] },
          renderer: { renderMode: 1, texture: 0 },
          emission: { rateOverTime: [0, 0], bursts: [{ time: 0, count: 20, cycles: 1, interval: 0 }] },
          positionOverLifetime: { startSpeed: [4, [1, 2]], gravity: [0, -1, 0], gravityOverLifetime: [0, 1] },
        },
      }] : [],
    }],
    images: [{ url: 'textures/dot.png', webp: '' }], shapes: [], plugins: [], requires: [],
  };
}

const STATIC = {
  rotation: { a: false, value: [0, 0, 0] }, scale: { a: false, value: [1, 1, 1] },
  anchor: { a: false, value: [0, 0, 0] }, opacity: { a: false, value: 1 },
};

// An image layer and a Particle Layer "sparks" as the particle contract writes it: the GE
// source's shape form, which design-bridge rejects as it is (no "shape" name).
function particleDsl(imageUrl) {
  return {
    meta: { name: 'Particles', duration: 3, fps: 30, width: 400, height: 300, loop: true, background_color: '#102030' },
    layers: [
      {
        id: 'picture', name: 'picture', type: 'layer', width: 16, height: 16, time_range: [0, 3],
        description: { self: 'picture', composite: 'picture' },
        asset: { url: imageUrl, source: 'user', format: 'png', prompt: '' },
        position: { a: false, value: [60, 60, 0] }, ...STATIC,
      },
      {
        id: 'sparks', name: 'sparks', type: 'particle', width: 200, height: 150,
        description: { self: 'sparks', composite: 'sparks in the middle' },
        position: { a: false, value: [200, 150, 1] },
        particle: {
          shape: { type: 2, angle: 25, radius: 0.4, arc: 360, arcMode: 0 },
          options: { maxCount: 30, startLifetime: [4, [1, 1.5]] },
          emission: { rateOverTime: [0, 0], bursts: [{ time: 0, count: 20, cycles: 0, interval: 1 }] },
        },
      },
    ],
  };
}

// <dir>/scene/sparks.ge.json + textures/dot.png, the DSL and an image; returns paths.
function fixture(dir, scene = particleScene()) {
  const png = dotPng();
  write(path.join(dir, 'scene', 'textures', 'dot.png'), png);
  const ge = write(path.join(dir, 'scene', 'sparks.ge.json'), scene);
  const image = write(path.join(dir, 'picture.png'), png);
  const dsl = write(path.join(dir, 'dsl.json'), particleDsl(pathToFileURL(image).href));
  return { png, ge, dsl, out: path.join(dir, 'out') };
}

function sources(dir, list) {
  return write(path.join(dir, 'sources.json'), list);
}

function pageData(file) {
  const html = fs.readFileSync(file, 'utf8');
  return JSON.parse(/<script type="application\/json" id="kiwibeat-data">(.*?)<\/script>/s.exec(html)[1]);
}

test('convert binds a particle layer to its GE source and copies the texture', (t) => {
  const dir = workspace(t);
  const f = fixture(dir);
  const before = fs.readFileSync(f.dsl, 'utf8');
  const { status, result } = run('convert.mjs', ['--input', f.dsl, '--out', f.out, '--particle-sources', sources(dir, [{
    ge_source: f.ge, bindings: { sparks: 'spark-item' }, authoring_bounds: [100, 75, 200, 150],
    texture_fills: { 'spark-item': 0.4 }, label: 'hand-written sparks',
  }])]);
  assert.equal(status, 0);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.skipped, {});
  const p = result.particles;
  assert.equal(p.count, 1);
  assert.deepEqual(p.bound.map((row) => [row.layer, row.source, row.ge_item]), [['sparks', 'hand-written sparks', 'spark-item']]);
  assert.deepEqual(p.unbound, []);
  assert.equal(p.lottie, 'not_rendered');
  assert.equal(p.sources[0].version, '3.6');
  assert.equal(p.sources[0].upgraded_from, null);
  // The size compensation and texture fill notes of design-bridge come back; the given fill is used.
  const codes = p.diagnostics.map((item) => item.code);
  assert.ok(codes.includes('GE_PARTICLE_SIZE_COMPENSATION'), codes.join());
  assert.ok(p.diagnostics.some((item) => item.code === 'GE_PARTICLE_TEXTURE_FILL' && /source: given/.test(item.message)));
  // What was normalised in the copy that was converted; the input file is untouched.
  assert.deepEqual(p.normalized, [{ layer: 'sparks', path: 'particle.shape', rule: 'shape_parsed' }]);
  assert.equal(fs.readFileSync(f.dsl, 'utf8'), before);

  // GE: the particle system is there, its texture copied into assets/ and referenced relatively.
  const ge = JSON.parse(fs.readFileSync(result.files.ge, 'utf8'));
  assert.ok(ge.items.some((item) => item.type === '2' && item.name === 'sparks'));
  const urls = ge.images.map((image) => image.url);
  assert.equal(urls.length, 2);
  assert.ok(urls.every((url) => /^assets\/\d\d-(picture|dot)\.png$/.test(url)), urls.join());
  for (const url of urls) assert.ok(fs.readFileSync(path.join(f.out, url)).equals(f.png));
  assert.deepEqual(p.sources[0].textures, [urls.find((url) => url.endsWith('-dot.png'))]);
  assert.ok(!fs.readFileSync(result.files.ge, 'utf8').includes('file:'));

  // Lottie leaves the Particle Layer out (no particle system) and says so once.
  const lottie = JSON.parse(fs.readFileSync(result.files.lottie, 'utf8'));
  const names = lottie.layers.map((layer) => layer.nm);
  assert.ok(names.includes('picture') && !names.includes('sparks'), names.join());
  assert.ok(!(lottie.assets || []).some((asset) => asset.layers), 'no empty precomposition for the particles');
  assert.ok(!result.diagnostics.lottie.some((text) => /particle/.test(text)));

  // The preview embeds the texture and knows about the particles.
  const data = pageData(result.files.preview);
  assert.ok(data.ge.images.every((image) => image.url.startsWith('data:image/png;base64,')));
  assert.equal(data.particles.count, 1);
  assert.equal(data.particles.ge_skipped, null);
  assert.ok(!JSON.stringify(data).includes(dir), 'no local path in the page');
});

test('a particle layer without a source: Lottie is written, GE is skipped naming the layer', (t) => {
  const dir = workspace(t);
  const f = fixture(dir);
  const { status, result } = run('convert.mjs', ['--input', f.dsl, '--out', f.out]);
  assert.equal(status, 0);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(Object.keys(result.files).sort(), ['lottie', 'preview']);
  assert.match(result.skipped.ge, /no particle source for particle layer sparks/);
  assert.deepEqual(result.particles.unbound, [{ layer: 'sparks', reason: 'no_source', message: 'no particle source binds particle layer sparks' }]);
  assert.equal(result.particles.lottie, 'not_rendered');
  assert.ok(!fs.existsSync(path.join(f.out, 'ge.json')));
  const data = pageData(result.files.preview);
  assert.equal(data.ge, null);
  assert.match(data.particles.ge_skipped, /sparks/);
});

test('validate checks the copy convert converts, with or without sources', (t) => {
  const dir = workspace(t);
  const f = fixture(dir);
  const { validateDSL } = require('@galacean/dsl-ir');
  const raw = JSON.parse(fs.readFileSync(f.dsl, 'utf8'));
  assert.ok(validateDSL(raw).errors.some((issue) => issue.code === 'PT009'), 'design-bridge rejects the contract form as it is');

  const plain = run('validate.mjs', [f.dsl]);
  assert.equal(plain.status, 0);
  assert.equal(plain.result.ok, true, JSON.stringify(plain.result));
  assert.deepEqual(plain.result.normalized, [{ layer: 'sparks', path: 'particle.shape', rule: 'shape_parsed' }]);

  // A shape design-bridge cannot read (a cone without its angle): dropped from the copy without
  // sources, the bound system's shape with them; convert agrees either way.
  delete raw.layers[1].particle.shape.angle;
  const broken = write(path.join(dir, 'broken.json'), raw);
  const list = sources(dir, [{ ge_source: f.ge, bindings: { sparks: 'spark-item' } }]);
  const without = run('validate.mjs', [broken]).result;
  assert.equal(without.ok, true, JSON.stringify(without));
  assert.ok(without.normalized.some((row) => row.rule === 'shape_dropped'));
  const withSources = run('validate.mjs', [broken, '--particle-sources', list]).result;
  assert.equal(withSources.ok, true);
  assert.ok(withSources.normalized.some((row) => row.rule === 'shape_from_source'));
  const converted = run('convert.mjs', ['--input', broken, '--out', f.out, '--particle-sources', list]).result;
  assert.equal(converted.ok, true, JSON.stringify(converted));
  assert.deepEqual(converted.validation.normalized, withSources.normalized);
  assert.ok(converted.files.ge);

  // Anything else fails both, with the same errors: a real mistake, and the numeric strings and
  // interval-less repeating bursts the Python side rewrites (core/bridge_compat.py), not this one.
  for (const [name, edit, code] of [
    ['negative count', (p) => { p.emission.bursts[0].count = -5; }, 'PT004'],
    ['numeric string', (p) => { p.options.maxCount = '30'; }, 'PT007'],
    ['repeating burst without interval', (p) => { p.emission.bursts[0].interval = 0; }, 'PT004'],
  ]) {
    const copy = structuredClone(raw);
    edit(copy.layers[1].particle);
    const file = write(path.join(dir, 'mistake.json'), copy);
    const checked = run('validate.mjs', [file]).result;
    const refused = run('convert.mjs', ['--input', file, '--out', path.join(dir, 'mistake-out')]).result;
    assert.equal(checked.ok, false, name);
    assert.equal(refused.ok, false, name);
    assert.equal(refused.error_kind, 'validation', name);
    assert.deepEqual(refused.validation.errors, checked.errors, name);
    assert.ok(checked.errors.some((issue) => issue.code === code), name);
    assert.ok(!fs.existsSync(path.join(dir, 'mistake-out')), name);
  }
});

test('a GE scene older than 3.5 is upgraded with the player; an empty one is refused', (t) => {
  const dir = workspace(t);
  const f = fixture(dir, legacyScene());
  const { result } = run('convert.mjs', ['--input', f.dsl, '--out', f.out, '--particle-sources',
    sources(dir, [{ ge_source: f.ge, bindings: { sparks: '7' } }])]);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.skipped, {});
  assert.equal(result.particles.sources[0].upgraded_from, '2.2');
  assert.deepEqual(result.particles.bound.map((row) => row.layer), ['sparks']);
  const ge = JSON.parse(fs.readFileSync(result.files.ge, 'utf8'));
  assert.ok(ge.items.some((item) => item.type === '2'));

  // Without design-bridge-visible particle systems (also after the upgrade): refused, GE skipped.
  write(f.ge, legacyScene(false));
  const empty = run('convert.mjs', ['--input', f.dsl, '--out', f.out, '--particle-sources',
    sources(dir, [{ ge_source: f.ge, bindings: { sparks: '7' } }])]).result;
  assert.equal(empty.ok, true, JSON.stringify(empty));
  assert.match(empty.particles.sources[0].error, /has no particle system design-bridge can import/);
  assert.equal(empty.particles.unbound[0].reason, 'source_error');
  assert.match(empty.skipped.ge, /particle layer sparks: .*no particle system/);
  assert.ok(empty.files.lottie && !empty.files.ge);
});

test('a binding to an item that is not a particle system leaves the layer unbound', (t) => {
  const dir = workspace(t);
  const f = fixture(dir);
  const { result } = run('convert.mjs', ['--input', f.dsl, '--out', f.out, '--particle-sources',
    sources(dir, [{ ge_source: f.ge, bindings: { sparks: 'no-such-item', elsewhere: 'spark-item' } }])]);
  assert.equal(result.ok, true);
  assert.equal(result.particles.unbound[0].reason, 'source_error');
  assert.match(result.skipped.ge, /GE item no-such-item is not a particle system/);
  assert.deepEqual(result.particles.unused.map((row) => row.layer), ['elsewhere']);
});

test('a malformed --particle-sources file is a usage error', (t) => {
  const dir = workspace(t);
  const f = fixture(dir);
  for (const [list, message] of [
    [{ ge_source: f.ge }, /must hold a JSON list/],
    [[{ ge_source: 'relative.json', bindings: { sparks: 'spark-item' } }], /absolute path/],
    [[{ ge_source: f.ge, bindings: {} }], /bindings/],
    [[{ ge_source: f.ge, bindings: { sparks: 'spark-item' }, authoring_bounds: [0, 0, 0, 10] }], /authoring_bounds/],
    [[{ ge_source: f.ge, bindings: { sparks: 'spark-item' }, texture_fills: { x: 2 } }], /texture_fills/],
  ]) {
    const done = run('convert.mjs', ['--input', f.dsl, '--out', f.out, '--particle-sources', sources(dir, list)]);
    assert.equal(done.status, 2);
    assert.equal(done.result.error_kind, 'usage');
    assert.match(done.result.error, message);
    assert.ok(!fs.existsSync(f.out));
  }
});

// The built-in particle presets of the Python package (kiwibeat/presets/particles/<id>): each GE
// scene converts as the particle source of its own request item, as `kiwibeat convert` passes it.
const PRESETS = path.join(BRIDGE, '..', 'kiwibeat', 'presets', 'particles');
const PRESET_IDS = ['ambient_dust', 'bubbles', 'confetti', 'fire_embers', 'golden_rain', 'neon_pixels',
  'petal_breeze', 'snow_drift', 'sparkle_burst'];

test('every built-in preset converts with its own GE scene as the particle source',
  { skip: !fs.existsSync(PRESETS) && 'no preset folder next to the bridge' }, async (t) => {
    const found = fs.readdirSync(PRESETS).filter((name) => fs.existsSync(path.join(PRESETS, name, 'preset.json')));
    assert.deepEqual(found.sort(), PRESET_IDS);
    for (const id of PRESET_IDS) {
      await t.test(id, (st) => {
        const folder = path.join(PRESETS, id);
        const preset = JSON.parse(fs.readFileSync(path.join(folder, 'preset.json'), 'utf8'));
        const geSource = path.join(folder, preset.ge_source);
        const scene = JSON.parse(fs.readFileSync(geSource, 'utf8'));
        const dir = workspace(st);
        const image = write(path.join(dir, 'picture.png'), dotPng());
        const [width, height] = preset.default_size;
        const dsl = write(path.join(dir, 'dsl.json'), {
          meta: { name: id, duration: 3, fps: 30, width, height, loop: true },
          layers: [
            {
              id: 'picture', name: 'picture', type: 'layer', width: 16, height: 16, time_range: [0, 3],
              description: { self: 'picture', composite: 'picture' },
              asset: { url: pathToFileURL(image).href, source: 'user', format: 'png', prompt: '' },
              position: { a: false, value: [60, 60, 0] }, ...STATIC,
            },
            ...preset.particle_effect.particle_layers,
          ],
        });
        const out = path.join(dir, 'out');
        const { status, result } = run('convert.mjs', ['--input', dsl, '--out', out, '--particle-sources', sources(dir, [{
          ge_source: geSource, bindings: preset.bindings, authoring_bounds: preset.authoring_bounds,
          texture_fills: preset.texture_fills, label: `preset ${id}`,
        }])]);
        assert.equal(status, 0);
        assert.equal(result.ok, true, JSON.stringify(result));
        assert.deepEqual(result.skipped, {});
        const p = result.particles;
        const systems = Object.keys(preset.bindings).length;
        assert.equal(p.count, systems);
        assert.deepEqual(Object.fromEntries(p.bound.map((row) => [row.layer, row.ge_item])), preset.bindings);
        assert.deepEqual(p.unbound, []);
        // The request item's shape is already in design-bridge's form: nothing to normalise.
        assert.deepEqual(p.normalized, []);
        assert.equal(p.sources[0].version, preset.ge_version);
        assert.equal(p.sources[0].upgraded_from, null);
        const codes = p.diagnostics.map((item) => item.code);
        assert.ok(codes.includes('GE_PARTICLE_SIZE_COMPENSATION'), codes.join());
        assert.ok(!codes.includes('GE_PARTICLE_TEXTURE_FILL_MISSING'), codes.join());
        assert.ok(!codes.includes('GE_PARTICLE_MOTION_APPROXIMATED'), codes.join());
        assert.equal(p.diagnostics.filter((item) => item.code === 'GE_PARTICLE_TEXTURE_FILL'
          && /source: given/.test(item.message)).length, Object.keys(preset.texture_fills).length);

        // GE: one particle system per binding; every texture of the scene copied byte for byte.
        const ge = JSON.parse(fs.readFileSync(result.files.ge, 'utf8'));
        assert.equal(ge.items.filter((item) => item.type === '2').length, systems);
        const copied = p.sources[0].textures;
        assert.equal(copied.length, scene.images.length);
        for (const { url } of scene.images) {
          const copy = copied.find((item) => item.endsWith(`-${path.basename(url)}`));
          assert.ok(copy && /^assets\//.test(copy), `${url} -> ${copied.join()}`);
          assert.ok(fs.readFileSync(path.join(out, copy)).equals(fs.readFileSync(path.join(folder, url))));
        }
        // Lottie: the picture alone (no particle system in Lottie).
        const lottie = JSON.parse(fs.readFileSync(result.files.lottie, 'utf8'));
        assert.deepEqual(lottie.layers.map((layer) => layer.nm), ['picture']);
      });
    }
  });
