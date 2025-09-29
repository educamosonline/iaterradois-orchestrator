import secrets
import string
import hashlib
import base64
from typing import Dict, Optional, Any
from cryptography.fernet import Fernet
from pathlib import Path
import json

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class SecretsService:
    """Service for generating and managing secrets"""

    def __init__(self):
        self.secrets_file = settings.base_path / "secrets" / "secrets.enc"
        self.key_file = settings.base_path / "secrets" / "master.key"

        # Ensure secrets directory exists
        self.secrets_file.parent.mkdir(parents=True, exist_ok=True)

        # Initialize encryption
        self._init_encryption()

    def _init_encryption(self):
        """Initialize encryption key"""
        if self.key_file.exists():
            with open(self.key_file, "rb") as f:
                self.encryption_key = f.read()
        else:
            # Generate new encryption key
            self.encryption_key = Fernet.generate_key()
            with open(self.key_file, "wb") as f:
                f.write(self.encryption_key)
            # Set secure permissions
            self.key_file.chmod(0o600)

        self.cipher = Fernet(self.encryption_key)

    def generate_jwt_secret(self, length: int = None) -> str:
        """Generate JWT secret"""
        length = length or settings.default_jwt_secret_length
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        secret = ''.join(secrets.choice(alphabet) for _ in range(length))
        logger.info("Generated new JWT secret")
        return secret

    def generate_api_key(self, prefix: str = "terra", length: int = 32) -> str:
        """Generate API key with prefix"""
        alphabet = string.ascii_lowercase + string.digits
        key = ''.join(secrets.choice(alphabet) for _ in range(length))
        api_key = f"{prefix}_{key}"
        logger.info(f"Generated new API key with prefix: {prefix}")
        return api_key

    def generate_database_password(self, length: int = 24) -> str:
        """Generate database password"""
        # Use safe characters for database passwords
        alphabet = string.ascii_letters + string.digits + "-_"
        password = ''.join(secrets.choice(alphabet) for _ in range(length))
        logger.info("Generated new database password")
        return password

    def generate_random_string(self, length: int = 16, use_symbols: bool = False) -> str:
        """Generate random string"""
        alphabet = string.ascii_letters + string.digits
        if use_symbols:
            alphabet += "!@#$%^&*"

        return ''.join(secrets.choice(alphabet) for _ in range(length))

    def hash_password(self, password: str, salt: Optional[str] = None) -> Dict[str, str]:
        """Hash password with salt"""
        if not salt:
            salt = secrets.token_hex(16)

        # Use PBKDF2 with SHA256
        key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
        hashed = base64.b64encode(key).decode()

        return {
            "hash": hashed,
            "salt": salt,
            "algorithm": "pbkdf2_sha256",
            "iterations": 100000,
        }

    def verify_password(self, password: str, hash_data: Dict[str, str]) -> bool:
        """Verify password against hash"""
        try:
            salt = hash_data["salt"]
            stored_hash = hash_data["hash"]
            iterations = hash_data.get("iterations", 100000)

            key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), iterations)
            computed_hash = base64.b64encode(key).decode()

            return secrets.compare_digest(stored_hash, computed_hash)
        except Exception as e:
            logger.error(f"Password verification failed: {e}")
            return False

    def store_secret(self, key: str, value: str, metadata: Optional[Dict] = None) -> bool:
        """Store encrypted secret"""
        try:
            # Load existing secrets
            secrets_data = self._load_secrets()

            # Add new secret
            secrets_data[key] = {
                "value": value,
                "metadata": metadata or {},
                "created_at": self._get_timestamp(),
            }

            # Save encrypted
            return self._save_secrets(secrets_data)

        except Exception as e:
            logger.error(f"Failed to store secret {key}: {e}")
            return False

    def get_secret(self, key: str) -> Optional[str]:
        """Retrieve decrypted secret"""
        try:
            secrets_data = self._load_secrets()
            secret_info = secrets_data.get(key)
            return secret_info["value"] if secret_info else None

        except Exception as e:
            logger.error(f"Failed to retrieve secret {key}: {e}")
            return None

    def delete_secret(self, key: str) -> bool:
        """Delete secret"""
        try:
            secrets_data = self._load_secrets()
            if key in secrets_data:
                del secrets_data[key]
                return self._save_secrets(secrets_data)
            return True

        except Exception as e:
            logger.error(f"Failed to delete secret {key}: {e}")
            return False

    def list_secrets(self) -> Dict[str, Dict]:
        """List all secrets (without values)"""
        try:
            secrets_data = self._load_secrets()
            return {
                key: {
                    "metadata": info.get("metadata", {}),
                    "created_at": info.get("created_at"),
                }
                for key, info in secrets_data.items()
            }
        except Exception as e:
            logger.error(f"Failed to list secrets: {e}")
            return {}

    def rotate_secret(self, key: str, generator_func=None, **generator_kwargs) -> Optional[str]:
        """Rotate a secret"""
        try:
            # Generate new secret
            if generator_func:
                new_value = generator_func(**generator_kwargs)
            else:
                new_value = self.generate_random_string()

            # Store old value as backup
            old_value = self.get_secret(key)
            if old_value:
                backup_key = f"{key}_backup_{self._get_timestamp()}"
                self.store_secret(backup_key, old_value, {"backup_of": key})

            # Store new value
            metadata = {"rotated_at": self._get_timestamp()}
            if self.store_secret(key, new_value, metadata):
                logger.info(f"Rotated secret: {key}")
                return new_value

            return None

        except Exception as e:
            logger.error(f"Failed to rotate secret {key}: {e}")
            return None

    def generate_service_secrets(self, service: str, host: str) -> Dict[str, str]:
        """Generate all secrets needed for a service"""
        secrets_map = {}

        # Common secrets
        secrets_map["JWT_SECRET"] = self.generate_jwt_secret()

        # Service-specific secrets
        if service == "bff":
            secrets_map.update({
                "API_KEY": self.generate_api_key("bff"),
                "SESSION_SECRET": self.generate_random_string(32),
            })

        elif service == "agent":
            secrets_map.update({
                "PORTKEY_API_KEY": self.generate_api_key("portkey"),
                "AGENT_SECRET": self.generate_random_string(24),
            })

        elif service == "voice":
            secrets_map.update({
                "VAPI_SECRET": self.generate_random_string(32),
                "WEBHOOK_SECRET": self.generate_random_string(24),
            })

        elif service == "frontend":
            secrets_map.update({
                "APP_SECRET": self.generate_random_string(24),
            })

        # Store secrets
        for key, value in secrets_map.items():
            secret_key = f"{host}_{key}"
            self.store_secret(secret_key, value, {
                "service": service,
                "host": host,
                "type": "auto_generated",
            })

        logger.info(f"Generated {len(secrets_map)} secrets for {service} on {host}")
        return secrets_map

    def get_service_secrets(self, service: str, host: str) -> Dict[str, str]:
        """Get all secrets for a service"""
        secrets_data = self._load_secrets()
        service_secrets = {}

        for key, info in secrets_data.items():
            metadata = info.get("metadata", {})
            if (metadata.get("service") == service and
                metadata.get("host") == host):
                # Extract the secret name from the key
                secret_name = key.replace(f"{host}_", "")
                service_secrets[secret_name] = info["value"]

        return service_secrets

    def rotate_service_secrets(self, service: str, host: str, secret_names: Optional[list] = None) -> Dict[str, str]:
        """Rotate secrets for a service"""
        current_secrets = self.get_service_secrets(service, host)
        rotated = {}

        secrets_to_rotate = secret_names or list(current_secrets.keys())

        for secret_name in secrets_to_rotate:
            if secret_name in current_secrets:
                secret_key = f"{host}_{secret_name}"

                # Choose appropriate generator
                if secret_name == "JWT_SECRET":
                    new_value = self.generate_jwt_secret()
                elif "API_KEY" in secret_name:
                    new_value = self.generate_api_key()
                else:
                    new_value = self.generate_random_string(32)

                # Rotate
                if self.store_secret(secret_key, new_value, {
                    "service": service,
                    "host": host,
                    "type": "rotated",
                    "rotated_at": self._get_timestamp(),
                }):
                    rotated[secret_name] = new_value

        logger.info(f"Rotated {len(rotated)} secrets for {service} on {host}")
        return rotated

    def _load_secrets(self) -> Dict:
        """Load and decrypt secrets from file"""
        if not self.secrets_file.exists():
            return {}

        try:
            with open(self.secrets_file, "rb") as f:
                encrypted_data = f.read()

            if not encrypted_data:
                return {}

            decrypted_data = self.cipher.decrypt(encrypted_data)
            return json.loads(decrypted_data.decode())

        except Exception as e:
            logger.error(f"Failed to load secrets: {e}")
            return {}

    def _save_secrets(self, secrets_data: Dict) -> bool:
        """Encrypt and save secrets to file"""
        try:
            json_data = json.dumps(secrets_data, indent=2).encode()
            encrypted_data = self.cipher.encrypt(json_data)

            with open(self.secrets_file, "wb") as f:
                f.write(encrypted_data)

            # Set secure permissions
            self.secrets_file.chmod(0o600)
            return True

        except Exception as e:
            logger.error(f"Failed to save secrets: {e}")
            return False

    def _get_timestamp(self) -> str:
        """Get current timestamp as string"""
        from datetime import datetime
        return datetime.utcnow().isoformat()

    def backup_secrets(self, backup_path: Optional[Path] = None) -> bool:
        """Create backup of secrets"""
        if not backup_path:
            timestamp = self._get_timestamp().replace(":", "-")
            backup_path = settings.base_path / "backups" / f"secrets_{timestamp}.enc"

        backup_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            if self.secrets_file.exists():
                import shutil
                shutil.copy2(self.secrets_file, backup_path)
                logger.info(f"Created secrets backup: {backup_path}")
                return True
            return False

        except Exception as e:
            logger.error(f"Failed to backup secrets: {e}")
            return False