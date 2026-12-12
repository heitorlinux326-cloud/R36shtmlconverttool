# Pacote .deb do HTML2R36S

Gera `html2r36s_<versão>_all.deb` com `dpkg-deb --build` (sem debhelper,
sem sudo). Instalação: `sudo apt install ./html2r36s_1.3.0_all.deb`
(resolva as dependências GTK4 pelo apt).

## Build

```sh
./build_deb.sh                  # versão 1.3.0, fonte ../../src
./build_deb.sh --version 1.3.0 --src ../../src \
               --out /caminho/html2r36s_1.3.0_all.deb
```

Parâmetros: `--version`, `--src`, `--out`. Ambiente equivalente:
`HTML2R36S_VERSION`, `HTML2R36S_SRC_DIR`, `HTML2R36S_DEB_OUT`,
`HTML2R36S_BUILD_DIR`, `SOURCE_DATE_EPOCH` (cabeçalho do script).
Staging em `../../packaging-work/deb-build/root`, saída padrão em
`../../packaging-work/out/`.

## Layout instalado

| Caminho | Conteúdo |
|---|---|
| `/usr/bin/html2r36s` | lançador shell relocável |
| `/usr/lib/html2r36s/html2r36s.py` | núcleo (`src/html2r36s.py`) |
| `/usr/lib/html2r36s/assets/runtime-aarch64/` | runtime quixjs |
| `/usr/share/applications/html2r36s.desktop` | entrada no menu |
| `/usr/share/icons/hicolor/{scalable,256x256}/apps/html2r36s.{svg,png}` | ícone |
| `/usr/share/doc/html2r36s/{copyright,changelog.gz}` | docs |

`Depends: python3, python3-gi, gir1.2-gtk-4.0, python3-cairo`,
`Architecture: all` (o runtime aarch64 é dado embutido no port, não
código do host), `Maintainer: Heitor`.

## Localização do runtime — nenhum ajuste no núcleo é necessário

`assets_dir()` em `src/html2r36s.py` já procura, nesta ordem:
`$HTML2R36S_ASSETS`, `sys._MEIPASS/assets` (PyInstaller),
`<pasta do .py>/assets` e caminhos `share/html2r36s/assets`. Como o
`.py` e `assets/` ficam lado a lado em `/usr/lib/html2r36s/`, o runtime
é achado direto; o lançador ainda exporta
`HTML2R36S_ASSETS=/usr/lib/html2r36s/assets` por explicitude (respeita
um valor já definido pelo usuário).

O lançador resolve o prefixo a partir da própria localização, então o
pacote extraído com `dpkg-deb -x` numa pasta qualquer também roda
(foi assim que a CLI foi testada: `--version` e conversão do
`example-game` com cache limpo, runtime embutido a partir do `.deb`).

## Limitações

- Sem maintainer scripts: cache de ícones/desktop é atualizado pelos
  triggers do dpkg nas distros Debian/Ubuntu.
- `changelog.gz` é mínimo, gerado no build; e-mail do mantenedor no
  changelog é placeholder (`heitor@localhost`).
