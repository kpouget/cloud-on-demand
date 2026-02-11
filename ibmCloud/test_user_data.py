#!/usr/bin/env python3
"""
Test different ways to pass user_data to IBM VPC
"""
import base64
from ibm_vpc import VpcV1

# Test what parameters create_instance accepts
vpc_client = VpcV1(authenticator=None)  # Just for testing method signature

# Print the method signature
import inspect
sig = inspect.signature(vpc_client.create_instance)
print("create_instance signature:")
for param_name, param in sig.parameters.items():
    print(f"  {param_name}: {param.annotation}")

# Test user_data encoding
test_script = "#cloud-config\nssh_pwauth: true"
encoded = base64.b64encode(test_script.encode()).decode()
print(f"\nTest user_data: {test_script}")
print(f"Encoded length: {len(encoded)}")
print(f"Encoded: {encoded}")