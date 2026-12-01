#!/bin/bash
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Libraries
#
# Build all zynthian libraries
#
# Copyright (C) 2026 Brian Walton <riban@zynthian.org>
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

BUILD_TYPE="Release"
if [ $# -ge 1 ]; then
    BUILD_TYPE=$1
fi

scripts=(
  "zynsmf/build.sh"
  "zynseq/build.sh"
  "zynaudioplayer/build.sh"
  "zynmixer/build.sh"
  "zynclippy/build.sh"
  "zynaudio2midi/build.sh"
)

overall_success=0
failed_scripts=()

for script in "${scripts[@]}"; do
  echo "Running $script..."
  "$SCRIPT_PATH/$script" $BUILD_TYPE
  exit_code=$?

  if [ $exit_code -ne 0 ]; then
    echo "❌ $script failed (exit code $exit_code)"
    overall_success=1
    failed_scripts+=("$script")
  else
    echo "✅ $script succeeded"
  fi

  echo
done

echo "=============================="
if [ $overall_success -eq 0 ]; then
  echo "🎉 Overall result: SUCCESS — all scripts completed successfully"
else
  echo "⚠️  Overall result: FAILURE"
  echo "Failed scripts:"
  for script in "${failed_scripts[@]}"; do
    echo "  - $script"
  done
fi
echo "=============================="

exit $overall_success
