"""
IBM Cloud cluster provider.

This module implements IBM Cloud specific functionality for OpenShift
cluster deployment, replacing the functionality from ibm.mk.
"""

import os
import logging
from typing import Dict, Any, Optional
from ..config import ClusterConfig
from ..installer import OpenShiftInstaller, OpenShiftInstallerError
from ..utils.shell import ShellExecutor, ShellExecutionError
from ..utils.yaml_utils import YAMLManager

logger = logging.getLogger(__name__)


class IBMClusterProviderError(Exception):
    """Raised when IBM-specific operations fail."""
    pass


class IBMClusterProvider:
    """
    IBM Cloud specific cluster provider.

    Handles IBM Cloud specific configuration and operations,
    replacing the functionality from ibm.mk.
    """

    def __init__(self, config: ClusterConfig):
        """
        Initialize the IBM cluster provider.

        Args:
            config: Cluster configuration
        """
        self.config = config
        self.installer = OpenShiftInstaller(config)
        self.shell = ShellExecutor(
            working_dir=config.base_dir,
            env_vars=config.get_environment_variables()
        )
        self.yaml_manager = YAMLManager()
        self.logger = logger

    def validate_prerequisites(self) -> None:
        """
        Validate IBM-specific prerequisites.

        Raises:
            IBMClusterProviderError: If prerequisites are not met
        """
        # Check for IC_API_KEY
        ic_api_key = os.getenv('IC_API_KEY')
        if not ic_api_key:
            raise IBMClusterProviderError(
                "FATAL: IC_API_KEY not set\\n"
                "Set the IBM Cloud API key environment variable before proceeding."
            )

        self.logger.info("IC_API_KEY is set")

        # Check for required tools
        required_tools = ['oc', 'ccoctl', 'yq']
        missing_tools = []

        for tool in required_tools:
            if not self.shell.check_command_exists(tool):
                missing_tools.append(tool)

        if missing_tools:
            raise IBMClusterProviderError(
                f"Missing required tools: {', '.join(missing_tools)}\\n"
                "Please install the missing tools before proceeding."
            )

        self.logger.info("All required tools are available")

    def configure_ibm_settings(self) -> None:
        """
        Configure IBM-specific settings in install-config.yaml.

        Equivalent to the 'config_ibm' target.

        Raises:
            IBMClusterProviderError: If configuration fails
        """
        self.logger.info("Setting the IBM cluster configuration")

        if not self.config.install_config_path.exists():
            raise IBMClusterProviderError(
                f"Install config not found: {self.config.install_config_path}\\n"
                "Run prepare_base_install_config() first."
            )

        try:
            # Update IBM-specific configuration
            updates = {
                "platform": {
                    "ibmcloud": {
                        "region": self.config.ibm_region
                    }
                },
                "baseDomain": "ibm.rhperfscale.org",
                "credentialsMode": "Manual",
                "compute[0].replicas": 1,
                "compute[0].platform": {
                    "ibmcloud": {
                        "type": self.config.compute_plane_machine_type
                    }
                },
                "controlPlane.replicas": 1,
                "controlPlane.platform": {
                    "ibmcloud": {
                        "type": self.config.control_plane_machine_type
                    }
                }
            }

            self.yaml_manager.update_multiple_values(self.config.install_config_path, updates)
            self.logger.info(f"Updated install-config.yaml with IBM settings:")
            self.logger.info(f"  Region: {self.config.ibm_region}")
            self.logger.info(f"  Control plane type: {self.config.control_plane_machine_type}")
            self.logger.info(f"  Compute plane type: {self.config.compute_plane_machine_type}")

        except Exception as e:
            raise IBMClusterProviderError(f"Failed to configure IBM settings: {e}")

    def create_ibm_manifests(self) -> None:
        """
        Create IBM-specific manifests and credentials.

        Equivalent to the 'manifest_ibm' target.

        Raises:
            IBMClusterProviderError: If manifest creation fails
        """
        self.logger.info("Setting the IBM cluster manifest")
        try:
            # Get release image from installer
            result = self.shell.run_command([
                str(self.config.openshift_installer_path), "version"
            ], capture_output=True)

            release_image = None
            for line in result.stdout.split('\n'):
                if 'release image' in line:
                    # Extract the release image (third field)
                    parts = line.split()
                    if len(parts) >= 3:
                        release_image = parts[2]
                        break

            if not release_image:
                raise IBMClusterProviderError("Could not extract release image from installer version output")

            self.logger.info(f"Using release image: {release_image}")

            # Create credentials requests directory
            self.config.credentials_requests_dir.mkdir(parents=True, exist_ok=True)

            # Extract credentials requests for IBM Cloud
            self.logger.info("Extracting credentials requests...")
            self.shell.run_command([
                "oc", "adm", "release", "extract",
                "--cloud=ibmcloud",
                "--credentials-requests",
                release_image,
                f"--to={self.config.credentials_requests_dir}"
            ])
            # Clean up any leftover service IDs from previous failed deployments
            self.logger.info("Cleaning up any existing IBM Cloud service IDs...")
            self._cleanup_ibm_service_ids_if_exist()

            # Create IBM Cloud service IDs using ccoctl
            self.logger.info("Creating IBM Cloud service IDs...")
            self.shell.run_command([
                "ccoctl", "ibmcloud", "create-service-id",
                f"--credentials-requests-dir={self.config.credentials_requests_dir}",
                f"--name={self.config.cluster_name}",
                f"--output-dir={self.config.cluster_path}"
            ])

            self.logger.info("IBM manifests and credentials created successfully")

        except ShellExecutionError as e:
            error_msg = f"Failed to create IBM manifests: {e}"
            if e.stderr:
                error_msg += f"\n\nSTDERR:\n{e.stderr}"
            if e.stdout:
                error_msg += f"\n\nSTDOUT:\n{e.stdout}"
            self.logger.error(error_msg)
            raise IBMClusterProviderError(error_msg)

    def deploy_ibm_cluster(self, skip_confirmations: bool = False) -> None:
        """
        Deploy a complete IBM cluster.

        Args:
            skip_confirmations: Skip all confirmation prompts

        Equivalent to the 'cluster_ibm' workflow.

        Raises:
            IBMClusterProviderError: If deployment fails
        """
        self.logger.info("Starting IBM cluster deployment")

        try:
            # Check if cluster is already installed - fail early
            if self.config.is_cluster_installed():
                raise IBMClusterProviderError(
                    f"Cluster already installed. Found {self.config.install_log_path}\n"
                    f"Use 'uninstall' to remove existing cluster first."
                )

            # Print initial status
            self.config.print_status()

            # Ensure installer is available
            self.logger.info("Ensuring OpenShift installer is available...")
            self.installer.ensure_installer()

            # Validate prerequisites
            self.logger.info("Validating IBM prerequisites...")
            self.validate_prerequisites()

            # Prepare base install config
            self.logger.info("Preparing base install configuration...")
            self.installer.prepare_base_install_config()

            # Configure IBM settings
            self.logger.info("Configuring IBM-specific settings...")
            self.configure_ibm_settings()

            # Show configuration diff
            self.logger.info("Showing configuration diff...")
            self.installer.show_config_diff(skip_confirmations=skip_confirmations)

            # Create manifests
            self.logger.info("Creating OpenShift manifests...")
            self.installer.create_manifests()

            # Create IBM-specific manifests
            self.logger.info("Creating IBM-specific manifests...")
            self.create_ibm_manifests()

            # Install cluster
            self.logger.info("Installing cluster...")
            self.installer.install_cluster()

            # Show kubeconfig info
            self.logger.info("Cluster installation completed!")
            self.installer.print_kubeconfig_info()

        except (OpenShiftInstallerError, IBMClusterProviderError) as e:
            self.logger.error(f"IBM cluster deployment failed: {e}")
            raise

    def get_cluster_info(self) -> Dict[str, Any]:
        """
        Get comprehensive cluster information.

        Returns:
            Dictionary containing cluster status and configuration
        """
        info = {
            "cluster_name": self.config.cluster_name,
            "cluster_path": str(self.config.cluster_path),
            "ocp_version": self.config.ocp_version,
            "ibm_region": self.config.ibm_region,
            "control_plane_type": self.config.control_plane_machine_type,
            "compute_plane_type": self.config.compute_plane_machine_type,
            "is_installed": self.config.is_cluster_installed(),
            "is_uninstalled": self.config.is_cluster_uninstalled(),
            "has_kubeconfig": self.config.has_kubeconfig(),
            "has_installer": self.config.has_installer(),
        }

        # Add kubeconfig info if available
        if self.config.has_kubeconfig():
            try:
                kubeconfig_info = self.installer.get_kubeconfig_info()
                info.update(kubeconfig_info)
            except OpenShiftInstallerError:
                pass

        return info

    def print_cluster_status(self) -> None:
        """Print detailed cluster status."""
        print("=== IBM OpenShift Cluster Status ===")
        info = self.get_cluster_info()

        print(f"Cluster Name: {info['cluster_name']}")
        print(f"Cluster Path: {info['cluster_path']}")
        print(f"OCP Version: {info['ocp_version']}")
        print(f"IBM Region: {info['ibm_region']}")
        print(f"Control Plane Type: {info['control_plane_type']}")
        print(f"Compute Plane Type: {info['compute_plane_type']}")
        print()

        # Status indicators
        statuses = [
            ("Installed", info['is_installed']),
            ("Has Kubeconfig", info['has_kubeconfig']),
            ("Uninstalled", info['is_uninstalled']),
            ("Has Installer", info['has_installer'])
        ]

        for status_name, status_value in statuses:
            indicator = "✓" if status_value else "✗"
            print(f"{indicator} {status_name}")

        # Show kubeconfig commands if available
        if 'export_command' in info:
            print()
            print("Kubeconfig Commands:")
            print(f"  {info['export_command']}")
            print(f"  {info['project_command']}")

    def uninstall_ibm_cluster(self) -> None:
        """
        Uninstall the IBM cluster.

        Raises:
            IBMClusterProviderError: If uninstallation fails
        """
        self.logger.info("Starting IBM cluster uninstallation")

        try:
            # Clean up IBM Cloud service IDs first
            self._cleanup_ibm_service_ids()

            # Then uninstall the cluster
            self.installer.uninstall_cluster()
            self.logger.info("IBM cluster uninstallation completed")
        except OpenShiftInstallerError as e:
            raise IBMClusterProviderError(f"Failed to uninstall IBM cluster: {e}")

    def _cleanup_ibm_service_ids(self) -> None:
        """
        Clean up IBM Cloud service IDs created during deployment.

        Raises:
            IBMClusterProviderError: If service ID cleanup fails
        """
        if not self.config.credentials_requests_dir.exists():
            self.logger.info("Credentials requests directory not found, skipping service ID cleanup")
            return

        try:
            self.logger.info("Cleaning up IBM Cloud service IDs...")
            self.shell.run_command([
                "ccoctl", "ibmcloud", "delete-service-id",
                f"--credentials-requests-dir={self.config.credentials_requests_dir}",
                f"--name={self.config.cluster_name}"
            ])
            self.logger.info("IBM Cloud service IDs cleaned up successfully")

        except ShellExecutionError as e:
            error_msg = f"Failed to cleanup IBM service IDs: {e}"
            if e.stderr:
                error_msg += f"\n\nSTDERR:\n{e.stderr}"
            if e.stdout:
                error_msg += f"\n\nSTDOUT:\n{e.stdout}"
            self.logger.error(error_msg)
            # Don't raise here - we want uninstall to continue even if service ID cleanup fails
            self.logger.warning("Service ID cleanup failed, but continuing with cluster uninstall")

    def _cleanup_ibm_service_ids_if_exist(self) -> None:
        """
        Clean up any existing IBM Cloud service IDs before deployment.

        This is a best-effort cleanup to handle leftover service IDs from
        previous failed deployments. Silently continues if cleanup fails.
        """
        if not self.config.credentials_requests_dir.exists():
            self.logger.debug("Credentials requests directory not found, skipping pre-deployment service ID cleanup")
            return

        try:
            self.shell.run_command([
                "ccoctl", "ibmcloud", "delete-service-id",
                f"--credentials-requests-dir={self.config.credentials_requests_dir}",
                f"--name={self.config.cluster_name}"
            ])
            self.logger.info("Pre-deployment service ID cleanup completed successfully")

        except ShellExecutionError:
            # Silently continue - this is just best-effort cleanup
            # Service IDs might not exist, or there might be permission issues
            self.logger.debug("Pre-deployment service ID cleanup failed (this is normal if no leftover service IDs exist)")

    def cleanup_ibm_cluster(self) -> None:
        """
        Clean up IBM cluster files.

        Raises:
            IBMClusterProviderError: If cleanup fails
        """
        self.logger.info("Cleaning up IBM cluster files")

        try:
            self.installer.cleanup_cluster()
            self.logger.info("IBM cluster cleanup completed")
        except OpenShiftInstallerError as e:
            raise IBMClusterProviderError(f"Failed to cleanup IBM cluster: {e}")

    def validate_ibm_configuration(self) -> bool:
        """
        Validate IBM-specific configuration.

        Returns:
            True if configuration is valid, False otherwise
        """
        try:
            # Check if install config exists
            if not self.config.install_config_path.exists():
                self.logger.error(f"Install config not found: {self.config.install_config_path}")
                return False

            # Validate YAML structure
            if not self.yaml_manager.validate_install_config(self.config.install_config_path):
                self.logger.error("Install config validation failed")
                return False

            # Load and validate IBM-specific settings
            config_data = self.yaml_manager.load_yaml(self.config.install_config_path)

            # Check platform settings
            platform = config_data.get('platform', {})
            if 'ibmcloud' not in platform:
                self.logger.error("IBM Cloud platform not configured")
                return False

            ibmcloud_config = platform['ibmcloud']
            if 'region' not in ibmcloud_config:
                self.logger.error("IBM Cloud region not configured")
                return False

            # Check credentials mode
            if config_data.get('credentialsMode') != 'Manual':
                self.logger.error("Credentials mode must be 'Manual' for IBM Cloud")
                return False

            # Check base domain
            if config_data.get('baseDomain') != 'ibm.rhperfscale.org':
                self.logger.warning("Base domain is not 'ibm.rhperfscale.org'")

            self.logger.info("IBM configuration validation passed")
            return True

        except Exception as e:
            self.logger.error(f"Configuration validation error: {e}")
            return False
