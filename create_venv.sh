#!/bin/bash
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian UI
#
# Create the python virtual environment for development and testing
#
# Copyright (C) 2026 Fernando Moyano <jofemodo@zynthian.org>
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

python3 -m venv --system-site-packages venv
source venv/bin/activate
python -m pip install --upgrade pip
if [[ "$1" == "all" ]]; then
	pip install -r requirements_all.txt
else
	pip install -r requirements.txt
fi
