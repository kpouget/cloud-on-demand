"""
OpenShift Cluster Management Python Package

This package provides Python-based cluster management functionality
to replace the Makefile-based approach, with specific support for
IBM Cloud clusters.
"""

__version__ = "1.0.0"

from .cluster import ClusterManager, CloudProvider
from .config import ClusterConfig
from .installer import OpenShiftInstaller
from .providers.ibm import IBMClusterProvider

__all__ = [
    "ClusterManager",
    "CloudProvider",
    "ClusterConfig",
    "OpenShiftInstaller",
    "IBMClusterProvider"
]