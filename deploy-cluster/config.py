"""
Configuration management for OpenShift cluster deployment.

This module handles all configuration variables, paths, and validation
that were previously managed by config.mk and utils/config.mk.
"""

import os
import getpass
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

    # Core cluster settings
    cluster_name: Optional[str] = None
    cluster_path: Optional[Path] = None
    ocp_version: str = "4.21.0"

    # IBM-specific settings
    ibm_region: str = "ca-tor"
    control_plane_machine_type: str = "bx3d-4x40"
    compute_plane_machine_type: str = "bx3d-4x40"

    # Base paths
    base_dir: Path = field(default_factory=lambda: Path.cwd())
    utils_dir: Optional[Path] = None

    # Configuration files
    base_install_config: Optional[Path] = None

    # Tools
    diff_tool: Optional[str] = None # "meld"
    metadata_json_dest: Optional[Path] = None

    # URLs and paths
    openshift_installer_url_template: str = "https://mirror.openshift.com/pub/openshift-v4/clients/ocp/{version}/openshift-install-linux-{version}.tar.gz"

    def __post_init__(self):
        """Initialize derived paths and validate configuration."""
        self._setup_default_values()
        self._setup_paths()
        self._validate_configuration()

    def _setup_default_values(self):
        """Set up default values for optional fields."""
        if self.cluster_name is None:
            today = datetime.now().strftime('%Y%m%d')
            user = getpass.getuser()
            self.cluster_name = f"{user}-{today}"

        if self.utils_dir is None:
            self.utils_dir = self.base_dir / "utils"

    def _setup_paths(self):
        """Set up all derived paths."""
        # Always recalculate cluster_path based on current cluster_name
        # This ensures it updates when cluster_name is changed
        if self.cluster_path is None:
            self.cluster_path = self.base_dir / "clusters" / self.cluster_name
        else:
            # If cluster_path was already set but cluster_name changed,
            # check if we need to update the path
            expected_path = self.base_dir / "clusters" / self.cluster_name
            if str(self.cluster_path) != str(expected_path):
                # Only update if it looks like an auto-generated path
                if self.cluster_path.parent.name == "clusters":
                    self.cluster_path = expected_path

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
