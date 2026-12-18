// Run with `npm test` (needs `npm install` first). Inputs are built here; nothing is recorded data.
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import zlib from 'node:zlib';

import { redactUrl, redactUrls } from '../common.mjs';

const BRIDGE = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const MARKER = '.kiwibeat-preview';

function run(script, args) {
  const done = spawnSync(process.execPath, [path.join(BRIDGE, script), ...args], { encoding: 'utf8' });
  const line = done.stdout.trim().split('\n').pop();
  return { status: done.status, result: line ? JSON.parse(line) : null, stderr: done.stderr };
}

// A valid 2x2 opaque PNG, built without any image library.
function png() {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type, 'latin1'), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(zlib.crc32(body) >>> 0, body.length + 4);
    return out;
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(2, 0); header.writeUInt32BE(2, 4); header[8] = 8; header[9] = 2;
  const rows = Buffer.from([0, 255, 0, 0, 0, 255, 0, 0, 0, 0, 255, 255, 255, 255]);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', zlib.deflateSync(rows)), chunk('IEND', Buffer.alloc(0)),
  ]);
}

const STATIC = {
  rotation: { a: false, value: [0, 0, 0] }, scale: { a: false, value: [1, 1, 1] },
  anchor: { a: false, value: [0, 0, 0] }, opacity: { a: false, value: [1] },
};

function dsl(imageUrl, extra = {}) {
  return {
    meta: { name: 'Bridge <test> & "quotes"', duration: 2, fps: 30, width: 200, height: 100, loop: true },
    layers: [
      {
        id: 'picture', name: 'picture', type: 'layer', width: 2, height: 2, time_range: [0, 2],
        description: { self: 'picture', composite: 'picture' },
        asset: { url: imageUrl, source: 'user', format: 'png', prompt: '' },
        position: { a: true, animation: [{ t: [0, 1], start: [0, 0, 0], end: [100, 50, 0], easing: [0.42, 0, 0.58, 1] }] },
        ...STATIC,
      },
      {
        id: 'label', name: 'label', type: 'text', width: 120, height: 30, time_range: [0, 2],
        description: { self: 'label', composite: 'label' },
        text: { content: '</script><script>window.pwned=1</script>', font: 'sans-serif', size: 20, color: '#000000', align: 'center' },
        position: { a: false, value: [100, 60, 1] }, ...STATIC,
      },
    ],
    ...extra,
  };
}

function workspace(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kiwibeat-bridge-test-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function write(file, value) {
  fs.writeFileSync(file, typeof value === 'string' || Buffer.isBuffer(value) ? value : JSON.stringify(value));
  return file;
}

test('validate reports a valid DSL as ok', (t) => {
  const dir = workspace(t);
  const { status, result } = run('validate.mjs', [write(path.join(dir, 'dsl.json'), dsl('https://example.com/a.png'))]);
  assert.equal(status, 0);
  assert.equal(result.ok, true);
  assert.deepEqual(result.errors, []);
  assert.ok(result.versions['@galacean/dsl-ir']);
});

test('validate lists errors with code, path and layer id', (t) => {
  const dir = workspace(t);
  const bad = dsl('https://example.com/a.png');
  bad.layers[1].id = 'picture';
  const { status, result } = run('validate.mjs', [write(path.join(dir, 'dsl.json'), bad)]);
  assert.equal(status, 0);
  assert.equal(result.ok, false);
  assert.ok(result.errors.length >= 1);
  for (const key of ['code', 'path', 'layer_id', 'message']) assert.ok(key in result.errors[0]);
});

test('validate exits 2 with a JSON error for an unreadable file', (t) => {
  const dir = workspace(t);
  const missing = run('validate.mjs', [path.join(dir, 'nope.json')]);
  assert.equal(missing.status, 2);
  assert.equal(missing.result.ok, false);
  assert.equal(missing.result.error_kind, 'usage');
  const garbled = run('validate.mjs', [write(path.join(dir, 'bad.json'), '{not json')]);
  assert.equal(garbled.status, 2);
});

test('convert writes Lottie, GE and a preview; local images become relative files', (t) => {
  const dir = workspace(t);
  const image = write(path.join(dir, 'my image (1).png'), png());
  const out = path.join(dir, 'out');
  const { status, result } = run('convert.mjs', ['--input', write(path.join(dir, 'dsl.json'), dsl(pathToFileURL(image).href)), '--out', out]);
  assert.equal(status, 0);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.skipped, {});

  const lottie = JSON.parse(fs.readFileSync(result.files.lottie, 'utf8'));
  const picture = lottie.assets.find((asset) => asset.p && !asset.layers);
  assert.equal(picture.u, 'assets/');
  assert.match(picture.p, /^01-my_image_1_\.png$/);
  assert.ok(fs.readFileSync(path.join(out, 'assets', picture.p)).equals(png()));

  const ge = JSON.parse(fs.readFileSync(result.files.ge, 'utf8'));
  assert.deepEqual(ge.images.map((item) => item.url), [`assets/${picture.p}`]);
  assert.ok(!fs.readFileSync(result.files.ge, 'utf8').includes('file://'));

  const html = fs.readFileSync(result.files.preview, 'utf8');
  assert.ok(html.includes('<title>Bridge &lt;test&gt; &amp; &quot;quotes&quot; · KiwiBeat preview</title>'));
  assert.ok(!html.includes('__KIWIBEAT_'));
  // Text from the DSL cannot close the data element or start a script.
  assert.equal(html.split('</script>').length, html.split('<script').length);
  assert.ok(!html.includes('<script>window.pwned'));
  const data = JSON.parse(/<script type="application\/json" id="kiwibeat-data">(.*?)<\/script>/s.exec(html)[1]);
  assert.equal(data.layer_count, 2);
  assert.ok(data.lottie.assets.find((asset) => asset.e === 1).p.startsWith('data:image/png;base64,'));
  assert.ok(data.ge.images[0].url.startsWith('data:image/png;base64,'));
  assert.ok(fs.existsSync(path.join(out, 'vendor', 'lottie.min.js')));
});

test('convert keeps remote URLs and embeds mapped local copies only in the preview', (t) => {
  const dir = workspace(t);
  const url = 'https://example.com/pictures/a.png';
  const local = write(path.join(dir, 'a.png'), png());
  const out = path.join(dir, 'out');
  const { result } = run('convert.mjs', [
    '--input', write(path.join(dir, 'dsl.json'), dsl(url)), '--out', out,
    '--asset-map', write(path.join(dir, 'map.json'), { [url]: local }),
  ]);
  assert.equal(result.ok, true, JSON.stringify(result));
  const lottie = JSON.parse(fs.readFileSync(result.files.lottie, 'utf8'));
  assert.equal(lottie.assets.find((asset) => asset.p && !asset.layers).p, url);
  assert.ok(!fs.existsSync(path.join(out, 'assets')));
  const html = fs.readFileSync(result.files.preview, 'utf8');
  const data = JSON.parse(/<script type="application\/json" id="kiwibeat-data">(.*?)<\/script>/s.exec(html)[1]);
  assert.ok(data.ge.images[0].url.startsWith('data:image/png;base64,'));
});

test('convert refuses a local file that is not an image, and says so', (t) => {
  const dir = workspace(t);
  const secret = write(path.join(dir, 'notes.png'), 'plain text, not an image');
  const out = path.join(dir, 'out');
  const { result } = run('convert.mjs', ['--input', write(path.join(dir, 'dsl.json'), dsl(pathToFileURL(secret).href)), '--out', out]);
  assert.equal(result.ok, true);
  assert.equal(result.asset_problems.length, 1);
  assert.match(result.asset_problems[0].message, /not a PNG, JPEG, GIF or WebP image/);
  assert.ok(!fs.existsSync(path.join(out, 'assets')));
});

test('convert reports validation errors and writes nothing', (t) => {
  const dir = workspace(t);
  const bad = dsl('https://example.com/a.png');
  delete bad.meta.fps;
  const out = path.join(dir, 'out');
  const { status, result } = run('convert.mjs', ['--input', write(path.join(dir, 'dsl.json'), bad), '--out', out]);
  assert.equal(status, 0);
  assert.equal(result.ok, false);
  assert.equal(result.error_kind, 'validation');
  assert.ok(result.validation.errors.length >= 1);
  assert.ok(!fs.existsSync(out));
});

test('convert --formats and --no-preview limit the output', (t) => {
  const dir = workspace(t);
  const out = path.join(dir, 'out');
  const { result } = run('convert.mjs', ['--input', write(path.join(dir, 'dsl.json'), dsl('https://example.com/a.png')), '--out', out, '--formats', 'lottie', '--no-preview']);
  assert.equal(result.ok, true);
  assert.deepEqual(Object.keys(result.files), ['lottie']);
  assert.deepEqual(fs.readdirSync(out).sort(), [MARKER, 'lottie.json']);
  assert.equal(run('convert.mjs', ['--input', 'x', '--out', out, '--formats', 'gif']).status, 2);
});

// --- the output folder ------------------------------------------------------------

function tree(dir) {
  const out = {};
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) for (const [name, body] of Object.entries(tree(full))) out[`${entry.name}/${name}`] = body;
    else out[entry.name] = fs.readFileSync(full, 'utf8');
  }
  return out;
}

test('convert refuses a non-empty folder it did not write and touches nothing', (t) => {
  const dir = workspace(t);
  const input = write(path.join(dir, 'dsl.json'), dsl('https://example.com/a.png'));
  for (const [name, files] of Object.entries({
    site: { 'index.html': '<h1>my site</h1>', 'assets/logo.png': 'mine', 'notes.txt': 'keep' },
    // A preview folder of an earlier version: its own files, but no marker.
    earlier: { 'index.html': 'old', 'lottie.json': '{}', 'ge.json': '{}', 'vendor/lottie.min.js': 'x' },
  })) {
    const out = path.join(dir, name);
    for (const [file, body] of Object.entries(files)) {
      fs.mkdirSync(path.dirname(path.join(out, file)), { recursive: true });
      fs.writeFileSync(path.join(out, file), body);
    }
    const { status, result } = run('convert.mjs', ['--input', input, '--out', out]);
    assert.equal(status, 2);
    assert.equal(result.ok, false);
    assert.equal(result.error_kind, 'out_dir_refused');
    assert.match(result.error, /delete the folder or choose another/);
    assert.ok(result.error.includes(out) && result.error.includes(MARKER));
    assert.deepEqual(tree(out), files);
  }
  const file = write(path.join(dir, 'a-file'), 'not a folder');
  const { status, result } = run('convert.mjs', ['--input', input, '--out', file]);
  assert.equal(status, 2);
  assert.equal(result.error_kind, 'out_dir_refused');
  assert.equal(fs.readFileSync(file, 'utf8'), 'not a folder');
});

test('convert marks its folder and cleans only its own files on the next run', (t) => {
  const dir = workspace(t);
  const image = write(path.join(dir, 'pic.png'), png());
  const input = write(path.join(dir, 'dsl.json'), dsl(pathToFileURL(image).href));
  const out = path.join(dir, 'out');
  fs.mkdirSync(out);                                   // an empty folder is fine
  assert.equal(run('convert.mjs', ['--input', input, '--out', out]).result.ok, true);
  assert.ok(fs.statSync(path.join(out, MARKER)).isFile());
  write(path.join(out, 'notes.txt'), 'keep');
  write(path.join(out, 'assets', 'stale.png'), 'old');
  write(path.join(out, 'vendor', 'old.js'), 'old');
  fs.mkdirSync(path.join(out, 'mine'));
  write(path.join(out, 'mine', 'a.txt'), 'keep');

  const { result } = run('convert.mjs', ['--input', input, '--out', out, '--formats', 'ge', '--no-preview']);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(fs.readdirSync(out).sort(), [MARKER, 'assets', 'ge.json', 'mine', 'notes.txt']);
  assert.deepEqual(fs.readdirSync(path.join(out, 'assets')), ['01-pic.png']);
  assert.equal(fs.readFileSync(path.join(out, 'notes.txt'), 'utf8'), 'keep');
  assert.equal(fs.readFileSync(path.join(out, 'mine', 'a.txt'), 'utf8'), 'keep');
});

// --- URLs in what people read -------------------------------------------------------

test('redactUrl masks userinfo and query values and keeps the rest', () => {
  const cases = {
    'https://user:pw@cdn.example.com/a/b.png?x=1&sig=abc#frag': 'https://[REDACTED]@cdn.example.com/a/b.png?x=[REDACTED]&sig=[REDACTED]',
    'https://cdn.example.com/a.png?token': 'https://cdn.example.com/a.png?[REDACTED]',
    'https://cdn.example.com/a.png?x=&y=1': 'https://cdn.example.com/a.png?x=&y=[REDACTED]',
    'http://[::1]:8080/a.png?k=v': 'http://[::1]:8080/a.png?k=[REDACTED]',
    'https://cdn.example.com/a.png': 'https://cdn.example.com/a.png',
    'file:///tmp/a.png': 'file:///tmp/a.png',
    'data:image/png;base64,AAAA': 'data:image/png;base64,AAAA',
  };
  for (const [url, shown] of Object.entries(cases)) {
    assert.equal(redactUrl(url), shown, url);
    assert.equal(redactUrl(shown), shown, `idempotent: ${shown}`);
  }
  assert.equal(redactUrls('image https://h.example/a.png?k=v failed; see https://u:p@h.example/b'),
    'image https://h.example/a.png?k=[REDACTED] failed; see https://[REDACTED]@h.example/b');
  // Sentence punctuation after a URL stays outside it.
  assert.equal(redactUrls('(https://h.example/a.png?k=v#f): no. Try https://h.example/b?x=[REDACTED].'),
    '(https://h.example/a.png?k=[REDACTED]): no. Try https://h.example/b?x=[REDACTED].');
});

test('convert masks remote URLs in its result and the details panel, not in the players\' data', (t) => {
  const dir = workspace(t);
  const url = 'https://user:pw@example.com/pics/a.png?token=abc123&size=2';
  const shown = 'https://[REDACTED]@example.com/pics/a.png?token=[REDACTED]&size=[REDACTED]';
  const notImage = write(path.join(dir, 'a.png'), 'plain text, not an image');
  const out = path.join(dir, 'out');
  const { result } = run('convert.mjs', [
    '--input', write(path.join(dir, 'dsl.json'), dsl(url)), '--out', out,
    '--asset-map', write(path.join(dir, 'map.json'), { [url]: notImage }),
  ]);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.asset_problems.map((item) => item.url), [shown]);
  const { files, ...rest } = result;
  for (const secret of ['abc123', 'user:pw']) assert.ok(!JSON.stringify(rest).includes(secret), secret);
  // The players need the real URL.
  assert.equal(JSON.parse(fs.readFileSync(files.lottie, 'utf8')).assets.find((a) => a.p && !a.layers).u
    + JSON.parse(fs.readFileSync(files.lottie, 'utf8')).assets.find((a) => a.p && !a.layers).p, url);
  assert.deepEqual(JSON.parse(fs.readFileSync(files.ge, 'utf8')).images.map((item) => item.url), [url]);
  const html = fs.readFileSync(files.preview, 'utf8');
  const data = JSON.parse(/<script type="application\/json" id="kiwibeat-data">(.*?)<\/script>/s.exec(html)[1]);
  assert.deepEqual(data.asset_problems.map((item) => item.url), [shown]);
  const { lottie, ge, ...panel } = data;
  assert.ok(!JSON.stringify(panel).includes('abc123'));
  assert.deepEqual(ge.images.map((item) => item.url), [url]);
});

test('the preview page masks URLs in player errors with the same rule', () => {
  const template = fs.readFileSync(path.join(BRIDGE, 'preview', 'template.html'), 'utf8');
  const source = /\n  (function maskUrls\(text\) \{[\s\S]*?\n  \})\n/.exec(template)[1];
  const maskUrls = new Function(`${source}; return maskUrls;`)();
  const text = 'Galacean Effects: image https://u:p@h.example/a.png?k=v&x=&t failed, '
    + 'see https://h.example/b.png#frag and data:image/png;base64,AAAA (https://h.example/c?s=1).';
  assert.equal(maskUrls(text), redactUrls(text));
  assert.ok(!maskUrls(text).includes('u:p') && !maskUrls(text).includes('k=v'));
});
