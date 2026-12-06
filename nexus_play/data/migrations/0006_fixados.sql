-- Jogos e instâncias fixados no topo da biblioteca e da página Minecraft.
-- Só acrescenta uma coluna: nenhum dado existente é alterado.
--
-- pinned_order: NULL = não fixado; número = ordem em que foi fixado (os
-- fixados primeiro aparecem antes). Vale para qualquer jogo da tabela games
-- (convencionais, portáteis, Flashpoint, emuladores e Minecraft), pelo id.
ALTER TABLE games ADD COLUMN pinned_order INTEGER;
CREATE INDEX idx_games_pinned ON games (pinned_order) WHERE pinned_order IS NOT NULL;
