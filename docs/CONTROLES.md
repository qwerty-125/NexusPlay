# Controles no Nexus Play

## Como os controles são lidos

| Fonte | Quando é usada | Controles |
|---|---|---|
| **SDL2** (pygame-ce, sem janela) | Padrão | Xbox, DualShock 4, DualSense, Switch Pro e centenas de genéricos com o layout padrão; genéricos desconhecidos aparecem com botões e eixos brutos |
| **XInput** (Windows, `ctypes`) | Só se o SDL2 não puder ser iniciado | Controles Xbox e compatíveis (até 4) |

- O vídeo do SDL é iniciado com o driver `dummy`: nenhuma janela é criada. As opções do SDL são passadas por
  `SDL_SetHint` (não por variáveis de ambiente), então não afetam os jogos abertos pelo Nexus Play.
- Conexões e desconexões são percebidas na hora (USB e Bluetooth).
- A leitura é feita 60 vezes por segundo apenas quando necessário (navegação com a janela em primeiro plano,
  página Controles aberta ou detecção de botão); no restante do tempo, 2 vezes por segundo.
- **Enquanto um jogo aberto pelo Nexus Play está rodando, os controles são liberados por completo** e voltam
  quando o último jogo fecha.
- O modelo (Xbox/PlayStation/Switch/genérico) vem do fabricante gravado no identificador do controle
  (Microsoft 045E, Sony 054C, Nintendo 057E) ou, sem ele, do nome.
- A bateria é a informada pelo Windows/SDL (vazia, fraca, média, cheia, com fio); alguns controles não informam.

## Nomes dos botões

Os botões são identificados pela **posição**: `a` = botão de baixo (A no Xbox, ✕ no PlayStation, B no Switch),
`b` = direita, `x` = esquerda, `y` = cima. Na tela, os nomes seguem o modelo do controle.

## Perfis

Cada perfil tem: tipo de controle, zonas mortas dos analógicos (radiais, com reescala), a partir de quanto os
gatilhos contam, inversão do eixo vertical do analógico direito, vibração de confirmação e troca de botões
(qualquer botão ou gatilho pode agir como outro ou ser desativado; o botão central é reservado).

- **Por controle**: o perfil associado na página Controles vale para a navegação no Nexus Play.
- **Por jogo**: o perfil associado na página do jogo é lembrado ao jogar e serve de referência para o emulador.
- Sem perfil, vale o padrão: zona morta 15%, gatilhos a partir de 10%, sem trocas.

## Navegação pelo Nexus Play

| Controle (layout Xbox) | Ação |
|---|---|
| Direcional ou analógico esquerdo | Mover a seleção (repete ao segurar) |
| A | Confirmar / abrir (nas listas de jogos: página do jogo) |
| B | Voltar / fechar janela ou menu |
| X | Menu de opções do jogo |
| Y | Buscar na biblioteca |
| Menu (Start) | Jogar o jogo selecionado |
| LB / RB | Página anterior / próxima do menu |
| Analógico direito | Rolar |

Só funciona com uma janela do Nexus Play em primeiro plano. Um contorno mostra o elemento selecionado e some ao
usar o mouse ou o teclado. Pode ser desligada em Controles → Navegação pelo controle.

## Vibração

**Por que “o controle não aceitou o comando”** (causa investigada): o Nexus Play lê os controles pelo SDL2 e
antes só recebia “verdadeiro/falso” do pygame, marcando todo controle como compatível com vibração. Com um
DualSense conectado por **Bluetooth**, o Windows o apresenta como um controle simples (o SDL2 o abre sem LED,
touchpad nem bateria) e o SDL2 responde *“That operation is not supported”* — por padrão ele não envia vibração
a controles PlayStation via Bluetooth. Por USB, o mesmo controle vibra.

Como funciona agora:

| Controle | Método | Observação |
|---|---|---|
| Xbox (cabo, adaptador ou Bluetooth) | SDL2 (`SDL_GameControllerRumble`); se recusar e houver um único controle Xbox e uma única porta ocupada, **XInput direto** (`XInputSetState`) | Dois motores: grande (grave) e pequeno (agudo) |
| PlayStation por USB | SDL2 (driver HIDAPI) | |
| PlayStation por Bluetooth | SDL2 só com o **modo estendido** (opcional, abaixo) | Sem ele o botão de teste nem aparece: a tela explica a causa |
| Switch Pro | SDL2 (driver HIDAPI) | Depende do driver reconhecer o controle |
| Genérico (DirectInput) | — | Sem motores informados: não há como vibrar pelo SDL2 nem pelo XInput |

- O comando é enviado direto ao SDL2 pela mesma DLL do pygame (`ctypes`), para ler a **capacidade** informada
  pelo driver (`SDL_GameControllerHasRumble`) e o **texto de erro** (`SDL_GetError`). A página mostra “Vibração
  disponível / não confirmada / Sem vibração” e, quando falha, a causa e o detalhe técnico — nunca uma mensagem
  genérica. O XInput não informa se há motores: nesse caso aparece “não confirmada” e o teste mostra se o driver
  aceitou o comando (“se você não sentir nada, o controle pode não ter motores”).
- **Teste**: *Ativar vibração* (dois motores até parar, no máximo 30 s), *Vibração fraca* (motor pequeno, 1,5 s),
  *Vibração forte* (motor grande, 1,5 s), **intensidade** de 0 a 100% (muda ao vivo) e *Parar vibração*
  (imediato). Toda vibração tem tempo limite e é interrompida ao desconectar, ao abrir um jogo, ao entrar/sair
  do modo de teste e ao fechar o Nexus Play. No XInput, o Nexus Play só desliga a vibração das portas em que
  ele mesmo a iniciou.
- **Modo estendido (PlayStation via Bluetooth)**: desativado por padrão. Ele liga as opções
  `SDL_JOYSTICK_HIDAPI_PS4_RUMBLE`/`PS5_RUMBLE` do SDL2, que colocam o controle em relatórios estendidos — o
  único jeito de vibrá-lo sem cabo, mas o controle fica nesse formato **até ser desligado e religado** e
  programas que o leem por DirectInput podem reconhecê-lo de outra forma. Por isso só entra com confirmação
  do usuário; desativar a opção não reverte o controle sem desligá-lo e religá-lo.

## Modo de teste

Em **Controles → Teste ao vivo → ATIVAR MODO DE TESTE**:

- Os controles ficam **reservados dentro do Nexus Play**: nada navega nem executa ações (o bloqueio é do app;
  nada é desativado no Windows nem em outros programas). Todas as entradas continuam sendo lidas.
- A tela mostra a faixa **MODO DE TESTE ATIVO**, o desenho do controle em tempo real (botões A/B/X/Y,
  direcional, ombros, gatilhos com porcentagem, analógicos com posição) **sempre com a leitura física** (sem
  perfil nem trocas de botões), a lista de **componentes verificados** (cada um fica verde ao responder:
  botões, direcional, gatilhos até 80%, cada analógico nas 4 direções e o clique), o **registro de eventos** com
  horário e o painel de vibração. “Reiniciar teste” zera a lista. Controles sem layout padrão mostram botões,
  eixos e direcionais brutos.
- **Saída**: o botão **SAIR DO MODO DE TESTE** fica no cabeçalho (sempre visível) e só aceita o **clique do
  mouse**: não recebe foco, ignora teclado e nenhuma entrada do controle chega a ele. Ao sair, os controles
  são liberados, a navegação volta ao normal, a vibração para e o estado do teste é descartado.
- Se o controle for desconectado, a vibração é interrompida e o modo **continua ativo, aguardando** a
  reconexão (o progresso é mantido). Sair da página Controles (mouse ou teclado) também encerra o modo.
- Perfis, mapeamentos e associações não são alterados pelo modo de teste.

## Exportação para o RetroArch

“Exportar para RetroArch” salva um **arquivo de remapeamento** (`.rmp`) com as trocas de botões do perfil. Ele
atua sobre o RetroPad, por isso funciona com qualquer driver de controle do RetroArch. Para usar: no RetroArch,
Menu rápido → Controles → Gerenciar arquivos de remapeamento → Carregar arquivo de remapeamento (ou salve em
`config/remaps/<nome do núcleo>/` com o nome do núcleo, do conteúdo ou da pasta). Zonas mortas e inversão não
fazem parte desse formato.

## Limitações

- O Nexus Play **não remapeia controles em nível de sistema**. Isso exigiria um driver de controle virtual
  (o ViGEmBus foi descontinuado em 2023) ou injeção nos jogos; ficou fora do escopo por estabilidade e
  segurança. Os perfis não mudam o controle dentro de outros jogos.
- Alternativas: **Steam Input** (adicione o jogo à Steam) ou **DS4Windows** (controles PlayStation).
- Via Bluetooth, recursos como gatilhos adaptativos e luz do DualSense não são acessíveis.
- **Vibração**: controles genéricos (DirectInput) e controles PlayStation por Bluetooth (sem o modo estendido) não
  vibram pelo Nexus Play, e o app diz o motivo. O XInput não informa se o controle tem motores. Um comando aceito
  pelo driver não prova que o motor girou: quem confirma é o usuário, sentindo a vibração.
- **Dispositivos duplicados**: o mesmo aparelho físico lido por dois drivers é ignorado pelo caminho do
  dispositivo. Programas que criam controles virtuais (DS4Windows, Steam Input) fazem aparecer, além do físico,
  um controle Xbox virtual: são dispositivos diferentes para o Windows.
- **Modo de teste**: o bloqueio vale só dentro do Nexus Play; outros programas continuam recebendo o controle.
- Controles sem layout padrão podem ser testados, mas não navegam nem usam perfis.
