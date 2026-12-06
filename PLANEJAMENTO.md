# NEXUS PLAY — Planejamento Técnico

> Documento de arquitetura para aprovação. Nenhuma linha de código será escrita antes do aceite.
> Data: 05/12/2026

---

## 1. Análise dos requisitos

| Área | Interpretação | Viabilidade |
|---|---|---|
| Biblioteca universal | Um modelo único de "jogo" com um **tipo de lançamento** (executável, URL, arquivo HTML5, SWF, emulador+ROM, Flashpoint, protocolo de outra loja). | Total |
| Detecção de instalados | Varredura de pastas escolhidas + leitura opcional de registros do Windows (Desinstalar programas) e manifestos de Steam/Epic/GOG/EA quando presentes. | Total para pastas; parcial para lojas (somente leitura de arquivos locais) |
| Tempo de jogo | Monitorar o processo iniciado **e** seus processos filhos (launchers que reabrem o jogo). | Total, com heurística para lançadores que encerram cedo |
| Flashpoint | Ler `Data/flashpoint.sqlite` em **somente leitura**, mostrar capas de `Data/Images`, iniciar via protocolo oficial `flashpoint://run/<id>`. | Total — verificado na instalação local (v14.0.3 Infinity, 221.660 jogos, protocolo registrado) |
| Controles | Detecção, identificação Xbox/PlayStation, perfis, mapeamento. | Parcial — ver Riscos §8 |
| Interface | 6 páginas, tema escuro, animações, pt-BR. | Total |
| Executável .exe | PyInstaller (one-folder) + instalador Inno Setup opcional. | Total |

**Decisões de escopo explícitas**
- O Nexus Play **não** reproduz jogos Flash por conta própria; Flash/Shockwave/etc. sempre passam pelo Flashpoint ou por um player configurado pelo usuário (ex.: Ruffle standalone, Flash Projector).
- Jogos HTML5/navegador abrem no navegador padrão ou num navegador escolhido (ex.: modo `--app` do Edge/Chrome para janela própria). Não haverá motor web embutido (QtWebEngine pesa ~150 MB e contraria "baixo consumo").
- Não há metadados online obrigatórios. Busca de capas online fica como **opcional** e só via fontes gratuitas sem chave; o essencial funciona offline.

---

## 2. Tecnologias escolhidas

| Camada | Escolha | Motivo |
|---|---|---|
| Linguagem | **Python 3.12** (já instalado em `C:\Program Files\Python312`) | Requisito |
| Interface | **PySide6 (Qt 6, Widgets + QSS)** | Nativo, LGPL, rápido, sem WebEngine. Widgets consomem bem menos memória que QML para grades grandes; usarei `QListView` + modelo virtualizado para suportar dezenas de milhares de capas. |
| Banco | **SQLite** (módulo `sqlite3` da stdlib) em modo WAL | Requisito, sem ORM para reduzir dependências e tempo de boot |
| Processos | **psutil** | Rastrear árvore de processos, tempo de jogo e encerramento |
| Controles | **pygame-ce** (apenas o subsistema SDL2 joystick/gamecontroller, sem janela) + **XInput via ctypes** | SDL2 tem a melhor base de dados de controles (Xbox, DualShock 4, DualSense, Switch Pro, genéricos). XInput via ctypes dá vibração e leitura confiável de Xbox sem dependência extra. |
| Imagens | Qt (`QImage`/`QImageReader`) | Redimensiona/gera miniaturas sem Pillow |
| Ícones de .exe | API Win32 via ctypes (`ExtractIconEx`/`SHGetFileInfo`) + `QFileIconProvider` | Extrair ícone como capa provisória |
| Testes | **pytest** + **pytest-qt** | Testes de lógica e de widgets |
| Empacotamento | **PyInstaller** + **Inno Setup** (opcional, gratuito) | `.exe` e instalador |

**Dependências de execução (3):** `PySide6-Essentials`, `psutil`, `pygame-ce`.
**Dependências de desenvolvimento:** `pytest`, `pytest-qt`, `pyinstaller`.

> `PySide6-Essentials` em vez de `PySide6` completo: exclui WebEngine, 3D, Multimedia etc. (~60% menor).

---

## 3. Arquitetura

Arquitetura em camadas, com a interface sem acesso direto ao banco:

```
┌──────────────────────── UI (PySide6) ────────────────────────┐
│ Páginas · Componentes · Diálogos · Tema · Atalhos · Toasts   │
└──────────────▲───────────────────────────────────────────────┘
               │ sinais Qt / chamadas a serviços
┌──────────────┴─────────── Serviços (core) ───────────────────┐
│ LibraryService · LaunchService · PlaytimeTracker              │
│ ScannerService · ImportExport · BackupService · Integrity     │
│ ControllerService · NotificationBus · SettingsService · Stats │
└──────────────▲──────────────────────────────▲────────────────┘
               │                              │
┌──────────────┴──── Dados ───────┐   ┌───────┴──── Integrações ────┐
│ Database (sqlite3, migrações)   │   │ Flashpoint (somente leitura)│
│ Repositórios por entidade       │   │ Emuladores (modelos de cmd) │
│ AssetStore (imagens em disco)   │   │ Steam/Epic/GOG (manifestos) │
└─────────────────────────────────┘   │ Windows (registro, ícones,  │
                                      │ inicialização automática)   │
                                      └─────────────────────────────┘
```

Princípios:
- **Interface nunca bloqueia**: varreduras, importação do Flashpoint, verificação de integridade e geração de miniaturas rodam em `QThreadPool`, com progresso e cancelamento.
- **Lançadores plugáveis**: cada tipo de jogo tem uma classe `Launcher` (`ExecutableLauncher`, `UrlLauncher`, `EmulatorLauncher`, `FlashpointLauncher`, `ProtocolLauncher`). Adicionar um tipo novo não mexe no resto.
- **Uma única instância** do app (`QLocalServer`), que também permite atalhos externos `nexusplay.exe --launch <id>`.

---

## 4. Estrutura de pastas

```
Nexus Play/
├─ nexus_play/
│  ├─ __main__.py              # ponto de entrada (python -m nexus_play)
│  ├─ app.py                   # bootstrap: logs, banco, tema, janela
│  ├─ paths.py                 # %LOCALAPPDATA%\Nexus Play\ (dados do usuário; antes %APPDATA%\NexusPlay\, ver seção 14)
│  ├─ core/
│  │  ├─ models.py             # dataclasses: Game, Category, Session, Profile...
│  │  ├─ library.py            # CRUD, busca, filtros, ordenação
│  │  ├─ launching/            # base.py, executable.py, url.py, emulator.py,
│  │  │                        # flashpoint.py, protocol.py
│  │  ├─ playtime.py           # rastreador de processos (psutil)
│  │  ├─ scanner.py            # detecção de executáveis em pastas
│  │  ├─ exe_heuristics.py     # escolhe o executável "principal" de uma pasta
│  │  ├─ integrity.py          # caminhos inválidos
│  │  ├─ backup.py             # backup/restauração (.nexusbackup = zip)
│  │  ├─ import_export.py      # listas JSON/CSV
│  │  ├─ stats.py
│  │  ├─ settings.py
│  │  └─ notifications.py
│  ├─ data/
│  │  ├─ database.py           # conexão, WAL, transações, backup automático
│  │  ├─ migrations/           # 0001_inicial.sql, 0002_...sql
│  │  ├─ repositories/         # games, categories, sessions, controllers...
│  │  └─ assets.py             # armazenamento de capas/fundos/miniaturas
│  ├─ integrations/
│  │  ├─ flashpoint/           # detector, leitor do sqlite, imagens, launcher
│  │  ├─ emulators.py          # predefinições (RetroArch, PCSX2, Dolphin, PPSSPP...)
│  │  ├─ stores.py             # Steam (libraryfolders.vdf/appmanifest),
│  │  │                        # Epic (manifests .item), GOG (registro)
│  │  └─ windows.py            # registro, ícones, Run key, atalhos
│  ├─ controllers/
│  │  ├─ backend_sdl.py        # pygame-ce (SDL2) sem janela
│  │  ├─ xinput.py             # ctypes XInput 1.4
│  │  ├─ service.py            # detecção, eventos de conexão
│  │  └─ profiles.py           # perfis, mapeamentos, associação por jogo
│  └─ ui/
│     ├─ main_window.py        # barra lateral + área de páginas animada
│     ├─ theme/                # tokens de cor, QSS gerado, temas
│     ├─ icons/                # SVGs próprios (conjunto único e consistente)
│     ├─ widgets/              # GameCard, GameGrid, SearchBar, Toast, ...
│     ├─ pages/                # home, library, game_detail, controllers,
│     │                        # platforms, settings, stats
│     └─ dialogs/              # editar jogo, importar, scan, confirmar...
├─ tests/                      # pytest + pytest-qt
├─ resources/                  # logo, ícone .ico, fontes
├─ scripts/
│  ├─ run.bat / run.ps1        # cria venv se preciso e inicia
│  ├─ build.ps1                # PyInstaller (movido para instalador\ na seção 14)
│  └─ installer.iss            # Inno Setup (movido para instalador\ na seção 14)
├─ docs/                       # ARQUITETURA.md, CONTROLES.md, FLASHPOINT.md
├─ requirements.txt / requirements-dev.txt
├─ pyproject.toml
└─ README.md
```

**Dados do usuário** (fora da pasta do programa, sobrevivem a atualizações; desde a seção 14 em
`%LOCALAPPDATA%\Nexus Play\`, com a pasta antiga mantida para quem já a usava):

```
%APPDATA%\NexusPlay\
├─ nexus.db                 # banco SQLite
├─ backups\                 # backups automáticos (rotação: últimos 10)
├─ assets\
│  ├─ covers\<id>.webp|png  # capas (originais redimensionadas a ≤ 1200 px)
│  ├─ backgrounds\
│  ├─ icons\
│  └─ thumbs\               # miniaturas em cache (regeneráveis)
└─ logs\nexus.log           # rotação por tamanho (5 × 2 MB)
```

---

## 5. Modelo de banco de dados

Todas as datas em UTC ISO-8601. Imagens são **caminhos relativos** a `assets\`, nunca BLOBs.

```sql
schema_version(version INTEGER, applied_at TEXT)

platforms(                         -- "Windows", "Flashpoint", "Navegador", "RetroArch – SNES"...
  id INTEGER PK, name TEXT UNIQUE, kind TEXT,          -- native|browser|flash|emulator|flashpoint|store
  executable TEXT, args_template TEXT,                 -- ex.: -L "{core}" "{rom}"
  working_dir TEXT, icon_path TEXT, enabled INTEGER, created_at TEXT)

games(
  id INTEGER PK,
  title TEXT NOT NULL, sort_title TEXT,
  description TEXT, developer TEXT, publisher TEXT,
  release_date TEXT,                                   -- pode ser só o ano
  platform_id INTEGER REFERENCES platforms,
  launch_type TEXT NOT NULL,                           -- executable|url|file|emulator|flashpoint|protocol
  launch_target TEXT NOT NULL,                         -- caminho, URL, ROM, id do Flashpoint, appid...
  launch_args TEXT, working_dir TEXT,
  run_as_admin INTEGER DEFAULT 0,
  cover_path TEXT, background_path TEXT, icon_path TEXT,
  source TEXT,                                         -- manual|scan|flashpoint|steam|epic|gog|import
  external_id TEXT,                                    -- id na origem (evita duplicatas)
  install_status TEXT,                                 -- installed|missing|not_installed|unknown
  is_favorite INTEGER DEFAULT 0, is_hidden INTEGER DEFAULT 0,
  rating INTEGER, notes TEXT,
  playtime_seconds INTEGER DEFAULT 0,                  -- cache agregado de play_sessions
  play_count INTEGER DEFAULT 0,
  last_played_at TEXT, added_at TEXT, updated_at TEXT,
  path_checked_at TEXT,
  UNIQUE(source, external_id))
  -- índices: title, last_played_at, playtime_seconds, platform_id, is_favorite

genres(id PK, name UNIQUE)             game_genres(game_id, genre_id, PK(both))
categories(id PK, name UNIQUE, color, icon, sort_order, created_at)
game_categories(game_id, category_id, PK(both))

play_sessions(                        -- histórico
  id PK, game_id REFERENCES games ON DELETE CASCADE,
  started_at TEXT, ended_at TEXT, duration_seconds INTEGER,
  exit_code INTEGER, ended_reason TEXT)               -- normal|crash|app_closed|recovered

launch_errors(id PK, game_id, occurred_at, message)

watched_folders(id PK, path UNIQUE, recursive INTEGER, auto_scan INTEGER, last_scan_at)
scan_ignore(id PK, path UNIQUE)       -- executáveis que o usuário rejeitou (não reaparecem)

settings(key TEXT PK, value TEXT)     -- JSON por chave

controller_profiles(
  id PK, name UNIQUE, controller_type TEXT,           -- xbox|playstation|switch|generic|any
  deadzone_left REAL, deadzone_right REAL, trigger_threshold REAL,
  invert_y INTEGER, vibration INTEGER, created_at, updated_at)
controller_mappings(profile_id, source_input TEXT, target_action TEXT, PK(profile_id, source_input))
game_controller_profiles(game_id PK, profile_id)       -- associação por jogo
known_controllers(guid TEXT PK, name, type, last_seen_at, default_profile_id)

flashpoint_install(id PK, root_path, version, db_mtime, last_sync_at)
```

**Proteção contra perda de dados**
1. `PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `synchronous=NORMAL`.
2. Migrações numeradas, cada uma dentro de transação; **antes de qualquer migração** é feita cópia com a API `sqlite3.backup()`.
3. Backup automático diário + na saída (rotação de 10).
4. Sessão de jogo gravada no **início** e atualizada a cada 60 s → se o app travar, o tempo não se perde (`ended_reason = recovered` no próximo boot).
5. `PRAGMA integrity_check` no boot (rápido) com oferta de restaurar o último backup se falhar.
6. Remoção de jogos sempre com confirmação; remoção nunca apaga arquivos do jogo.

---

## 6. Detalhamento das funcionalidades-chave

### 6.1 Detecção e importação
- **Varredura de pastas**: procura `.exe`, `.lnk`, `.url`, `.html`, `.swf`, ROMs (extensões por emulador). Descarta instaladores/desinstaladores/redistribuíveis por heurística (`unins*`, `setup`, `vc_redist`, `UnityCrashHandler`, `dxsetup`, `*launcher*` com menor prioridade etc.) e prefere o executável com nome parecido com a pasta e maior tamanho. Resultado vai para uma **tela de revisão**: o usuário marca o que importar, corrige nome e executável. Nada entra sem confirmação.
- **Importação em lote**: arrastar vários arquivos/pastas para a janela, ou escolher vários de uma vez.
- **Lojas** (opcional, somente leitura de arquivos locais): Steam (`libraryfolders.vdf` + `appmanifest_*.acf` → lança `steam://rungameid/<id>`), Epic (`ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item`), GOG (registro `GOG.com\Games`). Isso cobre "jogos instalados no Windows" sem prometer leitura de contas online.

### 6.2 Flashpoint
- **Detecção**: protocolo `flashpoint://` no registro (aponta para o launcher), pastas comuns (`C:\Flashpoint`, `D:\Flashpoint`, `%USERPROFILE%\Flashpoint`) e configuração manual.
- **Leitura**: `Data/flashpoint.sqlite` aberto em **somente leitura** (`mode=ro`), sem nunca escrever nele. Tabelas usadas: `game`, `game_data`, `tag`, `platform`.
- **Catálogo vs. biblioteca**: o Flashpoint tem 221 mil jogos — importar tudo seria inútil. A página Plataformas → Flashpoint terá um **navegador do catálogo** (busca, filtro por plataforma Flash/HTML5/Shockwave/Unity…, tags, ocultar "extreme" por padrão) consultando o sqlite do Flashpoint diretamente, e o usuário **adiciona à biblioteca** os jogos que quiser (individual ou seleção múltipla, ou por playlist do Flashpoint).
- **Capas**: `Data/Images/Logos/<aa>/<bb>/<id>.png` e `Screenshots/...` (convertidos em miniaturas; se ausentes no Infinity, mostra placeholder e explica que o Flashpoint baixa a imagem ao abrir o jogo lá).
- **Iniciar**: `flashpoint://run/<gameId>` — mecanismo oficial do launcher, que cuida de servidor proxy, download do jogo (Infinity) e player correto. Tempo de jogo é medido pela árvore de processos do launcher, com aviso de que é aproximado.
- **Curations (aba Curar)** — adicionado em 05/12/2026: pastas em `Curations/Working/<pasta>` com `meta.yaml`, `content/`, `logo.png`, `ss.png`, lidas sem alteração. A pasta é o identificador da curation; o `UUID` do `meta.yaml` só vira ID de jogo quando publicada (usado para não duplicar). Não há URL `flashpoint://` para curations: a abertura usa o mesmo pedido do botão “Executar” da aba Curar (`LAUNCH_CURATION`, com a curation obtida por `CURATE_GET_LIST`), enviado ao backend local do Launcher (WebSocket em `localhost`, portas de `Launcher/config.json`, autenticado com `Launcher/secret.dat`). Os números das mensagens são lidos do `app.asar` instalado. O Launcher é aberto se estiver fechado. Curations incompletas são sinalizadas e não são enviadas.
- **Erros tratados**: Flashpoint não encontrado/movido, banco bloqueado/versão de esquema desconhecida, jogo removido do catálogo, protocolo não registrado (oferece abrir o launcher), jogo marcado como "broken".

### 6.3 Tempo de jogo
`psutil` acompanha o PID iniciado e descendentes. Para lançadores que se fecham e deixam o jogo rodando, o usuário pode definir "processo a monitorar" (nome do .exe) por jogo. Sessões < 10 s não contam (configurável).

### 6.4 Controles
- Lista de controles conectados com nome, tipo (Xbox/PlayStation/Switch/genérico), bateria (quando o Windows informa), teste visual dos botões em tempo real e teste de vibração.
- Perfis: zonas mortas, inversão de eixos, vibração, mapeamento de botões.
- **Uso dos mapeamentos**: (a) navegação do próprio Nexus Play pelo controle (modo "sofá"), (b) exportação do mapeamento como texto de configuração para emuladores que aceitam (RetroArch `.cfg`), (c) associação perfil↔jogo exibida antes de jogar.
- **Limitação honesta** (ver §8): o Nexus Play **não remapeia controles em nível de sistema** para outros jogos. Isso exige driver virtual (ViGEmBus — descontinuado em 2023) ou injeção; fora de escopo por estabilidade e segurança. A documentação vai dizer isso claramente e sugerir Steam Input / DS4Windows quando necessário.

### 6.5 Páginas
Início · Biblioteca · Detalhes do jogo · Controles · Plataformas · Estatísticas · Configurações (tema/cor de destaque, pastas monitoradas, plataformas, iniciar com o Windows, desempenho — animações on/off, tamanho de cache, minimizar ao jogar — backup/restauração, logs).

### 6.6 Atalhos de teclado (iniciais)
`Ctrl+F` buscar · `Ctrl+N` adicionar jogo · `Ctrl+1..7` páginas · `Enter` jogar selecionado · `F2` editar · `Del` remover (com confirmação) · `Ctrl+G` alternar grade/lista · `F5` reescanear · `Esc` voltar.

---

## 7. Plano de implementação (etapas)

Cada etapa termina com: testes executados → correções → documentação atualizada → relatório → próxima etapa. O app permanece executável ao fim de cada uma.

| # | Etapa | Entregáveis | Testes |
|---|---|---|---|
| **1** | Fundação | venv, `pyproject`, `run.bat`, logs, caminhos de dados, banco + migração 0001, backup pré-migração, janela principal com barra lateral, tema escuro, sistema de ícones, navegação animada entre páginas vazias* | migrações, backup, abertura do app |
| **2** | Biblioteca e CRUD | modelos, repositórios, AssetStore, diálogo adicionar/editar (com validação), remover com confirmação, Biblioteca em grade/lista virtualizada, busca, filtros, ordenação, favoritos, categorias | repositórios, busca/filtros, widgets com pytest-qt |
| **3** | Lançamento e tempo de jogo | lançadores executável/URL/arquivo/protocolo, rastreador psutil, sessões, histórico, recuperação após travamento, tela Detalhes completa, página Início | lançar processo de teste, cálculo de sessões, recuperação |
| **4** | Detecção e importação | varredura de pastas com revisão, heurística de executável, pastas monitoradas, arrastar-e-soltar, Steam/Epic/GOG, verificação de integridade dos caminhos | heurística com árvores de pastas falsas em `tmp_path` |
| **5** | Flashpoint | detecção, navegador de catálogo, importação, capas, `flashpoint://run`, tratamento de erros; **curations da aba Curar** (leitura, importação, abertura pelo Launcher) | leitor com sqlite de teste; curations simuladas; backend WebSocket simulado; teste manual com a instalação real em `C:\Flashpoint` |
| **6** | Emuladores e plataformas | página Plataformas, predefinições de emuladores, modelos de argumentos, ROMs, Ruffle/Flash Projector/navegadores como players | montagem de linha de comando |
| **7** | Controles | backend SDL + XInput, detecção a quente, teste ao vivo, perfis, mapeamento, associação por jogo, navegação da UI por controle, exportação RetroArch | perfis/mapeamentos; backend com dispositivo simulado |
| **8** | Recursos adicionais | backup/restauração completa, exportação/importação JSON/CSV, temas personalizáveis, notificações (toasts + bandeja), atalhos, Estatísticas, iniciar com o Windows, preferências de desempenho, visualizador de logs | round-trip de backup e export/import |
| **9** | Acabamento e entrega | revisão visual, acessibilidade de teclado, tempo de boot e memória medidos, PyInstaller `.exe`, instalador Inno Setup, README/docs finais | suíte completa + teste do `.exe` gerado |

\* "Páginas vazias" apenas na etapa 1 e com estado vazio explicativo — nenhum botão sem função será exposto; botões de funções futuras só aparecem quando a etapa correspondente estiver pronta.

**Metas de desempenho**: abrir em < 1,5 s com 5.000 jogos; memória ociosa < 150 MB; grade rolando a 60 fps (miniaturas em cache e carregamento sob demanda).

---

## 8. Riscos e limitações técnicas

| Risco / limitação | Impacto | Mitigação |
|---|---|---|
| **Remapear controle para jogos de terceiros** é impossível sem driver virtual (ViGEmBus, descontinuado) ou injeção | Perfis não alteram o comportamento de jogos que não leem o arquivo de configuração | Escopo claro: perfis servem ao app, a emuladores configuráveis e como referência; documentação explica e indica alternativas |
| Controles PlayStation não usam XInput | Sem SDL apareceriam como genéricos | SDL2 (pygame-ce) reconhece DS4/DualSense nativamente; via Bluetooth alguns recursos (gatilhos adaptativos, LED) não são acessíveis |
| Esquema do Flashpoint muda entre versões | Leitura pode quebrar | Detecção de colunas via `PRAGMA table_info`, consultas tolerantes, testado com a v14.0.3; mensagem clara se incompatível |
| Flashpoint Infinity baixa jogos/capas sob demanda | Capas podem não existir localmente | Placeholder + aviso; o próprio Flashpoint baixa ao iniciar |
| Tempo de jogo em jogos com launcher próprio/anti-cheat ou elevados (admin) | Medição pode encerrar cedo ou falhar | Monitorar descendentes + "processo a monitorar" configurável; aviso quando o processo é elevado |
| Heurística de executável erra | Executável errado sugerido | Tela de revisão obrigatória antes de importar; lista de ignorados |
| Antivírus marca executáveis PyInstaller como suspeitos | Falso positivo | Build one-folder (menos falsos positivos que one-file), sem UPX; assinatura de código fica a critério do usuário |
| Metadados (descrição, gênero, data) para jogos locais | Não há fonte offline | Preenchimento manual + extração da versão/empresa do recurso VERSIONINFO do .exe; dados do Flashpoint e manifestos de loja quando disponíveis. **Nada é inventado**: campos ausentes ficam vazios |
| Jogos de lojas exigem o cliente da loja | Iniciar depende dele | Lança pelo protocolo oficial (`steam://`, `com.epicgames.launcher://`) |

---

## 9. Decisões aprovadas (05/12/2026)

Plano aprovado com as propostas padrão:
1. Lojas Steam/Epic/GOG: **incluídas** na etapa 4, somente leitura local.
2. Busca de capas online: **fora** desta versão (100% offline).
3. Controles: escopo de §6.4 **aceito** (sem remapeamento em nível de sistema).
4. Instalador Inno Setup: **sim**, além da pasta com `.exe`.

### Pontos originalmente submetidos

1. **Lojas (Steam/Epic/GOG)**: incluir a detecção na etapa 4? (proposta: sim, somente leitura local)
2. **Busca de capas online**: deixar fora (100% offline) ou incluir como opcional sem chave na etapa 8? (proposta: fora nesta versão)
3. **Controles**: aceita o escopo de §6.4 (sem remapeamento em nível de sistema)?
4. **Instalador**: gerar também o instalador Inno Setup além da pasta com `.exe`? (proposta: sim, requer instalar o Inno Setup — gratuito)

---

## 10. Progresso

| # | Etapa | Estado |
|---|---|---|
| 1 | Fundação | ✅ Concluída |
| 2 | Biblioteca e CRUD | ✅ Concluída |
| 3 | Lançamento e tempo de jogo | ✅ Concluída |
| 4 | Detecção e importação | ✅ Concluída |
| 5 | Flashpoint (+ curations da aba Curar) | ✅ Concluída |
| 6 | Emuladores e plataformas | ✅ Concluída |
| 7 | Controles | ✅ Concluída |
| 8 | Recursos adicionais | ✅ Concluída |
| 9 | Acabamento e entrega | ✅ Concluída |
| — | Atualização: integração com Minecraft (Launcher, Bedrock, CurseForge, Modrinth) | ✅ Concluída (06/12/2026) |
| — | Atualização: jogos e instâncias fixados | ✅ Concluída (06/12/2026) |
| — | Correção: Minecraft separado da biblioteca principal | ✅ Concluída (06/12/2026) |
| — | Distribuição: instalador oficial para o GitHub (`instalador/`) | ✅ Concluída (06/12/2026) |
| — | Correção: janelas em telas pequenas (importar jogos e outras) | ✅ Concluída (06/12/2026) |

Detalhes, testes e medições de cada etapa: [docs/PROGRESSO.md](docs/PROGRESSO.md).

---

## 11. Atualização pós-entrega: integração com Minecraft (06/12/2026)

Atualização **somente aditiva** (nenhum recurso, tabela ou registro existente foi removido ou substituído).

**Objetivo**: nova seção “Minecraft” com três abas — Minecraft Launcher (Java Edition e Bedrock Edition),
CurseForge e Modrinth — cujas instalações e instâncias são **jogos comuns da biblioteca** (mesmos cartões,
favoritos, categorias, tempo de jogo e estados).

**Pesquisa das plataformas (conferida nas versões instaladas neste PC)**

| Plataforma | Onde estão os dados | Como abrir |
|---|---|---|
| Minecraft Launcher (Store, pacote `Microsoft.4297127D64EC6_8wekyb3d8bbwe`, ou `MinecraftLauncher.exe` antigo) | `%APPDATA%\.minecraft\launcher_profiles.json` (`profiles`) e `versions\<id>\<id>.json` | Não há comando para abrir uma instalação: o launcher é aberto e mostra selecionada a de `lastUsed` mais recente |
| Bedrock (pacote `Microsoft.MinecraftUWP_8wekyb3d8bbwe`) | Registro de pacotes do usuário (HKCU…\AppModel\Repository\Packages) | `shell:AppsFolder\Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game` (Preview nunca é usado) |
| CurseForge (app Electron) | `<raiz>\Instances\*\minecraftinstance.json`; raiz em `%APPDATA%\CurseForge\storage.json` | `curseforge://launch-game?instanceId=<guid>&gameId=432` (o mesmo link dos atalhos do app) |
| Modrinth App (Tauri) | `%APPDATA%\ModrinthApppp.db` (tabelas `instances` e `instance_content_sets`), pastas em `profiles\<path>` | `modrinth://launch/instance/<id>` (o mesmo link dos atalhos do app) |

**Decisões**
- Origem identificada pelo campo `source` dos jogos: `minecraft_java`, `minecraft_bedrock`, `curseforge`,
  `modrinth` (jogos convencionais continuam com as origens anteriores). Tipo de abertura `protocol`, com o
  despacho pela origem em `start_game` — o `CHECK` da tabela `games` não precisou mudar.
- Migração `0005_minecraft.sql`: tabela `minecraft_instances` (cache: versão, loader, pasta, problema,
  vínculo com o jogo, “removido pelo usuário”) e gatilho que marca a instância como removida quando o jogo
  é apagado da biblioteca. Nenhuma tabela existente é alterada.
- Somente leitura. A única escrita fora do Nexus Play é **opcional e autorizada**: marcar `lastUsed` da
  instalação Java escolhida (com cópia de segurança e gravação atômica; nunca com o launcher aberto). Sem
  autenticação própria, sem ler ou guardar contas/tokens, sem contornar licenciamento.
- Tempo de jogo das edições Java (launcher, CurseForge, Modrinth): processo `java(w).exe` cuja linha de
  comando tem `--gameDir <pasta da instância>` (e `--version` nas instalações do launcher). Bedrock:
  processo `Minecraft.Windows.exe`.
- Instância que some da plataforma fica “Indisponível” (não é apagada); jogo removido pelo usuário não volta
  sozinho (“Adicionar de volta” na página).
- Leitura em segundo plano na primeira visita de cada aba e no botão Atualizar; o último resultado fica no
  banco e aparece enquanto a nova leitura acontece.

**Limitação conhecida**: o Minecraft Launcher oficial não aceita pedidos de outros programas para iniciar
uma instalação. O Nexus Play abre o launcher com a instalação pré-selecionada (se autorizado) e o usuário
clica em “Jogar” nele.

---

## 12. Atualização pós-entrega: jogos e instâncias fixados (06/12/2026)

Atualização **somente aditiva**.

- **Sistema único** para todos os jogos da tabela `games` (convencionais, portáteis, Flashpoint, emuladores,
  Minecraft Java e Bedrock, CurseForge e Modrinth): migração `0006_fixados.sql` acrescenta a coluna
  `games.pinned_order` (NULL = não fixado; número = ordem da fixação). Identificação pelo id do jogo, nunca
  pelo nome. Nenhum dado anterior é alterado.
- **Ordem**: fixados primeiro, na ordem em que foram fixados (um novo vai para o fim da fila dos fixados);
  os demais seguem a ordenação escolhida. Vale na Biblioteca (`GameQuery.pinned_first`) e em cada aba da
  página Minecraft. Busca, filtros e “Exibir” continuam valendo: um fixado fora do resultado não aparece.
  O Início e as estatísticas mantêm a ordem própria (jogados recentemente, mais jogados…).
- **Cartão**: botão de alfinete no canto superior esquerdo da capa (sempre visível nos fixados; nos demais,
  ao passar o mouse ou selecionar), contorno de 2,5 px na cor escolhida; com o cartão selecionado, o
  contorno de seleção fica logo por dentro. Na lista, a miniatura ganha o contorno. Menus de contexto
  (Biblioteca, Início, Minecraft) com “Fixar no topo”/“Desafixar”; painel do Bedrock com botão próprio.
- **Cor**: Configurações → Aparência → “Contorno dos jogos fixados” (seletor de cores, prévia, restaurar
  amarelo `#FACC15`), configuração `ui.pin_color`, aplicada na hora.

---

## 13. Correção pós-entrega: Minecraft separado da biblioteca principal (06/12/2026)

Correção **aditiva** de organização (decisão do usuário): as instalações e instâncias do Minecraft não
aparecem mais na biblioteca principal; ficam só na página Minecraft, cada uma na própria aba.

- **Sem migração e sem apagar nada**: os registros continuam na tabela `games` (integração técnica,
  sessões, favoritos e fixação preservados). A separação é feita nas consultas, pela origem (`source`):
  `GameQuery.include_minecraft` (padrão `False`) exclui `minecraft_java`, `minecraft_bedrock`, `curseforge`
  e `modrinth` da Biblioteca, do Início e do menu da bandeja; `LibraryService.count_library()` conta só a
  biblioteca principal; as contagens de plataformas e categorias dos filtros também ignoram o Minecraft.
- A página Minecraft continua lendo por origem (`MinecraftService.games(source)`), então cada aba mostra
  só as suas instâncias, com fixados primeiro.
- Fixar, favoritar ou pôr uma instância numa categoria não a leva para a biblioteca principal.
- Estatísticas (tempo de jogo e histórico) continuam contando as sessões do Minecraft.
- Textos da página Minecraft passaram a dizer “Nexus Play” em vez de “biblioteca” (remover / adicionar de volta).

## 14. Distribuição: instalador oficial para o GitHub (06/12/2026)

Tarefa de **empacotamento** (sem mudar interface nem funcionalidades): gerar um instalador público,
`NexusPlay-Setup-x64.exe`, que instala o Nexus Play em qualquer Windows 11 x64 sem Python nem
configuração, sempre com uma instalação zerada.

- **Tecnologia**: PyInstaller 6 (programa em uma pasta, sem console, sem UPX) + Inno Setup 6.6+
  (assistente moderno em modo escuro, com a marca do app). Escolhidos por já estarem em uso e testados
  no projeto; nenhuma dependência nova no aplicativo.
- **Organização**: tudo o que é de distribuição está em `instalador/` (`config/` com o spec, o ponto de
  entrada e o `.iss`; `scripts/` com licenças, imagens do assistente, verificação do pacote e testes do
  instalador; `licenses/`; `build/`, `dist/` e `logs/` ignorados pelo Git). `packaging/` e
  `scripts/build.ps1` foram movidos para lá (sem duplicação). Início: `instalador\build_installer.bat`.
- **Build reprodutível e limpo**: ambiente próprio `instalador\build\venv` com versões fixas
  (`requirements-build.txt`), sem pytest nem ferramentas de desenvolvimento no pacote. `check_package.py`
  bloqueia o build se o pacote tiver banco, log, backup, arquivo de credenciais, caminho deste computador
  ou componente faltando.
- **Dados do usuário** (mudança mínima no app, em `paths.py`): instalações novas usam
  `%LOCALAPPDATA%\Nexus Play\`, por usuário e fora da pasta do programa. Se já existir banco em
  `%APPDATA%\NexusPlay\` (versões anteriores) e não no local novo, o app continua usando a pasta antiga;
  nada é movido, copiado ou apagado. Primeira execução: pastas, banco, migrações e configurações padrão
  criados sozinhos, biblioteca vazia.
- **Instalador**: por usuário, sem administrador; escolha da pasta; progresso; atalho no Menu Iniciar e
  opção (marcada) na área de trabalho; registro em "Aplicativos instalados" com versão, ícone e editor;
  aviso ao instalar uma versão mais antiga por cima de uma mais nova.
- **Atualização**: mesmo `AppId` da versão anterior (não pode mudar). Substitui só os arquivos do
  programa; o app aberto é fechado pelo Gerenciador de Reinicialização ou detectado pelo mutex
  `NexusPlayRunning`, criado pelo app (única mudança além de `paths.py`). As migrações do banco rodam na
  primeira abertura, com backup antes.
- **Desinstalação**: remove programa, atalhos, registro e a entrada "Iniciar com o Windows". Os dados só
  são apagados se o usuário responder "Sim" e confirmar de novo (as duas perguntas com "Não" como padrão);
  numa desinstalação silenciosa, nunca.
- **Licenças**: textos de Python (PSF), Qt/PySide6 (LGPL v3 + GPL v3), pygame-ce (LGPL v2.1), psutil
  (BSD), PyYAML (MIT), websocket-client (Apache 2.0) e PyInstaller, com o aviso `LEIA-ME-LICENCAS.txt`;
  instalados em `licencas\`.
- **Sem assinatura digital** (não há certificado); o SmartScreen pode avisar na primeira execução.
- **Testes internos** (`build_installer.bat -Test`): variante "Nexus Play (teste interno)" com outro
  `AppId`, pasta temporária e perfil de usuário falso; nunca toca na instalação real nem nos dados reais.

## 15. Correção: janelas em notebooks e telas pequenas (06/12/2026)

Problema: a janela "Importar jogos" tinha tamanho e mínimo fixos (1000×680, mínimo 760×520) e o conteúdo
da página de origens exigia ainda mais altura. Em telas pequenas (ex.: 1366×768 com escala de 150%, ~910×490
úteis) a janela passava da tela e o botão "Importar" podia ficar fora dela, sem como redimensionar.

- Novo `ui/screen_fit.py`: `fit_to_screen` limita o tamanho preferido e o mínimo a 94% da área útil da
  tela da janela-mãe (sem a barra de tarefas), centraliza e habilita maximizar; `scroll_body` envolve o
  conteúdo numa rolagem sem moldura.
- Importar jogos: cada página tem conteúdo rolável e **rodapé fixo** (Fechar / Cancelar / Voltar /
  Importar sempre visíveis); a caixa "Mostrar os que já estão…" desce para uma segunda linha quando falta
  largura; colunas da revisão proporcionais à largura (o nome do jogo continua legível); aviso das lojas
  com quebra de linha.
- Mesmo cuidado no editor de jogo (coluna das imagens também rolável; listas "Tipo", "Emulador" e
  "Plataforma" podem ficar mais estreitas que o item mais longo), na busca do Flashpoint, na importação
  de lista, nos registros e nas categorias.
- Em telas grandes nada muda: mesmos tamanhos e mesmo visual de antes.
