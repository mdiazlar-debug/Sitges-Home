"""Centralized branding and application identity for Sitges Home."""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class BrandingConfig:
    app_name: str = "Sitges Home"
    app_slug: str = "sitges-home"
    app_version: str = "0.1.0"
    app_license: str = "GPL-3.0-only"
    description: str = "Centro de control y asistente de escritorio para PC conectada a TV"
    backup_extension: str = ".sitgesbackup"
    drive_backup_folder: str = "SitgesHomeBackups/"
    keyring_service: str = "sitges-home"
    default_host: str = "127.0.0.1"
    default_port: int = 8765


BRANDING = BrandingConfig()

APP_NAME = BRANDING.app_name
APP_SLUG = BRANDING.app_slug
APP_VERSION = BRANDING.app_version
APP_LICENSE = BRANDING.app_license
BACKUP_EXTENSION = BRANDING.backup_extension
DRIVE_BACKUP_FOLDER = BRANDING.drive_backup_folder


def get_branding_dict() -> dict:
    return asdict(BRANDING)
