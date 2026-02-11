#!/bin/bash
# IBM Cloud VM Manager Setup Script

set -e

echo "🚀 Setting up IBM Cloud VM Manager..."

# Check if Python 3 is available
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 is required but not installed."
    exit 1
fi

# Check if pip is available
if ! command -v pip3 &> /dev/null; then
    echo "❌ pip3 is required but not installed."
    exit 1
fi

# Install Python dependencies
echo "📦 Installing Python dependencies..."
pip3 install -r requirements.txt

# Check if IBM Cloud CLI is installed
if ! command -v ibmcloud &> /dev/null; then
    echo "⚠️  IBM Cloud CLI not found. Installing..."
    curl -fsSL https://clis.cloud.ibm.com/install/linux | sh

    echo "📋 Please run the following commands to complete setup:"
    echo "1. ibmcloud login"
    echo "2. ibmcloud plugin install vpc-infrastructure"
else
    echo "✅ IBM Cloud CLI found"

    # Check if VPC plugin is installed
    if ! ibmcloud plugin list | grep -q vpc-infrastructure; then
        echo "📦 Installing VPC Infrastructure plugin..."
        ibmcloud plugin install vpc-infrastructure
    fi
fi

# Create directories
echo "📁 Creating directory structure..."
mkdir -p var/logs var/state generated

# Check if .env.secret exists
if [ ! -f ".env.secret" ]; then
    echo "⚠️  Creating .env.secret from template..."
    cp .env.secret.template .env.secret
    echo "📝 Please edit .env.secret with your IBM Cloud credentials:"
    echo "   - IBM_API_KEY: Get from https://cloud.ibm.com/iam/apikeys"
    echo "   - VM_USERNAME: Username for the VM user"
    echo "   - VM_PASSWORD: Password for the VM user"
    echo "   - SSH_PUBLIC_KEY: (optional) Your SSH public key"
else
    echo "✅ .env.secret already exists"
fi

# Verify IBM Cloud authentication
echo "🔐 Checking IBM Cloud authentication..."
if ibmcloud account show &> /dev/null; then
    echo "✅ IBM Cloud authentication verified"

    # Show current account info
    echo "📋 Current IBM Cloud account:"
    ibmcloud account show

    # Check VPC service availability
    echo "🌐 Checking VPC service availability..."
    if ibmcloud is regions &> /dev/null; then
        echo "✅ VPC service accessible"

        # Show available regions
        echo "📍 Available regions:"
        ibmcloud is regions | head -10
    else
        echo "⚠️  VPC service not accessible. Please check your permissions."
    fi
else
    echo "⚠️  IBM Cloud authentication required. Please run:"
    echo "   ibmcloud login"
    echo "   Or use API key: ibmcloud login --apikey YOUR_API_KEY"
fi

# Verify configuration
echo "🔍 Validating configuration..."
if [ -f "config.yaml" ]; then
    echo "✅ config.yaml found"
else
    echo "⚠️  config.yaml not found (using defaults)"
fi

# Test VM manager import
echo "🧪 Testing VM manager import..."
if python3 -c "from ibm_vm_manager import IBMCloudVMManager; print('✅ Import successful')" 2>/dev/null; then
    echo "✅ IBM Cloud VM Manager ready"
else
    echo "❌ Import failed. Please check dependencies and try again."
    exit 1
fi

echo ""
echo "🎉 Setup complete!"
echo ""
echo "📋 Next steps:"
echo "1. Edit .env.secret with your credentials"
echo "2. Review and customize config.yaml if needed"
echo "3. Create your first VM: python3 ibm_vm_manager.py create"
echo ""
echo "💡 Quick start:"
echo "   python3 ibm_vm_manager.py create    # Create VM"
echo "   python3 ibm_vm_manager.py info      # Check status"
echo "   python3 ibm_vm_manager.py destroy-vm # Shutdown (preserve data)"
echo "   python3 ibm_vm_manager.py recreate  # Restart with same data"
echo "   python3 ibm_vm_manager.py destroy-all # Delete everything"