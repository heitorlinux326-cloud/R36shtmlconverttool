// Testes do núcleo mobile (extrai o <script> principal do template)
const fs = require('fs');
const html = fs.readFileSync('mobile/template.html', 'utf8');
const m = html.match(/<script>([\s\S]*?)\/\* === CORE END === \*\//);
if (!m) throw new Error('core script not found');
eval(m[1]);
const H = globalThis.HTML2R36S;
const enc = new TextEncoder();
const files = obj => new Map(Object.entries(obj).map(([k, v]) => [k, enc.encode(v)]));
function eq(a, b, msg) { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(msg + ': ' + JSON.stringify(a) + ' != ' + JSON.stringify(b)); }

// package.json não-objeto / título numérico não crasham
let info = H.analyzeGame(files({'index.html':'<title>X</title><script>1</script>','package.json':'null'}), 'g.zip', 'en');
eq(info.title, 'X', 'pkg null');
info = H.analyzeGame(files({'index.html':'<canvas></canvas>','package.json':'{"name":123}'}), 'g.zip', 'en');
if (!info.title) throw new Error('numeric title');
// script codificado + absoluto + single-file
info = H.analyzeGame(files({'index.html':'<title>E</title><script src="my%20game.js"></script>','my game.js':'x'}), 'g.zip', 'en');
eq(info.scripts, ['my game.js'], 'encoded script');
info = H.analyzeGame(files({'game.html':'<title>S</title><script src="main.js"></script>'}), 'game.html', 'en');
eq(info.scripts, [], 'single drops external');
// shell injection escapada + resolução sanitizada + xml limpo
info = H.analyzeGame(files({'index.html':'<title>I</title><script>1</script>'}), 'g.zip', 'en');
const shot = new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]);
const {entries} = H.buildPortEntries(info,
  {title:'Evil $(touch PWNED) `id`', width:-5, height:999999, controls:'auto',
   description:'baddesc & <x>', lang:'en'}, null, shot,
  {data: enc.encode('not an image'), ext:'png'});
const byName = Object.fromEntries(entries.map(e => [e.name, new TextDecoder().decode(e.data)]));
const sh = entries.find(e => e.name.endsWith('.sh'));
const echo = new TextDecoder().decode(sh.data).split('\n').find(l => l.startsWith('echo'));
if (!echo.includes('\\$(touch') || !echo.includes('\\`id\\`')) throw new Error('shell injection: ' + echo);
const toml = entries.find(e => e.name.endsWith('port.toml'));
const tomlTxt = new TextDecoder().decode(toml.data);
if (!tomlTxt.includes('width = 640') || tomlTxt.includes('999999')) throw new Error('dims: ' + tomlTxt);
const xml = new TextDecoder().decode(entries.find(e => e.name.endsWith('gameinfo.xml')).data);
if (xml.includes('')) throw new Error('xml control char');
// capa falsa rejeitada (screenshot = placeholder passado)
const shotEntry = entries.find(e => e.name.endsWith('screenshot.png'));
eq([...shotEntry.data.slice(0,4)], [0x89,0x50,0x4e,0x47], 'fake cover');
// controls shim despacha p/ window
if (!H.controlsJs('en', false).includes('targets.push(window)')) throw new Error('controls window');
// zip slip no readZip
(async () => {
  const blob = await H.writeZip([{name:'../../evil.txt', data:enc.encode('x')},
                                 {name:'index.html', data:enc.encode('<title>Z</title>')}]);
  const back = await H.readZip(new Uint8Array(await blob.arrayBuffer()));
  if ([...back.keys()].some(k => k.includes('..'))) throw new Error('zip slip: ' + [...back.keys()]);
  console.log('MOBILE TESTS OK');
})().catch(e => { console.error(e); process.exit(1); });
// --- regressões da auditoria (M1/M2/M4/M6) ---
(async () => {
  // M1: entradas de diretório não viram arquivos; ../ inicial não perde o zip
  let blob = await H.writeZip([
    {name:'game/', data:new Uint8Array(0)},
    {name:'game/index.html', data:enc.encode('<title>G</title><script src="g.js"></script>')},
    {name:'game/js/', data:new Uint8Array(0)},
    {name:'game/g.js', data:enc.encode('x')}]);
  let back = await H.readZip(new Uint8Array(await blob.arrayBuffer()));
  eq([...back.keys()], ['game/index.html','game/g.js'], 'M1 dirs');
  blob = await H.writeZip([{name:'../', data:new Uint8Array(0)},
    {name:'index.html', data:enc.encode('<title>G</title>')}]);
  back = await H.readZip(new Uint8Array(await blob.arrayBuffer()));
  if (!back.has('index.html')) throw new Error('M1 empty-name entry lost zip');
  // M3: CRC adulterado é detectado
  blob = await H.writeZip([{name:'index.html', data:enc.encode('<title>Hi</title>')}]);
  const raw = new Uint8Array(await blob.arrayBuffer());
  const at = new TextDecoder().decode(raw).indexOf('Hi');
  raw[at] = 0x58; // Hi -> Xi sem atualizar CRC
  let threw = false;
  try { await H.readZip(raw); } catch (e) { threw = /CRC/.test(e.message); }
  if (!threw) throw new Error('M3 CRC not checked');
  // M4: node_modules referenciado é copiado; script sem aspas; escape avisa
  let inf = H.analyzeGame(files({'index.html':'<title>N</title><script src=node_modules/lib.js></script>',
    'node_modules/lib.js':'x'}), 'g.zip', 'en');
  eq(inf.scripts, ['node_modules/lib.js'], 'M4 unquoted/node_modules');
  const shot2 = new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]);
  let built = H.buildPortEntries(inf, {controls:'auto', lang:'en'}, null, shot2, null);
  if (!built.entries.some(e => e.name.endsWith('gamedata/node_modules/lib.js')))
    throw new Error('M4 node_modules not copied');
  // M2: capa JPG com screenshot válido; runtime vazio gera erro
  const jpg = new Uint8Array([0xff,0xd8,0xff,0xe0,0,0,0,0,0,0]);
  built = H.buildPortEntries(inf, {controls:'auto', lang:'en'}, null, shot2,
    {data: jpg, ext:'jpg'});
  const shotEntry = built.entries.find(e => e.name.endsWith('screenshot.png'));
  eq([...shotEntry.data.slice(0,4)], [0x89,0x50,0x4e,0x47], 'M2 jpg screenshot');
  threw = false;
  try { H.buildPortEntries(inf, {controls:'auto', lang:'en'}, new Map(), shot2, null); }
  catch (e) { threw = true; }
  if (!threw) throw new Error('M5 empty runtime accepted');
  // M6: entidades no título
  inf = H.analyzeGame(files({'index.html':'<title>Tom &amp; Jerry</title><script>1</script>'}), 'g.zip', 'en');
  eq(inf.title, 'Tom & Jerry', 'M6 entities');
  console.log('MOBILE AUDIT TESTS OK');
})().catch(e => { console.error(e); process.exit(1); });
