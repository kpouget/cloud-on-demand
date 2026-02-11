# IBM Cloud Linux GPU VM Manager

A Python script for managing IBM Cloud Linux VMs with L4 GPU support and persistent storage, designed for ML/AI workloads.

## Features

- **GPU Support**: Creates VMs with NVIDIA L4 GPUs for ML/AI workloads
- **Persistent Storage**: Preserves data when shutting down VMs to save costs
- **Automated Setup**: Installs packages, creates users, and configures GPU drivers
- **Fedora Linux**: Uses latest Fedora with CUDA toolkit pre-installed
- **State Management**: Tracks VM and resource state across operations
- **Cost Optimization**: Shutdown VMs while preserving volumes/data

## Quick Start

### 1. Prerequisites

Install IBM Cloud CLI and authenticate:
```bash
# Install IBM Cloud CLI
curl -fsSL https://clis.cloud.ibm.com/install/linux | sh

# Login to IBM Cloud
ibmcloud login
ibmcloud plugin install vpc-infrastructure
```

Install Python dependencies:
```bash
pip install -r requirements.txt
```

### 2. Configuration

Copy and configure secrets:
```bash
cp .env.secret.template .env.secret
# Edit .env.secret with your IBM Cloud API key and VM credentials
```

Review and customize `config.yaml` for your needs:
- GPU instance profile (default: `gx3-16x1x80` with L4 GPU)
- Packages to install
- User configuration
- Region/zone settings

### 3. Create VM

```bash
# Create new GPU VM with Fedora and L4 GPU
python ibm_vm_manager.py create

# View VM information
python ibm_vm_manager.py info
```

### 4. Use VM

SSH into your VM:
```bash
# Using generated SSH key
ssh -i ml-gpu-vm-ssh-key mluser@<vm-ip>

# Or using password
ssh mluser@<vm-ip>
```

### 5. Shutdown (Preserve Data)

```bash
# Shutdown VM but keep volume (saves money)
python ibm_vm_manager.py destroy-vm

# Later: restart VM with same data
python ibm_vm_manager.py recreate
```

## VM Configuration

### GPU Support

The VM comes with:
- NVIDIA L4 GPU (24GB VRAM)
- NVIDIA drivers and CUDA toolkit
- Docker with GPU support
- PyTorch and TensorFlow GPU support

### Pre-installed Packages

Default packages include:
- **Development**: git, vim, gcc, cmake, python3, nodejs
- **GPU/ML**: nvidia-driver, cuda-toolkit, docker
- **Python ML**: torch, tensorflow, jupyter, numpy, pandas
- **Utilities**: htop, tmux, curl, wget

Customize the package list in `config.yaml`.

### User Setup

Creates a user with:
- Username/password from `.env.secret`
- Sudo privileges
- Docker group membership
- GPU access permissions
- SSH key authentication

## Commands

### VM Lifecycle

```bash
# Create new VM with GPU and persistent volume
python ibm_vm_manager.py create

# Get VM status and connection info
python ibm_vm_manager.py info

# Shutdown VM but preserve volume/data
python ibm_vm_manager.py destroy-vm

# Recreate VM using existing volume
python ibm_vm_manager.py recreate

# Delete everything (VM + volume + data)
python ibm_vm_manager.py destroy-all
```

### Configuration Options

```bash
# Override default settings
python ibm_vm_manager.py create \
  --project-name "my-ml-project" \
  --region "eu-gb" \
  --zone "eu-gb-1" \
  --instance-profile "gx3-32x1x160" \
  --vm-username "researcher" \
  --packages python3 jupyter docker

# Auto-confirm destructive operations
python ibm_vm_manager.py destroy-all --yes
```

## GPU Instance Profiles

Available GPU profiles on IBM Cloud:

| Profile | vCPUs | RAM | GPU | VRAM | Use Case |
|---------|--------|-----|-----|------|----------|
| `gx3-16x1x80` | 16 | 80GB | 1x L4 | 24GB | Single model training |
| `gx3-32x1x160` | 32 | 160GB | 1x L4 | 24GB | Large model training |
| `gx3-48x2x240` | 48 | 240GB | 2x L4 | 48GB | Multi-GPU training |

## Cost Management

### Typical Costs (US South)
- `gx3-16x1x80`: ~$1.20/hour when running
- Volume storage: ~$0.10/GB/month
- Floating IP: ~$8/month

### Cost Optimization Tips

1. **Use destroy-vm, not destroy-all**: Preserves your data and environment setup
2. **Monitor usage**: Use `ibmcloud billing usage` to track costs
3. **Right-size**: Start with smaller profiles and scale up if needed
4. **Shutdown when idle**: VM billing stops when destroyed, volume billing continues

## Troubleshooting

### Common Issues

**Authentication Error**:
```bash
# Check IBM Cloud CLI login
ibmcloud account show

# Refresh authentication
ibmcloud login --apikey YOUR_API_KEY
```

**GPU Not Available**:
```bash
# Check GPU profiles in your region
ibmcloud is instance-profiles --resource-group-name default | grep gx3

# Try different region if needed
python ibm_vm_manager.py create --region us-east --zone us-east-1
```

**SSH Connection Issues**:
```bash
# Check VM status
python ibm_vm_manager.py info

# Test connectivity
ping <vm-ip>
telnet <vm-ip> 22
```

**Package Installation Failures**:
- Check `cloud-init` logs on the VM: `sudo journalctl -u cloud-init`
- Packages install via cloud-init may take 5-10 minutes after VM creation

### Logs and State

- VM state: `var/state/ml-gpu-vm_state.json`
- Logs: `var/logs/ml-gpu-vm.log`
- Generated files: `generated/host` (VM IP address)

## Configuration Files

### `.env.secret` (Required)
```bash
IBM_API_KEY=your_ibm_api_key
VM_USERNAME=mluser
VM_PASSWORD=SecurePassword123!
SSH_PUBLIC_KEY=ssh-rsa AAAAB3... (optional)
```

### `config.yaml` (Optional)
```yaml
project_name: "my-ml-project"
region: "us-south"
zone: "us-south-1"
instance_profile: "gx3-16x1x80"
packages:
  - git
  - python3-pytorch
  - jupyter
```

## Advanced Usage

### Custom User Data

Modify the user data script in `VMConfig._generate_user_data_script()` to:
- Install additional software
- Configure development environments
- Set up ML frameworks
- Download datasets

### Multi-Region Deployment

```bash
# Deploy in different regions
python ibm_vm_manager.py create --region us-east --zone us-east-1
python ibm_vm_manager.py create --region eu-gb --zone eu-gb-1
```

### Integration with ML Workflows

```bash
# Create VM for experiment
python ibm_vm_manager.py create --project-name "experiment-1"

# Run training (on VM)
ssh mluser@<vm-ip> "cd workspace && python train.py"

# Preserve results and shutdown
ssh mluser@<vm-ip> "tar czf results.tar.gz workspace/results/"
python ibm_vm_manager.py destroy-vm

# Later: restore for analysis
python ibm_vm_manager.py recreate --project-name "experiment-1"
```

## Security Notes

- VM has public IP - configure security groups appropriately
- Default security group allows SSH (22), HTTP (80), HTTPS (443), Jupyter (8888)
- SSH key authentication recommended over password-only
- Consider VPN or private connectivity for production workloads

## Support

For issues:
1. Check logs in `var/logs/`
2. Verify IBM Cloud CLI authentication
3. Check quota limits: `ibmcloud is quotas`
4. Review IBM Cloud status page for service issues