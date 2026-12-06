-- Nexus Play — esquema inicial
-- Datas em UTC ISO-8601. Imagens são caminhos relativos à pasta assets\, nunca BLOBs.

CREATE TABLE platforms (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind          TEXT NOT NULL CHECK (kind IN ('native', 'browser', 'flash', 'emulator', 'flashpoint', 'store', 'other')),
    executable    TEXT,
    args_template TEXT,
    working_dir   TEXT,
    icon_path     TEXT,
    is_builtin    INTEGER NOT NULL DEFAULT 0,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE games (
    id               INTEGER PRIMARY KEY,
    title            TEXT NOT NULL CHECK (length(trim(title)) > 0),
    sort_title       TEXT,
    description      TEXT,
    developer        TEXT,
    publisher        TEXT,
    release_date     TEXT,
    platform_id      INTEGER REFERENCES platforms(id) ON DELETE SET NULL,
    launch_type      TEXT NOT NULL CHECK (launch_type IN ('executable', 'url', 'file', 'emulator', 'flashpoint', 'protocol')),
    launch_target    TEXT NOT NULL,
    launch_args      TEXT,
    working_dir      TEXT,
    run_as_admin     INTEGER NOT NULL DEFAULT 0,
    monitor_process  TEXT,
    cover_path       TEXT,
    background_path  TEXT,
    icon_path        TEXT,
    source           TEXT NOT NULL DEFAULT 'manual',
    external_id      TEXT,
    install_status   TEXT NOT NULL DEFAULT 'unknown' CHECK (install_status IN ('installed', 'missing', 'not_installed', 'unknown')),
    is_favorite      INTEGER NOT NULL DEFAULT 0,
    is_hidden        INTEGER NOT NULL DEFAULT 0,
    rating           INTEGER CHECK (rating IS NULL OR rating BETWEEN 0 AND 5),
    notes            TEXT,
    playtime_seconds INTEGER NOT NULL DEFAULT 0,
    play_count       INTEGER NOT NULL DEFAULT 0,
    last_played_at   TEXT,
    added_at         TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    path_checked_at  TEXT,
    UNIQUE (source, external_id)
);
CREATE INDEX idx_games_title       ON games (sort_title COLLATE NOCASE);
CREATE INDEX idx_games_last_played ON games (last_played_at);
CREATE INDEX idx_games_playtime    ON games (playtime_seconds);
CREATE INDEX idx_games_platform    ON games (platform_id);
CREATE INDEX idx_games_favorite    ON games (is_favorite);

CREATE TABLE genres (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE game_genres (
    game_id  INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    genre_id INTEGER NOT NULL REFERENCES genres(id) ON DELETE CASCADE,
    PRIMARY KEY (game_id, genre_id)
);

CREATE TABLE categories (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color      TEXT,
    icon       TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE game_categories (
    game_id     INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    PRIMARY KEY (game_id, category_id)
);

CREATE TABLE play_sessions (
    id               INTEGER PRIMARY KEY,
    game_id          INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    started_at       TEXT NOT NULL,
    ended_at         TEXT,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    exit_code        INTEGER,
    ended_reason     TEXT CHECK (ended_reason IS NULL OR ended_reason IN ('normal', 'crash', 'app_closed', 'recovered', 'too_short'))
);
CREATE INDEX idx_sessions_game    ON play_sessions (game_id, started_at);
CREATE INDEX idx_sessions_started ON play_sessions (started_at);

CREATE TABLE launch_errors (
    id          INTEGER PRIMARY KEY,
    game_id     INTEGER REFERENCES games(id) ON DELETE CASCADE,
    occurred_at TEXT NOT NULL,
    message     TEXT NOT NULL
);

CREATE TABLE watched_folders (
    id           INTEGER PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    recursive    INTEGER NOT NULL DEFAULT 1,
    auto_scan    INTEGER NOT NULL DEFAULT 0,
    last_scan_at TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE scan_ignore (
    id         INTEGER PRIMARY KEY,
    path       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL
);

CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE controller_profiles (
    id                INTEGER PRIMARY KEY,
    name              TEXT NOT NULL UNIQUE COLLATE NOCASE,
    controller_type   TEXT NOT NULL DEFAULT 'any' CHECK (controller_type IN ('xbox', 'playstation', 'switch', 'generic', 'any')),
    deadzone_left     REAL NOT NULL DEFAULT 0.15 CHECK (deadzone_left BETWEEN 0 AND 0.9),
    deadzone_right    REAL NOT NULL DEFAULT 0.15 CHECK (deadzone_right BETWEEN 0 AND 0.9),
    trigger_threshold REAL NOT NULL DEFAULT 0.10 CHECK (trigger_threshold BETWEEN 0 AND 0.9),
    invert_y          INTEGER NOT NULL DEFAULT 0,
    vibration         INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE controller_mappings (
    profile_id    INTEGER NOT NULL REFERENCES controller_profiles(id) ON DELETE CASCADE,
    source_input  TEXT NOT NULL,
    target_action TEXT NOT NULL,
    PRIMARY KEY (profile_id, source_input)
);

CREATE TABLE game_controller_profiles (
    game_id    INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    profile_id INTEGER NOT NULL REFERENCES controller_profiles(id) ON DELETE CASCADE
);

CREATE TABLE known_controllers (
    guid               TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    controller_type    TEXT NOT NULL,
    last_seen_at       TEXT NOT NULL,
    default_profile_id INTEGER REFERENCES controller_profiles(id) ON DELETE SET NULL
);

CREATE TABLE flashpoint_installs (
    id           INTEGER PRIMARY KEY,
    root_path    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    version      TEXT,
    db_mtime     REAL,
    last_sync_at TEXT,
    created_at   TEXT NOT NULL
);

-- Plataformas básicas sempre disponíveis (não são jogos nem dados fictícios).
INSERT INTO platforms (name, kind, is_builtin, created_at, updated_at) VALUES
    ('Windows',   'native',  1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Navegador', 'browser', 1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));
