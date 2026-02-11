#!/usr/bin/env python3
"""
Check and fix floating IP attachment to VM
"""

import json
import os
from dotenv import load_dotenv
from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
from ibm_vpc import VpcV1

# Load environment
load_dotenv('.env.secret')
api_key = os.getenv('IC_API_KEY')

authenticator = IAMAuthenticator(api_key)
vpc_client = VpcV1(authenticator=authenticator)
vpc_client.set_service_url('https://eu-gb.iaas.cloud.ibm.com/v1')

def check_floating_ip():
    try:
        # Find our floating IP
        floating_ips = vpc_client.list_floating_ips().get_result()
        target_fip = None

        for fip in floating_ips['floating_ips']:
            if 'kpouget-gpu-vm' in fip['name']:
                target_fip = fip
                break

        if not target_fip:
            print("ERROR: Could not find floating IP")
            return

        print(f"Floating IP: {target_fip['address']} ({target_fip['name']})")
        print(f"Status: {target_fip['status']}")

        # Check if it's attached
        if 'target' in target_fip and target_fip['target']:
            print(f"Attached to: {target_fip['target']}")
        else:
            print("❌ Floating IP is NOT attached!")

            # Find our VM instance
            instances = vpc_client.list_instances().get_result()
            target_instance = None

            for instance in instances['instances']:
                if 'kpouget-gpu-vm' in instance['name']:
                    target_instance = instance
                    break

            if not target_instance:
                print("ERROR: Could not find VM instance")
                return

            print(f"Found VM: {target_instance['name']} ({target_instance['id']})")

            # Get primary network interface ID
            primary_ni = target_instance['primary_network_interface']
            ni_id = primary_ni['id']
            print(f"Primary network interface: {ni_id}")

            # Attach floating IP to network interface
            print("Attempting to attach floating IP...")
            try:
                result = vpc_client.add_instance_network_interface_floating_ip(
                    target_instance['id'],
                    ni_id,
                    target_fip['id']
                ).get_result()
                print(f"✅ Floating IP attached successfully!")
                print(f"You should now be able to access VM at {target_fip['address']}")
            except Exception as e:
                print(f"❌ Failed to attach floating IP: {e}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == '__main__':
    check_floating_ip()