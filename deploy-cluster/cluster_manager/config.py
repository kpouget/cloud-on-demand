"""
Configuration management for OpenShift cluster deployment.

This module handles all configuration variables, paths, and validation
that were previously managed by config.mk and utils/config.mk.
"""

import os
import getpass
import yaml
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any
from dataclasses import dataclass, field


@dataclass
class ClusterConfig:
    """
    Manages cluster configuration settings and paths.

    Replaces the configuration variables from config.mk and utils/config.mk.
    """

    # Core cluster settings (no hardcoded defaults)
    cluster_name: Optional[str] = None
    cluster_path: Optional[Path] = None
    ocp_version: Optional[str] = None

    # IBM-specific settings (no hardcoded defaults)
    ibm_region: Optional[str] = None
    control_plane_machine_type: Optional[str] = None
    compute_plane_machine_type: Optional[str] = None

    # Base paths
    base_dir: Path = field(default_factory=lambda: Path.cwd())
    utils_dir: Optional[Path] = None

    # Configuration files
    base_install_config: Optional[Path] = None

    # Tools (no hardcoded defaults)
    diff_tool: Optional[str] = None
    metadata_json_dest: Optional[Path] = None

    # URLs and paths (no hardcoded defaults)
    openshift_installer_url_template: Optional[str] = None

    # Configuration storage
    _config_data: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        """Initialize configuration by loading YAML files sequentially."""
        self._load_configurations()
        self._apply_config_values()
        self._setup_default_values()
        self._setup_paths()
        self._validate_configuration()

    def _load_configurations(self):
        """Load configuration files sequentially, each overriding the previous."""
        configs_dir = self.base_dir / "configs"

        # Start with empty config
        config = {}

        # 1. Load OpenShift config as base
        openshift_config_path = configs_dir / "openshift-config.yaml"
        if openshift_config_path.exists():
            with open(openshift_config_path, 'r') as f:
                openshift_data = yaml.safe_load(f) or {}
                config.update(openshift_data)

        # 2. Load IBM config, override OpenShift config
        ibm_config_path = configs_dir / "ibm-config.yaml"
        if ibm_config_path.exists():
            with open(ibm_config_path, 'r') as f:
                ibm_data = yaml.safe_load(f) or {}
                self._deep_update(config, ibm_data)

        # 3. Load user config, override everything
        user_config_path = configs_dir / "user-config.yaml"
        if user_config_path.exists():
            with open(user_config_path, 'r') as f:
                user_data = yaml.safe_load(f) or {}
                self._deep_update(config, user_data)

        # Store the merged configuration
        self._config_data = config

    def _deep_update(self, base_dict: Dict, update_dict: Dict) -> Dict:
        """Deep update a dictionary with another dictionary."""
        for key, value in update_dict.items():
            if isinstance(value, dict) and key in base_dict and isinstance(base_dict[key], dict):
                self._deep_update(base_dict[key], value)
            else:
                base_dict[key] = value
        return base_dict

    def _apply_config_values(self):
        """Apply loaded configuration values to dataclass fields."""
        # Apply values from merged config to object fields
        installer = self._config_data.get('installer')
        if installer:
            if not self.ocp_version and installer.get('default_version'):
                self.ocp_version = installer['default_version']
            if not self.openshift_installer_url_template and installer.get('url_template'):
                self.openshift_installer_url_template = installer['url_template']

        platform = self._config_data.get('platform')
        if platform:
            if not self.control_plane_machine_type and platform.get('default_control_plane_type'):
                self.control_plane_machine_type = platform['default_control_plane_type']
            if not self.compute_plane_machine_type and platform.get('default_compute_type'):
                self.compute_plane_machine_type = platform['default_compute_type']

            # Check for IBM-specific platform settings
            ibm = platform.get('ibm')
            if ibm:
                if not self.ibm_region and ibm.get('default_region'):
                    self.ibm_region = ibm['default_region']
                if ibm.get('control_plane_machine_type'):
                    self.control_plane_machine_type = ibm['control_plane_machine_type']
                if ibm.get('compute_plane_machine_type'):
                    self.compute_plane_machine_type = ibm['compute_plane_machine_type']

        tools = self._config_data.get('tools')
        if tools:
            if not self.diff_tool and tools.get('diff_tool'):
                self.diff_tool = tools['diff_tool']
            if not self.metadata_json_dest and tools.get('metadata_json_dest'):
                self.metadata_json_dest = Path(tools['metadata_json_dest'])

    def get_pull_secret(self) -> str:
        """Load pull secret from file specified in user config."""
        files = self._config_data.get('files', {})
        pull_secret_file = files.get('pull_secret_file')

        if not pull_secret_file:
            raise ValueError("pull_secret_file not specified in user configuration")

        secret_path = self.base_dir / pull_secret_file
        if not secret_path.exists():
            raise FileNotFoundError(f"Pull secret file not found: {secret_path}")

        with open(secret_path, 'r') as f:
            return f.read().strip()

    def get_ssh_key(self) -> str:
        """Load SSH key from file specified in user config."""
        files = self._config_data.get('files', {})
        ssh_key_file = files.get('ssh_key_file')

        if not ssh_key_file:
            raise ValueError("ssh_key_file not specified in user configuration")

        ssh_key_path = self.base_dir / ssh_key_file
        if not ssh_key_path.exists():
            raise FileNotFoundError(f"SSH key file not found: {ssh_key_path}")

        with open(ssh_key_path, 'r') as f:
            return f.read().strip()

    def _setup_default_values(self):
        """Set up default values for optional fields after YAML loading."""
        if self.cluster_name is None:
            today = datetime.now().strftime('%Y%m%d')
            user = getpass.getuser()
            self.cluster_name = f"{user}-{today}"

        if self.utils_dir is None:
            self.utils_dir = self.base_dir / "utils"

    def _setup_paths(self):
        """Set up all derived paths."""
        if self.cluster_path is None:
            self.cluster_path = self.base_dir / "clusters" / self.cluster_name

        if self.base_install_config is None:
            self.base_install_config = self.utils_dir / "install-config.yaml"

    def _validate_configuration(self):
        """Validate the configuration settings."""
        if not self.cluster_name:
            raise ValueError("cluster_name cannot be empty")

        if not self.ocp_version:
            raise ValueError("ocp_version cannot be empty")

        # Validate IBM region format (basic validation)
        if not self.ibm_region or len(self.ibm_region) < 3:
            raise ValueError(f"Invalid IBM region: {self.ibm_region}")

    @property
    def install_config_path(self) -> Path:
        """Path to the cluster-specific install-config.yaml."""
        return self.cluster_path / "install-config.yaml"

    @property
    def openshift_installer_path(self) -> Path:
        """Path to the OpenShift installer binary."""
        return self.utils_dir / "installers" / self.ocp_version / "openshift-install"

    @property
    def openshift_installer_url(self) -> str:
        """URL to download the OpenShift installer."""
        return self.openshift_installer_url_template.format(version=self.ocp_version)

    @property
    def cluster_kubeconfig_path(self) -> Path:
        """Path to the cluster's kubeconfig file."""
        return self.cluster_path / "auth" / "kubeconfig"

    @property
    def cluster_metadata_path(self) -> Path:
        """Path to the cluster's metadata.json file."""
        return self.cluster_path / "metadata.json"

    @property
    def install_log_path(self) -> Path:
        """Path to the installation log."""
        return self.cluster_path / "install.log"

    @property
    def uninstall_log_path(self) -> Path:
        """Path to the uninstallation log."""
        return self.cluster_path / "uninstall.log"

    @property
    def renamed_install_log_path(self) -> Path:
        """Path to the renamed installation log during uninstall."""
        return self.cluster_path / "_install.log"

    @property
    def credentials_requests_dir(self) -> Path:
        """Path to the credentials requests directory (IBM-specific)."""
        return self.cluster_path / "credreqs"

    def is_cluster_installed(self) -> bool:
        """Check if the cluster is already installed."""
        return self.install_log_path.exists()

    def is_cluster_uninstalled(self) -> bool:
        """Check if the cluster has been uninstalled."""
        return self.uninstall_log_path.exists()

    def has_kubeconfig(self) -> bool:
        """Check if the cluster has a kubeconfig file."""
        return self.cluster_kubeconfig_path.exists()

    def has_installer(self) -> bool:
        """Check if the OpenShift installer is available."""
        return self.openshift_installer_path.exists() and self.openshift_installer_path.is_file()

    def ensure_cluster_directory(self) -> None:
        """Ensure the cluster directory exists."""
        self.cluster_path.mkdir(parents=True, exist_ok=True)

    def get_environment_variables(self) -> Dict[str, str]:
        """Get environment variables that should be set for operations."""
        env_vars = {
            "CLUSTER_NAME": self.cluster_name,
            "CLUSTER_PATH": str(self.cluster_path),
            "OCP_VERSION": self.ocp_version,
            "OPENSHIFT_INSTALLER": str(self.openshift_installer_path),
            "UTILS_DIR": str(self.utils_dir),
        }

        # Add IBM-specific environment variables
        env_vars.update({
            "IBM_REGION": self.ibm_region,
            "CONTROL_PLANE_MACHINE_TYPE": self.control_plane_machine_type,
            "COMPUTE_PLANE_MACHINE_TYPE": self.compute_plane_machine_type,
        })

        # Add optional variables if they exist
        if self.diff_tool:
            env_vars["DIFF_TOOL"] = self.diff_tool

        if self.metadata_json_dest:
            env_vars["METADATA_JSON_DEST"] = str(self.metadata_json_dest)

        return env_vars

    def print_status(self) -> None:
        """Print cluster status information (equivalent to 'make all')."""
        print(f"CLUSTER_NAME = {self.cluster_name}")
        print(f"CLUSTER_PATH = {self.cluster_path}")

        if self.is_cluster_installed():
            print("    Installed")
        else:
            print("    Not installed")

        if self.has_kubeconfig():
            print("    Has kubeconfig")
        else:
            print("    No  kubeconfig")

        if self.is_cluster_uninstalled():
            print("    Uninstalled")
        else:
            print("    Not uninstalled")

        print(f"OCP_VERSION = {self.ocp_version}")

        if self.has_installer():
            print("    Installer found")
        else:
            print("    Installer not found")

        print(f"OPENSHIFT_INSTALLER = {self.openshift_installer_path}")
        print(f"OpenShift Installer URL: {self.openshift_installer_url}")
        print(f"DIFF_TOOL = {self.diff_tool}")

    @classmethod
    def from_environment(cls, **overrides) -> "ClusterConfig":
        """
        Create configuration from environment variables.

        Args:
            **overrides: Override specific configuration values

        Returns:
            ClusterConfig instance with values from environment
        """
        config_data = {}

        # Read from environment variables
        if cluster_name := os.getenv("CLUSTER_NAME"):
            config_data["cluster_name"] = cluster_name

        if cluster_path := os.getenv("CLUSTER_PATH"):
            config_data["cluster_path"] = Path(cluster_path)

        if ocp_version := os.getenv("OCP_VERSION"):
            config_data["ocp_version"] = ocp_version

        if ibm_region := os.getenv("IBM_REGION"):
            config_data["ibm_region"] = ibm_region

        if control_plane_type := os.getenv("CONTROL_PLANE_MACHINE_TYPE"):
            config_data["control_plane_machine_type"] = control_plane_type

        if compute_plane_type := os.getenv("COMPUTE_PLANE_MACHINE_TYPE"):
            config_data["compute_plane_machine_type"] = compute_plane_type

        if diff_tool := os.getenv("DIFF_TOOL"):
            config_data["diff_tool"] = diff_tool

        if metadata_dest := os.getenv("METADATA_JSON_DEST"):
            config_data["metadata_json_dest"] = Path(metadata_dest)

        # Apply overrides
        config_data.update(overrides)

        return cls(**config_data)