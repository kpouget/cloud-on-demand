#!/usr/bin/env python3
"""
Quick script to check and fix security group rules for SSH access
"""

import json
import os
from dotenv import load_dotenv
from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
from ibm_vpc import VpcV1

# Load environment
load_dotenv('.env.secret')
api_key = os.getenv('IC_API_KEY')

if not api_key:
    print("ERROR: IC_API_KEY not found in environment")
    exit(1)

# Initialize IBM Cloud VPC client
authenticator = IAMAuthenticator(api_key)
vpc_client = VpcV1(authenticator=authenticator)
vpc_client.set_service_url('https://eu-gb.iaas.cloud.ibm.com/v1')

def check_and_fix_security_groups():
    try:
        # Find our security group
        security_groups = vpc_client.list_security_groups().get_result()
        target_sg = None

        for sg in security_groups['security_groups']:
            if 'kpouget-gpu-vm-sg' in sg['name']:
                target_sg = sg
                print(f"Found security group: {sg['name']} ({sg['id']})")
                break

        if not target_sg:
            print("ERROR: Could not find security group for kpouget-gpu-vm")
            return

        sg_id = target_sg['id']

        # Check current rules
        print("\nCurrent security group rules:")
        rules = vpc_client.list_security_group_rules(sg_id).get_result()

        has_ssh_inbound = False
        for rule in rules['rules']:
            direction = rule['direction']
            protocol = rule['protocol']
            port_min = rule.get('port_min', 'N/A')
            port_max = rule.get('port_max', 'N/A')
            remote = rule.get('remote', {})
            remote_cidr = remote.get('cidr_block', 'N/A')

            print(f"  {direction} {protocol} {port_min}-{port_max} from {remote_cidr}")

            # Check if SSH inbound rule exists
            if (direction == 'inbound' and
                protocol == 'tcp' and
                port_min == 22 and port_max == 22):
                has_ssh_inbound = True

        # Add SSH rule if missing
        if not has_ssh_inbound:
            print("\nSSH inbound rule missing! Adding it...")
            ssh_rule = {
                'direction': 'inbound',
                'protocol': 'tcp',
                'port_min': 22,
                'port_max': 22,
                'remote': {'cidr_block': '0.0.0.0/0'}
            }

            result = vpc_client.create_security_group_rule(
                sg_id,
                security_group_rule_prototype=ssh_rule
            ).get_result()
            print(f"SSH rule added: {result['id']}")
        else:
            print("\nSSH inbound rule already exists")

        # Also check if we need ICMP (ping)
        has_icmp_inbound = False
        for rule in rules['rules']:
            if (rule['direction'] == 'inbound' and
                rule['protocol'] == 'icmp'):
                has_icmp_inbound = True
                break

        if not has_icmp_inbound:
            print("Adding ICMP (ping) rule...")
            icmp_rule = {
                'direction': 'inbound',
                'protocol': 'icmp',
                'remote': {'cidr_block': '0.0.0.0/0'}
            }

            result = vpc_client.create_security_group_rule(
                sg_id,
                security_group_rule_prototype=icmp_rule
            ).get_result()
            print(f"ICMP rule added: {result['id']}")

        print("\nSecurity group configuration complete!")
        print("Try SSH again in 30-60 seconds...")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == '__main__':
    check_and_fix_security_groups()