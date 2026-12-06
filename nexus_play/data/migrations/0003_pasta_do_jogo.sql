-- Pasta de instalação do jogo (lojas e importação). Usada para medir o
-- tempo de jogos abertos por links de loja: qualquer programa aberto a
-- partir desta pasta conta como o jogo em execução.
ALTER TABLE games ADD COLUMN install_dir TEXT;

CREATE INDEX idx_games_source ON games (source, external_id);
