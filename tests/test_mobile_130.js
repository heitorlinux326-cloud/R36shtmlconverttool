// Regressões mobile da 1.3.0: CP437, zip64, limites anti zip-bomb
// (zip/tar/gzip), hook AndroidBridge de salvamento.
const fs = require('fs');
const zlib = require('zlib');
const html = fs.readFileSync('mobile/template.html', 'utf8');
const m = html.match(/<script>([\s\S]*?)\/\* === CORE END === \*\//);
if (!m) throw new Error('core script not found');
eval(m[1]);
const H = globalThis.HTML2R36S;
const enc = new TextEncoder();
function eq(a, b, msg) {
  if (JSON.stringify(a) !== JSON.stringify(b))
    throw new Error(msg + ': ' + JSON.stringify(a) + ' != ' + JSON.stringify(b));
}
async function throws(promise, re, msg) {
  try { await promise; } catch (e) {
    if (re.test(e.message)) return;
    throw new Error(msg + ': wrong error: ' + e.message);
  }
  throw new Error(msg + ': did not throw');
}
// zip cru (store) p/ controlar flags/nomes/zip64
function rawZip(entries, zip64) {
  const chunks = [], central = [];
  let offset = 0;
  for (const [nameBytes, data] of entries) {
    const crc = H.crc32(data);
    const extra = zip64 ? (() => {
      const b = new Uint8Array(4 + 24), dv = new DataView(b.buffer);
      dv.setUint16(0, 1, true); dv.setUint16(2, 24, true);
      dv.setBigUint64(4, BigInt(data.length), true);
      dv.setBigUint64(12, BigInt(data.length), true);
      dv.setBigUint64(20, BigInt(offset), true);
      return b;
    })() : new Uint8Array(0);
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true);
    local.setUint16(4, zip64 ? 45 : 20, true);
    local.setUint32(14, crc, true);
    local.setUint32(18, data.length, true);
    local.setUint32(22, data.length, true);
    local.setUint16(26, nameBytes.length, true);
    local.setUint16(28, extra.length, true);
    chunks.push(new Uint8Array(local.buffer), nameBytes, extra, data);
    const cen = new DataView(new ArrayBuffer(46));
    cen.setUint32(0, 0x02014b50, true);
    cen.setUint16(4, zip64 ? 45 : 20, true);
    cen.setUint16(6, zip64 ? 45 : 20, true);
    cen.setUint32(16, crc, true);
    cen.setUint32(20, zip64 ? 0xFFFFFFFF : data.length, true);
    cen.setUint32(24, zip64 ? 0xFFFFFFFF : data.length, true);
    cen.setUint16(28, nameBytes.length, true);
    cen.setUint16(30, extra.length, true);
    cen.setUint32(42, zip64 ? 0xFFFFFFFF : offset, true);
    central.push(new Uint8Array(cen.buffer), nameBytes, extra);
    offset += 30 + nameBytes.length + extra.length + data.length;
  }
  const cdSize = central.reduce((a, c) => a + c.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, entries.length, true);
  end.setUint16(10, entries.length, true);
  end.setUint32(12, cdSize, true);
  end.setUint32(16, offset, true);
  const all = [...chunks, ...central, new Uint8Array(end.buffer)];
  const out = new Uint8Array(all.reduce((a, c) => a + c.length, 0));
  let at = 0;
  for (const c of all) { out.set(c, at); at += c.length; }
  return out;
}

(async () => {
  // CP437: nome sem flag UTF-8, 0x82 = é (como o Python decodifica)
  let zip = rawZip([
    [enc.encode('index.html'),
     enc.encode('<title>C</title><script src="café.js"></script>')],
    [new Uint8Array([...enc.encode('caf'), 0x82, ...enc.encode('.js')]),
     enc.encode('x')],
  ], false);
  let files = await H.readZip(zip);
  eq([...files.keys()], ['index.html', 'café.js'], 'CP437 name');
  const info = H.analyzeGame(files, 'g.zip', 'en');
  eq(info.scripts, ['café.js'], 'CP437 script found');

  // zip64 com sentinelas 0xFFFFFFFF + extra 0x0001
  zip = rawZip([[enc.encode('index.html'),
                 enc.encode('<title>Z</title><script>1</script>')]], true);
  files = await H.readZip(zip);
  eq([...files.keys()], ['index.html'], 'zip64 sentinel');

  // limites: total descomprimido (mensagem PT) e nº de entradas
  const saved = { ...H.LIMITS };
  const bombBlob = await H.writeZip(
    [{ name: 'index.html', data: enc.encode('<title>B</title>') },
     { name: 'big.bin', data: new Uint8Array(5000) }]);
  try {
    H.LIMITS.maxExtractBytes = 1000;
    const blob = bombBlob;
    await throws(H.readZip(new Uint8Array(await blob.arrayBuffer()), 'pt'),
                 /zip-bomb/, 'zip bomb total PT');
    // gzip bomb (runtime)
    const gz = zlib.gzipSync(new Uint8Array(5000));
    await throws(H.gunzip(new Uint8Array(gz), 'en'), /zip-bomb/,
                 'gzip bomb');
    // tar bomb
    const tar = new Uint8Array(1024 + 5120);
    tar.set(enc.encode('quixjs-x/quixjs'), 0);
    tar.set(enc.encode((5000).toString(8).padStart(11, '0') + '\0'), 124);
    tar[156] = '0'.charCodeAt(0);
    let threw = false;
    try { H.parseTar(tar, 'en'); } catch (e) { threw = /zip-bomb/.test(e.message); }
    if (!threw) throw new Error('tar bomb not blocked');
    H.LIMITS.maxExtractBytes = saved.maxExtractBytes;
    H.LIMITS.maxExtractEntries = 2;
    const many = await H.writeZip([1, 2, 3].map(i =>
      ({ name: 'f' + i + '.txt', data: enc.encode('x') })))
      .catch(e => e);
    // writeZip também respeita o limite de entradas
    if (!(many instanceof Error) || !/zip-bomb/.test(many.message))
      throw new Error('entries limit on writeZip: ' + many);
  } finally {
    Object.assign(H.LIMITS, saved);
  }

  // AndroidBridge: usa saveBase64(nome, base64) em vez do download
  const payload = new Uint8Array([0, 1, 2, 250, 251, 252]);
  const blob = new Blob([payload], { type: 'application/zip' });
  let bridgeCall = null;
  globalThis.AndroidBridge = {
    saveBase64(name, b64) { bridgeCall = [name, b64]; },
  };
  let how = await H.savePortZip(blob, 'meujogo.zip');
  eq(how, 'bridge', 'bridge path chosen');
  eq(bridgeCall[0], 'meujogo.zip', 'bridge filename');
  eq([...Buffer.from(bridgeCall[1], 'base64')], [...payload],
     'bridge base64 round-trip');
  delete globalThis.AndroidBridge;

  // sem bridge: caminho clássico <a download> (env falso)
  let clicked = null, revoked = null;
  const fakeEnv = {
    document: {
      createElement: () => ({
        click() { clicked = [this.href, this.download]; },
        remove() {},
      }),
      body: { appendChild() {} },
    },
    URL: {
      createObjectURL: () => 'blob:fake',
      revokeObjectURL: u => { revoked = u; },
    },
    setTimeout: fn => fn(),
  };
  how = await H.savePortZip(blob, 'meujogo.zip', fakeEnv);
  eq(how, 'download', 'download path chosen');
  eq(clicked, ['blob:fake', 'meujogo.zip'], 'download anchor');
  eq(revoked, 'blob:fake', 'object URL revoked');

  console.log('MOBILE 1.3.0 TESTS OK');
})().catch(e => { console.error(e); process.exit(1); });

// fluxo completo simulado: analisar example-game, montar port com o
// runtime real, zipar, reler e salvar pelo bridge
(async () => {
  const tarPath = 'research/quixjs-aarch64.tar.gz';
  if (!fs.existsSync(tarPath)) {
    console.log('MOBILE ROUND-TRIP SKIPPED (no runtime tarball)');
    return;
  }
  const gameFiles = new Map([
    ['index.html', new Uint8Array(fs.readFileSync('example-game/index.html'))],
    ['game.js', new Uint8Array(fs.readFileSync('example-game/game.js'))],
  ]);
  const info = H.analyzeGame(gameFiles, 'example.zip', 'pt');
  if (!info.title) throw new Error('round-trip title');
  const runtime = H.parseTar(
    await H.gunzip(new Uint8Array(fs.readFileSync(tarPath)), 'pt'), 'pt');
  const shot = await H.pngPlaceholder(info.title);
  const { entries, portname } = H.buildPortEntries(info,
    { lang: 'pt', controls: 'auto', mouse: true }, runtime, shot, null);
  const blob = await H.writeZip(entries, null, 'pt');
  const back = await H.readZip(new Uint8Array(await blob.arrayBuffer()), 'pt');
  for (const suffix of ['.sh', '/port.toml', '/port.json', '/gameinfo.xml',
                        '/quixjs.aarch64', '/r36s-controls.js',
                        '/r36s-mouse.js', '/gamedata/index.html',
                        '/gamedata/game.js', '/screenshot.png']) {
    if (![...back.keys()].some(k => k.endsWith(suffix)))
      throw new Error('round-trip missing ' + suffix);
  }
  let saved = null;
  globalThis.AndroidBridge = { saveBase64(n, b) { saved = [n, b]; } };
  const how = await H.savePortZip(blob, portname + '.zip');
  delete globalThis.AndroidBridge;
  if (how !== 'bridge' || saved[0] !== portname + '.zip' ||
      Buffer.from(saved[1], 'base64').length !== blob.size)
    throw new Error('round-trip bridge save');
  console.log('MOBILE ROUND-TRIP OK (' + entries.length + ' entries)');
})().catch(e => { console.error(e); process.exit(1); });

// sintaxe de todos os <script> do template (core + UI)
for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g))
  new Function(m[1]);
console.log('MOBILE SCRIPT SYNTAX OK');
