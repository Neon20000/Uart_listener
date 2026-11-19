#!/usr/bin/env bash
# =============================================================================
# NOT for published releases.
# =============================================================================
# WSL Ubuntu is often newer than 22.04 and produces binaries that need
# GLIBC_2.42+ — they crash on typical Linux PCs.
#
# For anything that goes to GitHub downloads/, use Windows + Docker:
#   .\build_linux.ps1
# which builds FROM ubuntu:22.04 (see Dockerfile.linux).
# =============================================================================
set -euo pipefail

echo "ERROR: Do not use WSL for release Linux builds."
echo "       Use Docker ubuntu:22.04 instead:"
echo "         .\\build_linux.ps1"
echo ""
echo "       Reason: WSL glibc is often too new (e.g. GLIBC_2.42 not found"
echo "       on Ubuntu 22.04/24.04 desktops)."
exit 1
