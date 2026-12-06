# Nexus Play

Launcher universal de jogos para Windows 11: jogos instalados, portáteis,
HTML5/navegador, Flash (via Flashpoint), emuladores e jogos adicionados
manualmente, todos numa biblioteca única.

> **Estado atual:** as 9 etapas do [planejamento](PLANEJAMENTO.md) estão concluídas (fundação, biblioteca, jogar e
> tempo de jogo, detecção e importação, Flashpoint, emuladores, controles, recursos adicionais, acabamento e
> entrega). Detalhes em [progresso](docs/PROGRESSO.md).

## Requisitos

| | Mínimo |
|---|---|
| Sistema | Windows 11 64 bits (recomendado) ou Windows 10 64 bits versão 1809 ou mais nova |
| Processador | x64 (64 bits) |
| Espaço em disco | ~100 MB para o programa, mais o espaço das capas e backups |
| Outros | Nada: Python, bibliotecas e runtime já vêm no instalador |

Integrações opcionais (detectadas se estiverem instaladas; nenhuma vem junto com o Nexus Play): Steam,
Epic Games, GOG, Flashpoint, emuladores, Minecraft Launcher, CurseForge e Modrinth. Sem elas, o
Nexus Play funciona normalmente e só avisa que o programa não foi encontrado.

Para rodar a partir do código-fonte ou gerar o instalador: [Python 3.12](https://www.python.org/downloads/).

## Instalar

1. Baixe **`NexusPlay-Setup-x64.exe`** na página de *Releases* do repositório.
2. Abra o arquivo. Como ele não tem assinatura digital, o Windows SmartScreen pode mostrar
   “O Windows protegeu o computador” → **Mais informações → Executar assim mesmo**.
3. Siga o assistente: escolha a pasta (padrão: `%LOCALAPPDATA%\Programs\Nexus Play`, sem pedir
   administrador) e se quer um atalho na área de trabalho. O atalho do Menu Iniciar é sempre criado.

Na primeira abertura o Nexus Play cria sozinho o banco de dados, as configurações padrão e as pastas
de dados, e começa com a biblioteca vazia.

Para conferir o download, compare a soma SHA-256 do arquivo (`Get-FileHash NexusPlay-Setup-x64.exe`)
com a do arquivo `.sha256` publicado junto.

### Atualizar

Baixe o instalador da versão nova e execute-o: ele fecha o Nexus Play se estiver aberto, substitui
os arquivos do programa e mantém a biblioteca, os favoritos, os itens fixados, as instâncias e as
configurações. Se a versão nova mudar o banco de dados, a atualização é feita na primeira abertura,
com um backup automático antes.

### Desinstalar

Configurações do Windows → **Aplicativos → Aplicativos instalados → Nexus Play → ⋯ → Desinstalar** (ou
botão direito no Nexus Play do Menu Iniciar → Desinstalar). São removidos o programa,
os atalhos, o registro no Windows e a entrada “Iniciar com o Windows”. Os seus dados **são mantidos**,
a menos que você responda “Sim” à pergunta sobre apagá-los e confirme de novo. Os jogos, o Minecraft e
os outros programas nunca são afetados.

### Outras formas

- **Modo portátil**: crie um arquivo vazio `portable.txt` ao lado de `Nexus Play.exe`; os dados passam
  a ficar na subpasta `dados` (útil num pendrive).

## Como executar

Dê dois cliques em `scripts\run.bat`. Na primeira vez ele cria o ambiente
virtual `.venv` e instala as dependências.

Ou pelo PowerShell:

```powershell
.\scripts\run.ps1
```

Manualmente:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m nexus_play
```

## Testes

```powershell
.\scripts\test.ps1
```

Os testes de interface rodam sem abrir janelas (`QT_QPA_PLATFORM=offscreen`).

## Gerar o instalador

Tudo o que gera o instalador fica na pasta [`instalador`](instalador/README.md). Com Python 3.12 e o
[Inno Setup 6.6+](https://jrsoftware.org/isdl.php) instalados, dê dois cliques em
`instalador\build_installer.bat`. O resultado é `instalador\dist\NexusPlay-Setup-x64.exe`.
Detalhes, opções e como publicar uma versão nova: [instalador/README.md](instalador/README.md).

## Dependências

| Pacote | Uso |
|---|---|
| PySide6-Essentials | Interface gráfica (Qt 6), sem os módulos pesados como WebEngine |
| psutil | Rastreamento de processos e tempo de jogo |
| pygame-ce | Detecção de controles via SDL2 (sem janela) |
| PyYAML | Leitura dos `meta.yaml` das curations do Flashpoint (somente leitura) |
| websocket-client | Pedido de abertura de curations ao Flashpoint Launcher (somente `localhost`) |
| pytest, pytest-qt | Testes (somente desenvolvimento) |
| PyInstaller | Geração do `.exe` (somente desenvolvimento) |

Nenhum serviço pago ou conta online é necessário. Tudo funciona offline.

## Onde ficam os dados

Cada usuário do Windows tem os próprios dados, sempre fora da pasta do programa:

| Item | Local |
|---|---|
| Biblioteca e configurações | `%LOCALAPPDATA%\Nexus Play\nexus.db` |
| Backups | `%LOCALAPPDATA%\Nexus Play\backups\` |
| Capas e imagens | `%LOCALAPPDATA%\Nexus Play\assets\` |
| Cache de miniaturas | `%LOCALAPPDATA%\Nexus Play\assets\thumbs\` |
| Logs | `%LOCALAPPDATA%\Nexus Play\logs\nexus.log` |

- Instalações feitas antes desta organização guardavam os dados em `%APPDATA%\NexusPlay`. Se o banco já
  existe lá, o Nexus Play continua usando essa pasta, sem mover nada. O caminho em uso aparece em
  Configurações → Dados e diagnóstico.
- `NEXUS_PLAY_HOME` substitui esse local.
- `NEXUS_PLAY_DEBUG=1` ativa logs detalhados.
- No executável compilado, um arquivo `portable.txt` ao lado do `.exe` ativa o
  modo portátil (dados na pasta `dados\` do próprio programa).

## Proteção dos dados

- Banco SQLite em modo WAL, com chaves estrangeiras e restrições de validação.
- Migrações numeradas, cada uma numa transação; cópia completa do banco antes
  de qualquer atualização de esquema.
- Backup automático diário e ao fechar (quando houve alterações), com rotação.
- Verificação de integridade na abertura; se o banco estiver danificado, o app
  oferece restaurar o último backup. O arquivo danificado é renomeado, nunca apagado.
- **Backup completo** (Configurações → Backup e restauração): um arquivo `.nexusbackup` com o banco
  e as capas, fundos e ícones, com SHA-256 de cada arquivo. Serve para levar tudo para outro computador.
- **Restaurar** (`.nexusbackup` ou `.db`): o arquivo é conferido antes de qualquer alteração, o estado
  atual vira um backup completo de segurança e, se algo falhar no meio, nada muda. O app reinicia ao terminar.
  Não é possível restaurar com um jogo aberto.

## Exportar e importar a lista

Configurações → Exportar e importar lista.

- **JSON**: tudo (jogos, categorias, emuladores usados e, se marcado, o histórico de sessões, que traz o
  tempo de jogo). É o formato para levar a lista a outro computador.
- **CSV** (`;`, abre no Excel): uma linha por jogo. Ao importar um CSV, o tempo de jogo não vem junto.
- A importação aceita planilhas de outros programas com pelo menos as colunas **Nome** e **Destino**
  (ou “Título” e “Caminho”). Antes de gravar, uma revisão mostra o que é novo, o que já está na biblioteca
  (não é duplicado) e o que tem problema.
- Imagens não fazem parte da lista; para levá-las, use o backup completo.

## Estatísticas

Tempo jogado por dia ou mês (7 dias, 30 dias, 12 meses ou tudo), sessões, sessão mais longa, jogos mais
jogados, dias da semana e plataformas, calculados das sessões reais. Sessões que passam da meia-noite
são divididas entre os dias.

## Aparência, bandeja e inicialização

- 6 temas escuros e cor de destaque personalizada (Configurações → Aparência); mudam na hora.
- Ícone na bandeja com os jogos recentes; opção de fechar para a bandeja. Com a janela fora de vista,
  fim de sessão e erros ao abrir um jogo aparecem como aviso do Windows.
- **Iniciar com o Windows** (opcional, minimizado na bandeja), pelo registro do usuário, sem administrador.
- **Atalho do jogo na área de trabalho**: menu “⋯” da página do jogo. O atalho abre o jogo pelo
  Nexus Play, contando o tempo de jogo.
- Desempenho: prioridade reduzida do Nexus Play enquanto um jogo está aberto, quantidade de capas na
  memória e limite do cache de miniaturas.
- Registros (logs): Configurações → Dados e diagnóstico → Ver registros.

## Atalhos de teclado

| Atalho | Ação |
|---|---|
| `Ctrl+1` … `Ctrl+6` | Início, Biblioteca, Controles, Plataformas, Estatísticas, Configurações |
| `Ctrl+7` | Minecraft |
| `Ctrl+N` | Adicionar jogo |
| `Ctrl+I` | Importar jogos (pastas, arquivos e lojas) |
| `F5` | Procurar jogos novos nas pastas monitoradas e nas lojas |
| `Ctrl+F` | Buscar na biblioteca |
| `Ctrl+G` | Alternar grade/lista |
| `Enter` | Jogar o jogo selecionado (na página do jogo, joga) |
| `Espaço` / duplo clique | Abrir a página do jogo |
| `F2` | Editar jogo selecionado |
| `Del` | Remover jogos selecionados (com confirmação) |
| `Esc` / `Alt+←` | Voltar (da página do jogo) |
| `F11` | Tela cheia |

Os atalhos globais (páginas, adicionar, importar, procurar, tela cheia, voltar) podem ser trocados em
Configurações → Atalhos de teclado.

### Usar sem mouse

- `Tab` / `Shift+Tab` percorrem os controles; o item com foco recebe um contorno na cor de destaque (o contorno
  só aparece ao usar o teclado, não ao clicar).
- No menu lateral, as setas `↑`/`↓` trocam de item e `Enter` abre a página.
- Na grade ou lista de jogos, `Tab` entra já destacando o primeiro jogo; as setas movem a seleção, `Enter` joga e
  `Espaço` abre a página do jogo.
- `Espaço` marca/desmarca caixas e aciona botões; nas listas suspensas, `Alt+↓` abre as opções.

## Biblioteca

- **Adicionar jogo** (`Ctrl+N`): programa do Windows (`.exe`, `.bat`, `.lnk`), arquivo
  aberto pelo programa padrão (HTML5, SWF…), endereço web ou link de loja (`steam://…`).
  Ao escolher um `.exe`, nome, desenvolvedora e ícone são sugeridos a partir do próprio arquivo.
- Capas e imagens de fundo são copiadas para a pasta de dados; o arquivo original não é alterado.
- Remover um jogo **não apaga os arquivos do jogo** do computador — só o registro na biblioteca.
- Clique com o botão direito num jogo para favoritar, ocultar, organizar em categorias,
  abrir o local do arquivo ou verificar se o caminho ainda é válido.

### Fixar jogos no topo

Passe o mouse sobre a capa e clique no **alfinete** (canto superior esquerdo), ou use “Fixar no topo” no menu
do botão direito. O jogo vai para o topo da Biblioteca (as instâncias do Minecraft, para o topo da própria aba na página Minecraft), com um contorno
colorido; os fixados ficam na ordem em que foram fixados e respeitam busca e filtros. Clique de novo no
alfinete para desafixar (o jogo continua na biblioteca). Funciona com qualquer jogo: convencionais,
portáteis, Flashpoint, emuladores, Minecraft Java/Bedrock, CurseForge e Modrinth. A cor do contorno
(amarelo por padrão) fica em **Configurações → Aparência → Contorno dos jogos fixados**.

## Importar jogos

- **Biblioteca → Importar** (`Ctrl+I`) abre o assistente. Nada entra na biblioteca sem a sua revisão.
- **Procurar em uma pasta**: numa pasta com vários jogos, cada subpasta vira um jogo; na pasta de um
  único jogo, ela inteira vira um jogo. O programa principal é escolhido automaticamente (instaladores,
  desinstaladores, atualizadores, relatórios de erro e redistribuíveis são descartados); quando há mais
  de um candidato, dá para trocar na revisão. Nomes são limpos (`Hollow_Knight v1.5 [GOG]` → `Hollow Knight`).
- **Escolher arquivos**: programas, atalhos e jogos web (`.html`, `.swf`), vários de uma vez.
- **Lojas instaladas** — Steam, Epic Games e GOG: o Nexus Play **apenas lê** os arquivos que as lojas
  já mantêm no computador (manifestos e registro). Nada é alterado nelas e nada é baixado da internet.
  Jogos da Steam recebem a capa e o fundo que a própria Steam guardou localmente, quando existem.
  Os jogos da Steam e da Epic abrem pela loja (`steam://…`, `com.epicgames.launcher://…`); os do GOG,
  direto pelo executável.
- **Revisão**: marque/desmarque, corrija o nome (duplo clique), escolha o programa principal ou
  **ignore** itens (não aparecem nas próximas procuras; a lista pode ser limpa em Configurações).
  O que já está na biblioteca — mesmo arquivo, mesma pasta ou mesmo jogo da loja — é reconhecido.
- **Arrastar e soltar**: solte um programa na janela para cadastrá-lo; solte pastas ou vários
  arquivos para abrir a revisão.
- **Pastas monitoradas** (Configurações → Biblioteca e importação): `F5` procura jogos novos nelas
  e nas lojas. Opcionalmente, a procura roda ao abrir e só avisa o que encontrou.
- **Verificação de caminhos**: ao abrir (pode ser desativada) e em "Verificar agora", em segundo plano.
  Jogos cujo arquivo sumiu ficam marcados "Caminho inválido"; jogos de loja cuja pasta foi removida,
  "Não instalado". O filtro "Caminho inválido ou desinstalado" da Biblioteca mostra todos.
- Jogos de loja têm o campo **Pasta do jogo**: o tempo de jogo é medido por qualquer programa aberto
  de dentro dessa pasta, sem precisar informar o processo.

## Flashpoint

O Nexus Play integra o [Flashpoint Archive](https://flashpointarchive.org/) (Infinity ou Ultimate)
**sem substituí-lo**:

- **Plataformas → Flashpoint** mostra a instalação encontrada (pela pasta registrada para os links
  `flashpoint://` ou em locais comuns, como `C:\Flashpoint`). Também é possível escolher a pasta.
- **Adicionar jogos do Flashpoint** (também em Biblioteca → Importar): busca no catálogo local do
  Flashpoint por nome, desenvolvedora ou série, com filtros de tipo (jogos/animações) e plataforma, nas
  playlists do Flashpoint ou nos jogados recentemente. O catálogo é lido **somente para consulta**.
- Os jogos entram com título, desenvolvedora, publicadora, lançamento, descrição, tags (como gêneros) e
  a capa/fundo que o Flashpoint já tiver baixado. Nenhuma imagem é baixada pelo Nexus Play.
- **Jogar** pede ao Flashpoint Launcher para abrir o jogo com a URL oficial `flashpoint://run/<id>`
  (a mesma de “Copiar URL de atalho” no Launcher). O Launcher baixa os dados, inicia os servidores e
  escolhe o player. “Mostrar no Flashpoint” abre o Launcher no jogo.
- **Tempo de jogo**: medido enquanto um player do Flashpoint (`FPSoftware`, Ruffle) estiver aberto,
  aguardando até 5 minutos pelo download. Jogos que rodam dentro da janela do próprio Launcher não têm
  o tempo medido.
- Conteúdo marcado como extremo segue a preferência do próprio Flashpoint.

### Curations (aba Curar)

- **Plataformas → Flashpoint → Curations** mostra quantas curations há em `Curations\Working` (e quantas
  estão incompletas). **Adicionar curations** abre a aba **Curations** da janela do Flashpoint.
- As curations entram na plataforma **Flashpoint (curations)**, separada da **Biblioteca principal**,
  com os dados do `meta.yaml`, `logo.png` (capa) e `ss.png` (fundo). Os arquivos da curation não são
  alterados.
- **Jogar** faz o mesmo que o botão **Executar** da aba Curar: o Nexus Play abre o Launcher (se estiver
  fechado) e pede a ele para executar a curation. Curations incompletas mostram o que falta.
- Se a curation for publicada, exportada ou removida da aba Curar, o jogo fica como “Não instalado”.

## Emuladores e players

- **Plataformas → Emuladores e players → Adicionar emulador ou player**: escolha uma predefinição
  (RetroArch, Dolphin, PCSX2, DuckStation, PPSSPP, Cemu, mGBA, Snes9x, Project64, melonDS, DeSmuME,
  Ruffle, Flash Player Projector, Chrome, Edge, Firefox) ou “Outro programa”. Programas instalados são
  sugeridos automaticamente. No RetroArch, escolha o núcleo (core) — crie uma plataforma por sistema.
- **Argumentos**: `{rom}` é trocado pelo arquivo do jogo (obrigatório, entre aspas). Também há
  `{rom_dir}`, `{rom_name}` e `{emu_dir}`. A janela mostra um comando de exemplo.
- **Adicionar jogos** (na linha do emulador): escolha a pasta das ROMs; os arquivos com as extensões da
  plataforma aparecem para revisão. Também é possível cadastrar um jogo com o tipo **Emulador ou player**.
- O Nexus Play não inclui emuladores, BIOS nem jogos.

## Minecraft

Página **Minecraft** (menu lateral, `Ctrl+7`), com três abas:

- **Minecraft Launcher**
  - **Java Edition**: lista as instalações do Minecraft Launcher oficial (nome, versão do Minecraft e loader — Fabric, Forge, NeoForge, Quilt, OptiFine ou Vanilla). “Jogar” abre o launcher; ele não permite que outros programas iniciem uma instalação, então você confirma em “Jogar” nele. Com a opção “Deixar a instalação escolhida já selecionada no launcher” (perguntada na primeira vez), o Nexus Play marca só a data de último uso dessa instalação no `launcher_profiles.json`, com cópia de segurança em `backups\minecraft` da pasta de dados — nunca com o launcher aberto, e sem tocar em contas ou logins.
  - **Bedrock Edition**: abre o Minecraft da Microsoft Store (edição normal; o Minecraft Preview não é usado).
- **CurseForge** e **Modrinth**: lista as instâncias dos apps e as abre pelo próprio app (o mesmo link dos atalhos que eles criam). Mods, mundos e configurações nunca são alterados.

As instalações e instâncias ficam só nesta página (não aparecem na Biblioteca nem no Início), cada uma na aba da sua plataforma, com os mesmos recursos dos jogos: favoritos, categorias, fixação, tempo de jogo e página do jogo. O tempo é medido pelo processo do jogo (Java: a pasta da instância na linha de comando; Bedrock: `Minecraft.Windows.exe`). A primeira visita de cada aba procura as instalações em segundo plano; depois, use **Atualizar**. Uma instância apagada na plataforma aparece como “Indisponível” (o histórico continua); uma removida do Nexus Play não volta sozinha — use “Adicionar de volta”.

## Controles

- **Controles** mostra os controles conectados (Xbox, PlayStation, Switch Pro e genéricos, USB ou Bluetooth),
  com modelo e bateria, assim que são ligados. **Teste ao vivo**: botões, analógicos e gatilhos desenhados em
  tempo real, e **Testar vibração**.
- **Perfis**: zonas mortas, sensibilidade dos gatilhos, inversão do analógico direito, vibração e troca de
  botões (com **Detectar botão**). Associe um perfil a um controle (navegação) ou a um jogo (página do jogo;
  lembrado ao jogar). **Exportar para RetroArch** salva um remapeamento `.rmp`.
- **Navegação pelo controle**: direcional/analógico movem, A abre, B volta, X abre o menu do jogo, Y busca,
  Start joga, LB/RB trocam de página. Só com a janela do Nexus Play em primeiro plano.
- **Vibração**: *Ativar*, *fraca*, *forte*, intensidade e *Parar*; o app lê do driver se o controle tem vibração
  e, quando não tem (ou não pode), explica o motivo. PlayStation por Bluetooth só vibra com o modo estendido,
  opcional e com aviso.
- **Modo de teste** (*ATIVAR MODO DE TESTE*): reserva o controle para o diagnóstico — nada navega, tudo é
  monitorado em tempo real, componentes verificados ficam verdes e há um registro de eventos. A saída é só pelo
  botão **SAIR DO MODO DE TESTE**, com o clique do mouse.
- Os perfis **não** mudam o controle dentro de outros jogos (exigiria driver virtual); use Steam Input ou
  DS4Windows para isso. Enquanto um jogo aberto pelo Nexus Play roda, os controles são liberados.
  Detalhes em [docs/CONTROLES.md](docs/CONTROLES.md).

## Jogar e tempo de jogo

- **Jogar**: pelo botão na página do jogo, na página Início, no menu do botão direito ou com `Enter`.
- Jogos de emulador abrem com o programa e os argumentos da plataforma; o tempo é medido pelo processo
  do emulador.
- Programas (`.exe`, `.bat`) abrem na pasta do jogo; atalhos (`.lnk`, `.url`), arquivos, endereços
  web e links de loja abrem pelo Windows. "Executar como administrador" pede a confirmação do Windows.
- **Tempo de jogo**: medido enquanto o processo do jogo — ou um processo aberto por ele — estiver
  aberto. Iniciadores que abrem o jogo e fecham em seguida são acompanhados.
- Jogos abertos por **link de loja** ou **no navegador** não deixam um processo próprio para acompanhar.
  Para medir o tempo deles, informe o **Processo do jogo** (ex.: `Jogo.exe`) ao editar o jogo; sem isso,
  o Nexus Play registra que o jogo foi aberto, mas não conta tempo.
- Sessões mais curtas que o mínimo configurado (padrão 10 s) não contam.
- A sessão é gravada no início e atualizada a cada minuto. Se o Nexus Play fechar inesperadamente,
  o tempo é recuperado na próxima abertura (perde-se no máximo 1 minuto).
- Fechar o Nexus Play com um jogo aberto pede confirmação: o jogo continua, mas o tempo deixa de ser contado.
- Erros ao iniciar (arquivo ausente, programa que fecha com erro) ficam registrados na página do jogo.

## Estrutura

```
nexus_play/
  app.py              inicialização
  paths.py            locais de dados e recursos
  logging_setup.py    logs com rotação
  single_instance.py  instância única
  controllers/        controles: SDL2/XInput, perfis, mapeamento, exportação RetroArch
  core/               domínio: modelos, validação, biblioteca, lançador, sessões, varredura,
                      importação, emuladores, configurações, backup completo, exportação/importação
                      da lista, estatísticas, logs, desempenho
  data/               banco, migrações, backups, repositórios, imagens
  integrations/       Windows (executáveis, shell, iniciar com o Windows, atalhos), lojas (Steam, Epic,
                      GOG), Flashpoint e curations (lojas e Flashpoint somente leitura)
  ui/                 tema, ícones, marca, janela, páginas e componentes
tests/                testes automatizados
scripts/              execução, testes e ícone (run.bat, run.ps1, test.ps1, make_icon.py)
instalador/           geração do instalador: PyInstaller, Inno Setup, licenças, testes do instalador
resources/            ícone do aplicativo (nexus.ico, gerado)
docs/                 documentação técnica
```
