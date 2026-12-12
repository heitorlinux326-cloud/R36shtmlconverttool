# Instalador .msi do HTML2R36S (Windows x64)

Empacota o `.exe` do PyInstaller num MSI per-machine:

- Instala em `Program Files\HTML2R36S\HTML2R36S.exe`
- Atalhos no menu Iniciar e na área de trabalho
- Desinstalador registrado (Apps e recursos / Painel de Controle),
  com ícone e links do projeto
- `MajorUpgrade`: instalar uma versão nova remove a anterior
  (**não mude o `UpgradeCode` em `html2r36s.wxs` entre releases**)
- UI mínima do WiX (`WixUI_Minimal`, com `License.rtf` GPL-3.0)

## Build (no Linux, com wixl/msitools)

```sh
./build_msi.sh --version 1.3.0 \
  --exe ~/workspace/your_files/HTML2R36S-1.3.0-windows-x64.exe
```

Parâmetros: `--exe`, `--version` (X.Y.Z numérico, exigência do MSI),
`--out`. Ambiente equivalente: `HTML2R36S_EXE`, `HTML2R36S_VERSION`,
`HTML2R36S_MSI_OUT`, `HTML2R36S_BUILD_DIR`. Saída padrão:
`../../packaging-work/out/HTML2R36S-<versão>-x64.msi`.

Ferramenta: usa o `wixl` do PATH se existir; senão baixa os `.deb` do
Ubuntu (`wixl`, `wixl-data`, `msitools`, `libgcab-1.0-0`,
`libmsi-1.0-0`, `libgsf-1-114`) com `apt-get download` e extrai sem
sudo em `../../packaging-work/msitools-root`, rodando com
`LD_LIBRARY_PATH` e `--wxidir/--extdir` da árvore extraída.
Testado no Ubuntu 24.04 com wixl 0.103.

Detalhes do wixl 0.103 que o `.wxs` já contorna:

- `Package/@Platform` não é suportado (arquitetura vai por `wixl -a x64`).
- Elemento `WixVariable` não é suportado.
- O `WixUI_Minimal` lê `License.rtf` (nome fixo) do diretório atual —
  por isso o arquivo fica nesta pasta e o script roda a partir dela.

## Validação feita (placeholder 1.2.2)

- `msiinfo suminfo/tables/export`: ProductName/Version, UpgradeCode,
  File, Shortcut (menu Iniciar + área de trabalho), Directory
  (`ProgramFiles64Folder/HTML2R36S`) conferidos.
- Instalação silenciosa sob Wine em prefixo novo
  (`wine64 msiexec /i HTML2R36S-1.2.2-x64.msi /qn`): exe instalado com
  hash idêntico ao original, os dois atalhos criados, entrada de
  desinstalação registrada; `msiexec /x ... /qn` removeu tudo.

## Limitações

- Sem assinatura digital (Authenticode): o SmartScreen do Windows vai
  avisar na primeira execução, igual ao `.exe` atual.
- UI em inglês (idioma 1033 do pacote), como o restante do instalador.
- O `.msi` fica do tamanho do `.exe` (~28 MB): o cab não comprime mais
  um PyInstaller já comprimido.
