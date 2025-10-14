#!/bin/bash
#============================================================
# mac_backup_and_apps.sh
# Backup Desktop and Documents, and list installed apps
#============================================================

set -e

#------------------------------------------------------------
# Variables
#------------------------------------------------------------
USER_HOME="$HOME"
BACKUP_DIR="$USER_HOME/Desktop/mac_backup_$(date +%Y%m%d_%H%M%S)"
APP_LIST_FILE="$BACKUP_DIR/installed_apps.txt"

#------------------------------------------------------------
# Create Backup Folder
#------------------------------------------------------------
mkdir -p "$BACKUP_DIR/Desktop"
mkdir -p "$BACKUP_DIR/Documents"

echo "📁 Backup folder created at: $BACKUP_DIR"

#------------------------------------------------------------
# Copy Desktop and Documents
#------------------------------------------------------------
echo "⬆️ Copying Desktop..."
cp -R "$USER_HOME/Desktop/" "$BACKUP_DIR/Desktop/" 2>/dev/null || echo "⚠️ Skipped Desktop (maybe empty)"

echo "⬆️ Copying Documents..."
cp -R "$USER_HOME/Documents/" "$BACKUP_DIR/Documents/" 2>/dev/null || echo "⚠️ Skipped Documents (maybe empty)"

#------------------------------------------------------------
# List Installed Applications
#------------------------------------------------------------
echo "🧾 Gathering list of installed applications..."

{
    echo "==== Applications (/Applications) ===="
    ls /Applications | sort
    echo ""
    
    echo "==== System Applications (/System/Applications) ===="
    ls /System/Applications | sort
    echo ""
    
    echo "==== User Applications (~/Applications) ===="
    ls "$USER_HOME/Applications" 2>/dev/null | sort || echo "No user-level apps found."
} > "$APP_LIST_FILE"

echo "✅ Application list saved to: $APP_LIST_FILE"

#------------------------------------------------------------
# Summary
#------------------------------------------------------------
echo "🎉 Backup completed!"
echo "📦 Desktop and Documents copied to: $BACKUP_DIR"
echo "🧾 Installed apps listed in: $APP_LIST_FILE"
