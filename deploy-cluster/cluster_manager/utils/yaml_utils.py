"""
YAML manipulation utilities.

This module provides Python-based YAML manipulation to replace
yq commands used in the original Makefile implementation.
"""

import yaml
import shutil
from pathlib import Path
from typing import Any, Dict, Optional, Union
import logging

logger = logging.getLogger(__name__)


class YAMLManager:
    """
    Manages YAML file operations for cluster configuration.

    Replaces the yq commands used in the Makefile with Python-based
    YAML manipulation using PyYAML.
    """

    @staticmethod
    def load_yaml(file_path: Union[str, Path]) -> Dict[str, Any]:
        """
        Load YAML content from a file.

        Args:
            file_path: Path to the YAML file

        Returns:
            Dictionary containing the YAML data

        Raises:
            FileNotFoundError: If the file doesn't exist
            yaml.YAMLError: If the file is not valid YAML
        """
        file_path = Path(file_path)
        logger.debug(f"Loading YAML from {file_path}")

        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                content = yaml.safe_load(file)
                logger.debug(f"Successfully loaded YAML from {file_path}")
                return content or {}
        except FileNotFoundError:
            logger.error(f"YAML file not found: {file_path}")
            raise
        except yaml.YAMLError as e:
            logger.error(f"Invalid YAML in {file_path}: {e}")
            raise

    @staticmethod
    def save_yaml(data: Dict[str, Any], file_path: Union[str, Path], backup: bool = True) -> None:
        """
        Save YAML content to a file.

        Args:
            data: Dictionary to save as YAML
            file_path: Path where to save the YAML file
            backup: Whether to create a backup of existing file

        Raises:
            OSError: If there's an error writing the file
        """
        file_path = Path(file_path)
        logger.debug(f"Saving YAML to {file_path}")

        # Create backup if requested and file exists
        if backup and file_path.exists():
            backup_path = file_path.with_suffix(f"{file_path.suffix}.back")
            logger.debug(f"Creating backup at {backup_path}")
            shutil.copy2(file_path, backup_path)

        # Ensure parent directory exists
        file_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            with open(file_path, 'w', encoding='utf-8') as file:
                yaml.safe_dump(data, file, default_flow_style=False, sort_keys=False, indent=2)
                logger.debug(f"Successfully saved YAML to {file_path}")
        except OSError as e:
            logger.error(f"Error saving YAML to {file_path}: {e}")
            raise

    def update_yaml_value(self, file_path: Union[str, Path], key_path: str, value: Any) -> None:
        """
        Update a specific value in a YAML file.

        Equivalent to yq -yi '.key = value' file.yaml

        Args:
            file_path: Path to the YAML file
            key_path: Dot-separated path to the key (e.g., "platform.ibmcloud.region")
            value: Value to set

        Example:
            update_yaml_value("config.yaml", "platform.ibmcloud.region", "ca-tor")
        """
        file_path = Path(file_path)
        logger.debug(f"Updating {file_path}: {key_path} = {value}")

        data = self.load_yaml(file_path)
        self._set_nested_value(data, key_path.split('.'), value)
        self.save_yaml(data, file_path)

    @staticmethod
    def _set_nested_value(data: Dict[str, Any], keys: list, value: Any) -> None:
        """
        Set a nested value in a dictionary using a list of keys.

        Args:
            data: Dictionary to modify
            keys: List of keys representing the path
            value: Value to set
        """
        current = data
        for key in keys[:-1]:
            if key not in current:
                current[key] = {}
            elif not isinstance(current[key], dict):
                current[key] = {}
            current = current[key]

        current[keys[-1]] = value

    def update_multiple_values(self, file_path: Union[str, Path], updates: Dict[str, Any]) -> None:
        """
        Update multiple values in a YAML file in a single operation.

        Args:
            file_path: Path to the YAML file
            updates: Dictionary mapping key paths to values

        Example:
            updates = {
                "platform.ibmcloud.region": "ca-tor",
                "baseDomain": "ibm.rhperfscale.org",
                "compute[0].replicas": 1
            }
        """
        file_path = Path(file_path)
        logger.debug(f"Updating multiple values in {file_path}: {updates}")

        data = self.load_yaml(file_path)

        for key_path, value in updates.items():
            if '[' in key_path and ']' in key_path:
                # Handle array notation like "compute[0].replicas"
                self._set_array_value(data, key_path, value)
            else:
                # Handle regular dot notation
                self._set_nested_value(data, key_path.split('.'), value)

        self.save_yaml(data, file_path)

    @staticmethod
    def _set_array_value(data: Dict[str, Any], key_path: str, value: Any) -> None:
        """
        Set a value in an array using array notation.

        Args:
            data: Dictionary to modify
            key_path: Key path with array notation (e.g., "compute[0].replicas")
            value: Value to set
        """
        # Parse array notation like "compute[0].replicas"
        parts = key_path.split('[')
        array_key = parts[0]

        # Get array index and remaining path
        remaining = parts[1]
        index_end = remaining.find(']')
        index = int(remaining[:index_end])
        remaining_path = remaining[index_end + 1:].lstrip('.')

        # Navigate to the array
        current = data
        for key in array_key.split('.'):
            if key:
                current = current.setdefault(key, {})

        # Ensure the array exists and has enough elements
        if not isinstance(current, list):
            current = data
            for key in array_key.split('.')[:-1]:
                if key:
                    current = current[key]
            current[array_key.split('.')[-1]] = []
            current = current[array_key.split('.')[-1]]

        while len(current) <= index:
            current.append({})

        # Set the value
        if remaining_path:
            YAMLManager._set_nested_value(current[index], remaining_path.split('.'), value)
        else:
            current[index] = value

    def copy_and_replace_placeholder(self, source_path: Union[str, Path],
                                   dest_path: Union[str, Path],
                                   placeholder: str,
                                   replacement: str) -> None:
        """
        Copy a YAML file and replace a placeholder value.

        Equivalent to: cp source dest && sed -i "s/placeholder/replacement/" dest

        Args:
            source_path: Source YAML file path
            dest_path: Destination YAML file path
            placeholder: Placeholder text to replace
            replacement: Replacement text

        Example:
            copy_and_replace_placeholder("template.yaml", "cluster.yaml",
                                       "CLUSTER_NAME", "my-cluster")
        """
        source_path = Path(source_path)
        dest_path = Path(dest_path)

        logger.debug(f"Copying {source_path} to {dest_path} and replacing '{placeholder}' with '{replacement}'")

        # Ensure destination directory exists
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        # Read source file as text (not YAML) to preserve formatting
        with open(source_path, 'r', encoding='utf-8') as file:
            content = file.read()

        # Replace placeholder
        content = content.replace(placeholder, replacement)

        # Write to destination
        with open(dest_path, 'w', encoding='utf-8') as file:
            file.write(content)

        logger.debug(f"Successfully copied and modified {dest_path}")

    def validate_install_config(self, file_path: Union[str, Path]) -> bool:
        """
        Validate an install-config.yaml file.

        Args:
            file_path: Path to the install-config.yaml file

        Returns:
            True if valid, False otherwise
        """
        file_path = Path(file_path)
        logger.debug(f"Validating install-config.yaml at {file_path}")

        try:
            data = self.load_yaml(file_path)

            # Basic validation checks
            required_fields = ['apiVersion', 'metadata', 'baseDomain', 'compute', 'controlPlane']
            for field in required_fields:
                if field not in data:
                    logger.error(f"Missing required field: {field}")
                    return False

            # Validate metadata has name
            if 'name' not in data.get('metadata', {}):
                logger.error("Missing metadata.name field")
                return False

            # Validate compute and controlPlane are arrays
            if not isinstance(data.get('compute'), list):
                logger.error("compute field must be an array")
                return False

            if not isinstance(data.get('controlPlane'), dict):
                logger.error("controlPlane field must be an object")
                return False

            logger.debug("install-config.yaml validation passed")
            return True

        except Exception as e:
            logger.error(f"Validation failed: {e}")
            return False