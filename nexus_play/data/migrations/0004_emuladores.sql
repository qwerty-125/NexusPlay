-- Emuladores e players (Etapa 6). Uma plataforma com programa configurado
-- abre os jogos do tipo "emulator": o arquivo do jogo (ROM, SWF, HTML...)
-- é passado ao programa pelo modelo de argumentos.
ALTER TABLE platforms ADD COLUMN extensions TEXT;   -- ".sfc .smc .zip"
ALTER TABLE platforms ADD COLUMN preset TEXT;       -- chave da predefinição usada
