# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian UI
#
# Set the environment for running the zynthian UI in debug mode
#
# Copyright (C) 2024-2025 Fernando Moyano <jofemodo@zynthian.org>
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

# -----------------------------------------------------------------------------
# Use it like this:
# Run once:
# > source zynthian_debug.sh
# Run many:
# > ./zynthian_main.py
# -----------------------------------------------------------------------------

#killall -9 startx
#killall -9 xinit
#rm -f /tmp/.X0-lock

#startx xterm -- :0 &
export DISPLAY=:0
export ZYNTHIAN_LOG_LEVEL=10
export ZYNTHIAN_DEBUG_THREAD=1
export ZYNTHIAN_UI_POWER_SAVE_MINUTES="0"
powersave_control.sh off
./zynthian_main.py
