"""
Shell command execution utilities.

This module provides safe and logged shell command execution
to replace the various shell commands used in the Makefile.
"""

import subprocess
import logging
import os
import shlex
from typing import Dict, List, Optional, Tuple, Union
from pathlib import Path

logger = logging.getLogger(__name__)


class ShellExecutionError(Exception):
    """Raised when a shell command fails."""
    def __init__(self, command: str, return_code: int, stdout: str, stderr: str):
        self.command = command
        self.return_code = return_code
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(f"Command '{command}' failed with return code {return_code}")


class ShellExecutor:
    """
    Handles safe shell command execution with logging and error handling.

    Replaces the various shell commands and subprocess calls used in
    the original Makefile implementation.
    """

    def __init__(self, working_dir: Optional[Union[str, Path]] = None,
                 env_vars: Optional[Dict[str, str]] = None,
                 timeout: Optional[int] = None):
        """
        Initialize the shell executor.

        Args:
            working_dir: Working directory for commands (default: current directory)
            env_vars: Additional environment variables to set
            timeout: Default timeout for commands in seconds
        """
        self.working_dir = Path(working_dir) if working_dir else Path.cwd()
        self.env_vars = env_vars or {}
        self.timeout = timeout
        self.logger = logger

    def run_command(self, command: Union[str, List[str]],
                   check: bool = True,
                   capture_output: bool = True,
                   input_data: Optional[str] = None,
                   timeout: Optional[int] = None,
                   env_vars: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
        """
        Execute a shell command.

        Args:
            command: Command to execute (string or list of arguments)
            check: Whether to raise exception on non-zero exit code
            capture_output: Whether to capture stdout and stderr
            input_data: Input data to pass to the command
            timeout: Command timeout in seconds
            env_vars: Additional environment variables for this command

        Returns:
            CompletedProcess object with execution results

        Raises:
            ShellExecutionError: If command fails and check=True
        """
        # Prepare command
        if isinstance(command, str):
            cmd_args = shlex.split(command)
            cmd_str = command
        else:
            cmd_args = command
            cmd_str = shlex.join(command)

        # Prepare environment
        env = os.environ.copy()
        env.update(self.env_vars)
        if env_vars:
            env.update(env_vars)

        # Use provided timeout or default
        cmd_timeout = timeout or self.timeout

        self.logger.debug(f"Executing command: {cmd_str}")
        self.logger.debug(f"Working directory: {self.working_dir}")

        try:
            result = subprocess.run(
                cmd_args,
                cwd=self.working_dir,
                env=env,
                capture_output=capture_output,
                text=True,
                input=input_data,
                timeout=cmd_timeout,
                check=False  # We handle checking manually
            )

            self.logger.debug(f"Command completed with return code: {result.returncode}")

            if capture_output:
                self.logger.debug(f"STDOUT: {result.stdout}")
                if result.stderr:
                    self.logger.debug(f"STDERR: {result.stderr}")

            if check and result.returncode != 0:
                raise ShellExecutionError(
                    cmd_str,
                    result.returncode,
                    result.stdout if capture_output else "",
                    result.stderr if capture_output else ""
                )

            return result

        except subprocess.TimeoutExpired as e:
            self.logger.error(f"Command timed out after {cmd_timeout}s: {cmd_str}")
            raise ShellExecutionError(
                cmd_str,
                -1,
                e.stdout.decode() if e.stdout else "",
                e.stderr.decode() if e.stderr else ""
            )
        except FileNotFoundError:
            self.logger.error(f"Command not found: {cmd_args[0]}")
            raise ShellExecutionError(cmd_str, -1, "", f"Command not found: {cmd_args[0]}")

    def run_command_with_live_output(self, command: Union[str, List[str]],
                                   filter_patterns: Optional[List[str]] = None,
                                   log_file: Optional[Union[str, Path]] = None,
                                   env_vars: Optional[Dict[str, str]] = None) -> int:
        """
        Execute a command with live output streaming and optional filtering.

        Useful for long-running commands like cluster installation.

        Args:
            command: Command to execute
            filter_patterns: Patterns to filter out from output (for security)
            log_file: File to write output to
            env_vars: Additional environment variables

        Returns:
            Return code of the command
        """
        # Prepare command
        if isinstance(command, str):
            cmd_args = shlex.split(command)
            cmd_str = command
        else:
            cmd_args = command
            cmd_str = shlex.join(command)

        # Prepare environment
        env = os.environ.copy()
        env.update(self.env_vars)
        if env_vars:
            env.update(env_vars)

        self.logger.info(f"Executing command with live output: {cmd_str}")

        # Open log file if specified
        log_file_handle = None
        if log_file:
            log_file_path = Path(log_file)
            log_file_path.parent.mkdir(parents=True, exist_ok=True)
            log_file_handle = open(log_file_path, 'w')

        try:
            process = subprocess.Popen(
                cmd_args,
                cwd=self.working_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,  # Line buffered
                universal_newlines=True
            )

            # Stream output
            while True:
                output = process.stdout.readline()
                if output == '' and process.poll() is not None:
                    break

                if output:
                    line = output.strip()

                    # Filter sensitive information
                    if filter_patterns:
                        for pattern in filter_patterns:
                            if pattern.lower() in line.lower():
                                line = "[FILTERED]"
                                break

                    # Print to console
                    print(line)

                    # Write to log file
                    if log_file_handle:
                        log_file_handle.write(output)
                        log_file_handle.flush()

            return_code = process.poll()
            self.logger.info(f"Command completed with return code: {return_code}")

            return return_code

        finally:
            if log_file_handle:
                log_file_handle.close()

    def check_command_exists(self, command: str) -> bool:
        """
        Check if a command exists in the PATH.

        Args:
            command: Command name to check

        Returns:
            True if command exists, False otherwise
        """
        try:
            result = self.run_command(["which", command], check=False, capture_output=True)
            exists = result.returncode == 0
            self.logger.debug(f"Command '{command}' exists: {exists}")
            return exists
        except Exception:
            return False

    def download_file(self, url: str, output_path: Union[str, Path],
                     quiet: bool = True) -> bool:
        """
        Download a file using wget.

        Args:
            url: URL to download
            output_path: Where to save the file
            quiet: Whether to suppress wget output

        Returns:
            True if successful, False otherwise
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = ["wget"]
        if quiet:
            cmd.append("--quiet")
        cmd.extend(["-O", str(output_path), url])

        try:
            self.run_command(cmd)
            self.logger.info(f"Downloaded {url} to {output_path}")
            return True
        except ShellExecutionError as e:
            self.logger.error(f"Failed to download {url}: {e}")
            return False

    def extract_tar_gz(self, archive_path: Union[str, Path],
                      extract_file: str,
                      destination: Union[str, Path]) -> bool:
        """
        Extract a specific file from a tar.gz archive.

        Args:
            archive_path: Path to the tar.gz archive
            extract_file: Name of file to extract
            destination: Where to place the extracted file

        Returns:
            True if successful, False otherwise
        """
        try:
            # Extract the file
            self.run_command([
                "tar", "xzf", str(archive_path), extract_file
            ])

            # Move to destination
            extracted_path = Path(self.working_dir) / extract_file
            dest_path = Path(destination)

            if extracted_path.exists():
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                extracted_path.rename(dest_path)
                self.logger.info(f"Extracted {extract_file} to {dest_path}")
                return True
            else:
                self.logger.error(f"Expected file {extract_file} not found after extraction")
                return False

        except ShellExecutionError as e:
            self.logger.error(f"Failed to extract {extract_file}: {e}")
            return False

    def confirm_action(self, message: str, default: bool = True) -> bool:
        """
        Ask user for confirmation (equivalent to the Makefile read prompts).

        Args:
            message: Message to display to user
            default: Default value if user just presses Enter

        Returns:
            True if user confirms, False otherwise
        """
        suffix = "[Y/n]" if default else "[y/N]"
        response = input(f"{message} {suffix} ").strip().lower()

        if not response:
            return default

        return response in ['y', 'yes']

    def set_file_executable(self, file_path: Union[str, Path]) -> None:
        """
        Make a file executable.

        Args:
            file_path: Path to the file to make executable
        """
        try:
            self.run_command(["chmod", "+x", str(file_path)])
            self.logger.debug(f"Made {file_path} executable")
        except ShellExecutionError as e:
            self.logger.error(f"Failed to make {file_path} executable: {e}")