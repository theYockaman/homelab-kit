#!/usr/bin/env bash
# Tests for ensure_packages and ensure_app_packages functions

set -euo pipefail

# Source the utils.sh file
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/../lib/utils.sh"

echo "Running tests for ensure_packages functions..."

# Test 1: Check that functions exist
echo "Test 1: Checking if ensure_packages function exists..."
if declare -f ensure_packages > /dev/null; then
    echo "✓ ensure_packages function exists"
else
    echo "✗ ensure_packages function not found"
    exit 1
fi

echo "Test 2: Checking if ensure_app_packages function exists..."
if declare -f ensure_app_packages > /dev/null; then
    echo "✓ ensure_app_packages function exists"
else
    echo "✗ ensure_app_packages function not found"
    exit 1
fi

# Test 3: Check that the function detects apt-get and dpkg
echo "Test 3: Checking system detection..."
if command -v apt-get >/dev/null 2>&1 && command -v dpkg >/dev/null 2>&1; then
    echo "✓ apt-get and dpkg are available (Debian/Ubuntu system)"
    
    # Test 4: Test with a package that should already be installed
    echo "Test 4: Testing with likely installed package (bash)..."
    # Capture output to check if the function runs without error
    if ensure_packages bash 2>&1 | grep -q "already installed\|Installing"; then
        echo "✓ ensure_packages runs successfully with existing package"
    else
        echo "✗ ensure_packages failed with existing package"
        exit 1
    fi
    
    # Test 5: Test ensure_app_packages wrapper
    echo "Test 5: Testing ensure_app_packages wrapper..."
    if ensure_app_packages bash 2>&1 | grep -q "already installed\|Installing"; then
        echo "✓ ensure_app_packages wrapper works correctly"
    else
        echo "✗ ensure_app_packages wrapper failed"
        exit 1
    fi
else
    echo "⚠ Not on Debian/Ubuntu system, skipping installation tests"
fi

echo ""
echo "All tests passed! ✓"
