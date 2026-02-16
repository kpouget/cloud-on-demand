#!/usr/bin/env python3
"""
IBM OpenShift Cluster Management CLI

This script provides a command-line interface for managing OpenShift
clusters on IBM Cloud, replacing the Makefile-based approach.

Usage:
    ./ibm_cluster.py status
    ./ibm_cluster.py deploy
    ./ibm_cluster.py uninstall
    ./ibm_cluster.py cleanup
    ./ibm_cluster.py kubeconfig
"""

import argparse
import logging
import sys
import os
from pathlib import Path

# Add the current directory to Python path for imports
sys.path.insert(0, str(Path(__file__).parent))

from cluster_manager import ClusterManager, CloudProvider
from cluster_manager.config import ClusterConfig
from cluster_manager.cluster import ClusterManagerError


def setup_logging(verbose: bool = False) -> None:
    """Set up logging configuration."""
    level = logging.DEBUG if verbose else logging.INFO
    format_string = '%(asctime)s - %(name)s - %(levelname)s - %(message)s' if verbose else '%(levelname)s: %(message)s'

    logging.basicConfig(
        level=level,
        format=format_string,
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # Reduce noise from some libraries
    if not verbose:
        logging.getLogger('urllib3').setLevel(logging.WARNING)


def validate_environment() -> None:
    """Validate mandatory environment variables before any operations."""
    missing_vars = []

    # Check for mandatory IBM Cloud API key
    if not os.getenv('IC_API_KEY'):
        missing_vars.append('IC_API_KEY')

    if missing_vars:
        logging.error("Missing required environment variables:")
        for var in missing_vars:
            logging.error(f"  - {var}")

        logging.error("\nRequired setup for IBM Cloud deployment:")
        logging.error("  export IC_API_KEY='your-ibm-cloud-api-key'")
        logging.error("\nTo get your IBM Cloud API key:")
        logging.error("  1. Login to IBM Cloud Console")
        logging.error("  2. Go to Manage > Access (IAM) > API keys")
        logging.error("  3. Create an API key with appropriate permissions")

        sys.exit(1)

    logging.debug("Environment validation passed: IC_API_KEY is set")


def create_cluster_manager(args) -> ClusterManager:
    """Create and configure cluster manager from command line arguments."""
    config_overrides = {}

    # Override configuration from command line arguments
    if args.cluster_name:
        config_overrides['cluster_name'] = args.cluster_name

    if args.ocp_version:
        config_overrides['ocp_version'] = args.ocp_version

    if args.ibm_region:
        config_overrides['ibm_region'] = args.ibm_region

    if args.control_plane_type:
        config_overrides['control_plane_machine_type'] = args.control_plane_type

    if args.compute_plane_type:
        config_overrides['compute_plane_machine_type'] = args.compute_plane_type

    if args.cluster_path:
        config_overrides['cluster_path'] = Path(args.cluster_path)

    # Create cluster manager
    if config_overrides:
        # Create config with overrides - pass overrides directly to from_environment
        manager = ClusterManager.from_environment(CloudProvider.IBM, **config_overrides)
    else:
        # Create from environment
        manager = ClusterManager.from_environment(CloudProvider.IBM)

    return manager


def cmd_status(args) -> int:
    """Handle status command."""
    try:
        manager = create_cluster_manager(args)
        manager.print_status()
        return 0
    except Exception as e:
        logging.error(f"Status check failed: {e}")
        return 1


def cmd_deploy(args) -> int:
    """Handle deploy command."""
    try:
        manager = create_cluster_manager(args)

        # Deploy cluster (prerequisites are validated globally)
        manager.deploy(skip_confirmations=args.yes)

        logging.info("Deployment completed successfully!")
        return 0

    except ClusterManagerError as e:
        logging.error(f"Deployment failed: {e}")
        return 1
    except KeyboardInterrupt:
        logging.warning("Deployment interrupted by user")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during deployment: {e}")
        return 1


def cmd_uninstall(args) -> int:
    """Handle uninstall command."""
    try:
        manager = create_cluster_manager(args)

        # Confirm uninstallation unless skipped
        if not args.yes:
            cluster_name = manager.config.cluster_name
            response = input(f"Are you sure you want to uninstall cluster '{cluster_name}'? [y/N]: ")
            if response.lower() not in ['y', 'yes']:
                logging.info("Uninstallation cancelled")
                return 0

        manager.uninstall()

        logging.info("Uninstallation completed successfully!")
        return 0

    except ClusterManagerError as e:
        logging.error(f"Uninstallation failed: {e}")
        return 1
    except KeyboardInterrupt:
        logging.warning("Uninstallation interrupted by user")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during uninstallation: {e}")
        return 1


def cmd_cleanup(args) -> int:
    """Handle cleanup command."""
    try:
        manager = create_cluster_manager(args)

        # Confirm cleanup unless skipped
        if not args.yes:
            cluster_name = manager.config.cluster_name
            response = input(f"Are you sure you want to cleanup cluster '{cluster_name}' files? [y/N]: ")
            if response.lower() not in ['y', 'yes']:
                logging.info("Cleanup cancelled")
                return 0

        manager.cleanup()

        logging.info("Cleanup completed successfully!")
        return 0

    except ClusterManagerError as e:
        logging.error(f"Cleanup failed: {e}")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during cleanup: {e}")
        return 1


def cmd_kubeconfig(args) -> int:
    """Handle kubeconfig command."""
    try:
        manager = create_cluster_manager(args)
        manager.print_kubeconfig_info()
        return 0
    except Exception as e:
        logging.error(f"Failed to get kubeconfig info: {e}")
        return 1


def cmd_config_new(args) -> int:
    """Handle config-new command."""
    try:
        manager = create_cluster_manager(args)
        manager.create_install_config()

        logging.info("Install configuration created successfully!")
        logging.info(f"Location: {manager.config.install_config_path}")
        logging.info("Please customize it with your pull secret and SSH key,")
        logging.info(f"then copy it to: {manager.config.base_install_config}")

        return 0

    except ClusterManagerError as e:
        logging.error(f"Config creation failed: {e}")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during config creation: {e}")
        return 1


def cmd_config_prepare(args) -> int:
    """Handle config-prepare command."""
    try:
        manager = create_cluster_manager(args)
        manager.prepare_base_config()
        manager.configure_provider_settings()

        if args.show_diff:
            manager.show_config_diff()

        logging.info("Configuration prepared successfully!")
        return 0

    except ClusterManagerError as e:
        logging.error(f"Config preparation failed: {e}")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during config preparation: {e}")
        return 1


def cmd_config_validate(args) -> int:
    """Handle config-validate command."""
    try:
        manager = create_cluster_manager(args)
        is_valid = manager.validate_config()

        if is_valid:
            logging.info("Configuration validation passed")
            return 0
        else:
            logging.error("Configuration validation failed")
            return 1

    except Exception as e:
        logging.error(f"Validation error: {e}")
        return 1


def cmd_manifests(args) -> int:
    """Handle manifests command."""
    try:
        manager = create_cluster_manager(args)
        manager.create_manifests()

        logging.info("Manifests created successfully!")
        return 0

    except ClusterManagerError as e:
        logging.error(f"Manifest creation failed: {e}")
        return 1
    except Exception as e:
        logging.error(f"Unexpected error during manifest creation: {e}")
        return 1


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="IBM OpenShift Cluster Management CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s status                    Show cluster status
  %(prog)s deploy                    Deploy a new cluster
  %(prog)s deploy -y                 Deploy without confirmations
  %(prog)s uninstall                 Uninstall cluster
  %(prog)s uninstall -y              Uninstall without confirmations
  %(prog)s cleanup                   Clean up cluster files
  %(prog)s kubeconfig                Show kubeconfig commands

  %(prog)s config-new                Create new install config
  %(prog)s config-prepare            Prepare and configure install config
  %(prog)s config-validate           Validate install config
  %(prog)s manifests                 Create cluster manifests

Configuration can be set via environment variables:
  CLUSTER_NAME, OCP_VERSION, IBM_REGION, IC_API_KEY,
  CONTROL_PLANE_MACHINE_TYPE, COMPUTE_PLANE_MACHINE_TYPE

Use -y to skip all confirmation prompts for automated deployments.
        """
    )

    # Global options
    parser.add_argument('-v', '--verbose', action='store_true',
                       help='Enable verbose logging')
    parser.add_argument('-y', '--yes', action='store_true',
                       help='Skip all confirmation prompts')
    parser.add_argument('--cluster-name', metavar='NAME',
                       help='Cluster name (overrides CLUSTER_NAME)')
    parser.add_argument('--ocp-version', metavar='VERSION',
                       help='OpenShift version (overrides OCP_VERSION)')
    parser.add_argument('--ibm-region', metavar='REGION',
                       help='IBM Cloud region (overrides IBM_REGION)')
    parser.add_argument('--control-plane-type', metavar='TYPE',
                       help='Control plane machine type')
    parser.add_argument('--compute-plane-type', metavar='TYPE',
                       help='Compute plane machine type')
    parser.add_argument('--cluster-path', metavar='PATH',
                       help='Cluster directory path')

    # Subcommands
    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # Status command
    subparsers.add_parser('status', help='Show cluster status')

    # Deploy command
    subparsers.add_parser('deploy', help='Deploy a new cluster')

    # Uninstall command
    subparsers.add_parser('uninstall', help='Uninstall cluster')

    # Cleanup command
    subparsers.add_parser('cleanup', help='Clean up cluster files')

    # Kubeconfig command
    subparsers.add_parser('kubeconfig', help='Show kubeconfig information')

    # Configuration commands
    subparsers.add_parser('config-new', help='Create new install configuration')

    config_prepare_parser = subparsers.add_parser('config-prepare',
                                                 help='Prepare install configuration')
    config_prepare_parser.add_argument('--show-diff', action='store_true',
                                      help='Show configuration diff')

    subparsers.add_parser('config-validate', help='Validate install configuration')

    # Manifests command
    subparsers.add_parser('manifests', help='Create cluster manifests')

    # Parse arguments
    args = parser.parse_args()

    # Set up logging
    setup_logging(args.verbose)

    # Handle command
    if not args.command:
        parser.print_help()
        return 1

    # Validate mandatory environment variables for all IBM Cloud operations
    validate_environment()

    # Command mapping
    commands = {
        'status': cmd_status,
        'deploy': cmd_deploy,
        'uninstall': cmd_uninstall,
        'cleanup': cmd_cleanup,
        'kubeconfig': cmd_kubeconfig,
        'config-new': cmd_config_new,
        'config-prepare': cmd_config_prepare,
        'config-validate': cmd_config_validate,
        'manifests': cmd_manifests,
    }

    if args.command in commands:
        return commands[args.command](args)
    else:
        logging.error(f"Unknown command: {args.command}")
        return 1


if __name__ == '__main__':
    sys.exit(main())
