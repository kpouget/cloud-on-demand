"""
OpenShift installer management.

This module handles downloading, verifying, and executing the
OpenShift installer, replacing the installer management logic
from config_install.mk.
"""

import logging
import shutil
from pathlib import Path
from typing import List, Optional, Dict, Any
from .config import ClusterConfig
from .utils.shell import ShellExecutor, ShellExecutionError
from .utils.yaml_utils import YAMLManager

logger = logging.getLogger(__name__)


class OpenShiftInstallerError(Exception):
    """Raised when installer operations fail."""
    pass


class OpenShiftInstaller:
    """
    Manages OpenShift installer operations.

    Handles downloading, verifying, and executing the OpenShift installer,
    replacing the functionality from config_install.mk.
    """

    def __init__(self, config: ClusterConfig):
        """
        Initialize the installer manager.

        Args:
            config: Cluster configuration
        """
        self.config = config
        self.shell = ShellExecutor(
            working_dir=config.base_dir,
            env_vars=config.get_environment_variables()
        )
        self.yaml_manager = YAMLManager()
        self.logger = logger

    def ensure_installer(self) -> None:
        """
        Ensure the OpenShift installer is available.

        Downloads the installer if it doesn't exist.
        Equivalent to the 'has_installer' target.

        Raises:
            OpenShiftInstallerError: If installer cannot be obtained
        """
        if self.config.has_installer():
            self.logger.info(f"Installer found at {self.config.openshift_installer_path}")
            return

        self.logger.warning(f"Installer v{self.config.ocp_version} not found: {self.config.openshift_installer_path}")
        self.logger.info(f"Downloading from: {self.config.openshift_installer_url}")

        try:
            self._download_installer()
            self.logger.info(f"Successfully downloaded installer to {self.config.openshift_installer_path}")
        except Exception as e:
            raise OpenShiftInstallerError(f"Failed to download installer: {e}")

    def _download_installer(self) -> None:
        """Download and extract the OpenShift installer."""
        # Create installer directory
        installer_dir = self.config.openshift_installer_path.parent
        installer_dir.mkdir(parents=True, exist_ok=True)

        # Download archive
        archive_name = f"openshift-install-linux-{self.config.ocp_version}.tar.gz"
        archive_path = self.config.base_dir / archive_name

        try:
            # Download
            if not self.shell.download_file(self.config.openshift_installer_url, archive_path):
                raise OpenShiftInstallerError("Failed to download installer archive")

            # Extract specific file
            if not self.shell.extract_tar_gz(archive_path, "openshift-install", self.config.openshift_installer_path):
                raise OpenShiftInstallerError("Failed to extract installer from archive")

            # Make executable
            self.shell.set_file_executable(self.config.openshift_installer_path)

            # Verify installer works
            self._verify_installer()

        finally:
            # Clean up archive
            if archive_path.exists():
                archive_path.unlink()

    def _verify_installer(self) -> None:
        """Verify the installer is working."""
        try:
            result = self.shell.run_command([str(self.config.openshift_installer_path), "version"])
            self.logger.debug(f"Installer version output: {result.stdout}")
        except ShellExecutionError:
            raise OpenShiftInstallerError("Downloaded installer is not functional")

    def prepare_base_install_config(self) -> None:
        """
        Prepare the base install configuration.

        Equivalent to the 'config_base_install' target.

        Raises:
            OpenShiftInstallerError: If configuration cannot be prepared
        """
        self.config.ensure_cluster_directory()

        # Check if cluster install config already exists
        if self.config.install_config_path.exists():
            self.logger.info(f"Install config already exists: {self.config.install_config_path}")
            return

        # Check if base install config exists
        if not self.config.base_install_config.exists():
            raise OpenShiftInstallerError(
                f"Base install config file not found: {self.config.base_install_config}\\n"
                f"1. Generate one with create_new_install_config()\\n"
                f"2. Give 'cluster-name' as cluster name\\n"
                f"3. Customize it with your pull secret & ssh key\\n"
                f"4. Move it to '{self.config.base_install_config}'"
            )

        # Copy base config to cluster directory and replace all placeholders
        self.logger.info(f"Copying base install config to {self.config.install_config_path}")

        # Read template content
        with open(self.config.base_install_config, 'r') as f:
            content = f.read()

        # Replace all placeholders including secrets
        content = content.replace("CLUSTER_NAME", f"{self.config.cluster_name} # OCP_VERSION {self.config.ocp_version}")
        content = content.replace("PULL_SECRET_PLACEHOLDER", self.config.get_pull_secret())
        content = content.replace("SSH_KEY_PLACEHOLDER", self.config.get_ssh_key())

        # Write final config with secrets
        with open(self.config.install_config_path, 'w') as f:
            f.write(content)

    def create_new_install_config(self) -> None:
        """
        Create a new install configuration interactively.

        Equivalent to the 'config_new_install' target.

        Raises:
            OpenShiftInstallerError: If configuration cannot be created
        """
        self.ensure_installer()
        self.config.ensure_cluster_directory()

        if self.config.install_config_path.exists():
            raise OpenShiftInstallerError(f"Install config already exists: {self.config.install_config_path}")

        self.logger.info(f"Generating {self.config.install_config_path}")

        try:
            self.shell.run_command([
                str(self.config.openshift_installer_path),
                "create", "install-config",
                "--dir", str(self.config.cluster_path),
                "--log-level", "debug"
            ])
        except ShellExecutionError as e:
            raise OpenShiftInstallerError(f"Failed to create install config: {e}")

    def show_config_diff(self, skip_confirmations: bool = False) -> None:
        """
        Show diff between base config and cluster config with censored secrets.

        Args:
            skip_confirmations: Skip confirmation prompts

        Equivalent to the 'diff' target.
        """
        if self.config.diff_tool and self.config.base_install_config.exists():
            try:
                self.shell.run_command([
                    self.config.diff_tool,
                    str(self.config.base_install_config),
                    str(self.config.install_config_path)
                ], check=False)
            except ShellExecutionError:
                self.logger.warning("Diff tool failed, continuing...")

        # Display current config with censored secrets
        if self.config.install_config_path.exists():
            with open(self.config.install_config_path, 'r') as f:
                content = f.read()

            # Censor sensitive values for display
            censored_content = self._censor_secrets(content)
            print(censored_content)

        # Confirm with user unless skipped
        if not skip_confirmations and not self.shell.confirm_action("Validate the cluster config?"):
            raise OpenShiftInstallerError("Configuration validation cancelled by user")

    def _censor_secrets(self, content: str) -> str:
        """
        Censor pullSecret and sshKey values in the configuration for display.

        Args:
            content: The configuration content to censor

        Returns:
            Content with secrets censored
        """
        import yaml

        try:
            # Parse YAML content
            config_data = yaml.safe_load(content)

            # Censor sensitive fields
            if isinstance(config_data, dict):
                if 'pullSecret' in config_data:
                    config_data['pullSecret'] = '***CENSORED***'
                if 'sshKey' in config_data:
                    config_data['sshKey'] = '***CENSORED***'

            # Convert back to YAML string
            return yaml.dump(config_data, default_flow_style=False, sort_keys=False)

        except yaml.YAMLError:
            # If YAML parsing fails, fall back to original content
            self.logger.warning("Failed to parse YAML for censoring, showing original content")
            return content

    def create_manifests(self) -> None:
        """
        Create cluster manifests.

        Equivalent to the 'manifest' target.

        Raises:
            OpenShiftInstallerError: If manifests cannot be created
        """
        self.ensure_installer()

        # Backup existing install config if it exists
        if self.config.install_config_path.exists():
            backup_path = self.config.install_config_path.with_suffix(".yaml.back")
            if not backup_path.exists():
                # Create backup only if it doesn't exist
                shutil.copy2(self.config.install_config_path, backup_path)

        self.config.ensure_cluster_directory()

        log_path = self.config.cluster_path / "create_manifests.log"

        try:
            result = self.shell.run_command([
                str(self.config.openshift_installer_path),
                "create", "manifests",
                "--dir", str(self.config.cluster_path),
                "--log-level", "debug"
            ], capture_output=True)

            # Write logs on success
            with open(log_path, 'w') as f:
                f.write(result.stderr)

        except ShellExecutionError as e:
            # Write logs on failure too
            with open(log_path, 'w') as f:
                f.write(str(e))
                if hasattr(e, 'stderr') and e.stderr:
                    f.write(f"\n\nSTDERR:\n{e.stderr}")
                if hasattr(e, 'stdout') and e.stdout:
                    f.write(f"\n\nSTDOUT:\n{e.stdout}")

            raise OpenShiftInstallerError(f"Failed to create manifests: {e}. Check {log_path} for details.")

    def create_ignition_configs(self) -> None:
        """
        Create ignition configurations.

        Part of the install process.

        Raises:
            OpenShiftInstallerError: If ignition configs cannot be created
        """
        log_path = self.config.cluster_path / "create_ignition_configs.log"

        try:
            result = self.shell.run_command([
                str(self.config.openshift_installer_path),
                "create", "ignition-configs",
                "--dir", str(self.config.cluster_path),
                "--log-level", "debug"
            ], capture_output=True)

            # Write logs on success
            with open(log_path, 'w') as f:
                f.write(result.stderr)

            # Copy metadata.json if destination is specified
            if self.config.metadata_json_dest and self.config.cluster_metadata_path.exists():
                shutil.copy2(self.config.cluster_metadata_path, self.config.metadata_json_dest)
                self.logger.info(f"Copied metadata.json to {self.config.metadata_json_dest}")

        except ShellExecutionError as e:
            # Write logs on failure too
            with open(log_path, 'w') as f:
                f.write(str(e))
                if hasattr(e, 'stderr') and e.stderr:
                    f.write(f"\n\nSTDERR:\n{e.stderr}")
                if hasattr(e, 'stdout') and e.stdout:
                    f.write(f"\n\nSTDOUT:\n{e.stdout}")

            raise OpenShiftInstallerError(f"Failed to create ignition configs: {e}. Check {log_path} for details.")

    def install_cluster(self) -> None:
        """
        Install the OpenShift cluster.

        Equivalent to the 'install' target.

        Raises:
            OpenShiftInstallerError: If installation fails
        """
        self.ensure_installer()

        # Safety check if cluster is already installed (should be caught earlier)
        if self.config.is_cluster_installed():
            raise OpenShiftInstallerError(
                f"Cluster already installed. Found {self.config.install_log_path}"
            )

        # Backup install config
        if self.config.install_config_path.exists():
            backup_path = self.config.install_config_path.with_suffix(".yaml.back")
            shutil.copy2(self.config.install_config_path, backup_path)

        # Create ignition configs
        self.create_ignition_configs()

        # Install cluster with live output
        self.logger.info("Starting cluster installation...")
        filter_patterns = ['password', 'X-Auth-Token', 'UserData:']

        return_code = self.shell.run_command_with_live_output(
            [
                "time",
                str(self.config.openshift_installer_path),
                "create", "cluster",
                "--dir", str(self.config.cluster_path),
                "--log-level", "debug"
            ],
            filter_patterns=filter_patterns,
            log_file=self.config.install_log_path
        )

        if return_code != 0:
            raise OpenShiftInstallerError(f"Cluster installation failed with return code {return_code}")

        self.logger.info("Cluster installation completed successfully")

    def uninstall_cluster(self) -> None:
        """
        Uninstall the OpenShift cluster.

        Equivalent to the 'uninstall' target.

        Raises:
            OpenShiftInstallerError: If uninstallation fails
        """
        self.ensure_installer()

        # Check if cluster directory exists
        if not self.config.cluster_path.exists():
            raise OpenShiftInstallerError("Cluster not found")

        # Check if already uninstalled
        if self.config.is_cluster_uninstalled():
            self.logger.error(f"Found {self.config.uninstall_log_path}")
            raise OpenShiftInstallerError("Cluster already uninstalled")

        # Rename install.log to _install.log before starting uninstall
        if self.config.install_log_path.exists():
            self.logger.info(f"Renaming {self.config.install_log_path} to {self.config.renamed_install_log_path}")
            self.config.install_log_path.rename(self.config.renamed_install_log_path)

        self.logger.info("Starting cluster uninstallation...")

        return_code = self.shell.run_command_with_live_output(
            [
                "time",
                str(self.config.openshift_installer_path),
                "destroy", "cluster",
                "--dir", str(self.config.cluster_path),
                "--log-level", "debug"
            ],
            log_file=self.config.uninstall_log_path
        )

        if return_code != 0:
            raise OpenShiftInstallerError(f"Cluster uninstallation failed with return code {return_code}")

        self.logger.info("Cluster uninstallation completed successfully")

        # Remove the renamed install log after successful uninstall
        if self.config.renamed_install_log_path.exists():
            self.logger.info(f"Removing {self.config.renamed_install_log_path}")
            self.config.renamed_install_log_path.unlink()

    def cleanup_cluster(self) -> None:
        """
        Clean up cluster files after uninstallation.

        Equivalent to the 'cleanup' target.

        Raises:
            OpenShiftInstallerError: If cleanup cannot be performed safely
        """
        # Check if uninstalled
        if not self.config.is_cluster_uninstalled():
            raise OpenShiftInstallerError(
                f"Could not find {self.config.uninstall_log_path}\\n"
                "Cluster not uninstalled"
            )

        # Check if metadata.json still exists (indicates incomplete destruction)
        if self.config.cluster_metadata_path.exists():
            raise OpenShiftInstallerError(
                f"{self.config.cluster_metadata_path} still exists\\n"
                "Cluster not fully destroyed by openshift-installer"
            )

        # Remove cluster directory
        shutil.rmtree(self.config.cluster_path)
        self.logger.info(f"Cleaned up cluster directory: {self.config.cluster_path}")

    def get_kubeconfig_info(self) -> Dict[str, str]:
        """
        Get kubeconfig information for the cluster.

        Equivalent to the 'kubeconfig' target.

        Returns:
            Dictionary with kubeconfig information

        Raises:
            OpenShiftInstallerError: If kubeconfig is not available
        """
        if not self.config.has_kubeconfig():
            raise OpenShiftInstallerError(
                f"Kubeconfig for {self.config.cluster_name} not found in {self.config.cluster_kubeconfig_path}"
            )

        return {
            "kubeconfig_path": str(self.config.cluster_kubeconfig_path),
            "export_command": f"export KUBECONFIG={self.config.cluster_kubeconfig_path}",
            "project_command": f"project {self.config.cluster_name}"
        }

    def print_kubeconfig_info(self) -> None:
        """Print kubeconfig information to console."""
        try:
            info = self.get_kubeconfig_info()
            print("Command:")
            print(info["export_command"])
            print(info["project_command"])
        except OpenShiftInstallerError as e:
            self.logger.error(str(e))
            raise
