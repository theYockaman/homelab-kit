#!/usr/bin/env bash

set -euo pipefail
IFS=$'\n\t'

APP_NAME="git-utility"


exit_program() {
    echo "Exiting program."
    exit 0
}

delete_app() {
    source /usr/local/lib/$APP_NAME/delete_app.sh
}


log_info() {
    echo "[INFO] $*"
}

log_error() {
    echo "[ERROR] $*" >&2
}

# Ensure packages are installed on Debian/Ubuntu systems
# Usage: ensure_packages [package1 package2 ...]
# If no packages specified, installs default list
ensure_packages() {
    # Default package list
    local DEFAULT_PACKAGES=(
        git
        curl
        wget
        unzip
        ca-certificates
        gnupg
        lsb-release
        software-properties-common
        whiptail
        rsync
        ufw
    )
    
    # Use provided packages or default list
    local PACKAGES=("$@")
    if [ ${#PACKAGES[@]} -eq 0 ]; then
        PACKAGES=("${DEFAULT_PACKAGES[@]}")
    fi
    
    # Check if we're on a Debian/Ubuntu system
    if ! command -v apt-get >/dev/null 2>&1 || ! command -v dpkg >/dev/null 2>&1; then
        log_error "This function requires apt-get and dpkg (Debian/Ubuntu system)"
        return 1
    fi
    
    # Find missing packages
    local MISSING_PACKAGES=()
    for pkg in "${PACKAGES[@]}"; do
        if ! dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed"; then
            MISSING_PACKAGES+=("$pkg")
        fi
    done
    
    # Install missing packages if any
    if [ ${#MISSING_PACKAGES[@]} -gt 0 ]; then
        log_info "Installing missing packages: ${MISSING_PACKAGES[*]}"
        sudo apt-get update && sudo apt-get install -y "${MISSING_PACKAGES[@]}"
    else
        log_info "All requested packages are already installed"
    fi
}

# Wrapper function for ensure_packages
ensure_app_packages() {
    ensure_packages "$@"
}