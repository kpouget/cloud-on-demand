#!/usr/bin/env python3
"""
IBM Cloud Linux VM Manager with GPU and Persistent Disk Support

This script manages IBM Cloud VMs with L4 GPU for ML/AI workloads.
Features:
- Create VM with L4 GPU and Fedora Linux
- Install custom packages on creation
- Create user accounts
- Shutdown VM while preserving disk
- Recreate VM using existing disk
- Complete resource cleanup

Requirements:
- IBM Cloud CLI installed and authenticated
- Python packages: ibm-cloud-sdk-core, ibm-vpc, ibm-cloud-security-advisor, paramiko
"""

import json
import os
import sys
import time
import logging
import argparse
import yaml
import subprocess
import base64
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
from dotenv import load_dotenv

# IBM Cloud SDK imports
try:
    from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
    from ibm_vpc import VpcV1
    from ibm_platform_services import ResourceManagerV2, ResourceControllerV2
except ImportError as e:
    print(f"Error: Missing required IBM Cloud SDK packages. Install with:")
    print("pip install ibm-cloud-sdk-core ibm-vpc ibm-platform-services python-dotenv pyyaml paramiko")
    sys.exit(1)


def load_secrets() -> Dict[str, str]:
    """Load secrets from .env.secret file"""
    secret_file = '.env.secret'

    if not os.path.exists(secret_file):
        print(f"ERROR: {secret_file} file not found!")
        print(f"Create {secret_file} with the following content:")
        print("VM_USERNAME=your_vm_username")
        print("VM_PASSWORD=your_vm_password")
        print("SSH_PUBLIC_KEY=your_ssh_public_key")
        print("")
        print("For security reasons, no default credentials are provided.")
        print("Also set the IC_API_KEY environment variable with your IBM Cloud API key.")
        sys.exit(1)

    load_dotenv(secret_file)

    vm_username = os.getenv('VM_USERNAME')
    vm_password = os.getenv('VM_PASSWORD')
    ssh_public_key = os.getenv('SSH_PUBLIC_KEY')

    missing_vars = []
    if not vm_username:
        missing_vars.append('VM_USERNAME')
    if not vm_password:
        missing_vars.append('VM_PASSWORD')

    if missing_vars:
        print(f"ERROR: Required environment variables missing in {secret_file}:")
        for var in missing_vars:
            print(f"  - {var}")
        print("")
        print("Please add all required variables to your .env.secret file.")
        print("SSH_PUBLIC_KEY is optional - will generate if not provided.")
        sys.exit(1)

    return {
        'vm_username': vm_username,
        'vm_password': vm_password,
        'ssh_public_key': ssh_public_key
    }


def load_config() -> Dict:
    """Load configuration from config.yaml file"""
    config_file = 'config.yaml'
    if os.path.exists(config_file):
        with open(config_file, 'r') as f:
            return yaml.safe_load(f)
    else:
        print(f"Warning: {config_file} not found. Using default configuration.")
        return {}


@dataclass
class VMConfig:
    """VM Configuration Parameters"""
    project_name: str = None
    region: str = None
    zone: str = None
    instance_profile: str = None
    image_name: str = None
    packages: List[str] = None
    gpu_required: bool = None
    tags: Dict[str, str] = None
    vm_username: str = None
    vm_password: str = None
    ssh_public_key: str = None
    api_key: str = None
    user_data_script: str = None

    def __post_init__(self):
        # Load configuration from files
        config_data = load_config()
        secrets_data = load_secrets()

        # Apply configuration values with fallbacks
        self.project_name = self.project_name or config_data.get('project_name', 'ml-gpu-vm')
        self.region = self.region or config_data.get('region', 'us-south')
        self.zone = self.zone or config_data.get('zone', 'us-south-1')

        # L4 GPU instance profile - using gx3-16x1x80 or similar with L4
        self.instance_profile = self.instance_profile or config_data.get('instance_profile', 'gx3-16x1x80')

        # Linux image - force Ubuntu for stability
        self.image_name = self.image_name or config_data.get('image_name', 'ibm-ubuntu-22-04-minimal-amd64-3')

        self.gpu_required = self.gpu_required if self.gpu_required is not None else config_data.get('gpu_required', True)

        # Load API key from environment
        self.api_key = self.api_key or os.getenv('IC_API_KEY')
        if not self.api_key:
            print("ERROR: IC_API_KEY environment variable is required!")
            print("Set it with: export IC_API_KEY=your_ibm_api_key")
            print("Or get your API key from: https://cloud.ibm.com/iam/apikeys")
            sys.exit(1)

        # Load credentials from secrets
        self.vm_username = self.vm_username or secrets_data['vm_username']
        self.vm_password = self.vm_password or secrets_data['vm_password']
        self.ssh_public_key = self.ssh_public_key or secrets_data.get('ssh_public_key')

        # Package installation list
        if self.packages is None:
            self.packages = config_data.get('packages', [
                'git', 'curl', 'wget', 'htop', 'tmux', 'vim',
                'python3', 'python3-pip', 'python3-venv',
                'nvidia-driver', 'nvidia-utils', 'cuda',
                'docker', 'podman'
            ])

        # Handle tags
        if self.tags is None:
            self.tags = config_data.get('tags', {
                'project': 'ml-gpu',
                'user': 'ai-researcher',
                'purpose': 'gpu-computing'
            })

        # Generate user data script
        self._generate_user_data_script()

    def _generate_user_data_script(self):
        """Generate cloud-init user data script for VM setup"""
        ssh_key_line = f"      - {self.ssh_public_key}" if self.ssh_public_key else ""

        self.user_data_script = f"""#cloud-config
# Create the user and inject the SSH key for reliable access
users:
  - name: {self.vm_username}
    groups: [wheel, sudo]
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
{ssh_key_line}

# Disable password authentication for security
ssh_pwauth: false

# Simple diagnostic command to verify cloud-init execution
runcmd:
  - echo "Cloud-init execution successful." > /home/{self.vm_username}/cloud_init_test.txt
  - chown {self.vm_username}:{self.vm_username} /home/{self.vm_username}/cloud_init_test.txt
"""


@dataclass
class VMState:
    """VM State tracking"""
    vm_name: str
    resource_group: str
    vpc_id: str
    subnet_id: str
    security_group_id: str
    instance_id: str
    volume_id: str
    floating_ip_id: str
    created_at: str
    vm_exists: bool = False


class IBMCloudVMManager:
    """IBM Cloud VM Manager with GPU and persistent disk support"""

    def __init__(self, config: VMConfig):
        self.config = config

        # Initialize IBM Cloud authentication
        self.authenticator = IAMAuthenticator(config.api_key)
        self.vpc_client = VpcV1(authenticator=self.authenticator)
        self.vpc_client.set_service_url(f'https://{config.region}.iaas.cloud.ibm.com/v1')

        # Resource management
        self.resource_manager = ResourceManagerV2(authenticator=self.authenticator)
        self.resource_controller = ResourceControllerV2(authenticator=self.authenticator)

        # Ensure var directories exist
        self._ensure_var_directories()

        # Setup logging first (needed by _load_state)
        self._setup_logging()

        # State file for persistence
        self.state_file = f"var/state/{config.project_name}_state.json"
        self.state = self._load_state()

    def _ensure_var_directories(self):
        """Create var and generated directories if they don't exist"""
        var_dirs = ['var', 'var/logs', 'var/state', 'generated']
        for var_dir in var_dirs:
            if not os.path.exists(var_dir):
                os.makedirs(var_dir, exist_ok=True)

    def _setup_logging(self):
        """Setup logging configuration"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(f"var/logs/{self.config.project_name}.log"),
                logging.StreamHandler(sys.stdout)
            ]
        )

        # Reduce IBM SDK logging verbosity
        logging.getLogger('ibm_cloud_sdk_core').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)

        self.logger = logging.getLogger(__name__)

    def _load_state(self) -> Optional[VMState]:
        """Load VM state from file"""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, 'r') as f:
                    content = f.read().strip()
                    if not content:
                        self.logger.warning(f"State file is empty, removing it")
                        os.remove(self.state_file)
                        return None
                    data = json.loads(content)
                    return VMState(**data)
            except (json.JSONDecodeError, TypeError) as e:
                self.logger.warning(f"Could not load state file: {e}")
                self.logger.info(f"Removing corrupted state file: {self.state_file}")
                try:
                    os.remove(self.state_file)
                except:
                    pass
                return None
            except Exception as e:
                self.logger.warning(f"Unexpected error loading state file: {e}")
        return None

    def _save_state(self, state: VMState):
        """Save VM state to file"""
        try:
            with open(self.state_file, 'w') as f:
                json.dump(asdict(state), f, indent=2)
            self.state = state
        except Exception as e:
            self.logger.error(f"Could not save state: {e}")

    def _update_state(self, **kwargs):
        """Update current state with new values and save immediately"""
        if self.state:
            for key, value in kwargs.items():
                if hasattr(self.state, key):
                    setattr(self.state, key, value)
                else:
                    self.logger.warning(f"Unknown state attribute: {key}")
            self._save_state(self.state)
        else:
            # Create new state if none exists
            names = self._get_resource_names()
            self.state = VMState(
                vm_name=kwargs.get('vm_name', names['vm_name']),
                resource_group=kwargs.get('resource_group', names['resource_group']),
                vpc_id=kwargs.get('vpc_id', ''),
                subnet_id=kwargs.get('subnet_id', ''),
                security_group_id=kwargs.get('security_group_id', ''),
                instance_id=kwargs.get('instance_id', ''),
                volume_id=kwargs.get('volume_id', ''),
                floating_ip_id=kwargs.get('floating_ip_id', ''),
                created_at=kwargs.get('created_at', datetime.now().isoformat()),
                vm_exists=kwargs.get('vm_exists', False)
            )
            self._save_state(self.state)

    def _get_resource_names(self) -> Dict[str, str]:
        """Generate resource names based on project name"""
        base_name = self.config.project_name.replace('_', '-')
        return {
            'resource_group': f"{base_name}-rg",
            'vm_name': f"{base_name}-gpu-vm",
            'vpc_name': f"{base_name}-vpc",
            'subnet_name': f"{base_name}-subnet",
            'security_group_name': f"{base_name}-sg",
            'volume_name': f"{base_name}-volume",
            'floating_ip_name': f"{base_name}-fip"
        }

    def _format_duration(self, seconds: float) -> str:
        """Format duration in a human-readable way"""
        if seconds < 60:
            return f"{seconds:.1f} seconds"
        elif seconds < 3600:
            minutes = seconds / 60
            return f"{minutes:.1f} minutes ({seconds:.1f} seconds)"
        else:
            hours = seconds / 3600
            minutes = (seconds % 3600) / 60
            return f"{hours:.1f} hours, {minutes:.1f} minutes ({seconds:.1f} seconds)"

    def _log_operation_start(self, operation: str) -> float:
        """Log operation start and return start time"""
        start_time = time.time()
        self.logger.info(f"🚀 Starting {operation} at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        return start_time

    def _log_operation_end(self, operation: str, start_time: float):
        """Log operation completion with duration"""
        end_time = time.time()
        duration = end_time - start_time
        formatted_duration = self._format_duration(duration)
        self.logger.info(f"✅ {operation} completed in {formatted_duration}")

    def validate_configuration(self) -> bool:
        """Validate configuration before creating resources"""
        self.logger.info("🔍 Validating configuration...")

        # Check required files exist
        if not os.path.exists('.env.secret'):
            self.logger.error("❌ .env.secret not found")
            return False

        # Test IBM Cloud connectivity
        try:
            self.vpc_client.list_vpcs()
            self.logger.info("✅ IBM Cloud connectivity validated")
        except Exception as e:
            self.logger.error(f"❌ IBM Cloud connectivity failed: {e}")
            return False

        # Check GPU profile availability
        try:
            profiles = self.vpc_client.list_instance_profiles().get_result()
            gpu_profiles = [p for p in profiles['profiles']
                          if 'gpu' in p['name'].lower() or 'gx' in p['name'].lower()]

            if not any(p['name'] == self.config.instance_profile for p in gpu_profiles):
                self.logger.warning(f"⚠️ GPU profile '{self.config.instance_profile}' not found in available profiles")
                self.logger.info("Available GPU profiles:")
                for profile in gpu_profiles:
                    self.logger.info(f"  - {profile['name']}")
        except Exception as e:
            self.logger.warning(f"Could not validate GPU profile: {e}")

        if len(self.config.project_name) == 0:
            self.logger.error("❌ Project name cannot be empty")
            return False

        self.logger.info("✅ Configuration validation passed")
        return True

    def _validate_cloud_config(self):
        """Validate cloud-config YAML syntax before sending to IBM Cloud"""
        try:
            # Parse as YAML to check for syntax errors
            yaml.safe_load(self.config.user_data_script)
            self.logger.info("✅ Cloud-config YAML validation passed")
            return True
        except yaml.YAMLError as e:
            self.logger.error(f"❌ Cloud-config YAML syntax error: {e}")
            self.logger.error(f"Invalid YAML content:\n{self.config.user_data_script}")
            return False
        except Exception as e:
            self.logger.error(f"❌ Cloud-config validation failed: {e}")
            return False

    def _wait_for_ssh_port(self, ip_address: str, port: int = 22, timeout: int = 300):
        """Wait for SSH port to become available on the VM"""
        import socket

        ssh_start = self._log_operation_start(f"SSH port availability check for {ip_address}:{port}")

        start_time = time.time()
        max_attempts = timeout // 10  # Check every 10 seconds

        for attempt in range(max_attempts):
            try:
                # Test if SSH port is open
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5)  # 5 second timeout for connection attempt
                result = sock.connect_ex((ip_address, port))
                sock.close()

                if result == 0:
                    elapsed = time.time() - start_time
                    self.logger.info(f"✅ SSH port {port} is available on {ip_address}")
                    self._log_operation_end(f"SSH port availability check", ssh_start)
                    return True

            except Exception as e:
                self.logger.debug(f"SSH connection attempt {attempt + 1} failed: {e}")

            # Log progress every 30 seconds
            if attempt > 0 and attempt % 3 == 0:
                elapsed = time.time() - start_time
                self.logger.info(f"⏳ Still waiting for SSH port (attempt {attempt + 1}/{max_attempts}, elapsed: {self._format_duration(elapsed)})")

            time.sleep(10)

        # Timeout reached
        elapsed = time.time() - start_time
        self.logger.warning(f"⚠️ SSH port {port} not available after {self._format_duration(elapsed)}")
        self.logger.warning(f"VM may still be booting or cloud-init may be running")
        self.logger.info(f"You can try connecting manually: ssh {self.config.vm_username}@{ip_address}")
        return False

    def _verify_and_recover_vpc(self) -> str:
        """Find VPC by name (primary lookup method)"""
        names = self._get_resource_names()
        self.logger.info(f"🔍 Looking for VPC: {names['vpc_name']}")
        try:
            vpcs = self.vpc_client.list_vpcs().get_result()
            found_vpcs = [vpc for vpc in vpcs['vpcs'] if vpc['name'] == names['vpc_name']]
            if found_vpcs:
                vpc = found_vpcs[0]
                self.logger.info(f"✅ Found VPC: {vpc['name']} - {vpc['id']}")
                self._update_state(vpc_id=vpc['id'])
                return vpc['id']
            else:
                available_vpcs = [f"{vpc['name']} ({vpc['id']})" for vpc in vpcs['vpcs'][:5]]
                self.logger.error(f"Available VPCs: {available_vpcs}")
                raise ValueError(f"VPC '{names['vpc_name']}' not found in region {self.config.region}")
        except Exception as list_error:
            raise ValueError(f"Cannot list VPCs: {list_error}")

    def _verify_and_recover_subnet(self, vpc_id: str) -> str:
        """Find subnet by name (primary lookup method)"""
        names = self._get_resource_names()
        self.logger.info(f"🔍 Looking for subnet: {names['subnet_name']} in VPC {vpc_id}")
        try:
            subnets = self.vpc_client.list_subnets().get_result()
            found_subnets = [subnet for subnet in subnets['subnets']
                           if subnet['name'] == names['subnet_name'] and subnet['vpc']['id'] == vpc_id]
            if found_subnets:
                subnet = found_subnets[0]
                self.logger.info(f"✅ Found subnet: {subnet['name']} - {subnet['id']}")
                self._update_state(subnet_id=subnet['id'])
                return subnet['id']
            else:
                vpc_subnets = [f"{subnet['name']} ({subnet['id']})" for subnet in subnets['subnets']
                             if subnet['vpc']['id'] == vpc_id]
                self.logger.error(f"Subnets in VPC: {vpc_subnets}")
                raise ValueError(f"Subnet '{names['subnet_name']}' not found in VPC {vpc_id}")
        except Exception as list_error:
            raise ValueError(f"Cannot list subnets: {list_error}")

    def _verify_and_recover_security_group(self, vpc_id: str) -> str:
        """Find security group by name (primary lookup method)"""
        names = self._get_resource_names()
        self.logger.info(f"🔍 Looking for security group: {names['security_group_name']} in VPC {vpc_id}")
        try:
            security_groups = self.vpc_client.list_security_groups().get_result()
            found_sgs = [sg for sg in security_groups['security_groups']
                       if sg['name'] == names['security_group_name'] and sg['vpc']['id'] == vpc_id]
            if found_sgs:
                sg = found_sgs[0]
                self.logger.info(f"✅ Found security group: {sg['name']} - {sg['id']}")
                self._update_state(security_group_id=sg['id'])
                return sg['id']
            else:
                vpc_sgs = [f"{sg['name']} ({sg['id']})" for sg in security_groups['security_groups']
                         if sg['vpc']['id'] == vpc_id]
                self.logger.error(f"Security groups in VPC: {vpc_sgs}")
                raise ValueError(f"Security group '{names['security_group_name']}' not found in VPC {vpc_id}")
        except Exception as list_error:
            raise ValueError(f"Cannot list security groups: {list_error}")

    def _verify_and_recover_floating_ip(self) -> str:
        """Find floating IP by name (primary lookup method)"""
        names = self._get_resource_names()
        self.logger.info(f"🔍 Looking for floating IP: {names['floating_ip_name']}")
        try:
            floating_ips = self.vpc_client.list_floating_ips().get_result()
            found_fips = [fip for fip in floating_ips['floating_ips']
                        if fip['name'] == names['floating_ip_name']]
            if found_fips:
                fip = found_fips[0]
                self.logger.info(f"✅ Found floating IP: {fip['name']} - {fip['address']} ({fip['id']})")
                self._update_state(floating_ip_id=fip['id'])
                return fip['id']
            else:
                available_fips = [f"{fip['name']} - {fip['address']}" for fip in floating_ips['floating_ips'][:5]]
                self.logger.error(f"Available floating IPs: {available_fips}")
                raise ValueError(f"Floating IP '{names['floating_ip_name']}' not found in region {self.config.region}")
        except Exception as list_error:
            raise ValueError(f"Cannot list floating IPs: {list_error}")

    def check_resource_availability(self) -> bool:
        """Check if requested resources are available without creating them"""
        self.logger.info("🔍 Checking resource availability...")

        try:
            # Check instance profile availability in the zone
            self.logger.info(f"Checking instance profile '{self.config.instance_profile}' in zone '{self.config.zone}'...")

            # List instance profiles
            profiles_response = self.vpc_client.list_instance_profiles().get_result()
            available_profiles = [p['name'] for p in profiles_response['profiles']]

            if self.config.instance_profile not in available_profiles:
                self.logger.error(f"❌ Instance profile '{self.config.instance_profile}' not found")
                self.logger.info("Available profiles:")
                for profile in available_profiles:
                    self.logger.info(f"  - {profile}")
                return False

            # Get profile details
            profile_details = next(p for p in profiles_response['profiles'] if p['name'] == self.config.instance_profile)
            self.logger.info(f"✅ Profile found: {profile_details['name']}")
            self.logger.info(f"   vCPUs: {profile_details.get('vcpu_count', 'N/A')}")
            self.logger.info(f"   Memory: {profile_details.get('memory', 'N/A')} GB")
            if 'gpu_count' in profile_details:
                self.logger.info(f"   GPUs: {profile_details['gpu_count']}")

            # Check zone availability
            self.logger.info(f"Checking zone availability...")
            try:
                zones_response = self.vpc_client.list_region_zones(self.config.region).get_result()
                available_zones = [zone['name'] for zone in zones_response['zones']]

                if self.config.zone not in available_zones:
                    self.logger.error(f"❌ Zone '{self.config.zone}' not found in region '{self.config.region}'")
                    self.logger.info(f"Available zones in {self.config.region}:")
                    for zone in available_zones:
                        self.logger.info(f"  - {zone}")
                    return False

                self.logger.info(f"✅ Zone '{self.config.zone}' available")

            except Exception as e:
                self.logger.error(f"❌ Could not check zones for region '{self.config.region}': {e}")
                self.logger.info("💡 Check if the region name is correct")
                return False

            # Check quotas (if accessible)
            try:
                # Note: Quota checking might require additional permissions
                self.logger.info("Checking quotas...")
                # This might not be available in all accounts
                # quotas = self.vpc_client.list_quotas().get_result()
                # For now, just log that we're checking
                self.logger.info("💡 Tip: Check 'ibmcloud is quotas' manually if you encounter quota errors")
            except Exception as e:
                self.logger.debug(f"Could not check quotas: {e}")

            # Try to check capacity by attempting to get images (lightweight operation)
            self.logger.info("Checking basic VPC service availability...")
            images = self.vpc_client.list_images(visibility='public', limit=1).get_result()
            if not images['images']:
                self.logger.warning("⚠️ No public images available - this might indicate a service issue")
            else:
                self.logger.info("✅ VPC service responding normally")

            return True

        except Exception as e:
            self.logger.error(f"❌ Error checking resource availability: {e}")
            return False

    def _generate_ssh_keys(self) -> Tuple[str, str]:
        """Generate SSH key pair if not provided"""
        if self.config.ssh_public_key:
            self.logger.info("Using provided SSH public key")
            return None, self.config.ssh_public_key

        private_key_path = f"{self.config.project_name}-ssh-key"
        public_key_path = f"{private_key_path}.pub"

        if os.path.exists(private_key_path):
            self.logger.info(f"Using existing SSH key: {private_key_path}")
            with open(public_key_path, 'r') as f:
                public_key = f.read().strip()
            return private_key_path, public_key

        self.logger.info("🔑 Generating new SSH key pair...")
        try:
            subprocess.run([
                'ssh-keygen', '-t', 'rsa', '-b', '4096',
                '-C', f'{self.config.vm_username}@{self.config.project_name}',
                '-f', private_key_path,
                '-N', ''  # No passphrase
            ], check=True, capture_output=True)

            os.chmod(private_key_path, 0o600)

            with open(public_key_path, 'r') as f:
                public_key = f.read().strip()

            self.logger.info(f"✅ SSH key pair generated: {private_key_path}")
            return private_key_path, public_key

        except subprocess.CalledProcessError as e:
            self.logger.error(f"Failed to generate SSH keys: {e}")
            raise

    def get_account_id(self) -> str:
        """Get the current IBM Cloud account ID"""
        try:
            # Try to get account ID from existing resource groups first
            resource_groups = self.resource_manager.list_resource_groups().get_result()
            if resource_groups['resources']:
                return resource_groups['resources'][0]['account_id']
            else:
                # Fallback: use IBM CLI if available
                self.logger.debug("No existing resource groups found, trying IBM CLI")
                result = subprocess.run(['ibmcloud', 'account', 'show', '--output', 'json'],
                                      capture_output=True, text=True)
                if result.returncode == 0:
                    account_info = json.loads(result.stdout)
                    return account_info['AccountID']
                else:
                    raise Exception(f"IBM CLI failed: {result.stderr}")
        except Exception as e:
            self.logger.error(f"Failed to get account ID: {e}")
            raise

    def create_resource_group(self) -> str:
        """Create resource group if it doesn't exist"""
        names = self._get_resource_names()
        rg_name = names['resource_group']

        try:
            # List resource groups to check if it exists
            resource_groups = self.resource_manager.list_resource_groups().get_result()
            existing_rg = next((rg for rg in resource_groups['resources'] if rg['name'] == rg_name), None)

            if existing_rg:
                self.logger.info(f"Resource group {rg_name} already exists")
                return existing_rg['id']
            else:
                self.logger.info(f"Creating resource group {rg_name}")
                account_id = self.get_account_id()
                rg_params = {
                    'name': rg_name,
                    'account_id': account_id
                }
                result = self.resource_manager.create_resource_group(**rg_params).get_result()
                self.logger.info(f"Resource group {rg_name} created")
                return result['id']

        except Exception as e:
            self.logger.error(f"Failed to create resource group: {e}")
            raise

    def create_vpc_infrastructure(self, resource_group_id: str) -> Tuple[str, str, str]:
        """Create VPC, subnet, and security group"""
        names = self._get_resource_names()

        # Create VPC
        self.logger.info("Creating VPC infrastructure")

        # Check if VPC already exists
        vpcs = self.vpc_client.list_vpcs().get_result()
        existing_vpc = next((vpc for vpc in vpcs['vpcs'] if vpc['name'] == names['vpc_name']), None)

        if existing_vpc:
            self.logger.info(f"VPC {names['vpc_name']} already exists")
            vpc_id = existing_vpc['id']
        else:
            vpc_params = {
                'address_prefix_management': 'auto',
                'classic_access': False,
                'name': names['vpc_name'],
                'resource_group': {'id': resource_group_id}
            }

            vpc_result = self.vpc_client.create_vpc(**vpc_params).get_result()
            vpc_id = vpc_result['id']
            self.logger.info(f"VPC created: {vpc_id}")

        # Create subnet
        # Check if subnet already exists
        subnets = self.vpc_client.list_subnets().get_result()
        existing_subnet = next((subnet for subnet in subnets['subnets'] if subnet['name'] == names['subnet_name']), None)

        if existing_subnet:
            self.logger.info(f"Subnet {names['subnet_name']} already exists")
            subnet_id = existing_subnet['id']
        else:
            # Get VPC address prefixes to find compatible CIDR
            self.logger.info("Finding compatible subnet CIDR...")
            try:
                address_prefixes = self.vpc_client.list_vpc_address_prefixes(vpc_id).get_result()

                # Use the first available address prefix and create a /24 subnet within it
                if address_prefixes['address_prefixes']:
                    first_prefix = address_prefixes['address_prefixes'][0]
                    prefix_cidr = first_prefix['cidr']
                    self.logger.info(f"Using address prefix: {prefix_cidr}")

                    # Extract network part and create /24 subnet
                    import ipaddress
                    network = ipaddress.ip_network(prefix_cidr)
                    # Use the first /24 within the address prefix
                    subnet_cidr = str(list(network.subnets(new_prefix=24))[0])

                else:
                    # Fallback to common CIDR
                    subnet_cidr = '10.0.0.0/24'

            except Exception as e:
                self.logger.warning(f"Could not get VPC address prefixes: {e}")
                # Use a more standard CIDR as fallback
                subnet_cidr = '10.0.0.0/24'

            self.logger.info(f"Using subnet CIDR: {subnet_cidr}")

            subnet_prototype = {
                'ipv4_cidr_block': subnet_cidr,
                'name': names['subnet_name'],
                'vpc': {'id': vpc_id},
                'zone': {'name': self.config.zone},
                'resource_group': {'id': resource_group_id}
            }

            subnet_result = self.vpc_client.create_subnet(subnet_prototype=subnet_prototype).get_result()
            subnet_id = subnet_result['id']
            self.logger.info(f"Subnet created: {subnet_id}")

        # Create security group
        # Check if security group already exists
        security_groups = self.vpc_client.list_security_groups().get_result()
        existing_sg = next((sg for sg in security_groups['security_groups'] if sg['name'] == names['security_group_name']), None)

        if existing_sg:
            self.logger.info(f"Security group {names['security_group_name']} already exists")
            security_group_id = existing_sg['id']
        else:
            sg_params = {
                'name': names['security_group_name'],
                'vpc': {'id': vpc_id},
                'resource_group': {'id': resource_group_id}
            }

            sg_result = self.vpc_client.create_security_group(**sg_params).get_result()
            security_group_id = sg_result['id']

            # Add security group rules (SSH, HTTP, HTTPS, Jupyter, ICMP)
            # Using simplified format that's more likely to work
            rules = [
                # Inbound rules - simplified format
                {
                    'direction': 'inbound',
                    'protocol': 'tcp',
                    'port_min': 22,
                    'port_max': 22,
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'inbound',
                    'protocol': 'tcp',
                    'port_min': 80,
                    'port_max': 80,
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'inbound',
                    'protocol': 'tcp',
                    'port_min': 443,
                    'port_max': 443,
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'inbound',
                    'protocol': 'tcp',
                    'port_min': 8888,
                    'port_max': 8888,
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'inbound',
                    'protocol': 'icmp',
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                # Outbound rules - allow all
                {
                    'direction': 'outbound',
                    'protocol': 'tcp',
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'outbound',
                    'protocol': 'udp',
                    'remote': {'cidr_block': '0.0.0.0/0'}
                },
                {
                    'direction': 'outbound',
                    'protocol': 'icmp',
                    'remote': {'cidr_block': '0.0.0.0/0'}
                }
            ]

            # Create rules with error handling
            for i, rule in enumerate(rules):
                try:
                    self.logger.info(f"Creating security group rule {i+1}/{len(rules)}: {rule['direction']} {rule['protocol']}")
                    self.vpc_client.create_security_group_rule(security_group_id, security_group_rule_prototype=rule)
                    self.logger.info(f"✅ Rule {i+1} created successfully")
                except Exception as e:
                    self.logger.error(f"❌ Failed to create security group rule {i+1}: {e}")
                    self.logger.error(f"Rule details: {rule}")
                    # Don't fail completely, but log the issue

            self.logger.info(f"Security group created: {security_group_id}")

        return vpc_id, subnet_id, security_group_id

    def create_floating_ip(self, resource_group_id: str) -> str:
        """Create floating IP for external access"""
        names = self._get_resource_names()

        # Check if floating IP already exists
        floating_ips = self.vpc_client.list_floating_ips().get_result()
        existing_fip = next((fip for fip in floating_ips['floating_ips'] if fip['name'] == names['floating_ip_name']), None)

        if existing_fip:
            self.logger.info(f"Floating IP {names['floating_ip_name']} already exists: {existing_fip['address']}")
            return existing_fip['id']
        else:
            floating_ip_prototype = {
                'name': names['floating_ip_name'],
                'resource_group': {'id': resource_group_id},
                'zone': {'name': self.config.zone}
            }

            fip_result = self.vpc_client.create_floating_ip(floating_ip_prototype=floating_ip_prototype).get_result()
            self.logger.info(f"Floating IP created: {fip_result['address']}")
            return fip_result['id']

    def create_vm(self) -> VMState:
        """Create the complete VM with GPU support"""
        overall_start = self._log_operation_start("GPU VM creation process")

        self.logger.info(f"Project: {self.config.project_name}")
        self.logger.info(f"Region: {self.config.region}")
        self.logger.info(f"Zone: {self.config.zone}")
        self.logger.info(f"Instance Profile: {self.config.instance_profile}")

        # Check if VM already exists
        if self.state and self.state.vm_exists:
            self.logger.warning("⚠️ VM already exists! Use 'recreate' to recreate or 'info' to check status.")
            raise ValueError(f"VM {self.state.vm_name} already exists. Use 'python ibm_vm_manager.py recreate' instead.")

        # Validate configuration
        if not self.validate_configuration():
            raise ValueError("Configuration validation failed - aborting VM creation")

        # Validate cloud-config YAML syntax
        if not self._validate_cloud_config():
            raise ValueError("Cloud-config YAML validation failed - aborting VM creation")

        # Check resource availability
        if not self.check_resource_availability():
            raise ValueError("Resource availability check failed - aborting VM creation")

        # Generate SSH keys
        private_key_path, public_key = self._generate_ssh_keys()

        # Create resource group
        rg_start = time.time()
        resource_group_id = self.create_resource_group()
        self.logger.info(f"⏱️ Resource group created in {self._format_duration(time.time() - rg_start)}")

        # Save initial state
        names = self._get_resource_names()
        self._update_state(
            resource_group=resource_group_id,
            created_at=datetime.now().isoformat()
        )

        # Create VPC infrastructure
        network_start = self._log_operation_start("VPC infrastructure creation")
        vpc_id, subnet_id, security_group_id = self.create_vpc_infrastructure(resource_group_id)
        self._log_operation_end("VPC infrastructure creation", network_start)

        # Create floating IP
        floating_ip_id = self.create_floating_ip(resource_group_id)

        # Update state with network information
        self._update_state(
            vpc_id=vpc_id,
            subnet_id=subnet_id,
            security_group_id=security_group_id,
            floating_ip_id=floating_ip_id
        )

        # Find Linux image
        self.logger.info("🔍 Searching for Linux image...")
        images = self.vpc_client.list_images(visibility='public').get_result()

        # First try to find the specific image name from config
        linux_image = None
        if self.config.image_name:
            linux_image = next((img for img in images['images']
                               if img['name'] == self.config.image_name), None)
            if linux_image:
                self.logger.info(f"Found specific image: {linux_image['name']}")

        # If not found, try broader Linux search
        if not linux_image:
            self.logger.info("Specific image not found, searching for any Linux image...")
            # Look for common Linux distributions
            for distro in ['ubuntu', 'centos', 'rhel', 'fedora', 'debian']:
                linux_image = next((img for img in images['images']
                                   if distro in img['name'].lower() and
                                      img['status'] == 'available' and
                                      'amd64' in img['name'].lower()), None)
                if linux_image:
                    self.logger.info(f"Found Linux image: {linux_image['name']}")
                    break

        if not linux_image:
            # Show available images for debugging
            available_images = [img['name'] for img in images['images']
                              if img['status'] == 'available' and 'amd64' in img['name'].lower()]
            self.logger.error(f"Available Linux images: {available_images[:10]}")  # Show first 10
            raise ValueError("Linux image not found")

        # Check for existing VM instance first
        self.logger.info("Checking for existing VM instance...")
        instances = self.vpc_client.list_instances().get_result()
        existing_instance = next((inst for inst in instances['instances'] if inst['name'] == names['vm_name']), None)

        if existing_instance:
            self.logger.warning(f"❌ VM '{names['vm_name']}' already exists!")
            self.logger.info(f"Instance ID: {existing_instance['id']}")
            self.logger.info(f"Status: {existing_instance.get('status', 'unknown')}")
            if existing_instance.get('status') == 'running':
                # Get floating IP if attached
                primary_ni = existing_instance.get('primary_network_interface', {})
                floating_ips = primary_ni.get('floating_ips', [])
                if floating_ips:
                    ip = floating_ips[0].get('address', 'N/A')
                    self.logger.info(f"IP Address: {ip}")
            raise ValueError(f"VM '{names['vm_name']}' already exists. Use 'python ibm_vm_manager.py destroy-vm' first, or 'info' to see details.")

        # Check for existing boot volume
        self.logger.info("Checking for existing boot volume...")
        volumes = self.vpc_client.list_volumes().get_result()
        existing_volume = next((vol for vol in volumes['volumes'] if vol['name'] == names['volume_name']), None)

        # Create VM instance
        vm_start = self._log_operation_start(f"VM '{names['vm_name']}' provisioning")

        # Create primary network interface (security group attached separately)
        primary_network_interface = {
            'subnet': {'id': subnet_id}
        }

        if existing_volume:
            self.logger.info(f"Using existing boot volume: {existing_volume['name']}")
            volume_id = existing_volume['id']
            instance_params = {
                'name': names['vm_name'],
                'profile': {'name': self.config.instance_profile},
                'zone': {'name': self.config.zone},
                'vpc': {'id': vpc_id},
                'resource_group': {'id': resource_group_id},
                'boot_volume_attachment': {
                    'volume': {'id': volume_id},
                    'delete_volume_on_instance_delete': False
                },
                'primary_network_interface': primary_network_interface,
                'user_data': self.config.user_data_script
            }
        else:
            self.logger.info("Creating new boot volume with instance...")
            instance_params = {
                'name': names['vm_name'],
                'profile': {'name': self.config.instance_profile},
                'zone': {'name': self.config.zone},
                'vpc': {'id': vpc_id},
                'resource_group': {'id': resource_group_id},
                'image': {'id': linux_image['id']},
                'boot_volume_attachment': {
                    'volume': {
                        'name': names['volume_name'],
                        'profile': {'name': 'general-purpose'},
                        'capacity': 100,
                        'resource_group': {'id': resource_group_id}
                    },
                    'delete_volume_on_instance_delete': False
                },
                'primary_network_interface': primary_network_interface,
                'user_data': self.config.user_data_script
            }

        # The SSH key is now handled by cloud-init, so we don't need the 'keys' parameter.
        # Create the instance
        self.logger.info("🖥️ Submitting VM creation request...")
        self.logger.info(f"Full instance params (excluding user_data): {{key: val for key, val in instance_params.items() if key != 'user_data'}}")

        try:
            instance_result = self.vpc_client.create_instance(instance_prototype=instance_params).get_result()
            instance_id = instance_result['id']
        except Exception as e:
            self.logger.error(f"❌ Instance creation failed: {e}")
            self.logger.error(f"💡 Check the parameters sent to the API, especially user_data and networking settings.")
            raise

        self.logger.info("⏳ Waiting for VM to be running...")
        max_wait_time = 600
        wait_time = 0
        while wait_time < max_wait_time:
            instance_status = self.vpc_client.get_instance(instance_id).get_result()
            status = instance_status['status']

            if status == 'running':
                self.logger.info("✅ VM is running!")
                break
            elif status in ['failed', 'stopped']:
                self.logger.error(f"❌ VM creation failed with status: {status}")
                # Get more details about the failure
                try:
                    status_reasons = instance_status.get('status_reasons', [])
                    if status_reasons:
                        for reason in status_reasons:
                            self.logger.error(f"Failure reason: {reason.get('message', 'Unknown error')}")
                except:
                    pass
                raise ValueError(f"VM creation failed. Status: {status}")
            else:
                self.logger.info(f"Current status: {status}")
                time.sleep(15)
                wait_time += 15

        if wait_time >= max_wait_time:
            raise ValueError(f"VM creation timeout after {max_wait_time} seconds. Current status: {status}")

        # Attach security group using target binding (correct SDK method)
        self.logger.info("🔗 Attaching security group to VM's network interface...")
        try:
            instance_details = self.vpc_client.get_instance(instance_id).get_result()
            primary_ni_id = instance_details['primary_network_interface']['id']

            # Use the correct SDK method for security group attachment
            self.vpc_client.create_security_group_target_binding(
                security_group_id=security_group_id,
                id=primary_ni_id
            )
            self.logger.info("✅ Security group attached successfully")
        except Exception as e:
            self.logger.error(f"❌ Failed to attach security group: {e}")
            self.logger.error("🗑️ Deleting VM due to networking failure...")
            try:
                self.vpc_client.delete_instance(instance_id)
            except:
                pass
            raise ValueError(f"VM creation failed: could not attach security group. {e}")

        # Attach floating IP to the VM's network interface
        self.logger.info("🔗 Attaching floating IP to VM...")
        try:
            instance_details = self.vpc_client.get_instance(instance_id).get_result()
            primary_ni_id = instance_details['primary_network_interface']['id']

            # Attach the floating IP - use correct method name from working debug script
            self.vpc_client.add_instance_network_interface_floating_ip(
                instance_id,
                primary_ni_id,
                floating_ip_id
            )
            self.logger.info(f"✅ Floating IP attached successfully")

        except Exception as e:
            self.logger.error(f"❌ Failed to attach floating IP: {e}")
            self.logger.error("🗑️ Deleting VM due to networking failure...")
            try:
                self.vpc_client.delete_instance(instance_id)
            except:
                pass
            raise ValueError(f"VM creation failed: could not attach floating IP. {e}")

        # Get the volume ID (either existing or newly created)
        if not existing_volume:
            # Volume was created with the instance, get ID from instance details
            instance_details = self.vpc_client.get_instance(instance_id).get_result()
            volume_id = instance_details['boot_volume_attachment']['volume']['id']
            self.logger.info(f"Boot volume created: {volume_id}")
        else:
            self.logger.info(f"Using existing boot volume: {volume_id}")


        self._log_operation_end(f"VM '{names['vm_name']}' provisioning", vm_start)

        # Update final state
        self._update_state(
            instance_id=instance_id,
            volume_id=volume_id,
            vm_exists=True
        )

        # Get floating IP address
        fip_info = self.vpc_client.get_floating_ip(floating_ip_id).get_result()
        public_ip = fip_info['address']

        # Save IP to file
        self._save_ip_to_file(public_ip)

        # Wait for SSH port to become available
        self._wait_for_ssh_port(public_ip)

        # Summary
        self.logger.info("✅ VM and all resources created successfully!")
        self.logger.info(f"📁 Resource Group: {resource_group_id}")
        self.logger.info(f"🖥️ VM: {names['vm_name']} (GPU: {self.config.instance_profile})")
        self.logger.info(f"💾 Volume: {names['volume_name']}")
        self.logger.info(f"🌐 Public IP: {public_ip}")
        self.logger.info(f"🔗 VPC: {names['vpc_name']}")
        self.logger.info(f"🔒 Security Group: SSH:22, HTTP:80, HTTPS:443, Jupyter:8888")
        self.logger.info(f"🐧 OS: Fedora with GPU drivers and ML packages")
        self.logger.info("")
        self.logger.info("🔑 SSH Connection:")
        if private_key_path:
            self.logger.info(f"   ssh -i {private_key_path} {self.config.vm_username}@{public_ip}")
        self.logger.info(f"   ssh {self.config.vm_username}@{public_ip}  (with password)")

        self._log_operation_end("GPU VM creation process", overall_start)

        return self.state

    def destroy_vm_keep_disk(self) -> bool:
        """Destroy VM but keep the volume for later reuse (works without state file)"""
        names = self._get_resource_names()
        vm_name = names['vm_name']

        destroy_start = self._log_operation_start(f"VM '{vm_name}' destruction (preserving volume)")

        try:
            self.logger.info(f"🔍 Debug info:")
            self.logger.info(f"   Region: {self.config.region}")
            self.logger.info(f"   Zone: {self.config.zone}")
            self.logger.info(f"   VPC Service URL: {self.vpc_client.service_url}")
            self.logger.info(f"   Looking for VM: {vm_name}")

            # Find instance by name (no state file required)
            try:
                instances = self.vpc_client.list_instances().get_result()
                found_instances = [inst for inst in instances['instances']
                                 if inst['name'] == vm_name]

                if not found_instances:
                    self.logger.info(f"❌ No instance found with name '{vm_name}' in region {self.config.region}")
                    available_instances = [f"{inst['name']} ({inst['id']})" for inst in instances['instances'][:5]]
                    self.logger.info(f"Available instances: {available_instances}")
                    return False

                instance = found_instances[0]
                instance_id = instance['id']
                self.logger.info(f"✅ Found instance: {instance['name']} - {instance_id} (Status: {instance['status']})")

            except Exception as list_error:
                self.logger.error(f"❌ Failed to list instances: {list_error}")
                return False

            # Delete the instance
            self.logger.info("🗑️ Submitting VM deletion request...")
            self.vpc_client.delete_instance(instance_id)

            # Wait for deletion to complete
            while True:
                try:
                    self.vpc_client.get_instance(instance_id)
                    time.sleep(10)
                except Exception:
                    break  # Instance deleted

            # Update state if it exists
            if self.state:
                self._update_state(vm_exists=False, instance_id='')

            self._log_operation_end(f"VM destruction (volume preserved)", destroy_start)
            return True

        except Exception as e:
            self.logger.error(f"Failed to destroy VM: {e}")
            return False

    def recreate_vm_with_volume(self) -> VMState:
        """Recreate VM using existing volume (works without state file)"""
        names = self._get_resource_names()
        vm_name = names['vm_name']

        # Check if VM already exists
        try:
            instances = self.vpc_client.list_instances().get_result()
            existing_instances = [inst for inst in instances['instances'] if inst['name'] == vm_name]
            if existing_instances:
                instance = existing_instances[0]
                self.logger.warning(f"VM already exists: {instance['name']} - {instance['id']} (Status: {instance['status']})")
                if self.state:
                    return self.state
                else:
                    # Create minimal state for return
                    return VMState(
                        vm_name=vm_name,
                        resource_group="",
                        vpc_id="",
                        subnet_id="",
                        security_group_id="",
                        instance_id=instance['id'],
                        volume_id="",
                        floating_ip_id="",
                        created_at="",
                        vm_exists=True
                    )
        except Exception as e:
            self.logger.warning(f"Could not check for existing VM: {e}")

        recreate_start = self._log_operation_start(f"VM recreation with existing volume")

        # Find volume by name (primary lookup method)
        self.logger.info(f"🔍 Looking for volume: {names['volume_name']}")
        try:
            volumes = self.vpc_client.list_volumes().get_result()
            found_volumes = [vol for vol in volumes['volumes']
                           if vol['name'] == names['volume_name']]

            if found_volumes:
                volume = found_volumes[0]
                self.logger.info(f"✅ Found volume: {volume['name']} - {volume['id']} (Status: {volume.get('status', 'unknown')})")
                self._update_state(volume_id=volume['id'])
            else:
                available_volumes = [f"{vol['name']} ({vol['id']})" for vol in volumes['volumes'][:10]]
                self.logger.error(f"Available volumes: {available_volumes}")
                raise ValueError(f"Volume '{names['volume_name']}' not found in region {self.config.region}")
        except Exception as list_error:
            raise ValueError(f"Cannot list volumes: {list_error}")

        # Generate SSH keys
        private_key_path, public_key = self._generate_ssh_keys()

        # Verify and auto-recover all networking resources
        vpc_id = self._verify_and_recover_vpc()
        subnet_id = self._verify_and_recover_subnet(vpc_id)
        security_group_id = self._verify_and_recover_security_group(vpc_id)
        floating_ip_id = self._verify_and_recover_floating_ip()

        # Debug: Log current state values
        self.logger.info(f"State resource_group: {self.state.resource_group}")
        self.logger.info(f"State volume_id: {self.state.volume_id}")
        self.logger.info(f"VPC ID: {vpc_id}")
        self.logger.info(f"Subnet ID: {subnet_id}")

        # Fix resource group - convert name to ID if needed
        resource_group_id = self.state.resource_group
        if resource_group_id and not resource_group_id.startswith('r006-'):
            # This appears to be a name, not an ID - let's get the proper ID
            self.logger.info(f"Converting resource group name '{resource_group_id}' to ID...")
            try:
                rgs = self.resource_manager.list_resource_groups().get_result()
                for rg in rgs['resources']:
                    if rg['name'] == resource_group_id:
                        resource_group_id = rg['id']
                        self.logger.info(f"Found resource group ID: {resource_group_id}")
                        break
                else:
                    raise ValueError(f"Resource group '{self.state.resource_group}' not found")
            except Exception as e:
                self.logger.error(f"Failed to resolve resource group ID: {e}")
                raise ValueError(f"Cannot resolve resource group '{self.state.resource_group}': {e}")

        self.logger.info(f"Using resource group ID: {resource_group_id}")

        # Verify the volume exists and is available
        try:
            volume_info = self.vpc_client.get_volume(self.state.volume_id).get_result()
            self.logger.info(f"Volume status: {volume_info.get('status')}, zone: {volume_info.get('zone', {}).get('name')}")

            if volume_info.get('status') != 'available':
                raise ValueError(f"Volume {self.state.volume_id} is not available (status: {volume_info.get('status')})")

            # Check if volume is in the same zone
            volume_zone = volume_info.get('zone', {}).get('name')
            if volume_zone != self.config.zone:
                self.logger.warning(f"Volume is in zone {volume_zone}, but target zone is {self.config.zone}")

        except Exception as e:
            self.logger.error(f"Failed to verify volume {self.state.volume_id}: {e}")
            raise ValueError(f"Cannot recreate VM: volume verification failed - {e}")

        # Validate all required IDs are present and valid
        if not resource_group_id:
            raise ValueError("Resource group ID is missing or invalid")
        if not self.state.volume_id:
            raise ValueError("Volume ID is missing from state")
        if not vpc_id:
            raise ValueError("VPC ID is missing")
        if not subnet_id:
            raise ValueError("Subnet ID is missing")

        # Create VM instance with existing volume (using exact structure from working create_vm)
        instance_params = {
            'name': names['vm_name'],
            'profile': {'name': self.config.instance_profile},
            'zone': {'name': self.config.zone},
            'vpc': {'id': vpc_id},
            'resource_group': {'id': resource_group_id},
            'boot_volume_attachment': {
                'volume': {'id': self.state.volume_id},
                'delete_volume_on_instance_delete': False
            },
            'primary_network_interface': {
                'subnet': {'id': subnet_id}
            }
        }

        # Add user_data only if it exists
        if self.config.user_data_script:
            instance_params['user_data'] = self.config.user_data_script
            self.logger.info("User data script included in instance parameters")
        else:
            self.logger.warning("No user_data_script found, proceeding without user data")

        # Add SSH key if available
        if public_key:
            try:
                key_name = f"{self.config.project_name}-key"
                keys = self.vpc_client.list_keys().get_result()
                existing_key = next((k for k in keys['keys'] if k['name'] == key_name), None)

                if existing_key:
                    instance_params['keys'] = [{'id': existing_key['id']}]

            except Exception as e:
                self.logger.warning(f"Failed to find SSH key: {e}")

        # Create the instance
        self.logger.info("🖥️ Submitting VM recreation request...")
        # Debug: Log the exact parameters being sent to API (excluding sensitive user_data)
        debug_params = {k: v for k, v in instance_params.items() if k != 'user_data'}
        self.logger.info(f"Instance parameters: {debug_params}")

        try:
            import pdb;pdb.set_trace()
            instance_result = self.vpc_client.create_instance(instance_prototype=instance_params).get_result()
            instance_id = instance_result['id']
            self.logger.info(f"✅ VM creation submitted successfully, instance ID: {instance_id}")
        except Exception as e:
            self.logger.error(f"❌ VM recreation failed: {e}")
            self.logger.error(f"Failed with parameters: {debug_params}")
            raise ValueError(f"VM recreation failed: {e}")

        # Attach security group to the VM's network interface
        self.logger.info("🛡️ Attaching security group to VM...")
        try:
            instance_details = self.vpc_client.get_instance(instance_id).get_result()
            primary_ni_id = instance_details['primary_network_interface']['id']

            # Use the correct SDK method for security group attachment
            self.vpc_client.create_security_group_target_binding(
                security_group_id=security_group_id,
                id=primary_ni_id
            )
            self.logger.info("✅ Security group attached successfully")
        except Exception as e:
            self.logger.error(f"❌ Failed to attach security group: {e}")
            self.logger.error("🗑️ Deleting VM due to networking failure...")
            try:
                self.vpc_client.delete_instance(instance_id)
            except:
                pass
            raise ValueError(f"VM recreation failed: could not attach security group. {e}")

        # Wait for VM to be running
        self.logger.info("⏳ Waiting for VM to be running...")
        max_wait_time = 600  # 10 minutes maximum
        wait_time = 0
        while wait_time < max_wait_time:
            instance_status = self.vpc_client.get_instance(instance_id).get_result()
            status = instance_status['status']

            if status == 'running':
                self.logger.info("✅ VM is running!")
                break
            elif status in ['failed', 'stopped']:
                self.logger.error(f"❌ VM recreation failed with status: {status}")
                # Get more details about the failure
                try:
                    status_reasons = instance_status.get('status_reasons', [])
                    if status_reasons:
                        for reason in status_reasons:
                            self.logger.error(f"Failure reason: {reason.get('message', 'Unknown error')}")
                except:
                    pass
                raise ValueError(f"VM recreation failed. Status: {status}")
            else:
                self.logger.info(f"Current status: {status}")
                time.sleep(15)
                wait_time += 15

        if wait_time >= max_wait_time:
            raise ValueError(f"VM recreation timeout after {max_wait_time} seconds. Current status: {status}")

        # Attach floating IP to the VM's network interface
        self.logger.info("🔗 Attaching floating IP to recreated VM...")
        try:
            instance_details = self.vpc_client.get_instance(instance_id).get_result()
            primary_ni_id = instance_details['primary_network_interface']['id']

            # Attach the floating IP - use correct method name from working debug script
            self.vpc_client.add_instance_network_interface_floating_ip(
                instance_id,
                primary_ni_id,
                floating_ip_id
            )
            self.logger.info(f"✅ Floating IP attached successfully to recreated VM")

        except Exception as e:
            self.logger.error(f"❌ Failed to attach floating IP to recreated VM: {e}")
            self.logger.warning("You may need to manually attach the floating IP in the console")

        # Get floating IP address and wait for SSH
        try:
            fip_info = self.vpc_client.get_floating_ip(floating_ip_id).get_result()
            public_ip = fip_info['address']
            self._wait_for_ssh_port(public_ip)
        except Exception as e:
            self.logger.warning(f"Could not check SSH connectivity: {e}")

        # Update all corrected IDs in state (or create new state if none exists)
        if not self.state:
            # Create new state
            self.state = VMState(
                vm_name=vm_name,
                resource_group="",  # Could look this up too if needed
                vpc_id=vpc_id,
                subnet_id=subnet_id,
                security_group_id=security_group_id,
                instance_id=instance_id,
                volume_id=volume['id'],
                floating_ip_id=floating_ip_id,
                created_at=datetime.now().isoformat(),
                vm_exists=True
            )
            self._save_state(self.state)
        else:
            # Update existing state
            self._update_state(
                instance_id=instance_id,
                vpc_id=vpc_id,
                subnet_id=subnet_id,
                security_group_id=security_group_id,
                floating_ip_id=floating_ip_id,
                vm_exists=True
            )

        self._log_operation_end(f"VM recreation with existing volume", recreate_start)
        return self.state

    def get_vm_info(self) -> Dict:
        """Get current VM information (works without state file)"""
        names = self._get_resource_names()
        vm_name = names['vm_name']

        info = {
            "vm_name": vm_name,
            "resource_group": "",
            "vm_exists": False,
            "volume_id": "",
            "created_at": ""
        }

        # Look for VM by name
        try:
            instances = self.vpc_client.list_instances().get_result()
            found_instances = [inst for inst in instances['instances'] if inst['name'] == vm_name]

            if found_instances:
                instance = found_instances[0]
                info.update({
                    "vm_exists": True,
                    "instance_id": instance['id'],
                    "profile": instance['profile']['name'],
                    "status": instance['status'],
                    "zone": instance['zone']['name']
                })

                # Look for floating IP by name
                try:
                    floating_ips = self.vpc_client.list_floating_ips().get_result()
                    found_fips = [fip for fip in floating_ips['floating_ips']
                                if fip['name'] == names['floating_ip_name']]
                    if found_fips:
                        fip = found_fips[0]
                        info["public_ip"] = fip['address']
                        self._save_ip_to_file(fip['address'])
                except Exception as e:
                    info["floating_ip_error"] = str(e)

                # Look for volume by name
                try:
                    volumes = self.vpc_client.list_volumes().get_result()
                    found_volumes = [vol for vol in volumes['volumes']
                                   if vol['name'] == names['volume_name']]
                    if found_volumes:
                        volume = found_volumes[0]
                        info["volume_id"] = volume['id']
                        info["volume_status"] = volume.get('status', 'unknown')
                except Exception as e:
                    info["volume_error"] = str(e)

            else:
                info["status"] = f"No VM found with name '{vm_name}'"

        except Exception as e:
            info["error"] = str(e)

        # Include state file info if available
        if self.state:
            info["state_file"] = "present"
            info["created_at"] = self.state.created_at
        else:
            info["state_file"] = "missing"

        return info

    def _save_ip_to_file(self, ip_address: str):
        """Save IP address to generated/host file"""
        try:
            with open('generated/host', 'w') as f:
                f.write(f"{ip_address}\n")
            self.logger.info(f"💾 IP address saved to generated/host: {ip_address}")
        except Exception as e:
            self.logger.warning(f"⚠️ Failed to save IP to generated/host: {e}")

    def destroy_all_resources(self) -> bool:
        """Destroy all resources including volumes"""
        destroy_all_start = self._log_operation_start("complete resource destruction")

        failed_deletions = []
        names = self._get_resource_names()

        # Find all resources by name pattern (not just from state file)
        self.logger.info("🔍 Scanning for all resources to destroy...")

        # Find instances
        instances_to_delete = []
        try:
            instances = self.vpc_client.list_instances().get_result()
            for instance in instances['instances']:
                if instance['name'] == names['vm_name']:
                    instances_to_delete.append(instance)
                    self.logger.info(f"Found instance to delete: {instance['name']} ({instance['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list instances: {e}")

        # Find volumes
        volumes_to_delete = []
        try:
            volumes = self.vpc_client.list_volumes().get_result()
            for volume in volumes['volumes']:
                if volume['name'] == names['volume_name']:
                    volumes_to_delete.append(volume)
                    self.logger.info(f"Found volume to delete: {volume['name']} ({volume['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list volumes: {e}")

        # Find floating IPs
        floating_ips_to_delete = []
        try:
            floating_ips = self.vpc_client.list_floating_ips().get_result()
            for fip in floating_ips['floating_ips']:
                if fip['name'] == names['floating_ip_name']:
                    floating_ips_to_delete.append(fip)
                    self.logger.info(f"Found floating IP to delete: {fip['name']} ({fip['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list floating IPs: {e}")

        # Find security groups
        security_groups_to_delete = []
        try:
            security_groups = self.vpc_client.list_security_groups().get_result()
            for sg in security_groups['security_groups']:
                if sg['name'] == names['security_group_name']:
                    security_groups_to_delete.append(sg)
                    self.logger.info(f"Found security group to delete: {sg['name']} ({sg['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list security groups: {e}")

        # Find subnets
        subnets_to_delete = []
        try:
            subnets = self.vpc_client.list_subnets().get_result()
            for subnet in subnets['subnets']:
                if subnet['name'] == names['subnet_name']:
                    subnets_to_delete.append(subnet)
                    self.logger.info(f"Found subnet to delete: {subnet['name']} ({subnet['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list subnets: {e}")

        # Find VPCs
        vpcs_to_delete = []
        try:
            vpcs = self.vpc_client.list_vpcs().get_result()
            for vpc in vpcs['vpcs']:
                if vpc['name'] == names['vpc_name']:
                    vpcs_to_delete.append(vpc)
                    self.logger.info(f"Found VPC to delete: {vpc['name']} ({vpc['id']})")
        except Exception as e:
            self.logger.warning(f"Could not list VPCs: {e}")
        # Delete all discovered instances
        for instance in instances_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting VM instance: {instance['name']} ({instance['id']})")
                self.logger.info(f"Instance status: {instance.get('status', 'unknown')}")

                self.vpc_client.delete_instance(instance['id'])

                # Wait for deletion to complete
                self.logger.info("⏳ Waiting for instance deletion...")
                while True:
                    try:
                        inst_status = self.vpc_client.get_instance(instance['id']).get_result()
                        status = inst_status.get('status', 'unknown')
                        self.logger.info(f"Instance status: {status}")
                        time.sleep(10)
                    except Exception as e:
                        if "404" in str(e):
                            self.logger.info("✅ Instance successfully deleted")
                            break
                        else:
                            self.logger.warning(f"Error checking instance status: {e}")
                            time.sleep(10)

                # Wait for network cleanup
                self.logger.info("⏳ Waiting for network interfaces cleanup...")
                time.sleep(15)

            except Exception as e:
                self.logger.error(f"❌ Failed to delete instance: {e}")
                failed_deletions.append(f"Instance ({instance['id']}): {str(e)}")

        # Delete all discovered volumes
        for volume in volumes_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting volume: {volume['name']} ({volume['id']})")
                self.vpc_client.delete_volume(volume['id'])
            except Exception as e:
                if "404" in str(e) or "not found" in str(e).lower():
                    self.logger.info("Volume already deleted or not found")
                else:
                    self.logger.error(f"❌ Failed to delete volume: {e}")
                    failed_deletions.append(f"Volume ({volume['id']}): {str(e)}")

        # Delete all discovered floating IPs
        for fip in floating_ips_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting floating IP: {fip['name']} ({fip['id']})")
                self.vpc_client.delete_floating_ip(fip['id'])
            except Exception as e:
                if "404" in str(e) or "not found" in str(e).lower():
                    self.logger.info("Floating IP already deleted or not found")
                else:
                    self.logger.error(f"❌ Failed to delete floating IP: {e}")
                    failed_deletions.append(f"Floating IP ({fip['id']}): {str(e)}")

        # Delete all discovered security groups with retry
        for sg in security_groups_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting security group: {sg['name']} ({sg['id']})")
                max_retries = 3
                retry_count = 0
                success = False

                while retry_count < max_retries and not success:
                    try:
                        self.vpc_client.delete_security_group(sg['id'])
                        success = True
                        break
                    except Exception as e:
                        if "404" in str(e) or "not found" in str(e).lower():
                            self.logger.info("Security group already deleted or not found")
                            success = True
                            break
                        elif "still associated" in str(e):
                            retry_count += 1
                            if retry_count < max_retries:
                                self.logger.info(f"Security group still in use, retrying in 20 seconds... (attempt {retry_count}/{max_retries})")
                                time.sleep(20)
                            else:
                                self.logger.warning(f"⚠️ Security group still in use after {max_retries} attempts.")
                                failed_deletions.append(f"Security Group ({sg['id']}): Still in use after retries")
                                success = True  # Continue with other deletions
                                break
                        else:
                            raise
            except Exception as e:
                self.logger.error(f"❌ Failed to delete security group: {e}")
                failed_deletions.append(f"Security Group ({sg['id']}): {str(e)}")

        # Delete all discovered subnets
        for subnet in subnets_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting subnet: {subnet['name']} ({subnet['id']})")
                self.vpc_client.delete_subnet(subnet['id'])
            except Exception as e:
                if "404" in str(e) or "not found" in str(e).lower():
                    self.logger.info("Subnet already deleted or not found")
                elif "still in use" in str(e).lower() or "cannot delete" in str(e).lower():
                    self.logger.warning("⚠️ Subnet still has active network interfaces.")
                    failed_deletions.append(f"Subnet ({subnet['id']}): Still in use")
                else:
                    self.logger.error(f"❌ Failed to delete subnet: {e}")
                    failed_deletions.append(f"Subnet ({subnet['id']}): {str(e)}")

        # Delete all discovered VPCs with retry
        for vpc in vpcs_to_delete:
            try:
                self.logger.info(f"🗑️ Deleting VPC: {vpc['name']} ({vpc['id']})")
                max_retries = 3
                retry_count = 0
                success = False

                while retry_count < max_retries and not success:
                    try:
                        self.vpc_client.delete_vpc(vpc['id'])
                        success = True
                        break
                    except Exception as e:
                        if "404" in str(e) or "not found" in str(e).lower():
                            self.logger.info("VPC already deleted or not found")
                            success = True
                            break
                        elif ("still contains" in str(e).lower() or "cannot delete" in str(e).lower() or "in use" in str(e).lower()):
                            retry_count += 1
                            if retry_count < max_retries:
                                self.logger.info(f"VPC still contains resources, retrying in 15 seconds... (attempt {retry_count}/{max_retries})")
                                time.sleep(15)
                            else:
                                self.logger.warning(f"⚠️ VPC still contains resources after {max_retries} attempts.")
                                failed_deletions.append(f"VPC ({vpc['id']}): Still contains resources after retries")
                                success = True  # Continue
                                break
                        else:
                            raise
            except Exception as e:
                self.logger.error(f"❌ Failed to delete VPC: {e}")
                failed_deletions.append(f"VPC ({vpc['id']}): {str(e)}")

        # Remove state file
        try:
            if os.path.exists(self.state_file):
                os.remove(self.state_file)
                self.logger.info("State file removed")
            self.state = None
        except Exception as e:
            self.logger.error(f"❌ Failed to remove state file: {e}")
            failed_deletions.append(f"State file: {str(e)}")

        # Report results
        if failed_deletions:
            self.logger.warning(f"⚠️ {len(failed_deletions)} resource(s) could not be deleted:")
            for failure in failed_deletions:
                self.logger.warning(f"  - {failure}")
            self.logger.info("These resources may need manual cleanup in IBM Cloud console.")
        else:
            self.logger.info("✅ All resources successfully deleted")

        self._log_operation_end("complete resource destruction", destroy_all_start)
        return len(failed_deletions) == 0


def main():
    """Main CLI interface"""
    parser = argparse.ArgumentParser(description='IBM Cloud Linux GPU VM Manager')
    parser.add_argument('action', choices=[
        'create', 'destroy-vm', 'recreate', 'info', 'destroy-all', 'check'
    ], help='Action to perform: create (new VM), destroy-vm (keep volume), recreate (from volume), info (show status), destroy-all (delete everything), check (verify availability)')

    # Configuration options
    parser.add_argument('--project-name', help='Project name for resource naming')
    parser.add_argument('--region', help='IBM Cloud region')
    parser.add_argument('--zone', help='IBM Cloud zone')
    parser.add_argument('--instance-profile', help='Instance profile (for GPU support)')
    parser.add_argument('--vm-username', help='VM username')
    parser.add_argument('--vm-password', help='VM password')
    parser.add_argument('--packages', nargs='+', help='Additional packages to install')
    parser.add_argument('--yes', '-y', action='store_true',
                       help='Automatically answer yes to all prompts')

    args = parser.parse_args()

    # Create VM configuration
    config = VMConfig(
        project_name=args.project_name,
        region=args.region,
        zone=args.zone,
        instance_profile=args.instance_profile,
        vm_username=args.vm_username,
        vm_password=args.vm_password,
        packages=args.packages
    )

    # Initialize manager
    manager = IBMCloudVMManager(config)

    try:
        if args.action == 'create':
            print("Creating Linux GPU VM with L4 and persistent volume...")
            state = manager.create_vm()
            print(f"✅ VM created successfully!")
            print(f"VM Name: {state.vm_name}")
            print(f"Instance ID: {state.instance_id}")
            print(f"Volume ID: {state.volume_id}")

            # Get VM info to display connection details
            info = manager.get_vm_info()
            if 'public_ip' in info:
                print(f"Public IP: {info['public_ip']}")
                print(f"SSH: ssh {manager.config.vm_username}@{info['public_ip']}")
                private_key = f"{manager.config.project_name}-ssh-key"
                if os.path.exists(private_key):
                    print(f"SSH (key): ssh -i {private_key} {manager.config.vm_username}@{info['public_ip']}")

        elif args.action == 'destroy-vm':
            print("Destroying VM while preserving volume...")
            success = manager.destroy_vm_keep_disk()
            if success:
                print("✅ VM destroyed, volume preserved")
            else:
                print("❌ Failed to destroy VM")

        elif args.action == 'recreate':
            print("Recreating VM with existing volume...")
            state = manager.recreate_vm_with_volume()
            print("✅ VM recreated successfully!")

            # Get connection details
            info = manager.get_vm_info()
            if 'public_ip' in info:
                print(f"Public IP: {info['public_ip']}")
                print(f"SSH: ssh {manager.config.vm_username}@{info['public_ip']}")

        elif args.action == 'info':
            info = manager.get_vm_info()
            print("Current VM Status:")
            for key, value in info.items():
                print(f"  {key}: {value}")

        elif args.action == 'check':
            print("Checking resource availability...")
            available = manager.check_resource_availability()
            if available:
                print("✅ All requested resources appear to be available!")
                print("💡 This doesn't guarantee creation will succeed, but basic requirements are met.")
            else:
                print("❌ Some resources may not be available. Check the logs above for details.")

        elif args.action == 'destroy-all':
            print("⚠️ WARNING: This will destroy ALL resources including volumes!")

            if args.yes:
                confirm = True
            else:
                try:
                    response = input("Are you sure? [Y/n]: ").strip()
                    confirm = response.lower() in ['', 'y', 'yes']
                except KeyboardInterrupt:
                    print("\n❌ Operation cancelled by user")
                    return

            if confirm:
                success = manager.destroy_all_resources()
                if success:
                    print("✅ All resources destroyed")
                else:
                    print("❌ Failed to destroy all resources")
            else:
                print("Operation cancelled")

    except Exception as e:
        print(f"❌ Error: {e}")
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
