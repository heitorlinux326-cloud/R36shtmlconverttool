[English](README.md) · **Português**

# HTML2R36S — conversor de jogos HTML para o R36S (PortMaster)

Aplicativo Linux (`.AppImage`, interface **GTK4**) que converte um jogo
HTML5 em um port do **PortMaster** para o **R36S** (RK3326, ARM64, tela
640×480, 1 GB de RAM). A interface gráfica pede glibc ≥ 2.39 (Ubuntu
24.04+, Debian 13, Arch/CachyOS, Fedora 40+); a linha de comando roda em
sistemas mais antigos. Dá pra arrastar a pasta/zip do jogo pra janela.

O jogo convertido roda pelo runtime **quixjs** (JavaScriptCore + SDL2 +
OpenGL ES 2, sem navegador e sem X11), embutido em cada port gerado —
o mesmo runtime dos ports oficiais de RPG Maker MV/MZ, Construct,
GDevelop, Phaser, PixiJS e three.js do PortMaster.

## Downloads

Na [release mais recente](https://github.com/heitorlinux326-cloud/R36shtmlconverttool/releases/latest):

| Plataforma | Arquivo |
|---|---|
| Linux (qualquer distro) | `HTML2R36S-1.3.0-x86_64.AppImage` |
| Linux (Debian/Ubuntu) | `html2r36s_1.3.0_amd64.deb` — novo na 1.3.0 |
| Windows | `HTML2R36S-1.3.0-windows-x64.exe` ou `HTML2R36S-1.3.0-windows-x64.msi` (instalador, novo na 1.3.0) |
| Android | `HTML2R36S-1.3.0.apk` — novo na 1.3.0 |
| Qualquer celular/navegador | `HTML2R36S-mobile.html` (arquivo único offline) |

## Como usar o conversor

```bash
chmod +x HTML2R36S-1.3.0-x86_64.AppImage
./HTML2R36S-1.3.0-x86_64.AppImage
```

1. Selecione a **pasta do jogo**, um **.zip** (ex.: export HTML5 do itch.io)
   ou um **.html único**.
2. Confira o relatório de compatibilidade e ajuste título, resolução,
   FPS (30 é mais estável em jogos pesados), gênero e controles.
3. Clique em **Converter para o R36S** e salve o `.zip` do port.

Também funciona por linha de comando:

```bash
./HTML2R36S-1.3.0-x86_64.AppImage ~/jogos/meu-jogo --fps 30 -o meujogo.zip
./HTML2R36S-1.3.0-x86_64.AppImage jogo.zip --analyze-only   # só o relatório
./HTML2R36S-1.3.0-x86_64.AppImage --help
```

A interface é em inglês por padrão; use o seletor de idioma no
cabeçalho da janela ou `--lang pt` para português brasileiro.

> Se o AppImage não abrir com dois cliques, rode pelo terminal. Em distros
> sem FUSE, use `./HTML2R36S-1.3.0-x86_64.AppImage --appimage-extract-and-run`.

## Como instalar o port no R36S

Copie o `.zip` gerado (**sem extrair**) para a pasta `autoinstall` do
PortMaster no cartão SD:

| Firmware | Pasta |
|---|---|
| ArkOS / dArkOS | `roms/tools/PortMaster/autoinstall/` |
| ROCKNIX / AmberELEC | `roms/ports/PortMaster/autoinstall/` |

Abra o **PortMaster** no aparelho (ele instala sozinho), reinicie e abra o
jogo no menu **Ports**.

Alternativa manual: extraia o zip direto na pasta `ports/` do cartão —
o arquivo `Nome do Jogo.sh` e a pasta `nomedojogo/` ficam lado a lado.

### Estrutura do port gerado

```
meujogo.zip
├── Meu Jogo.sh              # aparece no menu Ports
└── meujogo/
    ├── port.json             # metadados do PortMaster
    ├── gameinfo.xml          # metadados do EmulationStation
    ├── port.toml             # descrição do jogo p/ o quixjs
    ├── quixjs.aarch64        # runtime ARM64
    ├── libs.aarch64/         # SDL2_ttf, libvpx, libopus
    ├── fonts/  licenses/
    ├── screenshot.png  cover.png  README.md
    ├── r36s-controls.js      # botões -> teclas (perfil automático)
    └── gamedata/             # arquivos do jogo + save/
```

## Controles

No perfil **automático** (recomendado para jogos de teclado):

| Botão | Tecla |
|---|---|
| D-pad / analógico esquerdo | Setas |
| A / B / X / Y | Espaço / X / Z / C |
| L1 / R1 | Q / E |
| L2 / R2 | Shift / Tab |
| Start / Select | Enter / Esc |

O mapeamento fica em `r36s-controls.js` dentro da pasta do port e pode ser
editado. Jogos com Gamepad API recebem os botões diretamente também.

**Analógico como mouse:** marque *"Analógico como mouse"* (ou passe
`--mouse` na linha de comando) e o analógico esquerdo move um cursor de
mouse virtual no jogo — **A** é o clique esquerdo, **B** é o clique
direito e **L2/R2** são a roda do mouse. Ótimo para jogos e menus que só
escutam o mouse. Combina com os perfis automático e Gamepad API (no
automático, A/B/L2/R2 e o analógico param de enviar teclas; D-pad, X, Y,
L1, R1, Start e Select continuam). O shim fica em `r36s-mouse.js` dentro
da pasta do port.

> A 1.2.1 corrige o mouse analógico que não respondia no R36S: os
> eventos agora são entregues ao canvas, body, document e window (o
> quixjs não os propaga), foram adicionados equivalentes de toque e a
> setinha do cursor é desenhada no próprio canvas do jogo. As
> coordenadas também batem com engines que convertem a partir de
> pageX/tamanho CSS (ex.: GDevelop).
>
> A 1.3.0 traz interface redesenhada no Linux (GTK4), no Windows e
> no mobile — seções agrupadas, relatório de compatibilidade legível
> com estado vazio amigável, status/progresso claros — e novos
> pacotes Android (.apk), Debian/Ubuntu (.deb) e instalador do
> Windows (.msi). Também protege a extração contra zip-bombs
> (limite de 2 GiB / 50.000 arquivos com erro amigável), decodifica
> nomes CP437 de zips antigos do Windows no mobile, lê arquivos
> zip64 no mobile e corrige a janela do Windows travando ao analisar
> jogos grandes e a troca de idioma no meio da conversão.
>
> A 1.2.2 é uma versão de correções de uma auditoria completa: os
> eventos de teclado agora chegam a canvas/body/document/window
> como os de mouse, injeção de shell pelo título do jogo é escapada,
> zip-slip na versão mobile é bloqueado, zip/package.json
> corrompidos não crasham mais, resoluções inválidas e capas falsas
> são rejeitadas, e vários casos de borda foram corrigidos nas
> versões Linux, Windows e mobile.

Atalhos do runtime: **Select+Start** sai, **Select+R2** volta ao menu do
port, **Select+R1** captura a tela, **Select+L1** abre a lupa.

Saves (incluindo `localStorage`) ficam em
`ports/<port>/gamedata/save/`.

## O que funciona / o que não funciona

O quixjs **não é um navegador completo**. Em geral funciona bem:

- Canvas 2D e WebGL1 (OpenGL ES 2)
- WebAudio com ogg/mp3/wav; `<video>` WebM/MP4
- Gamepad API, teclado, `localStorage` salvo em disco
- RPG Maker MV/MZ, Construct 2/3, GDevelop 5, Phaser 2, PixiJS v4,
  three.js e JavaScript puro

Não funciona ou é parcial:

- `fetch()` (use XMLHttpRequest para arquivos locais), WebGL2, WebAssembly
- Só toque (o R36S não tem tela sensível ao toque; jogos só de mouse precisam da opção "Analógico como mouse")
- HTML/CSS desenhado na tela: só o `<canvas>` aparece — menus em HTML
  precisam ser refeitos em canvas ou o jogo precisa desenhar tudo nele

O conversor avisa no relatório quando detecta esses casos.

## Créditos e licenças

- **quixjs 0.7.0** (GPL-3.0), de lowlevel-1989 —
  https://github.com/lowlevel-1989/quixjs
  (código-fonte do runtime; licenças completas vão em `licenses/` de
  cada port e dentro do AppImage)
- Python (PSF) e GTK4 embutido no AppImage.
- HTML2R36S: código em `src/html2r36s.py`.
