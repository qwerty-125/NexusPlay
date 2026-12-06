# Instalador do Nexus Play

Tudo o que gera o instalador para distribuição (por exemplo, nas *Releases* do
GitHub) fica nesta pasta. O código do aplicativo não é alterado pelo build.

## Gerar o instalador

1. Pré-requisitos (uma vez só):
   - [Python 3.12 (64 bits)](https://www.python.org/downloads/)
   - [Inno Setup 6.6 ou mais novo](https://jrsoftware.org/isdl.php) (gratuito)
   - Internet na primeira execução, para baixar as dependências de build
2. Dê dois cliques em **`build_installer.bat`** (ou rode-o de qualquer pasta do terminal).

Resultado:

```
instalador\dist\NexusPlay-Setup-x64.exe          instalador para publicar
instalador\dist\NexusPlay-Setup-x64.exe.sha256   soma SHA-256 (para conferir o download)
```

Opções:

| Comando | O que faz |
|---|---|
| `build_installer.bat -Test` | gera e roda os testes internos do instalador (instala, atualiza e desinstala uma variante isolada) |
| `build_installer.bat -RunUnitTests` | roda antes a suíte de testes do projeto |
| `build_installer.bat -AppUrl https://github.com/<usuario>/<repositorio>` | mostra o link do projeto em "Aplicativos instalados" do Windows |

O script verifica os pré-requisitos e informa o que estiver faltando. Cada execução
deixa um log em `logs\`.

## Etapas do build

1. Cria (na primeira vez) o ambiente `build\venv`, separado do ambiente de desenvolvimento,
   com as versões fixas de `requirements-build.txt`.
2. Copia as licenças de terceiros para `licenses\` (`scripts\collect_licenses.py`).
3. Gera as imagens do assistente com a marca do app (`scripts\make_wizard_images.py`).
4. Gera o programa com o PyInstaller (`config\nexus_play.spec`) em `build\app\Nexus Play\`.
5. Verifica o pacote (`scripts\check_package.py`): nenhum banco, log, backup ou caminho deste
   computador; nenhuma ferramenta de desenvolvimento; todos os componentes necessários.
   Se algo falhar, o instalador não é gerado.
6. Compila o instalador com o Inno Setup (`config\NexusPlay.iss`).

## Estrutura

```
instalador/
├── build_installer.bat      início rápido (chama o .ps1)
├── build_installer.ps1      build completo
├── requirements-build.txt   dependências fixas do build
├── config/
│   ├── nexus_play.spec      PyInstaller (programa em uma pasta, sem console)
│   ├── launcher.py          ponto de entrada do executável
│   └── NexusPlay.iss        Inno Setup (assistente, atalhos, registro, desinstalação)
├── scripts/
│   ├── collect_licenses.py
│   ├── make_wizard_images.py
│   ├── check_package.py
│   ├── test_installer.ps1   testes internos (-Test)
│   └── test_data.py         verificações do banco usadas pelos testes
├── licenses/                licenças dos componentes de terceiros (instaladas em "licencas\")
├── build/                   temporário (ignorado pelo Git)
├── dist/                    instalador final (ignorado pelo Git; publique nas Releases)
└── logs/                    logs de build e relatórios de teste (ignorado pelo Git)
```

## Nova versão

1. Altere `__version__` em `nexus_play/__init__.py` (por exemplo, `0.2.0`).
2. Anote as mudanças em `CHANGELOG.md`.
3. Rode `build_installer.bat -Test`.
4. Publique `dist\NexusPlay-Setup-x64.exe` (e o `.sha256`) numa nova Release do GitHub.

Não altere o `AppId` em `config\NexusPlay.iss`: é ele que faz cada versão nova atualizar a
instalação existente, preservando os dados do usuário. Mudanças no banco de dados são feitas
por migrações do próprio app (`nexus_play/data/migrations`), aplicadas automaticamente na
primeira abertura da versão nova, com backup antes.

## Testes internos (`-Test`)

Usam uma variante do instalador com outra identidade ("Nexus Play (teste interno)"), instalada
numa pasta temporária e com um perfil de usuário falso, para nunca tocar numa instalação real nem
nos dados reais. Verificam: primeira execução zerada, atalhos, registro no Windows, atualização
preservando os dados, desinstalação mantendo os dados, uso da pasta de dados de versões antigas e
remoção dos dados quando pedida. O relatório e capturas da janela ficam em `logs\`.

## Assinatura digital

O instalador e o programa **não são assinados digitalmente** (não há certificado de assinatura de
código). Por isso o Windows SmartScreen pode avisar na primeira execução. Para assinar no futuro,
configure um certificado e a diretiva `SignTool` do Inno Setup em `config\NexusPlay.iss`.
