"""Objeto com os serviços compartilhados, entregue à interface."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial

from nexus_play import __version__
from nexus_play.controllers.profiles import ProfileRepository
from nexus_play.controllers.service import ControllerService
from nexus_play.core.flashpoint import FlashpointService
from nexus_play.core.importer import ImportService
from nexus_play.core.launcher import start_game
from nexus_play.core.library import LibraryService
from nexus_play.core.minecraft import MinecraftService
from nexus_play.core.sessions import SessionService
from nexus_play.core.settings import SettingsService
from nexus_play.data.assets import AssetStore
from nexus_play.data.database import Database
from nexus_play.data.repositories.folders import FolderRepository
from nexus_play.paths import AppPaths


@dataclass
class AppContext:
    paths: AppPaths
    db: Database
    settings: SettingsService
    assets: AssetStore
    library: LibraryService
    sessions: SessionService
    importer: ImportService
    flashpoint: FlashpointService
    profiles: ProfileRepository
    controllers: ControllerService
    minecraft: MinecraftService
    version: str = __version__

    @classmethod
    def create(cls, paths: AppPaths, db: Database) -> "AppContext":
        assets = AssetStore(paths)
        settings = SettingsService(db)
        library = LibraryService(db, assets)
        flashpoint = FlashpointService(settings, library)
        profiles = ProfileRepository(db)
        minecraft = MinecraftService(db, library, settings, paths.backups / "minecraft")
        sessions = SessionService(db, library, settings,
                                  launch_fn=partial(start_game, flashpoint=flashpoint.install,
                                                    platforms=library.platforms.get,
                                                    minecraft=minecraft.start))
        controllers = ControllerService(profiles, settings=settings)
        controllers.attach_sessions(sessions)
        return cls(
            paths=paths,
            db=db,
            settings=settings,
            assets=assets,
            library=library,
            sessions=sessions,
            importer=ImportService(library, FolderRepository(db)),
            flashpoint=flashpoint,
            profiles=profiles,
            controllers=controllers,
            minecraft=minecraft,
        )
