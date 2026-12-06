-- Texto normalizado (sem acentos, minúsculas) para busca, mantido pelo
-- repositório de jogos. Linhas existentes são preenchidas na inicialização.
ALTER TABLE games ADD COLUMN search_text TEXT NOT NULL DEFAULT '';

-- sort_title passa a ser a chave normalizada usada na ordenação por nome.
UPDATE games SET sort_title = lower(title) WHERE sort_title IS NULL;

CREATE INDEX idx_categories_order ON categories (sort_order, name);
