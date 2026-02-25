"""
Main cluster management orchestration.

This module provides the main ClusterManager class that orchestrates
cluster lifecycle operations across different cloud providers.
"""

import logging
from enum import Enum
from typing import Optional, Dict, Any, Type
from .config import ClusterConfig
from .installer import OpenShiftInstaller
from .providers.ibm import IBMClusterProvider

logger = logging.getLogger(__name__)


class CloudProvider(Enum):
    """Supported cloud providers."""
    IBM = "ibm"
    # Future providers can be added here
    # AWS = "aws"
    # AZURE = "azure"
    # GCP = "gcp"


class ClusterManagerError(Exception):
    """Raised when cluster management operations fail."""
    pass


class ClusterManager:
    """
    Main cluster management orchestrator.

    Provides a unified interface for managing OpenShift clusters
    across different cloud providers, replacing the Makefile-based
    workflow.
    """

    # Provider class mapping
    PROVIDER_CLASSES = {
        CloudProvider.IBM: IBMClusterProvider,
    }

    def __init__(self, config: ClusterConfig, provider: CloudProvider = CloudProvider.IBM):
        """
        Initialize the cluster manager.

        Args:
            config: Cluster configuration
            provider: Cloud provider to use

        Raises:
            ClusterManagerError: If provider is not supported
        """
        self.config = config
        self.provider_type = provider
        self.installer = OpenShiftInstaller(config)

        # Initialize provider
        if provider not in self.PROVIDER_CLASSES:
            raise ClusterManagerError(f"Unsupported provider: {provider}")

        provider_class = self.PROVIDER_CLASSES[provider]
        self.provider = provider_class(config)

        self.logger = logger

    @classmethod
    def for_ibm(cls, cluster_name: Optional[str] = None,
                ibm_region: str = "ca-tor",
                ocp_version: str = "4.21.0",
                **config_overrides) -> "ClusterManager":
        """
        Create a cluster manager for IBM Cloud.

        Args:
            cluster_name: Name of the cluster (auto-generated if None)
            ibm_region: IBM Cloud region
            ocp_version: OpenShift version
            **config_overrides: Additional configuration overrides

        Returns:
            ClusterManager configured for IBM Cloud
        """
        config_data = {
            "ibm_region": ibm_region,
            "ocp_version": ocp_version,
        }

        if cluster_name:
            config_data["cluster_name"] = cluster_name

        config_data.update(config_overrides)
        config = ClusterConfig(**config_data)

        return cls(config, CloudProvider.IBM)

    @classmethod
    def from_environment(cls, provider: CloudProvider = CloudProvider.IBM,
                        **config_overrides) -> "ClusterManager":
        """
        Create a cluster manager from environment variables.

        Args:
            provider: Cloud provider to use
            **config_overrides: Configuration overrides

        Returns:
            ClusterManager configured from environment
        """
        config = ClusterConfig.from_environment(**config_overrides)
        return cls(config, provider)

    def status(self) -> Dict[str, Any]:
        """
        Get cluster status information.

        Returns:
            Dictionary containing cluster status and configuration
        """
        if hasattr(self.provider, 'get_cluster_info'):
            return self.provider.get_cluster_info()
        else:
            # Fallback for providers without get_cluster_info
            return {
                "cluster_name": self.config.cluster_name,
                "provider": self.provider_type.value,
                "is_installed": self.config.is_cluster_installed(),
                "has_kubeconfig": self.config.has_kubeconfig(),
                "is_uninstalled": self.config.is_cluster_uninstalled(),
            }

    def print_status(self) -> None:
        """Print cluster status to console."""
        if hasattr(self.provider, 'print_cluster_status'):
            self.provider.print_cluster_status()
        else:
            # Fallback for providers without print_cluster_status
            self.config.print_status()

    def deploy(self, skip_confirmations: bool = False) -> None:
        """
        Deploy a new cluster.

        Args:
            skip_confirmations: Skip all confirmation prompts

        Raises:
            ClusterManagerError: If deployment fails
        """
        try:
            self.logger.info(f"Deploying {self.provider_type.value} cluster: {self.config.cluster_name}")

            if hasattr(self.provider, 'deploy_ibm_cluster'):
                # Pass skip_confirmations to IBM provider if it supports it
                import inspect
                sig = inspect.signature(self.provider.deploy_ibm_cluster)
                if 'skip_confirmations' in sig.parameters:
                    self.provider.deploy_ibm_cluster(skip_confirmations=skip_confirmations)
                else:
                    self.provider.deploy_ibm_cluster()
            else:
                # Generic deployment workflow
                # Check if cluster is already installed - fail early
                if self.config.is_cluster_installed():
                    raise ClusterManagerError(
                        f"Cluster already installed. Found {self.config.install_log_path}\n"
                        f"Use 'uninstall' to remove existing cluster first."
                    )

                self.installer.ensure_installer()
                self.installer.prepare_base_install_config()

                if hasattr(self.provider, 'configure_settings'):
                    self.provider.configure_settings()

                self.installer.show_config_diff(skip_confirmations=skip_confirmations)
                self.installer.create_manifests()

                if hasattr(self.provider, 'create_manifests'):
                    self.provider.create_manifests()

                self.installer.install_cluster()

            self.logger.info(f"Cluster {self.config.cluster_name} deployed successfully")

        except Exception as e:
            self.logger.error(f"Cluster deployment failed: {e}")
            raise ClusterManagerError(f"Deployment failed: {e}")

    def uninstall(self) -> None:
        """
        Uninstall the cluster.

        Raises:
            ClusterManagerError: If uninstallation fails
        """
        try:
            self.logger.info(f"Uninstalling cluster: {self.config.cluster_name}")

            if hasattr(self.provider, 'uninstall_ibm_cluster'):
                self.provider.uninstall_ibm_cluster()
            else:
                self.installer.uninstall_cluster()

            self.logger.info(f"Cluster {self.config.cluster_name} uninstalled successfully")

        except Exception as e:
            self.logger.error(f"Cluster uninstallation failed: {e}")
            raise ClusterManagerError(f"Uninstallation failed: {e}")

    def cleanup(self) -> None:
        """
        Clean up cluster files after uninstallation.

        Raises:
            ClusterManagerError: If cleanup fails
        """
        try:
            self.logger.info(f"Cleaning up cluster files: {self.config.cluster_name}")

            if hasattr(self.provider, 'cleanup_ibm_cluster'):
                self.provider.cleanup_ibm_cluster()
            else:
                self.installer.cleanup_cluster()

            self.logger.info(f"Cluster {self.config.cluster_name} cleanup completed")

        except Exception as e:
            self.logger.error(f"Cluster cleanup failed: {e}")
            raise ClusterManagerError(f"Cleanup failed: {e}")

    def create_install_config(self) -> None:
        """
        Create a new install configuration interactively.

        Raises:
            ClusterManagerError: If configuration creation fails
        """
        try:
            self.logger.info("Creating new install configuration")
            self.installer.create_new_install_config()
            self.logger.info("Install configuration created successfully")

        except Exception as e:
            self.logger.error(f"Install config creation failed: {e}")
            raise ClusterManagerError(f"Install config creation failed: {e}")

    def validate_config(self) -> bool:
        """
        Validate the cluster configuration.

        Returns:
            True if valid, False otherwise
        """
        try:
            if hasattr(self.provider, 'validate_ibm_configuration'):
                return self.provider.validate_ibm_configuration()
            else:
                # Basic validation
                if not self.config.install_config_path.exists():
                    self.logger.error("Install config does not exist")
                    return False

                return True

        except Exception as e:
            self.logger.error(f"Configuration validation failed: {e}")
            return False

    def get_kubeconfig_info(self) -> Dict[str, str]:
        """
        Get kubeconfig information.

        Returns:
            Dictionary with kubeconfig information

        Raises:
            ClusterManagerError: If kubeconfig is not available
        """
        try:
            return self.installer.get_kubeconfig_info()
        except Exception as e:
            raise ClusterManagerError(f"Failed to get kubeconfig info: {e}")

    def print_kubeconfig_info(self) -> None:
        """Print kubeconfig information to console."""
        try:
            self.installer.print_kubeconfig_info()
        except Exception as e:
            self.logger.error(f"Failed to print kubeconfig info: {e}")

    def prepare_base_config(self) -> None:
        """
        Prepare the base install configuration.

        Raises:
            ClusterManagerError: If preparation fails
        """
        try:
            self.logger.info("Preparing base install configuration")
            self.installer.prepare_base_install_config()
            self.logger.info("Base install configuration prepared")

        except Exception as e:
            self.logger.error(f"Base config preparation failed: {e}")
            raise ClusterManagerError(f"Base config preparation failed: {e}")

    def configure_provider_settings(self) -> None:
        """
        Configure provider-specific settings.

        Raises:
            ClusterManagerError: If configuration fails
        """
        try:
            self.logger.info(f"Configuring {self.provider_type.value} settings")

            if hasattr(self.provider, 'configure_ibm_settings'):
                self.provider.configure_ibm_settings()
            elif hasattr(self.provider, 'configure_settings'):
                self.provider.configure_settings()
            else:
                self.logger.warning("Provider does not support configuration")

            self.logger.info("Provider settings configured successfully")

        except Exception as e:
            self.logger.error(f"Provider configuration failed: {e}")
            raise ClusterManagerError(f"Provider configuration failed: {e}")

    def show_config_diff(self) -> None:
        """
        Show configuration differences.

        Raises:
            ClusterManagerError: If diff fails
        """
        try:
            self.installer.show_config_diff()
        except Exception as e:
            self.logger.error(f"Config diff failed: {e}")
            raise ClusterManagerError(f"Config diff failed: {e}")

    def create_manifests(self) -> None:
        """
        Create cluster manifests.

        Raises:
            ClusterManagerError: If manifest creation fails
        """
        try:
            self.logger.info("Creating cluster manifests")
            self.installer.create_manifests()

            if hasattr(self.provider, 'create_ibm_manifests'):
                self.provider.create_ibm_manifests()
            elif hasattr(self.provider, 'create_manifests'):
                self.provider.create_manifests()

            self.logger.info("Manifests created successfully")

        except Exception as e:
            self.logger.error(f"Manifest creation failed: {e}")
            raise ClusterManagerError(f"Manifest creation failed: {e}")

    def ensure_installer(self) -> None:
        """
        Ensure the OpenShift installer is available.

        Raises:
            ClusterManagerError: If installer cannot be obtained
        """
        try:
            self.installer.ensure_installer()
        except Exception as e:
            raise ClusterManagerError(f"Failed to ensure installer: {e}")

    def validate_prerequisites(self) -> None:
        """
        Validate provider prerequisites.

        Raises:
            ClusterManagerError: If prerequisites are not met
        """
        try:
            if hasattr(self.provider, 'validate_prerequisites'):
                self.provider.validate_prerequisites()
            else:
                self.logger.info("No provider-specific prerequisites to validate")

        except Exception as e:
            raise ClusterManagerError(f"Prerequisites validation failed: {e}")

    def get_provider_info(self) -> Dict[str, Any]:
        """
        Get provider-specific information.

        Returns:
            Dictionary with provider information
        """
        info = {
            "provider": self.provider_type.value,
            "provider_class": self.provider.__class__.__name__,
        }

        if self.provider_type == CloudProvider.IBM:
            info.update({
                "ibm_region": self.config.ibm_region,
                "control_plane_type": self.config.control_plane_machine_type,
                "compute_plane_type": self.config.compute_plane_machine_type,
            })

        return info
