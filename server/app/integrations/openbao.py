"""OpenBao (Vault-compatible) integration for BMC credential storage."""

import logging

import hvac

from app.config import settings

logger = logging.getLogger(__name__)


class OpenBaoClient:
    """Client for storing and retrieving BMC credentials in OpenBao."""

    def __init__(self) -> None:
        self.client = hvac.Client(url=settings.openbao_url)
        self._authenticate()

    def _authenticate(self) -> None:
        """Authenticate using a direct token or AppRole."""
        if settings.openbao_token:
            self.client.token = settings.openbao_token
            logger.info("Authenticated to OpenBao via direct token")
        elif settings.openbao_role_id and settings.openbao_secret_id:
            self.client.auth.approle.login(
                role_id=settings.openbao_role_id,
                secret_id=settings.openbao_secret_id,
            )
            logger.info("Authenticated to OpenBao via AppRole")

    def _secret_path(self, device_name: str, location: str = "") -> str:
        """Build the KV path {location}/{device_name}."""
        prefix = location or (device_name.split("-")[0] if "-" in device_name else "default")
        return f"{prefix}/{device_name}"

    def secret_exists(self, device_name: str, location: str = "") -> bool:
        """Check if BMC credentials already exist on this server's secret."""
        data = self.read_credentials(device_name, location=location)
        return bool(data and "bmc_password" in data)

    def store_credentials(
        self,
        device_name: str,
        password: str,
        username: str = "ADMIN",
        location: str = "",
    ) -> None:
        """Store BMC credentials under {location}/{device_name} without clobbering other server keys."""
        path = self._secret_path(device_name, location=location)
        if self.secret_exists(device_name, location=location):
            logger.info("BMC credentials for %s already exist at %s, skipping", device_name, path)
            return

        bmc_fields = {
            "bmc_username": username,
            "bmc_password": password,
        }
        try:
            self.client.secrets.kv.v2.patch(
                path=path,
                secret=bmc_fields,
                mount_point=settings.openbao_mount_point,
            )
        except hvac.exceptions.InvalidPath:
            self.client.secrets.kv.v2.create_or_update_secret(
                path=path,
                secret=bmc_fields,
                mount_point=settings.openbao_mount_point,
            )
        logger.info("Stored BMC credentials for %s at %s", device_name, path)

    def read_credentials(self, device_name: str, location: str = "") -> dict | None:
        """Read secret data for a device."""
        try:
            result = self.client.secrets.kv.v2.read_secret_version(
                path=self._secret_path(device_name, location=location),
                mount_point=settings.openbao_mount_point,
            )
            return result["data"]["data"]
        except hvac.exceptions.InvalidPath:
            return None

