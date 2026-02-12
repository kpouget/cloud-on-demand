# Secrets Directory

This directory should contain your actual secret files. These files are referenced in `configs/user-config.yaml`.

## Required Files:

### `pull-secret.json`
Your OpenShift pull secret in JSON format. You can download this from:
https://console.redhat.com/openshift/install/pull-secret

Example structure:
```json
{"auths":{"cloud.openshift.com":{"auth":"<auth-token>","email":"your-email@example.com"},"quay.io":{"auth":"<auth-token>","email":"your-email@example.com"}}}
```

### `ssh-key.pub`
Your public SSH key for cluster access.

Example:
```
ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQC... your-email@example.com
```

## Security Notes:

- **DO NOT commit these files to version control**
- Add `secrets/` to your `.gitignore` file
- These files contain sensitive authentication information
- The `pull-secret.json` contains registry authentication tokens
- The SSH key allows access to your OpenShift cluster nodes

## Setup:

1. Create your pull secret file:
   ```bash
   # Download from Red Hat and save as:
   cp ~/Downloads/pull-secret.txt secrets/pull-secret.json
   ```

2. Copy your SSH public key:
   ```bash
   cp ~/.ssh/id_rsa.pub secrets/ssh-key.pub
   ```

3. Update `configs/user-config.yaml` if you use different filenames or paths.