#!/usr/bin/env python3
"""
Debug script to check what user data is being generated
"""
import base64
from ibm_vm_manager import VMConfig

# Create the same config as the main script
config = VMConfig()

print("=== USER DATA DEBUG ===")
print(f"Project name: {config.project_name}")
print(f"VM username: {config.vm_username}")
print(f"VM password: {config.vm_password}")
print("")

print("=== RAW USER DATA SCRIPT ===")
if config.user_data_script:
    print(config.user_data_script)
else:
    print("❌ user_data_script is None or empty!")

print("\n=== BASE64 ENCODED USER DATA ===")
if config.user_data_script:
    encoded = base64.b64encode(config.user_data_script.encode()).decode()
    print(f"Length: {len(encoded)} characters")
    print(f"First 200 chars: {encoded[:200]}...")
else:
    print("❌ Cannot encode - user_data_script is None!")