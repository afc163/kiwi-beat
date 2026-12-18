// Validate a DSL file with design-bridge (@galacean/dsl-ir).
//
// Usage: node validate.mjs <dsl.json> [--particle-sources <sources.json>]
// Prints {"ok", "errors": [{code, path, layer_id, message}], "warnings": [...], "normalized": [...],
// "versions"}.
//
// What is validated is the copy convert.mjs converts: each Particle Layer's particle.shape in
// design-bridge's form (particles.mjs normalizeParticles), so validate and convert agree on the
// same DSL. "normalized" lists those rewrites; the file is never modified. With
// --particle-sources (the list convert.mjs takes) a DSL shape design-bridge cannot read is
// replaced by the bound GE system's, as convert does; without it, such a shape is dropped from
// the copy (it is read-only context: the GE export takes the emitter from the GE scene).
import { UsageError, emit, loadDesignBridge, readJson, runMain, validate } from './common.mjs';
import { bindParticleSources, normalizeParticles, particleLayers, readParticleSpecs } from './particles.mjs';

runMain(async () => {
  const argv = process.argv.slice(2);
  let sourcesFile = null;
  const at = argv.indexOf('--particle-sources');
  if (at >= 0) {
    sourcesFile = argv[at + 1];
    if (!sourcesFile) throw new UsageError('--particle-sources needs a value');
    argv.splice(at, 2);
  }
  const [file, ...rest] = argv;
  if (!file || rest.length) throw new UsageError('usage: node validate.mjs <dsl.json> [--particle-sources <sources.json>]');
  const dsl = readJson(file, 'DSL file');
  const specs = sourcesFile ? readParticleSpecs(readJson(sourcesFile, 'particle sources file'), sourcesFile) : [];
  const bridge = loadDesignBridge();
  let shapes = {};
  if (specs.length && particleLayers(dsl).length) {
    const frameRate = Number(dsl && dsl.meta && dsl.meta.fps) > 0 ? Number(dsl.meta.fps) : 30;
    shapes = (await bindParticleSources(bridge, dsl, specs, { frameRate })).shapes;
  }
  const { dsl: prepared, changes } = normalizeParticles(bridge, dsl, shapes);
  emit({ ...validate(bridge, prepared), normalized: changes, versions: bridge.versions });
});
