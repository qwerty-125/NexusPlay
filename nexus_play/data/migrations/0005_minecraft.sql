-- Integração com Minecraft (Launcher oficial, Bedrock, CurseForge e Modrinth).
-- Só acrescenta: nenhuma tabela ou registro existente é alterado.
--
-- Cache do que foi encontrado em cada plataforma. Cada instância vira um jogo
-- comum da tabela games (source = minecraft_java | minecraft_bedrock |
-- curseforge | modrinth, external_id = id na plataforma). Aqui ficam as
-- informações que a biblioteca não tem (versão, loader) e o vínculo com o jogo.
CREATE TABLE minecraft_instances (
    source          TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    name            TEXT NOT NULL,
    game_version    TEXT,
    loader          TEXT,
    loader_version  TEXT,
    path            TEXT,
    version_id      TEXT,                  -- Java: versão usada pelo launcher
    problem         TEXT,                  -- motivo de não poder iniciar (NULL = disponível)
    available       INTEGER NOT NULL DEFAULT 1,
    game_id         INTEGER,               -- jogo na biblioteca (NULL = não está na biblioteca)
    removed_by_user INTEGER NOT NULL DEFAULT 0,
    icon_ref        TEXT,                  -- imagem de origem já importada
    icon_rel        TEXT,                  -- imagem copiada para a biblioteca
    first_seen_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL,
    PRIMARY KEY (source, external_id)
);
CREATE INDEX idx_minecraft_game ON minecraft_instances (game_id);

-- Jogo removido da biblioteca pelo usuário: não é adicionado de novo sozinho.
CREATE TRIGGER trg_minecraft_game_deleted AFTER DELETE ON games
BEGIN
    UPDATE minecraft_instances SET game_id = NULL, removed_by_user = 1 WHERE game_id = OLD.id;
END;
