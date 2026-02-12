# Configuration System

This directory contains the new YAML-based configuration system that replaces the previous Python configuration and Makefile variables.

## Configuration Files:

### 1. `ibm-config.yaml` - IBM Cloud Constants
Contains IBM Cloud-specific constants that rarely change:
- Base domain (`ibm.rhperfscale.org`)
- Default machine types (`bx3d-4x40`)
- IBM-specific requirements (credentials mode, publish type)
- Required tools and environment variables

### 2. `openshift-config.yaml` - OpenShift Constants
Contains OpenShift-specific constants:
- Default OpenShift version
- Installer download URL template
- Default networking configuration
- Template file paths and placeholders

### 3. `user-config.yaml` - User Preferences
Contains user-specific settings that can be customized:
- Default IBM region (e.g., `ca-tor`)
- Custom cluster names
- Paths to secret files
- Tool preferences (diff tool, backup settings)
- Override settings for machine types, replicas, etc.

## Usage:

1. **Setup secrets first:**
   ```bash
   # Create your secret files (see ../secrets/README.md)
   cp ~/Downloads/pull-secret.txt ../secrets/pull-secret.json
   cp ~/.ssh/id_rsa.pub ../secrets/ssh-key.pub
   ```

2. **Customize user preferences:**
   ```bash
   # Edit your personal settings
   vim user-config.yaml
   ```

3. **Deploy cluster:**
   ```bash
   # The Python tools will automatically load all three config files
   python3 ../ibm_cluster.py deploy
   ```

## Configuration Loading Order:

1. Load IBM constants (`ibm-config.yaml`)
2. Load OpenShift constants (`openshift-config.yaml`)
3. Load user preferences (`user-config.yaml`)
4. Apply environment variable overrides

User settings override defaults where applicable.

## Benefits:

- **Security**: Secrets are separated from configuration
- **Flexibility**: Easy to customize without modifying constants
- **Maintainability**: Clear separation of concerns
- **Version Control**: Safe to commit configs (secrets are gitignored)
- **Portability**: Easy to share configurations between users