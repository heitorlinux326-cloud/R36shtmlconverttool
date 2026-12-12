# HTML2R36S para Android (APK)

App Android nativo mínimo (Java puro, sem AndroidX/Gradle) que abre a
versão mobile numa WebView em tela cheia.

- Pacote: `com.heitor.html2r36s`, minSdk 26, targetSdk 34
- Asset embutido: `assets/mobile.html` (cópia do HTML mobile no build)
- Seletor de arquivos: `WebChromeClient.onShowFileChooser` +
  `ACTION_OPEN_DOCUMENT` (respeita `accept` com MIME types e seleção
  múltipla). Sem AndroidX, o resultado volta por `onActivityResult`.
- Ponte JS `window.AndroidBridge`:
  - `saveBase64(filename, base64)` → salva em Downloads (MediaStore no
    Android 10+, pasta pública/app no 8/9 com permissão) e mostra toast.
    Aceita base64 puro ou data URL. Retorna `boolean`.
  - `beginSave(filename)` / `appendBase64(chunk)` / `finishSave()` /
    `cancelSave()` → alternativa em pedaços para arquivos grandes
    (chunks base64 alinhados a múltiplos de 4 caracteres).
  - `isAndroid()` → `true`, para o template detectar o ambiente.
- Downloads http(s) vão para o DownloadManager; download de `blob:` não
  funciona em WebView — o template mobile deve usar o bridge (ver abaixo).
- Ícone adaptativo vetorial (gamepad) e tema escuro.

## Build

```sh
./build_apk.sh                     # usa ../mobile/HTML2R36S-mobile.html, v1.3.0
./build_apk.sh --version 1.3.0 --html ../mobile/HTML2R36S-mobile.html \
               --out /caminho/HTML2R36S-1.3.0.apk
```

Parâmetros: `--html`, `--version`, `--version-code` (derivado da versão:
1.3.0 → 10300), `--out`, `--keystore`. Equivalentes por ambiente:
`HTML2R36S_MOBILE_HTML`, `HTML2R36S_VERSION`, `HTML2R36S_APK_OUT`,
`HTML2R36S_KEYSTORE`, `ANDROID_TOOLS_DIR`, `HTML2R36S_BUILD_DIR`
(detalhes no cabeçalho do script).

Ferramentas: JDK 17 + Android SDK platform 34/build-tools 34 em
`~/workspace/camera-app/tools` por padrão; se não existirem, o script
baixa os zips diretos (Adoptium/dl.google.com) para `./tools`.
Pipeline: aapt2 → javac → d8 → zipalign → apksigner.
Scratch em `../packaging-work/apk-build`, saída padrão em
`../packaging-work/out/HTML2R36S-<versão>.apk`.

Assinatura: keystore debug gerado em `./debug.keystore` na primeira vez.
**Guarde o mesmo keystore entre releases** — trocar a chave impede o
Android de atualizar o app instalado (exige desinstalar antes). Para
distribuição séria (Play Store), gere uma chave de release e passe com
`--keystore` (a senha hoje é a padrão `android` do debug).

## Teste do bridge sem o template completo

```sh
HTML2R36S_MOBILE_HTML=test/bridge-test.html ./build_apk.sh \
  --out ../packaging-work/out/HTML2R36S-bridge-test.apk
```

`test/bridge-test.html` exercita `saveBase64`, o salvamento em pedaços e
o seletor de arquivos.

## O que o template mobile precisa fazer

No navegador, o template gera um `Blob` e clica num `<a download>`. No
app, detectar o bridge e salvar por ele, por exemplo:

```js
if (window.AndroidBridge && AndroidBridge.isAndroid()) {
  const buf = new Uint8Array(await blob.arrayBuffer());
  let bin = '';
  for (let i = 0; i < buf.length; i += 0x8000) {
    bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  }
  AndroidBridge.saveBase64(portname + '.zip', btoa(bin));
} else {
  // caminho atual com <a download>
}
```

Para ports grandes, preferir `beginSave`/`appendBase64`/`finishSave`
em pedaços (base64 de blocos de 3×N bytes, p.ex. 48 KiB por vez) para
não montar uma string base64 gigante de uma vez.

## Limitações

- Validação estrutural apenas (sem emulador/KVM aqui): apksigner verify,
  aapt2 dump badging, asset conferido por hash. Falta teste em aparelho.
- O APK carrega o HTML mobile inteiro como asset (~17 MB com o runtime
  embutido na 1.2.2).
