#!/bin/bash
# ******************************************************************************
# ZYNTHIAN PROJECT: Step Sequencer Library
#
# Build the zynseq library
#
# Copyright (C) 2019-2026 Brian Walton <riban@zynthian.org>
#                         Fernando Moyano <jofemodo@zynthian.org>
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

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"

BUILD_TYPE="Release"
if [ $# -ge 1 ]; then
    BUILD_TYPE=$1
fi

# Use the library prebuilt by CI for exactly these sources if there is one (see ../prebuilt.sh)
source "$DIR/../prebuilt.sh"
zynlibs_prebuilt_install "$DIR" "$BUILD_TYPE" && exit 0
rm -f "$DIR/build/.prebuilt"

pushd $DIR
	if [ ! -d build ]; then
		mkdir build
	fi
	pushd build
		cmake -DCMAKE_BUILD_TYPE="$BUILD_TYPE" -D CMAKE_CXX_FLAGS="-Wno-psabi" ..
		make
		success=$?
	popd
popd
exit $success
