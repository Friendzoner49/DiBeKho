"""Workspace folder layout and the tiny per-machine config file.

Everything the app stores lives inside one visible workspace folder
(default Documents/DiBeKho). Outside it there is only config.json.
"""

import json
import os
import platform
import socket
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from dibekho import APP_NAME

DELIVERIES = "phieu-giao-hang"
INPUT = "input"
PROCESSED = "da-xu-ly"
OUTPUT = "output"
BACKUPS = "sao-luu"
DATA = "data"
ORIGINALS = "phieu-goc"
DB_FILE = "kho.sqlite"


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def deliveries(self) -> Path:
        return self.root / DELIVERIES

    @property
    def deliveries_done(self) -> Path:
        """Delivery notes that are fully recorded are moved here, so the user sees what is left to do."""
        return self.root / DELIVERIES / PROCESSED

    @property
    def input(self) -> Path:
        return self.root / INPUT

    @property
    def processed(self) -> Path:
        return self.root / INPUT / PROCESSED

    @property
    def output(self) -> Path:
        return self.root / OUTPUT

    @property
    def backups(self) -> Path:
        return self.root / BACKUPS

    @property
    def data(self) -> Path:
        return self.root / DATA

    @property
    def originals(self) -> Path:
        return self.root / DATA / ORIGINALS

    @property
    def db_path(self) -> Path:
        return self.root / DATA / DB_FILE

    def ensure(self) -> None:
        for folder in (self.deliveries, self.deliveries_done, self.processed, self.output, self.backups,
                       self.originals):
            folder.mkdir(parents=True, exist_ok=True)

    def cloud_sync_warning(self) -> str | None:
        """Name of a cloud-sync service if the workspace sits inside its folder."""
        text = str(self.root).lower()
        for marker, name in (
            ("onedrive", "OneDrive"),
            ("icloud", "iCloud"),
            ("mobile documents", "iCloud"),
            ("google drive", "Google Drive"),
            ("googledrive", "Google Drive"),
            ("dropbox", "Dropbox"),
        ):
            if marker in text:
                return name
        return None


def workspace_missing(ws: Workspace, configured: bool) -> bool:
    """The app was set up with this workspace but its database is not there (USB stick or network drive not
    plugged in, folder renamed): creating an empty one would show zero stock as if the data were lost."""
    return configured and not ws.db_path.exists()


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_NAME


def default_workspace() -> Path:
    return Path.home() / "Documents" / APP_NAME


@dataclass
class Config:
    workspace: str
    language: str = "vi"
    device_id: str = ""
    device_name: str = ""
    ui_scale: float = 1.2  # size of text, cells and buttons (1.2 = 120%, easier to read on a laptop)
    last_cleanup: str = ""  # ISO date of the last two-week maintenance (core.backup.run_maintenance)
    currency: str = "vnd"  # what the screens show money in: "vnd" | "cny" (the ₫ / ¥ switch, core/fx.Display)
    # the import prices (core/costs): the currency they are seen in, and the one the last receipt was typed in
    cost_view: str = "VND"
    cost_currency: str = "VND"
    pinned_columns: str = ""  # Tồn kho: the columns kept in view when scrolling sideways ("code,name,zh")
    pinned_count: str = ""  # the same on Kiểm kê
    # Cloud (Supabase). URL and publishable key are public by design; the refresh token grants the same
    # access as the data already on this disk. The password itself is never stored.
    cloud_url: str = ""
    cloud_key: str = ""
    cloud_user: str = ""
    cloud_refresh_token: str = ""
    send_logs: bool = True  # send the anonymized activity log to the cloud for maychinh (core/cloud/logs.py)
    cloud_role: str = ""  # the account's role, kept so the app opens offline: desktop (owner) | editor (staff)
    check_updates: bool = True  # look for a newer version when the app opens (core/update.py), per machine

    @staticmethod
    def path() -> Path:
        return config_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config | None":
        try:
            data = json.loads(cls.path().read_text(encoding="utf-8"))
            cfg = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
            # Keys this version does not know (saved by a newer one) are kept and written back on save:
            # an old build once erased the cloud settings by rewriting config.json without them.
            cfg._extras = {k: v for k, v in data.items() if k not in cls.__dataclass_fields__}
            return cfg
        except (OSError, ValueError, TypeError):
            return None

    @classmethod
    def create(cls, workspace: Path) -> "Config":
        return cls(
            workspace=str(workspace),
            device_id=uuid.uuid4().hex[:12],
            device_name=(socket.gethostname() or platform.node() or "may").split(".")[0],
        )

    def save(self) -> None:
        data = {**getattr(self, "_extras", {}),
                **{k: v for k, v in self.__dict__.items() if not k.startswith("_")}}
        self.path().parent.mkdir(parents=True, exist_ok=True)
        self.path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def remove(cls) -> None:
        try:
            cls.path().unlink()
            cls.path().parent.rmdir()
        except OSError:
            pass
