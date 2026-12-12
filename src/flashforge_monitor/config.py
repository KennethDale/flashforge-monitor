"""Configuration, read from environment variables (all prefixed ``FFM_``)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """The configuration is missing something or contradicts itself."""


def _flag(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(slots=True)
class Config:
    printer_host: str
    printer_name: str = "Adventurer 5M"
    printer_serial: str = ""
    printer_check_code: str = ""
    tcp_port: int = 8899
    api_port: int = 8898
    camera_port: int = 8080
    data_dir: Path = field(default_factory=lambda: Path("/data"))
    public_url: str = ""
    auth: str = "oidc"  # "oidc" or "none"
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_group: str = ""
    oidc_scopes: str = "openid profile email groups"
    secret_key: str = ""
    read_only: bool = False
    poll_active: float = 2.0
    poll_idle: float = 5.0
    vapid_subject: str = "mailto:admin@example.com"

    @property
    def can_control(self) -> bool:
        """Control needs the printer's serial number and CheckCode, and read-only off."""
        return not self.read_only and bool(self.printer_check_code)

    def validate(self) -> None:
        if not self.printer_host:
            raise ConfigError("FFM_PRINTER_HOST is required (the printer's IP address).")
        if self.auth not in {"oidc", "none"}:
            raise ConfigError("FFM_AUTH must be 'oidc' or 'none'.")
        if self.auth == "oidc":
            missing = [
                name
                for name, value in (
                    ("FFM_PUBLIC_URL", self.public_url),
                    ("FFM_OIDC_ISSUER", self.oidc_issuer),
                    ("FFM_OIDC_CLIENT_ID", self.oidc_client_id),
                    ("FFM_OIDC_CLIENT_SECRET", self.oidc_client_secret),
                )
                if not value
            ]
            if missing:
                raise ConfigError(
                    "OIDC login needs " + ", ".join(missing) + ". Set FFM_AUTH=none only on a trusted network."
                )
            if not self.oidc_group and not self.read_only:
                raise ConfigError(
                    "Set FFM_OIDC_GROUP so only members of one group can control the printer "
                    "(or set FFM_READ_ONLY=true)."
                )

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        e = dict(os.environ if env is None else env)

        def get(name: str, default: str = "") -> str:
            return e.get(f"FFM_{name}", default).strip()

        cfg = cls(
            printer_host=get("PRINTER_HOST"),
            printer_name=get("PRINTER_NAME", "Adventurer 5M"),
            printer_serial=get("PRINTER_SERIAL"),
            printer_check_code=get("PRINTER_CHECK_CODE"),
            tcp_port=int(get("TCP_PORT", "8899")),
            api_port=int(get("API_PORT", "8898")),
            camera_port=int(get("CAMERA_PORT", "8080")),
            data_dir=Path(get("DATA_DIR", "/data")),
            public_url=get("PUBLIC_URL").rstrip("/"),
            auth=get("AUTH", "oidc").lower(),
            oidc_issuer=get("OIDC_ISSUER").rstrip("/"),
            oidc_client_id=get("OIDC_CLIENT_ID"),
            oidc_client_secret=get("OIDC_CLIENT_SECRET"),
            oidc_group=get("OIDC_GROUP"),
            oidc_scopes=get("OIDC_SCOPES", "openid profile email groups"),
            secret_key=get("SECRET_KEY"),
            read_only=_flag(e.get("FFM_READ_ONLY")),
            poll_active=float(get("POLL_ACTIVE", "2")),
            poll_idle=float(get("POLL_IDLE", "5")),
            vapid_subject=get("VAPID_SUBJECT", "mailto:admin@example.com"),
        )
        cfg.validate()
        return cfg
