// Convert a checked DSL file to Lottie and Galacean Effects with design-bridge and
// build a static preview page.
//
// Usage: node convert.mjs --input <dsl.json> --out <dir>
//          [--formats lottie,ge] [--no-preview] [--title <text>] [--asset-map <map.json>]
//          [--particle-sources <sources.json>]
//
// Writes into <dir>:
//   lottie.json, ge.json   the converted files; local (file://) images, particle textures
//                          included, are copied to assets/ and referenced by relative path;
//                          remote URLs stay as they are
//   index.html, vendor/    preview page: plays both formats, images embedded so the page
//                          works when opened straight from disk
//   .kiwibeat-preview      marker: this script wrote here. A later run replaces exactly
//                          lottie.json, ge.json, index.html, assets/ and vendor/; other files stay.
// <dir> must be new, empty or marked: any other folder (also one written by a version without
// the marker) is refused before anything is written (exit 2, error_kind "out_dir_refused").
//
// --asset-map is a JSON object {"<asset url in the DSL>": "<local file>"}: local copies of
// remote images (from the context.json of `kiwibeat prepare` or `generate`). They are used only
// to embed the images in the preview page; lottie.json and ge.json keep the remote URLs.
//
// --particle-sources is the JSON list described in particles.mjs: the GE particle scenes the
// DSL's Particle Layers come from. GE is produced only when every Particle Layer is bound to
// one; otherwise "skipped.ge" says which layers lack one. Lottie never draws Particle Layers.
//
// Prints one JSON object:
//   {"ok", "files": {lottie, ge, preview}, "validation": {errors, warnings, normalized},
//    "diagnostics": {dsl, lottie, ge}, "skipped": {<format>: <reason>}, "assets": [...],
//    "particles": null | {count, layers, bound, unbound, unused, sources, lottie, normalized,
//                         diagnostics}}
// validation.normalized lists the particle.shape rewrites made in a copy of the DSL before
// validating (particles.mjs normalizeParticles, as validate.mjs does); the input file is never
// modified.
// Remote URLs in that object and in the preview's details panel have their userinfo and query
// values masked (redactUrl); lottie.json, ge.json and the players' data in index.html keep them.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  BRIDGE_DIR, UsageError, emit, loadDesignBridge, packageFile, packageJson, readJson, redactUrl, redactUrls,
  runMain, shortMessage, validate, walkLayers,
} from './common.mjs';
import {
  LOTTIE_PARTICLES, bindParticleSources, convertWithParticles, isLottieParticleNote, normalizeParticles,
  particleLayers, readParticleSpecs, sourceTextures, unboundReason,
} from './particles.mjs';

const MAX_IMAGE_BYTES = 64 * 1024 * 1024;
const FORMATS = ['lottie', 'ge'];
const MARKER = '.kiwibeat-preview';
// Everything this script writes into --out besides the marker; a new run removes them first.
const OWN_ENTRIES = ['index.html', 'lottie.json', 'ge.json', 'assets', 'vendor'];

function parseArgs(argv) {
  const args = { formats: [...FORMATS], preview: true, title: null, assetMap: null, particleSources: null };
  for (let i = 0; i < argv.length; i += 1) {
    const name = argv[i];
    const value = () => {
      i += 1;
      if (i >= argv.length) throw new UsageError(`${name} needs a value`);
      return argv[i];
    };
    if (name === '--input') args.input = value();
    else if (name === '--out') args.out = value();
    else if (name === '--title') args.title = value();
    else if (name === '--asset-map') args.assetMap = value();
    else if (name === '--particle-sources') args.particleSources = value();
    else if (name === '--no-preview') args.preview = false;
    else if (name === '--formats') {
      args.formats = value().split(',').map((item) => item.trim()).filter(Boolean);
      const unknown = args.formats.filter((item) => !FORMATS.includes(item));
      if (unknown.length || !args.formats.length) {
        throw new UsageError(`--formats takes a comma-separated list of ${FORMATS.join(', ')}`);
      }
    } else throw new UsageError(`unknown argument ${name}`);
  }
  if (!args.input || !args.out) {
    throw new UsageError('usage: node convert.mjs --input <dsl.json> --out <dir> [--formats lottie,ge] '
      + '[--no-preview] [--title <text>] [--asset-map <map.json>] [--particle-sources <sources.json>]');
  }
  return args;
}

// --- images ---------------------------------------------------------------------

function imageMime(bytes) {
  if (bytes.length >= 8 && bytes.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))) return 'image/png';
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'image/jpeg';
  if (bytes.length >= 6 && ['GIF87a', 'GIF89a'].includes(bytes.subarray(0, 6).toString('latin1'))) return 'image/gif';
  if (bytes.length >= 12 && bytes.subarray(0, 4).toString('latin1') === 'RIFF'
    && bytes.subarray(8, 12).toString('latin1') === 'WEBP') return 'image/webp';
  return null;
}

const EXTENSION = { 'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp' };

function readLocalImage(file) {
  let stat;
  try {
    stat = fs.statSync(file);
  } catch (error) {
    throw new Error(`cannot read local image ${file}: ${shortMessage(error)}`);
  }
  if (!stat.isFile()) throw new Error(`local image ${file} is not a regular file`);
  if (stat.size > MAX_IMAGE_BYTES) throw new Error(`local image ${file} is larger than ${MAX_IMAGE_BYTES} bytes`);
  const bytes = fs.readFileSync(file);
  const mime = imageMime(bytes);
  if (!mime) throw new Error(`local file ${file} is not a PNG, JPEG, GIF or WebP image`);
  return { bytes, mime };
}

function safeStem(file) {
  const stem = path.basename(file, path.extname(file)).replace(/[^A-Za-z0-9._-]+/g, '_').slice(0, 48);
  return stem.replace(/^[._]+/, '') || 'image';
}

// Resolve every image URL used by the outputs. Returns Map url -> {relative?, dataUri?}.
function localizeImages(urls, outDir, assetMap, problems) {
  const resolved = new Map();
  let counter = 0;
  for (const url of urls) {
    if (typeof url !== 'string' || url.startsWith('data:')) continue;
    try {
      if (url.startsWith('file:')) {
        const source = fileURLToPath(url);
        const { bytes, mime } = readLocalImage(source);
        counter += 1;
        const name = `${String(counter).padStart(2, '0')}-${safeStem(source)}${EXTENSION[mime]}`;
        fs.mkdirSync(path.join(outDir, 'assets'), { recursive: true });
        fs.writeFileSync(path.join(outDir, 'assets', name), bytes);
        resolved.set(url, {
          relative: `assets/${name}`,
          dataUri: `data:${mime};base64,${bytes.toString('base64')}`,
          bytes: bytes.length,
        });
      } else if (assetMap && typeof assetMap[url] === 'string') {
        const { bytes, mime } = readLocalImage(assetMap[url]);
        resolved.set(url, { dataUri: `data:${mime};base64,${bytes.toString('base64')}`, bytes: bytes.length });
      }
    } catch (error) {
      problems.push({ url: displayUrl(url), message: redactUrls(shortMessage(error)) });
    }
  }
  return resolved;
}

// A URL as results and the details panel show it: masked, at most 200 characters.
function displayUrl(url) {
  const shown = redactUrl(url);
  return shown.length > 200 ? `${shown.slice(0, 200)}…` : shown;
}

// Validation issues with the URLs in their messages masked.
function shownValidation(validation) {
  const mask = (item) => ({ ...item, message: redactUrls(item.message) });
  return { ...validation, errors: validation.errors.map(mask), warnings: validation.warnings.map(mask) };
}

// --- the output folder ------------------------------------------------------------

// --out may be missing, empty or marked by an earlier run; anything else is refused.
function checkOutDir(outDir) {
  let stat;
  try {
    stat = fs.statSync(outDir);
  } catch (error) {
    if (error.code === 'ENOENT') return;
    throw new UsageError(`cannot read --out ${outDir}: ${shortMessage(error)}`);
  }
  if (!stat.isDirectory()) throw new UsageError(`--out ${outDir} exists and is not a folder`, 'out_dir_refused');
  let marked = false;
  try {
    marked = fs.lstatSync(path.join(outDir, MARKER)).isFile();
  } catch {
    marked = false;
  }
  if (marked || fs.readdirSync(outDir).length === 0) return;
  throw new UsageError(
    `--out ${outDir} is a non-empty folder without the ${MARKER} marker this script writes, so it was not `
    + 'written by it (or by an earlier version, which wrote no marker); its index.html, lottie.json, ge.json, '
    + 'assets/ and vendor/ would be replaced. Nothing was changed: delete the folder or choose another.',
    'out_dir_refused',
  );
}

// Mark --out as ours, then remove what an earlier run wrote there (and nothing else).
function claimOutDir(outDir) {
  checkOutDir(outDir);
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, MARKER), 'Written by kiwibeat convert (bridge/convert.mjs). A new run into '
    + 'this folder replaces index.html, lottie.json, ge.json, assets/ and vendor/; other files are left alone.\n');
  for (const name of OWN_ENTRIES) fs.rmSync(path.join(outDir, name), { recursive: true, force: true });
}

function lottieImageUrls(animation) {
  return (animation.assets || []).filter((asset) => typeof asset.p === 'string' && !asset.layers)
    .map((asset) => `${asset.u || ''}${asset.p}`);
}

function geImageUrls(scene) {
  return (scene.images || []).map((image) => image.url).filter((url) => typeof url === 'string');
}

// Alternate encodings the GE player prefers over url when set (resolved against a particle
// source's folder by design-bridge). Only url is copied: a local alternate is dropped.
const GE_ALTERNATES = ['webp', 'avif', 'ktx2'];

// kind "relative": the files written to disk; kind "dataUri": the copy embedded in the page.
function rewriteLottie(animation, resolved, kind) {
  const out = structuredClone(animation);
  for (const asset of out.assets || []) {
    if (typeof asset.p !== 'string' || asset.layers) continue;
    const hit = resolved.get(`${asset.u || ''}${asset.p}`);
    if (!hit || !hit[kind]) continue;
    if (kind === 'dataUri') {
      asset.u = '';
      asset.p = hit.dataUri;
      asset.e = 1;
    } else {
      asset.u = 'assets/';
      asset.p = hit.relative.slice('assets/'.length);
      asset.e = 0;
    }
  }
  return out;
}

function rewriteGE(scene, resolved, kind) {
  const out = structuredClone(scene);
  for (const image of out.images || []) {
    const hit = resolved.get(image.url);
    if (hit && hit[kind]) image.url = hit[kind];
    for (const key of GE_ALTERNATES) {
      if (typeof image[key] === 'string' && image[key].startsWith('file:')) delete image[key];
    }
  }
  return out;
}

// --- preview --------------------------------------------------------------------

const VENDOR = [
  { key: 'lottie', package: 'lottie-web', file: 'build/player/lottie.min.js', as: 'lottie.min.js' },
  { key: 'ge', package: '@galacean/effects', file: 'dist/index.min.js', as: 'galacean-effects.min.js' },
];

function copyVendor(outDir) {
  const out = {};
  for (const item of VENDOR) {
    const source = packageFile(item.package, item.file);
    if (!source) continue;
    fs.mkdirSync(path.join(outDir, 'vendor'), { recursive: true });
    fs.copyFileSync(source, path.join(outDir, 'vendor', item.as));
    out[item.key] = { src: `vendor/${item.as}`, version: packageJson(item.package)?.version ?? null };
  }
  return out;
}

// JSON inside <script>: "<" must not be able to close the element or open a comment.
function scriptJson(value) {
  return JSON.stringify(value)
    .replace(/</g, '\\u003c')
    .replace(new RegExp('[\\u2028\\u2029]', 'g'), (ch) => (ch.charCodeAt(0) === 0x2028 ? '\\u2028' : '\\u2029'));
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function buildPreview(outDir, payload, title) {
  const template = fs.readFileSync(path.join(BRIDGE_DIR, 'preview', 'template.html'), 'utf8');
  const vendor = copyVendor(outDir);
  const scripts = Object.values(vendor).map((item) => `<script src="${item.src}"></script>`).join('\n');
  const html = template
    .replaceAll('__KIWIBEAT_TITLE__', () => escapeHtml(title))
    .replace('__KIWIBEAT_VENDOR_SCRIPTS__', () => scripts)
    .replace('__KIWIBEAT_DATA__', () => scriptJson({ ...payload, vendor }));
  fs.writeFileSync(path.join(outDir, 'index.html'), html);
}

// --- particles ------------------------------------------------------------------

// The particles part of the result (null without Particle Layers).
function particlesResult(binding, changes, extra) {
  if (!binding) return null;
  return {
    count: binding.layers.length,
    layers: binding.layers,
    bound: binding.bound.map((row) => ({
      layer: row.layer, source: binding.sources[row.source].label, source_index: row.source, ge_item: row.ge_item,
    })),
    unbound: binding.unbound,
    unused: binding.unused.map((row) => ({
      layer: row.layer, source: binding.sources[row.source].label, source_index: row.source,
    })),
    sources: binding.sources,
    normalized: changes.filter((row) => binding.layers.includes(row.layer)),
    ...extra,
  };
}

// What the preview page needs about particles: counts, reasons and notes; sources by label,
// not by path (a source's error message still names the file it could not use).
function particlesForPage(particles, skipped) {
  if (!particles) return null;
  return {
    count: particles.count,
    bound: particles.bound.length,
    unbound: particles.unbound.map((row) => row.layer),
    ge_skipped: skipped.ge ?? null,
    lottie: particles.lottie,
    sources: particles.sources.map((row) => ({
      label: row.label, version: row.version, upgraded_from: row.upgraded_from,
      particle_systems: row.particle_systems ?? null, textures: row.textures ?? [], error: row.error ?? null,
    })),
    diagnostics: particles.diagnostics,
  };
}

// --- main -----------------------------------------------------------------------

runMain(async () => {
  const args = parseArgs(process.argv.slice(2));
  const dsl = readJson(args.input, 'DSL file');
  const assetMap = args.assetMap ? readJson(args.assetMap, 'asset map') : null;
  const specs = args.particleSources
    ? readParticleSpecs(readJson(args.particleSources, 'particle sources file'), args.particleSources) : [];
  const outDir = path.resolve(args.out);
  checkOutDir(outDir);  // refused before any work, so nothing is touched
  const bridge = loadDesignBridge();

  // Particle Layers: bind them to their GE scenes first (the bound system's shape can stand
  // in for a DSL shape design-bridge cannot read), then validate and convert a normalised copy.
  const frameRate = Number(dsl && dsl.meta && dsl.meta.fps) > 0 ? Number(dsl.meta.fps) : 30;
  const binding = particleLayers(dsl).length ? await bindParticleSources(bridge, dsl, specs, { frameRate }) : null;
  const { dsl: prepared, changes } = normalizeParticles(bridge, dsl, binding ? binding.shapes : {});

  const validation = { ...shownValidation(validate(bridge, prepared)), normalized: changes };
  if (!validation.ok) {
    emit({
      ok: false, error: 'the DSL does not pass design-bridge validation', error_kind: 'validation', validation,
      particles: particlesResult(binding, changes, { lottie: null, diagnostics: [] }), versions: bridge.versions,
    });
    return;
  }

  // Conversion notes that validation has not already reported, each one once.
  const diagnostics = { dsl: [], lottie: [], ge: [] };
  const reported = new Set(validation.warnings.map((item) => item.message));
  const note = (list) => (item) => {
    const text = redactUrls(typeof item === 'string' ? item : (item.message || item.code || JSON.stringify(item)));
    if (!reported.has(text)) {
      reported.add(text);
      list.push(text);
    }
  };
  // The scene without particle sources: Lottie's (and GE's when there is no Particle Layer).
  let scene;
  try {
    const converted = bridge.dsl.convertDSLToIR(prepared, { onWarning: note(diagnostics.dsl) });
    scene = converted.scene;
    (converted.diagnostics || []).forEach(note(diagnostics.dsl));
  } catch (error) {
    emit({ ok: false, error: `design-bridge could not read the DSL: ${redactUrls(shortMessage(error))}`, error_kind: 'conversion', validation, versions: bridge.versions });
    return;
  }

  const skipped = {};
  let lottie = null;
  let ge = null;
  const particleNames = binding ? particleLayers(prepared).map((layer) => String(layer.name ?? layer.id)) : [];
  const particleDiagnostics = [];  // GE_PARTICLE_* notes of the export (each source's import notes: sources[])
  if (args.formats.includes('lottie')) {
    try {
      const result = await bridge.lottie.convertIRToLottie(scene);
      lottie = result.animation;
      (result.diagnostics || []).filter((item) => !isLottieParticleNote(item, particleNames)).forEach(note(diagnostics.lottie));
    } catch (error) {
      skipped.lottie = redactUrls(shortMessage(error));
    }
  }
  if (args.formats.includes('ge')) {
    try {
      if (!binding) {
        const result = await bridge.ge.convertIRToGE(scene);
        ge = result.scene;
        (result.diagnostics || []).forEach(note(diagnostics.ge));
      } else if (binding.unbound.length) {
        skipped.ge = redactUrls(unboundReason(binding.unbound));
      } else {
        const result = convertWithParticles(bridge, prepared, binding, note(diagnostics.dsl));
        ge = result.scene;
        result.diagnostics.forEach(note(diagnostics.ge));
        particleDiagnostics.push(...result.particleDiagnostics);
      }
    } catch (error) {
      skipped.ge = redactUrls(binding ? `design-bridge could not place the particle sources: ${shortMessage(error)}`
        : shortMessage(error));
    }
  }
  if (!lottie && !ge) {
    emit({
      ok: false, error: 'no output format could be produced', error_kind: 'conversion', validation, diagnostics, skipped,
      particles: particlesResult(binding, changes, { lottie: null, diagnostics: particleDiagnostics }), versions: bridge.versions,
    });
    return;
  }

  claimOutDir(outDir);

  const assetProblems = [];
  const urls = new Set([...(lottie ? lottieImageUrls(lottie) : []), ...(ge ? geImageUrls(ge) : [])]);
  const resolved = localizeImages(urls, outDir, assetMap, assetProblems);

  const files = {};
  if (lottie) {
    files.lottie = path.join(outDir, 'lottie.json');
    fs.writeFileSync(files.lottie, JSON.stringify(rewriteLottie(lottie, resolved, 'relative')));
  }
  if (ge) {
    files.ge = path.join(outDir, 'ge.json');
    fs.writeFileSync(files.ge, JSON.stringify(rewriteGE(ge, resolved, 'relative')));
  }

  let particles = null;
  if (binding) {
    // Each source's textures, as the files copied into assets/.
    sourceTextures(binding).forEach((textureUrls, index) => {
      const copied = textureUrls.map((url) => resolved.get(url)).filter((hit) => hit && hit.relative);
      if (binding.loaded[index]) binding.sources[index].textures = copied.map((hit) => hit.relative);
    });
    particles = particlesResult(binding, changes, {
      lottie: lottie ? LOTTIE_PARTICLES : null, diagnostics: particleDiagnostics,
    });
  }

  const layers = [...walkLayers(dsl.layers)];
  const meta = dsl.meta || {};
  if (args.preview) {
    buildPreview(outDir, {
      meta: {
        name: meta.name ?? '', width: meta.width, height: meta.height, duration: meta.duration,
        fps: meta.fps, loop: meta.loop !== false, background_color: meta.background_color ?? null,
      },
      layer_count: layers.length,
      layer_types: layers.reduce((count, layer) => ({ ...count, [layer.type]: (count[layer.type] || 0) + 1 }), {}),
      lottie: lottie ? rewriteLottie(lottie, resolved, 'dataUri') : null,
      ge: ge ? rewriteGE(ge, resolved, 'dataUri') : null,
      files: { lottie: lottie ? 'lottie.json' : null, ge: ge ? 'ge.json' : null },
      skipped,
      warnings: validation.warnings,
      diagnostics,
      asset_problems: assetProblems,
      particles: particlesForPage(particles, skipped),
      versions: bridge.versions,
    }, args.title || meta.name || path.basename(args.input));
    files.preview = path.join(outDir, 'index.html');
  }

  emit({
    ok: true,
    files,
    validation,
    diagnostics,
    skipped,
    assets: [...resolved.entries()].map(([url, hit]) => ({
      url: displayUrl(url), file: hit.relative ? path.join(outDir, hit.relative) : null, bytes: hit.bytes,
    })),
    asset_problems: assetProblems,
    particles,
    versions: bridge.versions,
  });
});
