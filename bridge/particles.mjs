// Particle layers: the design-bridge work for a DSL whose Particle Layers come from Galacean
// Effects (GE) particle scenes. Used by convert.mjs and validate.mjs.
//
// A DSL Particle Layer carries only the editable part of a particle system (counts, lifetime,
// bursts, placement); the renderer, emitter and textures stay in the GE scene it was taken from.
// To export GE, design-bridge needs that scene: a "particle source".
//
// --particle-sources <file> is a JSON list, one object per source:
//   {"ge_source": "<absolute path of the GE scene>",
//    "bindings": {"<particle layer id in the DSL>": "<GE item id in that scene>"},
//    "authoring_bounds": [x, y, width, height],        optional: the area the particles cover,
//                                                       in the scene's preview pixels
//    "texture_fills": {"<GE item or ParticleSystem component id>": 0.4},   optional, (0, 1]:
//                                                       mean alpha of the particle texture
//    "label": "<how results name this source>"}         optional
// Relative texture URLs in a GE scene are resolved against the scene file's folder.
//
// The mechanism (design-bridge 1.0):
//   1. read each scene; a GE scene older than 3.5 is upgraded with the GE player's own
//      getStandardJSON first (design-bridge imports such a scene as an empty one, silently);
//      a scene that still has no particle system is refused;
//   2. convertGEToIR -> convertIRToDSL gives the source's own DSL and its preserved data; the
//      GE item ids are mapped to that source DSL's layer ids through the two sidecars;
//   3. the DSL's particle.shape is put into design-bridge's form (parseParticleShape; the
//      bound GE system's shape when the DSL's cannot be parsed; dropped when neither can).
//      Numeric strings and a repeating burst's missing interval are not touched here: the
//      Python side rewrites them (kiwibeat.core.bridge_compat) and design-bridge reports them;
//   4. the bindings become particleSources entries, one per source and placement;
//      convertDSLToIR(dsl, {particleSources}) -> convertIRToGE(scene, {sources}).
// Lottie cannot draw a GE particle system: Lottie is converted without the sources, and
// design-bridge's Lottie export leaves Particle Layers out.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { UsageError, shortMessage, walkLayers } from './common.mjs';

// What design-bridge's Lottie export does with a Particle Layer: leaves it out
// (IR_TO_LOTTIE_UNSUPPORTED_LAYER_TYPE). Reported as "lottie" in the particles result.
export const LOTTIE_PARTICLES = 'not_rendered';
const LOTTIE_UNSUPPORTED = 'IR_TO_LOTTIE_UNSUPPORTED_LAYER_TYPE';
// The first GE scene version design-bridge imports (it migrates 3.5 .. 3.9 to 3.10 itself).
const MIN_GE_VERSION = [3, 5];

export function particleLayers(dsl) {
  return [...walkLayers(dsl && dsl.layers)].filter((layer) => layer.type === 'particle');
}

// --- the --particle-sources file ------------------------------------------------------

const isObject = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = (value) => typeof value === 'number' && Number.isFinite(value);

// The list in --particle-sources, checked; a malformed list is a usage error.
export function readParticleSpecs(list, file) {
  if (!Array.isArray(list)) throw new UsageError(`--particle-sources ${file} must hold a JSON list`);
  return list.map((item, index) => {
    const where = `--particle-sources ${file} item ${index}`;
    if (!isObject(item)) throw new UsageError(`${where} must be an object`);
    if (typeof item.ge_source !== 'string' || !path.isAbsolute(item.ge_source)) {
      throw new UsageError(`${where}: ge_source must be the absolute path of a GE scene file`);
    }
    if (!isObject(item.bindings) || !Object.keys(item.bindings).length
      || Object.values(item.bindings).some((value) => typeof value !== 'string' || !value)) {
      throw new UsageError(`${where}: bindings must map particle layer ids to GE item ids`);
    }
    const bounds = item.authoring_bounds;
    if (bounds != null && !(Array.isArray(bounds) && bounds.length === 4 && bounds.every(finite)
      && bounds[2] > 0 && bounds[3] > 0)) {
      throw new UsageError(`${where}: authoring_bounds must be [x, y, width, height] with a positive size`);
    }
    const fills = item.texture_fills;
    if (fills != null && !(isObject(fills) && Object.values(fills).every((v) => finite(v) && v > 0 && v <= 1))) {
      throw new UsageError(`${where}: texture_fills must map ids to numbers in (0, 1]`);
    }
    return {
      geSource: item.ge_source,
      bindings: { ...item.bindings },
      authoringBounds: bounds ?? null,
      textureFills: fills ?? null,
      label: typeof item.label === 'string' && item.label ? item.label : path.basename(item.ge_source),
    };
  });
}

// --- loading a GE particle scene ------------------------------------------------------

class SourceError extends Error {}

function sceneVersion(value) {
  const match = /^(\d+)\.(\d+)$/.exec(String(value ?? '').trim());
  return match ? [Number(match[1]), Number(match[2])] : null;
}

// Run fn with console output sent to stderr: stdout carries the one JSON result.
async function toStderr(fn) {
  const saved = {};
  for (const name of ['log', 'info', 'warn', 'debug']) {
    saved[name] = console[name];
    console[name] = (...args) => process.stderr.write(`${args.map(String).join(' ')}\n`);
  }
  try {
    return await fn();
  } finally {
    Object.assign(console, saved);
  }
}

let player = null;
async function geStandardJSON() {
  if (!player) {
    try {
      player = await toStderr(() => import('@galacean/effects'));
    } catch (error) {
      throw new SourceError('the Galacean Effects player package (@galacean/effects) is not installed: '
        + `run "npm install" in the bridge folder (${shortMessage(error)})`);
    }
  }
  return player.getStandardJSON;
}

// GE 3.5+ as it is; older scenes upgraded the way the GE player itself loads them.
async function standardScene(raw) {
  const version = sceneVersion(raw.version);
  const older = version && (version[0] < MIN_GE_VERSION[0]
    || (version[0] === MIN_GE_VERSION[0] && version[1] < MIN_GE_VERSION[1]));
  if (!older) return { scene: raw, upgradedFrom: null };
  const getStandardJSON = await geStandardJSON();
  let scene;
  try {
    scene = await toStderr(() => getStandardJSON(structuredClone(raw)));
  } catch (error) {
    throw new SourceError(`GE ${raw.version} scene could not be upgraded with the GE player's getStandardJSON: `
      + shortMessage(error));
  }
  return { scene, upgradedFrom: String(raw.version) };
}

// One loaded source: the imported scene, its preserved data, the source DSL and the maps
// between GE items, ParticleSystem components and source DSL layers.
async function loadSource(bridge, spec, frameRate) {
  let raw;
  try {
    raw = JSON.parse(fs.readFileSync(spec.geSource, 'utf8'));
  } catch (error) {
    throw new SourceError(`cannot read the GE scene ${spec.geSource}: ${shortMessage(error)}`);
  }
  if (!isObject(raw)) throw new SourceError(`the GE scene ${spec.geSource} is not a JSON object`);
  const { scene: ge, upgradedFrom } = await standardScene(raw);
  const options = { frameRate, resourceBaseUrl: pathToFileURL(spec.geSource).href };
  if (spec.authoringBounds && typeof ge.compositionId === 'string') {
    options.particleAuthoringBounds = { [ge.compositionId]: { bounds: spec.authoringBounds, source: 'authored' } };
  }
  let imported;
  let source;
  try {
    imported = bridge.ge.convertGEToIR(ge, options);
    source = bridge.dsl.convertIRToDSL(imported.scene);
  } catch (error) {
    throw new SourceError(`design-bridge could not import the GE scene ${spec.geSource}: ${shortMessage(error)}`);
  }
  const sourceLayers = new Map([...walkLayers(source.dsl.layers)].map((layer) => [layer.id, layer]));
  const particleIds = [...sourceLayers.values()].filter((layer) => layer.type === 'particle').map((layer) => layer.id);
  if (!particleIds.length) {
    throw new SourceError(`the GE scene ${spec.geSource} (version ${raw.version ?? 'missing'}`
      + `${upgradedFrom ? `, upgraded to ${ge.version}` : ''}) has no particle system design-bridge can import`);
  }
  // GE item id -> source DSL layer id (and its IR composition: one particle group each).
  const itemToLayer = new Map();
  const groupOf = new Map();
  for (const [layerId, mapping] of Object.entries(source.preservedData.layerMapping.layers)) {
    const data = imported.preservedData.compositionBindings[mapping.irCompositionId]?.layerDataById[mapping.irLayerId];
    for (const itemId of data?.sourceItemIds ?? []) itemToLayer.set(itemId, layerId);
    groupOf.set(layerId, mapping.irCompositionId);
  }
  // An upgrade from before GE 3.0 gives items new ids and keeps the old one as oldId.
  const items = Array.isArray(ge.items) ? ge.items.filter(isObject) : [];
  const oldIds = new Map(items.filter((item) => item.oldId != null).map((item) => [String(item.oldId), item.id]));
  const componentOfItem = new Map((Array.isArray(ge.components) ? ge.components : [])
    .filter((c) => isObject(c) && c.dataType === 'ParticleSystem' && isObject(c.item))
    .map((c) => [c.item.id, c]));
  const textureUrls = (Array.isArray(raw.images) ? raw.images : [])
    .map((image) => (isObject(image) && typeof image.url === 'string' ? resolveUrl(image.url, options.resourceBaseUrl) : null))
    .filter(Boolean);
  return {
    spec, raw, ge, upgradedFrom, imported, source, sourceLayers, particleIds, itemToLayer, groupOf, oldIds,
    componentOfItem, textureUrls,
  };
}

function resolveUrl(url, base) {
  try {
    return new URL(url, base).href;
  } catch {
    return null;
  }
}

// The GE item a binding names, also under its pre-3.0 id.
function resolveItem(loaded, itemId) {
  if (loaded.itemToLayer.has(itemId)) return itemId;
  const renamed = loaded.oldIds.get(itemId);
  return renamed && loaded.itemToLayer.has(renamed) ? renamed : null;
}

// --- normalisation ------------------------------------------------------------------

// Does design-bridge accept `shape` on this layer? (Only its shape issues count here.)
function shapeAccepted(bridge, meta, layer, shape) {
  const probe = { ...layer, particle: { ...layer.particle, shape } };
  delete probe.children;
  try {
    return !bridge.dsl.validateDSL({ meta, layers: [probe] }).errors.some((issue) => issue.code === 'PT009');
  } catch {
    return false;
  }
}

function parsedShape(bridge, value) {
  try {
    return value === undefined ? undefined : bridge.dsl.parseParticleShape(value);
  } catch {
    return undefined;
  }
}

// A copy of the DSL with each Particle Layer's particle.shape in the form design-bridge validates
// and converts. sourceShapes: {layer id: the bound GE system's shape}. Returns {dsl, changes}
// (changes: {layer, path, rule}, rule shape_parsed / shape_from_source / shape_dropped); the
// input is not modified. particle.shape is read-only context in the DSL (design-bridge never
// writes the emitter from it: the GE export takes it from the GE scene), so replacing or
// dropping it changes nothing that is rendered.
export function normalizeParticles(bridge, dsl, sourceShapes = {}) {
  const out = structuredClone(dsl);
  const changes = [];
  for (const layer of particleLayers(out)) {
    const particle = layer.particle;
    if (!isObject(particle) || !('shape' in particle)) continue;
    const own = parsedShape(bridge, particle.shape);
    if (own && shapeAccepted(bridge, out.meta, layer, own)) {
      if (JSON.stringify(own) !== JSON.stringify(particle.shape)) {
        changes.push({ layer: layer.id, path: 'particle.shape', rule: 'shape_parsed' });
        particle.shape = own;
      }
      continue;
    }
    const fromSource = parsedShape(bridge, sourceShapes[layer.id]);
    if (fromSource && shapeAccepted(bridge, out.meta, layer, fromSource)) {
      changes.push({ layer: layer.id, path: 'particle.shape', rule: 'shape_from_source' });
      particle.shape = fromSource;
    } else {
      changes.push({ layer: layer.id, path: 'particle.shape', rule: 'shape_dropped' });
      delete particle.shape;
    }
  }
  return { dsl: out, changes };
}

// --- binding --------------------------------------------------------------------------

// Load every source and bind the DSL's Particle Layers to them. Never throws for a source:
// a source that cannot be used leaves its layers unbound with the reason.
// Returns {layers, sources, bound, unbound, unused, shapes, loaded}.
export async function bindParticleSources(bridge, dsl, specs, { frameRate }) {
  const targets = new Map(particleLayers(dsl).map((layer) => [layer.id, layer]));
  const sources = [];
  const loaded = [];
  for (const spec of specs) {
    const row = { label: spec.label, ge_source: spec.geSource, version: null, upgraded_from: null };
    try {
      const source = await loadSource(bridge, spec, frameRate);
      Object.assign(row, {
        version: source.raw.version ?? null, upgraded_from: source.upgradedFrom,
        particle_systems: source.particleIds.length,
        diagnostics: source.imported.diagnostics.map(diagnostic),
      });
      loaded.push(source);
    } catch (error) {
      if (!(error instanceof SourceError)) throw error;
      row.error = error.message;
      loaded.push(null);
    }
    sources.push(row);
  }
  const bound = [];
  const unbound = new Map();
  const unused = [];
  const shapes = {};
  specs.forEach((spec, index) => {
    for (const [layerId, itemId] of Object.entries(spec.bindings)) {
      if (!targets.has(layerId)) {
        unused.push({ layer: layerId, source: index });
        continue;
      }
      if (bound.some((row) => row.layer === layerId)) continue;  // the first source that binds it wins
      const source = loaded[index];
      if (!source) {
        if (!unbound.has(layerId)) unbound.set(layerId, { layer: layerId, reason: 'source_error', message: sources[index].error });
        continue;
      }
      const resolved = resolveItem(source, itemId);
      const sourceLayer = resolved ? source.sourceLayers.get(source.itemToLayer.get(resolved)) : null;
      if (!sourceLayer || sourceLayer.type !== 'particle') {
        unbound.set(layerId, {
          layer: layerId, reason: 'source_error',
          message: `${spec.label}: GE item ${itemId} is not a particle system design-bridge imported from ${spec.geSource}`,
        });
        continue;
      }
      unbound.delete(layerId);
      bound.push({ layer: layerId, source: index, ge_item: itemId, source_layer: sourceLayer.id });
      const component = source.componentOfItem.get(resolved);
      if (component && component.shape !== undefined) shapes[layerId] = component.shape;
    }
  });
  for (const layerId of targets.keys()) {
    if (!bound.some((row) => row.layer === layerId) && !unbound.has(layerId)) {
      unbound.set(layerId, { layer: layerId, reason: 'no_source', message: `no particle source binds particle layer ${layerId}` });
    }
  }
  return { layers: [...targets.keys()], sources, bound, unbound: [...unbound.values()], unused, shapes, loaded };
}

const placementKey = (layer) => JSON.stringify([
  layer.width, layer.height, layer.position?.value ?? layer.position,
  layer.scale?.value ?? [1, 1, 1], layer.rotation?.value ?? [0, 0, 0],
]);

// particleSources entries for convertDSLToIR: one per source, particle group and placement.
// design-bridge binds one system or a group's every system per entry: a partial group with a
// shared placement is split into one entry per system.
export function particleSourceEntries(binding, dsl) {
  const targets = new Map(particleLayers(dsl).map((layer) => [layer.id, layer]));
  const entries = [];
  binding.loaded.forEach((source, index) => {
    if (!source) return;
    const buckets = new Map();
    for (const row of binding.bound.filter((item) => item.source === index)) {
      const group = source.groupOf.get(row.source_layer);
      const key = JSON.stringify([group, placementKey(targets.get(row.layer))]);
      if (!buckets.has(key)) buckets.set(key, { group, rows: [] });
      buckets.get(key).rows.push(row);
    }
    for (const { group, rows } of buckets.values()) {
      const systems = source.particleIds.filter((id) => source.groupOf.get(id) === group).length;
      const parts = rows.length > 1 && rows.length < systems ? rows.map((row) => [row]) : [rows];
      for (const part of parts) {
        entries.push({
          source: index,
          layers: Object.fromEntries(part.map((row) => [row.layer, row.source_layer])),
        });
      }
    }
  });
  return entries;
}

// The GE export of a DSL whose Particle Layers are all bound.
// Returns {scene, diagnostics, particleDiagnostics}.
export function convertWithParticles(bridge, dsl, binding, onWarning) {
  const entries = particleSourceEntries(binding, dsl);
  const particleSources = entries.map((entry) => {
    const spec = binding.loaded[entry.source].spec;
    return {
      preservedData: binding.loaded[entry.source].source.preservedData,
      layers: entry.layers,
      ...(spec.authoringBounds && { authoringBounds: spec.authoringBounds }),
    };
  });
  const ir = bridge.dsl.convertDSLToIR(dsl, { particleSources, onWarning });
  const sources = (ir.sourceInstances || []).map(({ sourceIndex, idMap }) => {
    const loaded = binding.loaded[entries[sourceIndex].source];
    const { spec } = loaded;
    const fills = textureFills(loaded, spec.textureFills);
    return {
      scene: loaded.imported.scene, preservedData: loaded.imported.preservedData, idMap,
      ...(spec.authoringBounds && { authoringBounds: spec.authoringBounds }),
      ...(fills && { particleTextureFills: fills }),
    };
  });
  const result = bridge.ge.convertIRToGE(ir.scene, { sources });
  const all = [...(ir.diagnostics || []), ...(result.diagnostics || [])];
  return {
    scene: result.scene,
    diagnostics: all.filter((item) => !isParticleDiagnostic(item)),
    particleDiagnostics: all.filter(isParticleDiagnostic).map(diagnostic),
  };
}

// texture_fills keyed by GE item id (or by ParticleSystem component id) -> by component id.
function textureFills(loaded, fills) {
  if (!fills) return null;
  const out = {};
  for (const [id, fill] of Object.entries(fills)) {
    const item = resolveItem(loaded, id);
    const component = item ? loaded.componentOfItem.get(item) : null;
    out[component ? component.id : id] = fill;
  }
  return out;
}

const isParticleDiagnostic = (item) => typeof item?.code === 'string' && item.code.startsWith('GE_PARTICLE_');

// A diagnostic as results show it: local file URLs shortened to their file name (the
// preview page may be shared; a local path says nothing to its reader).
export function diagnostic(item) {
  const message = String(item?.message ?? item ?? '')
    .replace(/file:\/\/[^\s"'<>()]*\/([^/\s"'<>()]+)/g, (_, name) => name);
  return { code: item?.code ?? null, message };
}

// Lottie's notes without the per-layer "type 'particle' is not supported" ones (reported once
// as particles.lottie instead).
export function isLottieParticleNote(item, names) {
  return item?.code === LOTTIE_UNSUPPORTED && names.some((name) => String(item.message || '').includes(`'${name}'`))
    && String(item.message || '').includes("'particle'");
}

// Why GE could not be produced when some Particle Layers have no usable source.
export function unboundReason(unbound) {
  const missing = unbound.filter((row) => row.reason === 'no_source').map((row) => row.layer);
  const failed = unbound.filter((row) => row.reason !== 'no_source');
  const parts = [];
  if (missing.length) {
    parts.push(`no particle source for particle layer${missing.length > 1 ? 's' : ''} ${missing.join(', ')}`
      + ' (Galacean Effects needs the GE particle scene each one comes from: --particle-sources)');
  }
  for (const row of failed) parts.push(`particle layer ${row.layer}: ${row.message}`);
  return parts.join('; ');
}

// Source rows as results show them: which textures each one contributed.
export function sourceTextures(binding) {
  return binding.loaded.map((source) => (source ? source.textureUrls : []));
}
