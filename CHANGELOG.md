# Changelog

Todas as mudanças relevantes do Nexus Play. As versões seguem
[versionamento semântico](https://semver.org/lang/pt-BR/).

## [1.0.1] — 2026-12-06

### Corrigido
- Janelas em notebooks e telas pequenas: "Importar jogos", "Adicionar/Editar jogo", "Adicionar jogos do
  Flashpoint", "Importar lista", "Registros" e "Categorias" agora cabem na área útil da tela, ficam
  centralizadas e podem ser maximizadas. O conteúdo que não couber rola dentro da janela e os botões
  (Importar, Salvar, Cancelar, Fechar) ficam sempre visíveis.

## [1.0.0] — 2026-12-06

Primeira versão pública.

### Biblioteca e jogos
- Biblioteca única para jogos instalados, portáteis, HTML5/navegador, Flash (via Flashpoint),
  emuladores e jogos adicionados manualmente, com busca, filtros, ordenação, categorias e favoritos.
- Detecção e importação de jogos (pastas, Steam, Epic Games e GOG) e importação/exportação
  da lista.
- Tempo de jogo, sessões e estatísticas.
- Jogos e instâncias fixados no topo, com contorno na cor escolhida (amarelo por padrão).

### Integrações
- Flashpoint (busca, instalação de jogos e curations).
- Emuladores e players configuráveis.
- Página Minecraft com Minecraft Launcher (Java e Bedrock), CurseForge e Modrinth, separada da
  biblioteca principal. Apenas detecta e abre; nenhuma credencial é lida ou guardada.
- Controles (XInput/SDL) com perfis e navegação sem mouse.

### Aplicativo
- Temas, bandeja do sistema, iniciar com o Windows, atalhos de teclado.
- Backups automáticos, verificação de integridade e recuperação do banco.

### Distribuição
- Instalador para Windows 11 x64 (`NexusPlay-Setup-x64.exe`): escolha da pasta, atalhos no Menu
  Iniciar e na área de trabalho (opcional), registro em "Aplicativos instalados", atualização
  preservando os dados e desinstalação que só apaga os dados com confirmação explícita.
- Dados do usuário em `%LOCALAPPDATA%\Nexus Play`, separados por usuário do Windows e fora da pasta
  do programa. Instalações que já usavam `%APPDATA%\NexusPlay` continuam usando essa pasta.
