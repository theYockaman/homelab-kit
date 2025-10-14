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

# ensure_packages: Idempotently install missing packages on Debian/Ubuntu
# Usage: ensure_packages [package1 package2 ...]
# If no packages specified, installs a default set of utilities
ensure_packages() {
    # Default packages if none specified
    local packages=("$@")
    if [ ${#packages[@]} -eq 0 ]; then
        packages=(git curl wget unzip ca-certificates gnupg lsb-release software-properties-common whiptail rsync ufw)
    fi

    # Check if we're on a Debian/Ubuntu system with apt
    if ! command -v dpkg &> /dev/null || ! command -v apt-get &> /dev/null; then
        log_error "Package management requires dpkg and apt-get (Debian/Ubuntu)"
        log_error "Cannot install packages: ${packages[*]}"
        return 1
    fi

    # Find missing packages
    local missing=()
    for pkg in "${packages[@]}"; do
        if ! dpkg -l "$pkg" 2>/dev/null | grep -q "^ii"; then
            missing+=("$pkg")
        fi
    done

    # Install missing packages if any
    if [ ${#missing[@]} -gt 0 ]; then
        log_info "Installing missing packages: ${missing[*]}"
        if ! sudo apt-get install -y "${missing[@]}"; then
            log_error "Failed to install packages: ${missing[*]}"
            return 1
        fi
        log_info "Successfully installed packages: ${missing[*]}"
    else
        log_info "All requested packages already installed"
    fi

    return 0
}

# ensure_app_packages: Ensure app-specific packages are installed
# Usage: ensure_app_packages <app-name>
ensure_app_packages() {
    local app_name="$1"
    local packages=()

    case "$app_name" in
        torrent-utility)
            packages=(qbittorrent-nox)
            ;;
        nas-utility)
            packages=(samba filebrowser)
            ;;
        git-utility)
            packages=(git curl)
            ;;
        network-utility)
            packages=(netplan.io)
            ;;
        *)
            # Unknown app - no-op
            log_info "No specific package requirements for app: $app_name"
            return 0
            ;;
    esac

    log_info "Ensuring packages for $app_name: ${packages[*]}"
    ensure_packages "${packages[@]}"
}

# run_subapp: Launch a managed subapp after ensuring its packages
# Usage: run_subapp <app-name> [args...]
run_subapp() {
    local app_name="$1"
    shift
    
    # Ensure app packages are installed
    if ! ensure_app_packages "$app_name"; then
        log_error "Failed to ensure packages for $app_name"
        
        # Show error based on whether we're in interactive mode
        if [ -t 0 ] && command -v whiptail &> /dev/null; then
            whiptail --title "Package Installation Error" \
                --msgbox "Failed to install required packages for $app_name.\nPlease check your system and try again." 10 60
        else
            log_error "Cannot launch $app_name without required packages"
        fi
        return 1
    fi
    
    # Launch the subapp
    local subapp_path="/usr/local/bin/$app_name"
    if [ -x "$subapp_path" ]; then
        log_info "Launching $app_name..."
        exec "$subapp_path" "$@"
    else
        log_error "Subapp not found or not executable: $subapp_path"
        return 1
    fi
}