# OpenShift Cluster Management - Python Implementation

This directory contains a Python-based implementation for managing OpenShift clusters, specifically focused on IBM Cloud deployments. It replaces the original Makefile-based approach with a more maintainable, testable, and feature-rich Python solution.

## Features

- **Modular Architecture**: Clean separation between configuration, installation, and cloud provider logic
- **Type Safety**: Type hints and validation throughout
- **Better Error Handling**: Structured exception handling with informative error messages
- **Comprehensive Logging**: Detailed logging for troubleshooting and monitoring
- **Configuration Management**: Flexible configuration via environment variables or command line
- **YAML Manipulation**: Native Python YAML processing (replaces `yq` dependency)
- **Interactive Workflows**: User confirmation prompts and interactive configuration

## Quick Start

### Prerequisites

1. **Python 3.8+** with pip
2. **IBM Cloud CLI tools**:
   - `oc` (OpenShift CLI)
   - `ccoctl` (Cloud Credential Operator CLI)
3. **Environment Variables**:
   - `IC_API_KEY`: IBM Cloud API key (required)

### Installation

```bash
# Install Python dependencies
pip install -r requirements.txt

# Ensure the CLI script is executable
chmod +x ibm_cluster.py
```

### Basic Usage

```bash
# Show cluster status
./ibm_cluster.py status

# Deploy a new cluster
./ibm_cluster.py deploy

# Show kubeconfig information
./ibm_cluster.py kubeconfig

# Uninstall cluster
./ibm_cluster.py uninstall

# Clean up cluster files
./ibm_cluster.py cleanup
```

## Configuration

### Environment Variables

The system can be configured using environment variables (compatible with the original Makefile approach):

```bash
export CLUSTER_NAME="my-cluster"
export OCP_VERSION="4.21.0"
export IBM_REGION="ca-tor"
export IC_API_KEY="your-ibm-api-key"
export CONTROL_PLANE_MACHINE_TYPE="bx3d-4x20"
export COMPUTE_PLANE_MACHINE_TYPE="bx3d-4x20"
```

### Command Line Options

You can also override configuration via command line:

```bash
./ibm_cluster.py --cluster-name my-test-cluster \
                 --ocp-version 4.20.0 \
                 --ibm-region us-south \
                 deploy
```

## Workflow Comparison

### Original Makefile Workflow
```bash
make cluster_ibm
# which runs: make all → has_installer → config_base_install → config_ibm → diff → manifest → manifest_ibm → install → kubeconfig
```

### New Python Workflow
```bash
./ibm_cluster.py deploy
# which performs: validate_prerequisites → prepare_base_install_config → configure_ibm_settings → show_config_diff → create_manifests → create_ibm_manifests → install_cluster → print_kubeconfig_info
```

## Architecture

### Core Components

- **`ClusterConfig`** (`config.py`): Configuration management and validation
- **`OpenShiftInstaller`** (`installer.py`): OpenShift installer operations
- **`IBMClusterProvider`** (`providers/ibm.py`): IBM Cloud specific functionality
- **`ClusterManager`** (`cluster.py`): Main orchestration and workflow management
- **`YAMLManager`** (`utils/yaml_utils.py`): YAML file manipulation (replaces `yq`)
- **`ShellExecutor`** (`utils/shell.py`): Safe shell command execution

## Commands Reference

### Core Commands

| Command | Description | Makefile Equivalent |
|---------|-------------|-------------------|
| `status` | Show cluster status | `make all` |
| `deploy` | Deploy new cluster | `make cluster_ibm` |
| `uninstall` | Uninstall cluster | `make uninstall` |
| `cleanup` | Clean up files | `make cleanup` |
| `kubeconfig` | Show kubeconfig info | `make kubeconfig` |

### Configuration Commands

| Command | Description | Makefile Equivalent |
|---------|-------------|-------------------|
| `config-new` | Create new install config | `make config_new_install` |
| `config-prepare` | Prepare install config | `make config_base_install` |
| `config-validate` | Validate configuration | (new feature) |
| `manifests` | Create manifests | `make manifest` |

## Examples

### Deploy a Test Cluster

```bash
# Set required environment
export IC_API_KEY="your-api-key"

# Deploy with custom settings
./ibm_cluster.py --cluster-name test-cluster-001 \
                 --ibm-region us-east \
                 deploy
```

### Complete Cleanup

```bash
# Uninstall cluster
./ibm_cluster.py uninstall --force

# Remove all files
./ibm_cluster.py cleanup --force
```

## Troubleshooting

### Debug Mode

Enable verbose logging for detailed troubleshooting:

```bash
./ibm_cluster.py --verbose deploy
```