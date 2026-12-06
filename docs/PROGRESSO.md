# Progresso do desenvolvimento

| # | Etapa | Estado |
|---|---|---|
| 1 | Fundação | ✅ Concluída (05/12/2026) |
| 2 | Biblioteca e CRUD | ✅ Concluída (05/12/2026) |
| 3 | Lançamento e tempo de jogo | ✅ Concluída (05/12/2026) |
| 4 | Detecção e importação | ✅ Concluída (05/12/2026) |
| 5 | Flashpoint | ✅ Concluída (05/12/2026) |
| 6 | Emuladores e plataformas | ✅ Concluída (05/12/2026) |
| 7 | Controles | ✅ Concluída (05/12/2026) |
| 8 | Recursos adicionais | ✅ Concluída (05/12/2026) |
| 9 | Acabamento e entrega (.exe e instalador) | ✅ Concluída (06/12/2026) |
| — | Atualização: integração com Minecraft | ✅ Concluída (06/12/2026) |
| — | Atualização: jogos e instâncias fixados | ✅ Concluída (06/12/2026) |
| — | Correção: Minecraft separado da biblioteca principal | ✅ Concluída (06/12/2026) |

---

## Etapa 1 — Fundação

**Entregue**
- Projeto Python 3.12 (`pyproject.toml`, `requirements*.txt`, `.venv`), scripts `run.bat`/`run.ps1`/`test.ps1`.
- Dados do usuário em `%APPDATA%\NexusPlay` (substituível por `NEXUS_PLAY_HOME`; modo portátil previsto).
- Logs com rotação (5 × 2 MB), mensagens do Qt e exceções não tratadas registradas; diálogo amigável para erros inesperados.
- Banco SQLite com o esquema completo do planejamento (`0001_inicial.sql`): jogos, plataformas, gêneros, categorias, sessões, erros de lançamento, pastas monitoradas, ignorados, configurações, perfis e mapeamentos de controle, controles conhecidos, instalações do Flashpoint.
- Executor de migrações transacional, com cópia antes de atualizar o esquema e recusa de bancos criados por versões mais novas.
- Backups: manual, automático diário, ao fechar (só se houve alterações), antes de migração e de restauração; rotação por tipo.
- Recuperação na abertura: banco danificado → restaurar último backup ou começar do zero (o arquivo danificado é renomeado, nunca apagado).
- Configurações persistentes e tipadas (`SettingsService`).
- Instância única (a segunda execução traz a janela existente para frente).
- Identidade visual: tema escuro azul/roxo, marca própria (hexágono com "play"), 31 ícones próprios em SVG, barra de título escura no Windows 11.
- Janela principal com barra lateral, indicador animado, transições entre páginas, modo compacto abaixo de 980 px, posição/tamanho e última página lembrados.
- Notificações (toasts).
- Página **Configurações** funcional: animações, backup automático/ao fechar, criar backup agora, abrir pastas de dados/backups/logs, verificar integridade, lista de atalhos, versões.
- Demais páginas com estado vazio explicativo, sem botões sem função.

**Testes** — 40 testes automatizados passando (`scripts\test.ps1`):
banco (esquema, restrições, cascata, migração com backup, rollback de migração com erro, recusa de esquema mais novo, backup/restauração, rotação, arquivo corrompido), configurações, caminhos, ícones, marca, janela (navegação por clique e atalho, responsividade, botões de backup e integridade, persistência), instância única entre processos.

**Medições** (máquina de desenvolvimento): janela aberta em ~1,2 s; ~141 MB de memória.

**Limitações conhecidas**
- A restauração de backups pela interface (escolher um backup da lista) chega na Etapa 8; nesta etapa a restauração é oferecida automaticamente quando o banco está danificado.

---

## Etapa 2 — Biblioteca e cadastro de jogos

**Entregue**
- Modelos de domínio (`core/models.py`) e validação de entradas (`core/validation.py`): nome, tipo de inicialização, caminho absoluto, extensão de programa, URL `http(s)`, links de protocolo (`steam://`…), pasta de trabalho, datas parciais (`AAAA`, `MM/AAAA`, `DD/MM/AAAA`), limites de tamanho.
- Migração `0002_busca.sql`: texto de busca normalizado (sem acentos) — “pokemon” encontra “Pokémon”; ordenação por nome ignora artigos iniciais (“The Witcher” fica no W).
- Repositórios de jogos, categorias e plataformas; serviço `LibraryService` com sinais para a interface.
- Imagens: a capa e o fundo escolhidos são **copiados** e redimensionados (WebP) para `assets\`; o arquivo original nunca é alterado. Ícone extraído automaticamente do `.exe`. Miniaturas em cache no disco, carregadas em segundo plano. Imagens antigas são apagadas ao trocar ou remover. Proteção contra caminhos fora da pasta de imagens.
- Leitura do VERSIONINFO do `.exe` para sugerir nome e desenvolvedora (só o que o próprio arquivo declara).
- Diálogo **Adicionar/Editar jogo**: tipo (programa, arquivo, endereço web, link de loja), caminho com “Procurar…”, argumentos, pasta de trabalho, nome, plataforma (escolher ou criar), desenvolvedora, publicadora, gêneros, lançamento, descrição, notas, favorito, oculto, categorias (com criação na hora), capa e imagem de fundo com prévia. Erros destacados por campo; confirmação para arquivo inexistente (fica marcado “Caminho inválido”) e para duplicatas.
- Página **Biblioteca**: grade de capas responsiva (colunas se ajustam à largura) e lista com colunas que se escondem em janelas estreitas; capa gerada para jogos sem imagem; selo de favorito e de caminho inválido; busca instantânea; filtros por exibição (todos, favoritos, disponíveis, caminho inválido, nunca jogados, ocultos), plataforma, categoria e gênero; 6 ordenações; contagem; estados vazios com ação.
- Menu de contexto: editar, favoritar, ocultar/mostrar, categorias (marcar/desmarcar), abrir local do arquivo, verificar caminho, remover. Seleção múltipla.
- Remoção sempre com confirmação; remove apenas o registro e as imagens copiadas — **os arquivos do jogo nunca são apagados**.
- Gerenciador de **categorias**: criar, renomear, cor, reordenar, excluir (jogos permanecem).
- Atalhos: `Ctrl+N` adicionar, `Ctrl+F` buscar, `Ctrl+G` grade/lista, `Enter`/`F2` editar, `Del` remover. Modo de visualização, ordenação e filtro de exibição são lembrados.

**Testes** — 96 testes automatizados passando (56 novos): validação, normalização, CRUD, busca sem acento, filtros, ordenações, categorias, duplicatas, ciclo de vida das imagens, miniaturas, leitura de executáveis reais, migração 0002, página (busca, filtros, alternância, menu de contexto, remoção com confirmação, verificação de caminho, renderização), diálogos (validação, salvamento, sugestão a partir do `.exe`, arquivo inexistente, duplicata, edição preservando tempo de jogo, categoria e plataforma novas).

**Medições** com 3.000 jogos: janela + biblioteca em 0,71 s; busca em 6 ms; recarga completa em 59 ms; ~155 MB de memória (acima da meta de 150 MB com muitos jogos — será otimizada na Etapa 9).

**Limitações conhecidas**
- Duplo clique / Enter abre a edição; a tela de **Detalhes do jogo** e o botão **Jogar** chegam na Etapa 3.
- Tipos “Emulador” e “Flashpoint” não aparecem no cadastro manual: têm telas próprias nas Etapas 5 e 6.
- Importação em lote, detecção em pastas e arrastar-e-soltar: entregues na Etapa 4.

---

## Etapa 3 — Jogar, tempo de jogo, página do jogo e Início

**Entregue**
- **Lançador** (`core/launcher.py`): programas `.exe`/`.com` (com argumentos e pasta de trabalho, console próprio para jogos de console), `.bat`/`.cmd` (via `cmd /c`), atalhos `.lnk`/`.url`, arquivos pelo programa associado, endereços web e links de loja via `ShellExecuteExW` (`integrations/shell.py`), "Executar como administrador" (UAC). Mensagens claras para arquivo ausente, pasta de trabalho inexistente, falta de permissão, programa inválido e protocolo não registrado — este verificado no registro antes de abrir, para o Windows não exibir a janela da Store.
- **Rastreamento** (`core/process_watch.py`): acompanha o processo iniciado e todos os descendentes, inclusive quando o iniciador fecha antes (pelo PID do pai + hora de criação, o que também evita confundir PIDs reaproveitados). Campo opcional **Processo do jogo** para jogos abertos por lojas/navegador ou iniciadores sem vínculo direto, com espera de até 2 minutos para o processo aparecer. Leitura dos processos numa thread de fundo (≈13 ms por leitura, a cada 2 s; a cada 0,25 s nos primeiros 15 s de cada sessão).
- **Sessões** (`core/sessions.py`, `data/repositories/sessions.py`): gravadas no início, atualizadas a cada minuto, fechadas com motivo (normal, fechou com erro, app fechado, recuperada, curta demais). Tempo de jogo, número de vezes jogado e última vez atualizados numa transação. Recuperação automática após encerramento inesperado, com aviso. Sessões abaixo do mínimo configurável não contam. Erros de inicialização guardados por jogo (últimos 20).
- **Página do jogo**: faixa com a imagem de fundo (ou a capa desfocada), capa, plataforma, desenvolvedora, ano e gêneros; botões Jogar (vira “Em execução · tempo” durante a sessão), favorito, Editar e menu (abrir local, verificar caminho, ocultar, remover); aviso de caminho inválido com “Corrigir caminho”; cartões de tempo de jogo, última vez, sessões (média e mais longa) e data de entrada; descrição e notas; informações completas; categorias; histórico de sessões; problemas recentes ao iniciar; explicação quando o tempo do jogo não pode ser medido.
- **Página Início**: destaque “Continue jogando” (ou “Em execução”), resumo real (jogos, tempo total, últimos 7 dias, sessões) e fileiras Jogados recentemente, Favoritos, Mais jogados e Adicionados recentemente, cada uma com “Ver todos” (abre a Biblioteca já filtrada). Sem jogos, mostra boas-vindas com “Adicionar primeiro jogo”.
- **Biblioteca**: selo “Jogando” nas capas e “Em execução” na lista; `Enter` joga, duplo clique/`Espaço` abre a página do jogo; “Jogar” e “Ver detalhes” no menu de contexto.
- **Cadastro**: campos “Processo do jogo” e “Executar como administrador”.
- **Configurações → Jogos e tempo de jogo**: duração mínima de sessão e “Minimizar o Nexus Play ao jogar” (a janela volta ao fim do jogo).
- Navegação com histórico: `Esc`/`Alt+←` voltam da página do jogo; fechar o app com jogo aberto pede confirmação.

**Testes** — 144 testes automatizados passando (48 novos): rastreador (filhos após o iniciador fechar, PID reaproveitado, processo monitorado, tempo limite), lançador com processos reais (executável, arquivo ausente, pasta inválida, tipo não suportado, protocolo não registrado), sessões reais (tempo medido, filho que sobrevive ao pai, fechamento com erro, sessão curta, jogo sem rastreamento, recuperação, encerramento com o app, totais, remoção em cascata) e interface (jogar, erro, estado “Em execução”, minimizar/restaurar, confirmação ao fechar, página do jogo, histórico, voltar, favoritar/remover, Início, “Ver todos”, atalhos, cadastro, configurações).

**Verificação de ponta a ponta**: o app foi encerrado à força durante uma sessão real; ao reabrir, a sessão foi recuperada com o tempo gravado.

**Medições** com 3.000 jogos e 5.000 sessões: atualizar o Início em 7 ms; abrir a página do jogo em 26 ms; leitura de processos ≈13 ms (a primeira leva ≈1,4 s, em segundo plano). App real aberto: ~154 MB (a otimização de memória segue prevista para a Etapa 9).

**Limitações conhecidas**
- Jogos de navegador e links de loja só têm o tempo medido com o “Processo do jogo” informado; jogos que pedem elevação (administrador) são acompanhados pelo processo elevado, mas o código de saída não fica disponível.
- O tempo entre um iniciador fechar e o jogo abrir conta como tempo de jogo quando há “Processo do jogo”.
- Emuladores e Flashpoint: Flashpoint entregue na Etapa 5; emuladores na Etapa 6.
- A página **Estatísticas** (gráficos por período) chega na Etapa 8; o resumo já aparece no Início.

---

## Etapa 4 — Detecção e importação

**Entregue**
- **Banco**: migração `0003` com o campo **Pasta do jogo** (`install_dir`) e índice por origem/ID da loja.
- **Varredura de pastas** (`core/scanner.py`): uma subpasta = um jogo (ou a pasta inteira, se tiver o programa direto nela); pontuação do programa principal pelo nome da pasta, tamanho e profundidade; descarte de instaladores, desinstaladores, atualizadores, redistribuíveis, relatórios de erro e ferramentas; limpeza de nomes; ignora pastas do sistema e junções; profundidade máxima 6; cancelável, com progresso.
- **Lojas** (`integrations/stores/`), somente leitura e sem internet:
  - **Steam**: localiza a instalação pelo registro, lê `libraryfolders.vdf` (todas as bibliotecas) e os `appmanifest_*.acf` (só jogos totalmente instalados); exclui ferramentas (Proton, redistribuíveis, SDKs); capas e fundos do cache local da própria Steam (formatos novo e antigo).
  - **Epic Games**: manifestos `.item`; exclui DLCs, instalações incompletas e itens que não são jogos; abre pelo iniciador da Epic.
  - **GOG**: registro `GOG.com\Games`; abre direto pelo executável com argumentos e pasta de trabalho.
- **Importação** (`core/importer.py`): reconhece o que já está na biblioteca (ID da loja, qualquer programa candidato ou mesma pasta), itens ignorados e repetidos; importa em lote numa única atualização da tela; uma capa corrompida ou um item com erro não interrompe os demais.
- **Assistente de importação**: origens (pasta, arquivos, pastas monitoradas, Steam/Epic/GOG com contagem real), progresso cancelável em segundo plano, revisão com marcar/desmarcar todos, renomear, escolher o programa principal, ignorar (com confirmação) e “mostrar os que já estão na biblioteca”.
- **Janela**: botão **Importar** na Biblioteca (e na biblioteca vazia), `Ctrl+I`, `F5` (pastas monitoradas + lojas), **arrastar e soltar** (um programa abre o cadastro; pastas/vários arquivos abrem a revisão).
- **Configurações → Biblioteca e importação**: pastas monitoradas (adicionar/remover com confirmação, data da última procura), procurar ao abrir (só avisa), verificar caminhos ao abrir + “Verificar agora”, itens ignorados com “Limpar lista” (com confirmação).
- **Verificação de caminhos** em segundo plano: “Caminho inválido” (arquivo sumiu) e “Não instalado” (pasta do jogo da loja removida), com selo na capa e aviso.
- **Tempo de jogo de jogos de loja**: acompanhado por qualquer processo cujo programa esteja dentro da Pasta do jogo — sem precisar informar o processo.
- Correção: a extração de ícone de executável fora da thread da interface causava falha de acesso à memória; agora é recusada com segurança.

**Testes** — 194 testes automatizados passando (50 novos): varredura (agrupamento, escolha do principal, descarte, limpeza de nomes, cancelamento), parser VDF, Steam/Epic/GOG com instalações simuladas e as reais deste computador (leitura sem erros), classificação, importação com capas, ignorados, pastas monitoradas, verificação de caminhos, rastreamento por pasta, migração e interface (revisão de pasta e de loja, renomear, marcar/desmarcar, ignorar, cancelar, `F5`, botão Importar, arrastar e soltar, configurações e verificação de caminhos).

**Verificação com as lojas reais deste computador**: Steam — 15 jogos encontrados, 13 com capa local, todos importados sem erro; Epic — 1 jogo; GOG — não instalado (mensagem correspondente). Uma nova procura na pasta `steamapps\common` reconheceu os 15 como “já na biblioteca”.

**Medições**: leitura da Steam 19 ms, Epic 2 ms; varredura de `steamapps\common` (15 jogos) 0,27 s; 736 pastas ≈2 s; verificação de caminhos de 3.000 jogos ≈100 ms (em segundo plano).

**Limitações conhecidas**
- Programas que a Steam instala como “aplicativos” (ex.: editores) aparecem como jogos, pois o manifesto não diferencia; basta desmarcá-los ou ignorá-los na revisão.
- Capas só vêm do cache local da Steam; Epic e GOG não guardam capas utilizáveis localmente (sem busca online, conforme decidido).
- A escolha automática do programa principal pode errar em pastas incomuns; a revisão permite trocar.
- Outras lojas (EA app, Ubisoft Connect, Battle.net, Xbox) não são detectadas nesta etapa; seus jogos podem ser adicionados por pasta ou manualmente.

---

## Etapa 5 — Flashpoint

**Mecanismo oficial usado** (verificado no código do Flashpoint Launcher 14 instalado): o Launcher registra o protocolo `flashpoint://` e trata `flashpoint://run/<id>` (abre o jogo pelo fluxo normal do Launcher) e `flashpoint://open/<id>` (mostra o jogo). É a mesma URL de “Copiar URL de atalho” no menu do jogo. O Nexus Play chama `Launcher\Flashpoint.exe` com essa URL — funciona com o Launcher aberto ou fechado e mesmo que o atalho do Windows aponte para outra instalação.

**Entregue**
- **Detecção** (`integrations/flashpoint.py`): pasta escolhida pelo usuário; senão, a do comando registrado para `flashpoint://` e locais comuns (`C:\Flashpoint`, pasta do usuário, outras unidades). Lê `version.txt` e `preferences.json` (pastas de imagens e playlists, preferência de conteúdo extremo). Mensagens claras para pasta inválida, Launcher ausente ou catálogo ausente.
- **Catálogo somente leitura**: `Data\flashpoint.sqlite` aberto em modo `ro` + `query_only`; verificação das colunas esperadas (mensagem se o formato mudar). Busca por título, títulos alternativos, desenvolvedora e série, com os títulos que começam com o texto primeiro; filtros de tipo e plataforma; playlists (`Data\Playlists\*.json`, Favoritos primeiro); jogados recentemente; capas e fundos já baixados pelo Flashpoint.
- **Serviço** (`core/flashpoint.py`): pasta configurada, catálogo, adicionar jogos (sem duplicar, com metadados e imagens locais, plataforma “Flashpoint”), situação “Disponível/Não instalado” conforme o Flashpoint existir, “Mostrar no Flashpoint”.
- **Jogar**: tipo de inicialização `flashpoint` (ID do jogo validado como UUID); erros claros se o Flashpoint sumir. O rastreador passou a aceitar várias pastas: o tempo conta enquanto um programa de `FPSoftware` ou `Data\Ruffle` estiver aberto (o Launcher e os servidores não contam), com espera de até 5 minutos para downloads.
- **Telas**: página **Plataformas** real (situação da instalação, contagem do catálogo, edição, aviso sobre o atalho do Windows, pasta, “Como funciona”); janela **Adicionar jogos do Flashpoint** (busca em segundo plano com atraso de digitação, seleção mantida entre buscas e playlists, itens já na biblioteca e marcados “com problemas” pelo Flashpoint, “Mostrar no Flashpoint”); linha **Flashpoint** no assistente de importação; “Mostrar no Flashpoint” e “ID no Flashpoint” na página do jogo.

**Testes** — 215 testes automatizados passando (21 novos): instalação simulada completa (Launcher, catálogo SQLite, playlists, imagens), validação de pastas, detecção pelo registro, consultas e filtros, conteúdo extremo, playlists inválidas, **catálogo inalterado após o uso (hash do arquivo) e escrita recusada**, formato desconhecido, conversão em jogo, adicionar sem duplicar, situação, pasta configurada/automática, URL oficial no lançamento, erros, tempo medido pelos players (Launcher ignorado), interface (Plataformas, busca, playlists, seleção, adicionar, “Mostrar no Flashpoint”, importação, página do jogo, verificação de caminhos) e leitura do Flashpoint real deste computador sem alterá-lo.

**Verificação com o Flashpoint real deste computador** (14.0.3 Infinity, 221.660 itens: 187.431 jogos e 34.229 animações): detecção automática em `C:\Flashpoint` (2 ms); busca 150–200 ms; plataformas 250 ms; playlists 240 ms (21 listas); 4 jogos adicionados pela janela sem erros. O jogo não foi aberto de fato durante o desenvolvimento, para não iniciar downloads e janelas no computador; a URL usada foi conferida no código do Launcher.

**Limitações conhecidas**
- Jogos que o Flashpoint roda dentro da própria janela do Launcher (ex.: alguns com Ruffle embutido) não têm o tempo medido; o Nexus Play registra a abertura.
- Na edição Infinity, a maioria das capas só existe depois que o Flashpoint as baixa; sem elas, o Nexus Play usa a capa gerada.
- Logos do Flashpoint são usados como capa e podem aparecer cortados no formato vertical.
- O catálogo exibe até 300 resultados por busca; refinar a busca mostra os demais.

### Curations da aba Curar (complemento da Etapa 5)

**Mecanismo** (verificado no código do Flashpoint Launcher 14 instalado, `Launcher\resources\app.asar`): curations não têm URL `flashpoint://` nem chamada na API de extensões. A única forma de executá-las é a mesma do botão **Executar** da aba Curar: o pedido `LAUNCH_CURATION` ao serviço interno do Launcher (WebSocket em `localhost`, porta entre `backPortMin` e `backPortMax` de `Launcher\config.json`, autenticado com `Launcher\secret.dat`). Os números dos pedidos são lidos do próprio `app.asar` instalado, não fixados no código.

**Entregue**
- **Leitura** (`integrations/flashpoint_curations.py`): `Curations\Working\<pasta>\meta.yaml` lido com `yaml.safe_load`, sem alterar nada; título, biblioteca, plataformas, desenvolvedora, publicadora, data, descrição, notas, tags, comando de abertura, aplicativos extras, `logo.png` e `ss.png`. Curations **incompletas** (sem `meta.yaml`, YAML inválido, sem comando de abertura, sem conteúdo) são listadas com o problema e não podem ser abertas. Pacotes em `Curations\Exported` são contados e explicados (precisam ser importados no Flashpoint).
- **Biblioteca**: plataforma **“Flashpoint (curations)”**, separada da biblioteca principal (“Flashpoint”); sem duplicatas (pela pasta e pelo UUID, se a curation já foi publicada e adicionada da biblioteca principal); imagem corrompida não impede a adição.
- **Jogar**: o Nexus Play abre o Launcher se ele estiver fechado, aguarda o serviço, pede a lista de curations (e uma nova leitura da pasta se a curation for nova) e envia `LAUNCH_CURATION` com as mesmas opções do botão Executar. Erros (curation removida, incompleta, Launcher sem resposta, versão incompatível) aparecem em aviso e no histórico do jogo.
- **Telas**: na página Plataformas, linhas **Biblioteca principal** e **Curations (aba Curar)**; na janela do Flashpoint, abas **Biblioteca principal** e **Curations** com situação de cada uma (Disponível, Incompleta, Na biblioteca, Publicada); na página do jogo, “Abrir pasta da curation” e “Abrir o Flashpoint”.

**Testes**: 14 novos (curations simuladas, conteúdo inalterado por hash, servidor WebSocket simulado conferindo a sequência e os argumentos dos pedidos, segredo errado, curation nova, curation sumida, erros na interface, leitura real somente leitura das 151 curations deste computador).

**Correção de desempenho (abertura de curations)**: encontrar o backend do Launcher varria as 100 portas (12001–12100) uma a uma, e cada porta fechada custa ~1 s no Windows — até 101 s com o Launcher fechado ou ainda abrindo. Agora só são tentadas as portas que estão de fato escutando (lista instantânea do Windows via `psutil`; se não for possível listar, sondagem em paralelo) e a espera enquanto o Launcher abre é de 0,2 s em vez de 1 s. Medido: 101 s → 0,02 s para descobrir que o Launcher está fechado.

**Limitação**: o canal interno do Launcher não é uma API pública; uma versão futura do Flashpoint pode mudá-lo (nesse caso o Nexus Play mostra uma mensagem de versão incompatível). A abertura real de uma curation não foi executada durante o desenvolvimento (abriria janelas e servidores); foi verificada contra o servidor simulado e o código do Launcher.

---

## Etapa 6 — Emuladores e plataformas

**Entregue**
- **Banco**: migração `0004_emuladores.sql` (colunas `extensions` e `preset` em `platforms`, com backup automático antes de migrar). Uma plataforma com programa configurado é um **emulador ou player**.
- **Predefinições** (`core/emulators.py`), com os argumentos da linha de comando documentada de cada programa: RetroArch (`-L "<núcleo>" "{rom}"`, com lista dos núcleos da pasta `cores`), Dolphin (`-b -e "{rom}"`), PCSX2 (`-batch -- "{rom}"`), DuckStation (`-batch -- "{rom}"`), PPSSPP, Cemu (`-g "{rom}"`), mGBA, Snes9x, Project64, melonDS, DeSmuME, Ruffle (programa), Flash Player Projector, Chrome/Edge (`--new-window`), Firefox (`-new-window`) e “Outro programa”. Cada uma sugere nome e extensões; tudo pode ser editado.
- **Modelos de argumentos** com `{rom}`, `{rom_dir}`, `{rom_name}` e `{emu_dir}`; validação (`{rom}` obrigatório e entre aspas, marcadores desconhecidos, aspas e chaves sobrando, uma linha só) e prévia do comando.
- **Detecção** dos programas instalados: registro `App Paths` do Windows e pastas de instalação conhecidas (somente leitura). Neste computador: RetroArch, Chrome e Edge.
- **Jogar**: tipo `emulator` (antes recusado com “próxima versão”). O comando é montado com o programa da plataforma do jogo e iniciado diretamente; o tempo de jogo é medido pelo processo do emulador. Mensagens claras para jogo sem emulador, programa não encontrado, pasta de trabalho ausente e ROM ausente (só este último marca o jogo como “Caminho inválido”).
- **ROMs**: “Adicionar jogos” procura na pasta escolhida os arquivos com as extensões da plataforma (subpastas incluídas) e mostra a revisão do assistente de importação; não repete jogos já na biblioteca; partes de jogos com vários arquivos (`.bin` citados por `.cue`, discos citados por `.m3u`/`.gdi`) ficam de fora; títulos limpos (“Chrono Trigger (USA).sfc” → “Chrono Trigger”).
- **Telas**: seção **Emuladores e players** na página Plataformas (lista com programa, aviso de programa não encontrado, número de jogos e extensões; Adicionar jogos, Editar, Remover com confirmação explicando o que acontece com os jogos); janela **Adicionar/Editar emulador ou player**; tipo **Emulador ou player** no cadastro de jogo, com escolha do emulador e filtro de arquivos pelas extensões; página do jogo mostra “Emulador” e “Arquivo do jogo”.

**Testes** — 264 testes automatizados passando (35 novos): extensões, validação de modelos, todas as predefinições válidas, preenchimento de marcadores (incluindo pasta raiz), **linha de comando conferida com o separador de argumentos do próprio Windows** (`CommandLineToArgvW`) para caminhos com espaços e parênteses, núcleos do RetroArch, erros de configuração, **abertura real** usando o Python como “emulador” (confere os argumentos e a pasta recebidos), sessão acompanhada até o fim, validação do cadastro, salvar/editar/remover plataformas, procura de ROMs com vários discos, importação sem duplicatas, janelas e página Plataformas, e leitura real dos núcleos do RetroArch deste computador.

**Limitações conhecidas**
- O Nexus Play não inclui nem baixa emuladores, núcleos, BIOS ou jogos.
- Os argumentos das predefinições seguem a documentação atual de cada programa; versões antigas podem usar outros. Nenhum emulador foi aberto de fato com um jogo real durante o desenvolvimento (não há ROMs neste computador); a montagem do comando e a abertura foram verificadas com um programa de teste.
- Navegadores já abertos recebem a página na janela existente e encerram o processo novo na hora: o tempo de jogo não é medido nesse caso.
- Emuladores que abrem outro programa e fecham são acompanhados como os demais programas; se um emulador não deixar processo próprio, informe o **Processo do jogo** ao editar o jogo.
- A predefinição “Outro programa” é tratada como emulador; Ruffle, Projector e navegadores têm suas próprias predefinições.

### Complemento da Etapa 6 — vários tipos de arquivo por emulador

- Na janela do emulador/player, o campo único virou **Tipo de arquivo 1, 2, 3…**, um campo por extensão, com **+ Adicionar tipo de arquivo** embaixo e lixeira em cada campo. Aceita com ou sem ponto (`smc`, `.SMC`, `*.smc` → `.smc`), impede vazios, inválidos e repetidos (erro no próprio campo) e o formulário rola quando há muitos campos.
- Armazenamento sem migração: o mesmo texto de `platforms.extensions` (`.smc .sfc .fig`). Cadastros antigos (inclusive separados por vírgula) são lidos como lista e regravados padronizados ao salvar; nada se perde nem se duplica.
- **Reconhecimento**: arquivo com qualquer extensão cadastrada é reconhecido como jogo do emulador na importação (arquivos escolhidos ou arrastados para a janela), em “Adicionar jogos” da pasta e no cadastro manual (o emulador é sugerido pelo arquivo). O seletor de arquivos da importação inclui as extensões cadastradas.


## Etapa 7 — Controles

- **Leitura**: SDL2 pelo pygame-ce, sem janela (driver de vídeo `dummy`, opções via `SDL_SetHint`, sem variáveis de ambiente que vazem para os jogos); XInput por `ctypes` como alternativa automática. Detecção a quente (USB/Bluetooth), modelo pelo fabricante no GUID (Microsoft/Sony/Nintendo) ou pelo nome, bateria quando informada. Controles sem layout padrão são listados com botões/eixos brutos.
- **Consumo**: leitura a 60 Hz só com a navegação ativa e a janela em primeiro plano, a página Controles aberta ou a detecção de botão; senão 2 Hz. **Durante um jogo aberto pelo Nexus Play os controles são liberados** e retomados ao fechar. O SDL é iniciado 200 ms depois da janela aparecer (leva ~0,2 s).
- **Página Controles**: controles conectados com perfil por controle, **teste ao vivo** desenhado (botões, direcional, analógicos com valores, gatilhos com porcentagem, opção de ver com o perfil aplicado), teste de vibração, perfis (criar, editar, exportar, remover com confirmação) e ajuda da navegação com os nomes do controle conectado.
- **Perfis** (tabelas já existentes desde a migração 0001; sem migração nova): zonas mortas radiais com reescala, sensibilidade dos gatilhos, inversão do analógico direito, vibração de confirmação e troca de botões (inclusive desativar), com **Detectar botão**. Associação **por controle** (GUID, em `known_controllers`) e **por jogo** (card “Controle” na página do jogo; o perfil aparece no aviso “Iniciando…”).
- **Navegação pelo controle**: movimento espacial entre elementos e dentro das listas de jogos, A/B/X/Y/Start/LB/RB/analógico direito, menus e janelas, contorno de seleção que some com mouse/teclado; só com janela do Nexus Play em primeiro plano; pode ser desligada.
- **Exportação RetroArch**: arquivo de remapeamento `.rmp` (RetroPad, independente do driver). O planejamento citava `.cfg`; o `.rmp` foi escolhido porque o `.cfg` de botões depende do driver de controle usado no RetroArch.
- **Limitação mantida** (§6.4/§8): sem remapeamento em nível de sistema; documentado em [CONTROLES.md](CONTROLES.md).

**Testes** — 316 testes automatizados passando (42 novos, com controle simulado): identificação por GUID/nome, nomes por modelo, conversão XInput, zona morta, trocas/desativação/gatilhos/inversão, validação, repositório e associações (inclusive remoção em cascata), exportação RetroArch, detecção a quente, fonte alternativa e falhas, repetição do direcional, analógico, perfil alterando a navegação, rolagem, controles sem layout, liberação durante o jogo, vibração, frequência de leitura, página Controles, janela de perfil com detecção de botão, associação por controle e por jogo, navegação real na janela (foco, clique, páginas, busca, voltar, abrir jogo da grade) e janela fechada sem deixar ouvintes ativos. SDL2 e XInput reais foram abertos, lidos e fechados neste computador sem erro e sem vazar variáveis de ambiente; **nenhum controle físico estava conectado**, então botões reais, bateria e vibração reais dependem do teste manual.

### Complemento da Etapa 7 — vibração com diagnóstico e Modo de teste

- **Causa da falha de vibração** (reproduzida com um DualSense real por Bluetooth): o SDL2 abre o controle em modo simples e responde *“That operation is not supported”*; o código antigo marcava todo controle como compatível e escondia o motivo atrás de uma mensagem genérica. Detalhes e tabela por tipo de controle em [CONTROLES.md](CONTROLES.md).
- **Vibração reescrita**: SDL2 chamado direto por `ctypes` (capacidade do driver + texto de erro), XInput direto como alternativa para Xbox só quando inequívoco, `RumbleResult` com causa/detalhe, tempo limite em toda vibração, desligamento de segurança, parada ao desconectar/abrir jogo/sair do teste/fechar o app, painel com fraca/forte/ativar/intensidade/parar e estado “sem suporte” sem botões que enganem. Modo estendido (PlayStation via Bluetooth) **opcional, com confirmação** (nova configuração `controllers.ps_bluetooth_rumble`).
- **Modo de teste**: reserva exclusiva dos controles dentro do app (`ControllerService.set_exclusive`), leitura física sem perfil, desenho com componentes verificados em verde, lista de verificação (24 componentes + botão central opcional), registro de eventos, controles sem layout padrão (botões/eixos brutos), suspensão segura na desconexão. **Saída só pelo clique do mouse** (`MouseOnlyButton`: sem foco, ignora teclado e cliques programáticos); sair da página também encerra o modo.
- **Dispositivos**: dedupe por caminho do dispositivo e por instância; conexão (USB/Bluetooth) lida do caminho HID.
- Alterações de infraestrutura: `Page.on_leave()` (a janela avisa a página que está saindo), `SettingsService.unsubscribe`.

**Testes** — 358 testes automatizados passando (42 novos nesta rodada): diagnóstico por tipo/conexão, resultado e limite de tempo da vibração, desligamento de segurança, reserva exclusiva, XInput (nunca mexe em portas de outros programas), regras do XInput alternativo, painel (fraca/forte/ativar/intensidade/parar/recusa/sem suporte/modo estendido), sessão de diagnóstico, modo de teste (bloqueio de todos os comandos do controle, saída somente por mouse — teclado, clique programático, botão direito e soltar fora não saem —, desconexão/reconexão, troca de controle, sair da página) e **SDL2 real em outro processo com controles virtuais** (detecção, leitura, comando de vibração chegando ao driver com os motores certos, parar, recusa com o erro real). Verificado também com o DualSense real deste computador (Bluetooth): detecção única, “Sem vibração” com a causa exata e modo de teste entrando/saindo. **A vibração em si não foi sentida em hardware**: este controle não vibra via Bluetooth sem o modo estendido, que não foi ligado nele para não alterá-lo sem autorização.

## Etapa 8 — Recursos adicionais

- **Backup completo** (`.nexusbackup`, um ZIP com `manifest.json`): banco (cópia consistente pela API de backup do SQLite) + capas, fundos e ícones copiados pelo Nexus Play; SHA-256 e tamanho de cada arquivo; gravado em arquivo temporário e renomeado só no fim. O backup do banco (`.db`) das etapas anteriores continua existindo (automático, ao fechar e manual).
- **Restauração** (de `.nexusbackup` ou `.db`): confere formato, nomes (proteção contra arquivos que tentam escrever fora da pasta), SHA-256, integridade do banco e versão do esquema **antes** de tocar em qualquer coisa; cria um backup completo de segurança do estado atual (os 3 mais recentes são mantidos); a parte demorada roda em segundo plano com janela de progresso; se a troca falhar no meio, pastas e banco anteriores são devolvidos. Bloqueada com jogo aberto. O app reinicia ao terminar.
- **Exportar/importar a lista**: JSON completo (jogos, categorias com cor, emuladores usados, histórico de sessões opcional) e CSV (`;`, UTF-8 com BOM, abre direto no Excel; valores que o Excel trataria como fórmula recebem um apóstrofo, retirado na importação). A importação aceita também planilhas de outros programas (cabeçalhos alternativos como “Título”, “Caminho”, “Gênero”; UTF-8 ou Windows-1252; `;`, `,` ou tabulação), mostra uma revisão (novo / já na biblioteca / com problema e o motivo) e só grava depois da confirmação; jogos repetidos não são duplicados; opção de atualizar as informações dos que já existem. O tempo de jogo vem do histórico de sessões (somente no JSON).
- **Estatísticas** (página nova, substitui o “em breve”): 7 dias, 30 dias, 12 meses ou tudo; tempo jogado, sessões, jogos diferentes, sessão mais longa, gráfico por dia/mês com valor ao passar o mouse, mais jogados (clique abre o jogo), dias da semana, plataformas e resumo da biblioteca. Tudo calculado das sessões reais, pelo horário local, com sessões que passam da meia-noite divididas entre os dias.
- **Temas**: 6 temas escuros (Nexus, Grafite, Meia-noite, Ametista, Esmeralda, Brasa) e cor de destaque personalizada, recusada se ficar sem contraste com o fundo; tudo muda na hora, inclusive ícones já desenhados.
- **Notificações e bandeja**: ícone na bandeja com menu (abrir, jogar os jogos recentes, sair); opção de fechar para a bandeja (com aviso na primeira vez); avisos do Windows para fim de sessão e erro ao abrir jogo **quando a janela não está à vista** (sem duplicar quando está).
- **Atalhos personalizáveis**: as 11 ações globais podem ser trocadas, removidas ou voltar ao padrão; conflitos com outra ação, com os atalhos fixos das páginas ou com `Alt+F4` são recusados com o motivo.
- **Iniciar com o Windows** (chave `Run` do usuário, sem administrador; opção de abrir minimizado na bandeja); detecta quando o item foi desativado pelo Gerenciador de Tarefas ou aponta para outra cópia. **Atalho do jogo na área de trabalho** (menu “⋯” da página do jogo): abre o jogo pelo Nexus Play (`--launch <id>`), contando o tempo; se o Nexus Play já estiver aberto, a janela aberta é que joga.
- **Desempenho**: prioridade do Nexus Play reduzida enquanto há jogo aberto (só o próprio processo), quantidade de capas na memória (baixo/normal/alto), limite do cache de miniaturas no disco (as mais antigas são apagadas) com botão de limpar, e uso de memória atual.
- **Visualizador de logs**: arquivo atual e anteriores, filtro por nível, busca, “Acompanhar” (atualiza a cada 2 s), avisos e erros destacados, copiar o que está visível, abrir a pasta.
- Infraestrutura: `Database.snapshot`/`latest_schema`; `SessionRepository.import_sessions`, `closed_by_game`, `counted_between`; ícones com tema (`set_themed_icon`, `change_theme`); `scripts/nexusplay.pyw` (abre sem console no modo código-fonte); argumentos `--launch` e `--minimized`; reinício do app.

**Testes** — 400 testes automatizados passando (42 novos), entre eles: **round-trip do backup completo** (criar → alterar biblioteca, imagens e categorias → restaurar → dados e imagens idênticos byte a byte → desfazer pelo backup de segurança), recusa de backups danificados/alterados/com caminhos maliciosos/de versão mais nova sem alterar nada, desfazer automático quando a troca falha no meio, rotação; **round-trip de exportação/importação** JSON (jogos, categorias, emulador, histórico e tempo de jogo numa biblioteca vazia; reimportar não duplica; atualizar existentes) e CSV (proteção contra fórmulas, planilha de outro programa em Windows-1252 com cabeçalhos alternativos, linhas inválidas e repetidas); estatísticas (meia-noite, períodos, ranking, sessões curtas fora); logs; cache de miniaturas; prioridade; atalhos aplicados na janela e conflitos; contraste de todos os temas e troca ao vivo; bandeja (menu, fechar para a bandeja, sair, avisos só com a janela fora de vista); **iniciar com o Windows numa chave de registro própria dos testes** (nunca na chave real); criação real de atalho `.lnk`; segunda execução com `--launch` repassando o jogo à janela aberta; páginas Estatísticas e Configurações (exportar, importar, backup, restaurar com reinício simulado). A bandeja real do Windows e os avisos do Windows não aparecem no modo sem janela dos testes: dependem do teste manual.

## Etapa 9 — Acabamento e entrega

- **Abertura mais rápida**: as páginas são montadas na primeira visita (`LazyPages`), não todas ao abrir; tema, capas e configurações chegam às páginas montadas depois. A checagem de “já está na biblioteca” do Flashpoint passou a ler só os ids (`GamesRepository.external_ids`) em vez de carregar todos os jogos. O log registra “Janela pronta em X s (N jogos, M MB)” a cada abertura.
- **Medições** (`.exe`, biblioteca de teste com 5.000 jogos e 300 capas, este PC):

  | Medida | Meta | Resultado |
  |---|---|---|
  | Janela visível, abrindo no Início | < 1,5 s | 1,03–1,13 s (1,70 s na 1ª vez após o build, com o disco frio) |
  | Janela visível, abrindo na Biblioteca | < 1,5 s | 1,17–1,26 s (1,58–1,67 s na 1ª vez) |
  | Memória ociosa — privada | < 150 MB | 90–102 MB |
  | Memória ociosa — conjunto de trabalho (Gerenciador de Tarefas) | < 150 MB | 167–185 MB ⚠️ |
  | Primeira visita a cada página | — | < 0,3 s; visitas seguintes < 0,1 s |

  O conjunto de trabalho inclui as DLLs do Qt compartilháveis (~80 MB); a memória privada do processo fica bem abaixo da meta. Fechamento limpo (código 0) em todas as execuções.
- **Acessibilidade de teclado**: botões e caixas de seleção recebem foco por `Tab` (não ao clicar, via `KeyboardFocusStyle`); contorno de foco visível em todos os tipos de botão (normal, primário, fantasma, perigo, segmentado), caixas de seleção, listas e campos; menu lateral com contorno de foco, setas e `Enter`; grade/lista de jogos destaca o primeiro jogo ao receber foco por `Tab`.
- **Instância única por pasta de dados** (`name_for_data`): uma cópia portátil ou de testes não conflita com a instalada.
- **Executável** (PyInstaller 6, pasta única, sem UPX, sem console, ícone e informações de versão em português): `packaging/nexus_play.spec` exclui módulos e DLLs do Qt não usados (OpenGL por software, QML/Quick, PDF, traduções de outros idiomas). Pasta de 92 MB, zip de 39 MB. Modo portátil (`portable.txt`) conferido no `.exe`.
- **Instalador** (`packaging/installer.iss`, Inno Setup 6): por usuário, sem administrador, em português, atalho no Menu Iniciar e opcional na área de trabalho, fecha o Nexus Play aberto antes de atualizar, remove a entrada “Iniciar com o Windows” ao desinstalar e mantém os dados do usuário.
- **Ícone** `resources/nexus.ico` (9 tamanhos, 16–256 px) gerado da marca por `scripts/make_icon.py`.
- **`scripts/build.ps1`**: dependências → testes → ícone → `.exe` → zip → instalador (se o Inno Setup estiver instalado; senão avisa e mantém pasta e zip).

**Testes** — 412 testes automatizados passando (12 novos): páginas montadas sob demanda (uma vez só; tema aplicado às montadas depois), consulta leve de ids do Flashpoint, foco só pelo teclado, contorno de foco presente para cada tipo de controle e visível de fato (imagem do controle muda ao receber foco), navegação do menu lateral por setas/`Enter`, `Tab` na grade destacando o primeiro jogo e `Enter` pedindo para jogar (com o lançador substituído no teste), nome da instância por pasta, validade do `.ico`, coerência dos arquivos de empacotamento. Além da suíte: o `.exe` gerado foi aberto e fechado várias vezes com 5.000 jogos (sem erros no log, SDL iniciando, código de saída 0) e em modo portátil. **Instalador** (Inno Setup 6.7.4, 29 MB) compilado pelo `build.ps1` e testado em modo silencioso numa pasta temporária: instalação (exe, desinstalador, atalho no Menu Iniciar, item em Aplicativos do Windows), app instalado abrindo e fechando normalmente, **atualização por cima com o app aberto** (o instalador fechou o app com código 0 e removeu arquivos da versão anterior) e **desinstalação** (pasta, atalho e item de Aplicativos removidos; entrada `NexusPlay` da chave `Run` removida; dados mantidos). As telas do assistente de instalação não foram vistas (modo silencioso): dependem do teste manual.

## Atualização — Integração com Minecraft (06/12/2026)

Atualização somente aditiva: nada existente foi removido ou substituído.

- **Página Minecraft** (`ui/pages/minecraft.py`, menu lateral, `Ctrl+7`): abas Minecraft Launcher (Java Edition / Bedrock Edition), CurseForge e Modrinth, com ícones próprios das plataformas no acabamento do Nexus Play (`ui/minecraft_icons.py`). Grade com o mesmo cartão da biblioteca (versão e loader no lugar da plataforma; selo “Indisponível”), barra com a instância selecionada e “Jogar”, menu de contexto (jogar, detalhes, favoritos, categorias, abrir pasta, remover com confirmação), estados Procurando / plataforma não instalada / nenhuma instância / erro de leitura / indisponível / erro ao iniciar / em execução, e “Adicionar de volta” para instâncias removidas pelo usuário.
- **Detecção** (`integrations/minecraft.py`, só leitura): pacotes da Store pelo registro do usuário; launcher antigo pela lista de programas instalados; CurseForge e Modrinth pelos links `curseforge:`/`modrinth:` registrados; instalações Java em `launcher_profiles.json` (versão/loader por `versions\<id>\<id>.json`); instâncias do CurseForge por `minecraftinstance.json` (pastas sem ele e instâncias de outros jogos ignoradas); Modrinth pelo `app.db` aberto em modo somente leitura. Leituras em segundo plano, com cache (CurseForge por data/tamanho do arquivo; último resultado no banco).
- **Abertura** (`core/minecraft.py`): Bedrock por `shell:AppsFolder\…!Game`; CurseForge por `curseforge://launch-game?instanceId=<guid>&gameId=432`; Modrinth por `modrinth://launch/instance/<id>`; Java abrindo o Minecraft Launcher (pré-seleção opcional e autorizada de `lastUsed`, com cópia de segurança e gravação atômica, nunca com o launcher aberto). Antes de abrir, confere se a plataforma e a instância ainda existem.
- **Biblioteca**: cada instalação/instância é um jogo comum (`source` = `minecraft_java`/`minecraft_bedrock`/`curseforge`/`modrinth`, `launch_type` = `protocol`), sem duplicar ao atualizar; nome alterado pelo usuário é mantido; ícones da plataforma importados sem trocar imagem escolhida pelo usuário. Migração `0005_minecraft.sql` (tabela `minecraft_instances` e gatilho de remoção). Página do jogo mostra tipo, versão do Minecraft, loader e instalação; no editor, o modo de abrir fica bloqueado para esses jogos.
- **Tempo de jogo**: `process_watch` lê a linha de comando só de `java.exe`/`javaw.exe` (com cache por processo) e reconhece a instância por `--gameDir` (e `--version`); Bedrock por `Minecraft.Windows.exe`.
- **Atalhos**: nova ação “Ir para Minecraft” (`Ctrl+7`); um atalho personalizado que já usasse a mesma tecla continua valendo (o da página nova fica sem atalho).

**Testes** — 443 testes automatizados passando (31 novos em `tests/test_minecraft.py`, com as quatro plataformas simuladas em pastas temporárias e nenhum programa ou link aberto de verdade): leitura de instalações Java (Fabric, Forge, “Última versão”, ícone embutido), Bedrock sem Preview, CurseForge ignorando pastas baixadas e outros jogos, Modrinth com banco inalterado e instância de instalação incompleta, formato desconhecido; sincronização sem duplicar, preservando jogos comuns, favoritos e nomes do usuário; instância apagada marcada indisponível sem apagar nada; falha de leitura sem mudanças; remoção pelo usuário respeitada e “Adicionar de volta”; links de abertura; erros claros; pré-seleção alterando só `lastUsed` (com cópia idêntica ao original) e nada quando não autorizada ou com o launcher aberto; sessão reconhecendo o `javaw.exe` pela pasta da instância; migração e gatilho; atalho; página (sem plataformas, listando e jogando, removendo e readicionando), página do jogo e editor. Em `test_emulators`/`test_stage8`, a versão do esquema passou a `>= 4` e o atalho personalizado do teste passou de `Ctrl+7` para `Ctrl+8`. Também conferido neste PC, só leitura: 19 instalações Java, Bedrock 1.26.6501.0, 49 instâncias do CurseForge e 3 do Modrinth detectadas com versão e loader corretos (biblioteca temporária).

## Atualização — Jogos e instâncias fixados (06/12/2026)

- Migração `0006_fixados.sql` (coluna `games.pinned_order` e índice parcial); `Game.pinned_order`/`is_pinned`; `GameRepository.set_pinned` (novos fixados no fim da fila, sem reordenar os anteriores) e `GameQuery.pinned_first`; `LibraryService.set_pinned`; `MainWindow.toggle_pin`.
- Cartões (`GameCardDelegate`): botão de alfinete com dica (“Fixar no topo”/“Desafixar”), clique tratado pelas visualizações sem selecionar nem abrir o jogo (sinal `pin_requested`), contorno na cor de `ui.pin_color` (`set_pin_color` redesenha as grades abertas na hora); miniatura com contorno no modo lista; selo “Jogando” deslocado para não cobrir o alfinete.
- Biblioteca, Início e Minecraft ligados ao botão e aos menus de contexto; painel do Bedrock com botão “Fixar/Desafixar” e contorno no cartão; ícone `pin`.
- Configurações → Aparência: “Contorno dos jogos fixados” com prévia, “Escolher cor…” e “Restaurar amarelo”.

**Testes** — 457 testes automatizados passando (14 novos em `tests/test_pinning.py`): migração sem alterar dados; ordem de fixação e fila; itens com o mesmo nome independentes; desafixar volta à ordem normal sem remover; busca, “Favoritos” e ordenação respeitados; Início sem mudança de ordem; edição mantendo o fixado em todos os tipos (convencional, executável, Flashpoint, emulador, CurseForge); persistência após reabrir o banco (ordem e cor); seção Minecraft com fixados primeiro; clique real no alfinete do cartão (fixa, sobe ao topo, não abre o jogo; duplo clique não abre detalhes; clique fora seleciona normalmente); menus de contexto; cor aplicada na hora e restaurada; pixel do contorno na cor escolhida; botão do Bedrock.

## Correção — Minecraft separado da biblioteca principal (06/12/2026)

- `GameQuery.include_minecraft` (padrão `False`) e `models.MINECRAFT_SOURCES`/`not_minecraft_sql`: a consulta da biblioteca (Biblioteca, Início, bandeja) ignora as origens do Minecraft; `GameRepository.count(include_minecraft=…)` e `LibraryService.count_library()`; contagens de plataformas e categorias sem o Minecraft (os filtros não oferecem “Minecraft Java”, “CurseForge” etc.).
- Página Minecraft inalterada na estrutura (cada aba lê só a própria origem); textos “biblioteca” → “Nexus Play”.
- Nenhuma migração, nenhum registro apagado ou alterado.

**Testes** — 459 testes automatizados passando (2 novos: consultas e contagens sem Minecraft, busca, favoritos e fixação de instância sem levá-la à biblioteca, abas sem mistura; página Biblioteca, filtro de plataformas e prateleiras do Início só com jogos convencionais e abas do Minecraft completas). Expectativas de `test_pinning` e o texto do menu em `test_minecraft` atualizados. Conferido também numa **cópia** do banco real (o original só foi lido): 106 jogos antes e depois, por origem idênticos; biblioteca principal com 34 jogos convencionais e nenhum do Minecraft; 72 instalações/instâncias do Minecraft preservadas; 2 fixados mantidos.


## Distribuição — Instalador oficial para o GitHub (06/12/2026)

- Pasta `instalador/` com tudo o que é de distribuição: `build_installer.bat`/`.ps1` (funcionam de qualquer pasta, verificam Python 3.12 e Inno Setup 6.6+ e explicam o que falta), `requirements-build.txt` (versões fixas, ambiente próprio `build\venv`), `config/` (`nexus_play.spec`, `launcher.py`, `NexusPlay.iss`), `scripts/` (`collect_licenses.py`, `make_wizard_images.py`, `check_package.py`, `test_installer.ps1`, `test_data.py`), `licenses/` e `README.md`. `packaging/` e `scripts/build.ps1` foram movidos para lá.
- Saída: `instalador\dist\NexusPlay-Setup-x64.exe` e o `.sha256`. Assistente em português, modo escuro, imagens geradas a partir da marca do app em 7 escalas de tela.
- App: dados novos em `%LOCALAPPDATA%\Nexus Play` (a pasta antiga `%APPDATA%\NexusPlay` continua em uso se já tiver banco; nada é movido) e mutex `NexusPlayRunning` para o instalador e o desinstalador detectarem o app aberto. Nenhuma outra mudança no app.
- Desinstalação: dados apagados só com "Sim" + confirmação (padrão "Não"); nunca em modo silencioso.

**Testes** — 461 testes automatizados passando (2 novos em `test_settings_paths.py`: instalação nova em `%LOCALAPPDATA%\Nexus Play` sem criar nada ao resolver o caminho; pasta antiga usada sem mover dados e local novo com prioridade quando já tem banco; `test_packaging_files_are_consistent` atualizado para `instalador/`, incluindo AppId fixo, mutex e dados fora da lista de remoção). Build completo por `build_installer.bat -Test` executado a partir de `C:\` (outra pasta): instalador de 29,3 MB (programa instalado: 92 MB), verificação do pacote sem dados pessoais nem caminhos deste PC, e **39 de 39 verificações** dos testes internos (perfil falso e variante isolada): primeira execução zerada (banco novo v6, biblioteca vazia, configurações padrão, nenhuma imagem), nenhum dado na pasta do programa, atalhos no Menu Iniciar e na área de trabalho, registro em Aplicativos com versão e editor, dados simulados (jogo favorito e fixado, instância do CurseForge, categoria, sessão, cor do contorno) preservados após uso, atualização para 99.0.0 (uma entrada só) e desinstalação; atalhos e programa removidos; dados mantidos; pasta antiga `%APPDATA%\NexusPlay` usada sem mover nada; dados apagados só quando pedido. Janela do app e tela de boas-vindas do assistente capturadas e conferidas (tema, ícones, marca e modo escuro). As telas interativas da desinstalação (perguntas sobre apagar os dados) dependem do teste manual.

## Correção — Janelas em telas pequenas (06/12/2026)

- `ui/screen_fit.py` (`fit_to_screen`, `scroll_body`) aplicado a Importar jogos, editor de jogo, Flashpoint, importação de lista, registros e categorias.
- Importar jogos: conteúdo rolável com rodapé fixo, ferramentas da revisão em duas linhas quando estreito, colunas proporcionais.
- Editor de jogo: coluna das imagens rolável e listas que podem encolher.

**Testes** — 467 testes automatizados passando (6 novos): assistente de importação em áreas de 900×460, 1280×680 e 1920×1040 (janela, mínimo e conteúdo dentro da tela; Fechar, Voltar e Importar visíveis nas origens e na revisão, inclusive com a janela no tamanho mínimo); `fit_to_screen` limitando e centralizando em tela pequena e mantendo o tamanho original em tela grande; editor de jogo em 900×460 com Salvar/Cancelar visíveis e formulário sem corte (com a fonte real do Windows). Capturas conferidas em 900×460 e 1920×1040.
