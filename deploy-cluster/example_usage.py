#!/usr/bin/env python3
"""
Example usage of the IBM cluster management Python API.

This shows how to use the cluster management classes programmatically
instead of using the CLI script.
"""

import logging
from cluster_manager import ClusterManager, CloudProvider, ClusterConfig

# Set up logging
logging.basicConfig(level=logging.INFO)

def main():
    """Example usage of the cluster management API."""

    # Example 1: Create cluster manager from environment
    print("=== Example 1: Using environment variables ===")
    manager = ClusterManager.from_environment(CloudProvider.IBM)
    manager.print_status()

    print("\n" + "="*60 + "\n")

    # Example 2: Create cluster manager with custom configuration
    print("=== Example 2: Using custom configuration ===")

    # Create custom configuration
    config = ClusterConfig(
        cluster_name="my-test-cluster",
        ocp_version="4.21.0",
        ibm_region="us-south",
        control_plane_machine_type="bx3d-8x32",
        compute_plane_machine_type="bx3d-4x20"
    )

    # Create cluster manager with custom config
    custom_manager = ClusterManager(config, CloudProvider.IBM)
    custom_manager.print_status()

    print("\n" + "="*60 + "\n")

    # Example 3: Get cluster information programmatically
    print("=== Example 3: Getting cluster info programmatically ===")

    info = custom_manager.status()
    print(f"Cluster Name: {info['cluster_name']}")
    print(f"Provider: {info.get('provider', 'N/A')}")
    print(f"IBM Region: {info.get('ibm_region', 'N/A')}")
    print(f"Control Plane Type: {info.get('control_plane_type', 'N/A')}")
    print(f"Is Installed: {info['is_installed']}")
    print(f"Has Kubeconfig: {info['has_kubeconfig']}")

    print("\n" + "="*60 + "\n")

    # Example 4: Configuration validation
    print("=== Example 4: Configuration validation ===")

    try:
        # This will validate the configuration
        is_valid = custom_manager.validate_config()
        print(f"Configuration is valid: {is_valid}")
    except Exception as e:
        print(f"Configuration validation failed: {e}")

    print("\n" + "="*60 + "\n")

    # Example 5: Show how to use the convenient factory method
    print("=== Example 5: Using factory method ===")

    ibm_manager = ClusterManager.for_ibm(
        cluster_name="factory-test-cluster",
        ibm_region="ca-tor",
        ocp_version="4.21.0"
    )

    print(f"Factory-created cluster: {ibm_manager.config.cluster_name}")
    print(f"Cluster path: {ibm_manager.config.cluster_path}")

    # Get provider-specific info
    provider_info = ibm_manager.get_provider_info()
    print(f"Provider info: {provider_info}")


if __name__ == '__main__':
    main()