// Shared helpers for the bridge scripts.
//
// Every script prints exactly one JSON object on stdout and logs to stderr.
// Exit codes: 0 = the script ran (read "ok" in the JSON), 2 = usage or I/O error,
// 3 = unsupported Node version or missing npm packages.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

export const BRIDGE_DIR = path.dirname(fileURLToPath(import.meta.url));
export const MIN_NODE = [20, 19, 0];
const require = createRequire(import.meta.url);

// A problem with the command line or its files (exit 2). `kind` becomes the JSON's error_kind.
export class UsageError extends Error {
  constructor(message, kind = 'usage') {
    super(message);
    this.kind = kind;
  }
}

// Remote URLs as people may see them (results, notes, logs, the preview's details panel):
// scheme, host, port, path and query parameter names kept; userinfo and every query value
// masked; the fragment dropped. The same rule as kiwibeat.llm.redaction.redact_url.
const REDACTED = '[REDACTED]';
const URL_PARTS = /^([A-Za-z][A-Za-z0-9+.-]*:\/\/)([^/?#]*)([^?#]*)(?:\?([^#]*))?(?:#[\s\S]*)?$/;
// A URL in a message; trailing sentence punctuation is not part of it.
const URL_IN_TEXT = /[A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s"'<>]*[^\s"'<>.,;:!?)]/g;

function redactQuery(query) {
  return query.split('&').map((item) => {
    const at = item.indexOf('=');
    if (at < 0) return item ? REDACTED : item;
    return at === item.length - 1 ? item : `${item.slice(0, at)}=${REDACTED}`;
  }).join('&');
}

export function redactUrl(url) {
  const parts = URL_PARTS.exec(String(url));
  if (!parts) return String(url);  // not scheme://... (data:, a relative path): nothing to mask
  const [, scheme, authority, rest, query] = parts;
  const host = authority.includes('@') ? `${REDACTED}@${authority.slice(authority.lastIndexOf('@') + 1)}` : authority;
  return scheme + host + rest + (query ? `?${redactQuery(query)}` : '');
}

// Every scheme://... URL inside a message, masked as redactUrl does.
export function redactUrls(text) {
  return String(text).replace(URL_IN_TEXT, (url) => redactUrl(url));
}

export function emit(result) {
  process.stdout.write(JSON.stringify(result) + '\n');
}

export function checkNode() {
  const have = process.versions.node.split('.').map(Number);
  for (let i = 0; i < 3; i += 1) {
    if (have[i] > MIN_NODE[i]) return;
    if (have[i] < MIN_NODE[i]) {
      emit({
        ok: false,
        error: `Node ${process.versions.node} is too old: the design-bridge packages need Node ${MIN_NODE.join('.')} or newer`,
        error_kind: 'node_version',
      });
      process.exit(3);
    }
  }
}

// Load the design-bridge packages; a missing package becomes one clear message.
export function loadDesignBridge() {
  try {
    const dsl = require('@galacean/dsl-ir');
    const lottie = require('@galacean/lottie-ir');
    const ge = require('@galacean/ge-ir');
    return { dsl, lottie, ge, versions: packageVersions() };
  } catch (error) {
    emit({
      ok: false,
      error: `design-bridge packages are not installed in ${BRIDGE_DIR}: run "npm install" there (${shortMessage(error)})`,
      error_kind: 'packages_missing',
    });
    process.exit(3);
  }
}

export function packageVersions() {
  const out = { node: process.versions.node };
  for (const name of ['@galacean/dsl-ir', '@galacean/lottie-ir', '@galacean/ge-ir', '@galacean/animation-ir']) {
    out[name] = packageJson(name)?.version ?? null;
  }
  return out;
}

export function packageJson(name) {
  const file = path.join(BRIDGE_DIR, 'node_modules', ...name.split('/'), 'package.json');
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    return null;
  }
}

export function packageFile(name, relative) {
  const file = path.join(BRIDGE_DIR, 'node_modules', ...name.split('/'), ...relative.split('/'));
  return fs.existsSync(file) ? file : null;
}

export function readJson(file, what) {
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (error) {
    throw new UsageError(`cannot read ${what} ${file}: ${shortMessage(error)}`);
  }
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new UsageError(`${what} ${file} is not valid JSON: ${shortMessage(error)}`);
  }
}

export function shortMessage(error) {
  return String((error && error.message) || error).replace(/\s+/g, ' ').slice(0, 400);
}

export function issue(item) {
  return {
    code: item.code ?? null,
    path: item.path ?? null,
    layer_id: item.layerId ?? null,
    message: item.message ?? String(item),
  };
}

// design-bridge validation; never throws.
export function validate(bridge, dsl) {
  try {
    const result = bridge.dsl.validateDSL(dsl);
    return {
      ok: result.result === 'pass' && result.errors.length === 0,
      errors: result.errors.map(issue),
      warnings: result.warnings.map(issue),
    };
  } catch (error) {
    return {
      ok: false,
      errors: [{ code: 'THROWN', path: null, layer_id: null, message: shortMessage(error) }],
      warnings: [],
    };
  }
}

export function* walkLayers(layers) {
  for (const layer of Array.isArray(layers) ? layers : []) {
    if (layer && typeof layer === 'object') {
      yield layer;
      yield* walkLayers(layer.children);
    }
  }
}

// Run a script's main(); usage errors exit 2 with a JSON object, like every other outcome.
export async function runMain(main) {
  checkNode();
  try {
    await main();
  } catch (error) {
    if (error instanceof UsageError) {
      emit({ ok: false, error: redactUrls(error.message), error_kind: error.kind || 'usage' });
      process.exit(2);
    }
    emit({ ok: false, error: redactUrls(shortMessage(error)), error_kind: 'internal' });
    process.stderr.write(redactUrls(String((error && error.stack) || error)) + '\n');
    process.exit(2);
  }
}
