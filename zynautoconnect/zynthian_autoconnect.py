# ********************************************************************
# ZYNTHIAN PROJECT: Zynthian Autoconnector
#
# Autoconnect Jack clients
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#
# ********************************************************************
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
# ********************************************************************

import os
import re
import usb
import json
import jack
import psutil
import pexpect
import logging
import subprocess
import alsaaudio
import traceback
from time import sleep
from threading import Thread

# Zynthian specific modules
import zynconf
from zyncoder.zyncore import lib_zyncore
from zyngui import zynthian_gui_config
from zyngine.zynthian_mainloop_lock import MainLoopLock

# -------------------------------------------------------------------------------
# Configure logging
# -------------------------------------------------------------------------------

log_level = int(os.environ.get('ZYNTHIAN_LOG_LEVEL', logging.WARNING))

logger = logging.getLogger(__name__)
logger.setLevel(log_level)

# if log_level==logging.DEBUG:
# import inspect

# -------------------------------------------------------------------------------
# Fake port class
# -------------------------------------------------------------------------------


class fake_port:
    def __init__(self, name):
        self.name = name
        self.short_name = name
        self.aliases = [name, name]

    def set_alias(self, alias):
        if len(self.aliases < 2):
            self.aliases.append(alias)

    def unset_alias(self, alias):
        try:
            self.aliases.remove(alias)
        except:
            pass

# -------------------------------------------------------------------------------
# Patch the jack library when running under pipewire
# -------------------------------------------------------------------------------

# pipewire-jack keeps no aliases on another client's ports: zynautoconnect keeps them here, by port uuid.
# jack.Client.get_ports returns new port objects at every call, so aliases kept on the object were lost at the
# next cycle, every hardware MIDI port looked new and midi_autoconnect ran every 2 s.
pipewire_port_aliases = {}


def patch_jack_library(port_class=jack.Port):
    # 1. Capture the original, official read-only property logic
    original_aliases_getter = port_class.aliases

    # 2. Define a custom getter that checks for our injected fallback aliases
    def patched_aliases_getter(self):
        # Aliases we set on this port, whichever object stands for it
        if self.uuid in pipewire_port_aliases:
            return pipewire_port_aliases[self.uuid]

        # Otherwise, fallback cleanly to standard library behavior
        return original_aliases_getter.__get__(self, port_class)

    # 3. Define a custom setter to gracefully consume `port.aliases = [...]` calls
    def patched_aliases_setter(self, value):
        if isinstance(value, list):
            pipewire_port_aliases[self.uuid] = value
        else:
            raise TypeError("Aliases must be provided as a list of strings.")

    # 4. Inject the new writable property directly into the base library
    port_class.aliases = property(patched_aliases_getter, patched_aliases_setter)

    # 5. Patch the set_alias/unset_alias methods to avoid pw-jack failure loops
    def patched_set_alias(self, alias):
        if self.uuid not in pipewire_port_aliases:
            # Initialize with current system ones if empty
            pipewire_port_aliases[self.uuid] = list(original_aliases_getter.__get__(self, port_class))
        aliases = pipewire_port_aliases[self.uuid]
        if alias not in aliases and len(aliases) < 2:
            aliases.append(alias)
        return 0  # Return success code

    def patched_unset_alias(self, alias):
        if alias in pipewire_port_aliases.get(self.uuid, []):
            pipewire_port_aliases[self.uuid].remove(alias)
        return 0  # Return success code

    port_class.set_alias = patched_set_alias
    port_class.unset_alias = patched_unset_alias


# Friendly names published as JACK metadata, by port uuid
pipewire_port_pretty_names = {}


def publish_pipewire_port_names():
    """Publish each port's friendly name (alias 1) as its JACK pretty-name metadata

    Under jack2 every JACK client (webconf, jack_lsp -A) reads the aliases zynautoconnect sets. Under PipeWire they
    live in this process only (pipewire_port_aliases); JACK metadata is the server's, so other clients read it there.
    """

    for uuid, aliases in list(pipewire_port_aliases.items()):
        if len(aliases) < 2 or pipewire_port_pretty_names.get(uuid) == aliases[1]:
            continue
        try:
            jclient.set_property(uuid, jack.METADATA_PRETTY_NAME, aliases[1])
            pipewire_port_pretty_names[uuid] = aliases[1]
        except Exception as e:
            logging.debug(f"Can't publish the name of port {uuid} => {e}")


# Is the JACK server PipeWire (pipewire-jack's libjack)?
jack_is_pipewire = "pipewire" in jack.version_string().lower()

# Patch jack library when running under PipeWire
if jack_is_pipewire:
    logging.info("[*] Detected PipeWire backend. Patching jack library ...")
    patch_jack_library()


# -------------------------------------------------------------------------------
# Define some Constants and Global Variables
# -------------------------------------------------------------------------------

jclient = None					# JACK client
thread = None					# Thread to check for changed MIDI ports
lock = None						# Manage concurrence
exit_flag = False				# True to exit thread
paused_flag = False				# True id autoconnect task is paused
state_manager = None			# State Manager object
chain_manager = None			# Chain Manager object
xruns = 0						# Quantity of xruns since startup or last reset
# True to perform MIDI connect on next port check cycle
deferred_midi_connect = False
# True to perform audio connect on next port check cycle
deferred_audio_connect = False
# Audio to MIDI converter (global processor): JACK client and the UID of its MIDI port
AUDIO2MIDI_CLIENT = "audio2midi"
AUDIO2MIDI_PORTS = (f"{AUDIO2MIDI_CLIENT}:midi_out", f"{AUDIO2MIDI_CLIENT}:midi_out_2")  # MIDI port of each output
AUDIO2MIDI_INPUTS = (f"{AUDIO2MIDI_CLIENT}:input", f"{AUDIO2MIDI_CLIENT}:input_2")  # Audio port of each input
AUDIO2MIDI_UIDS = ("AUDIO2MIDI:in", "AUDIO2MIDI:in_2")  # UID of each output's MIDI port
AUDIO2MIDI_UID = AUDIO2MIDI_UIDS[0]
# List of hardware MIDI  source ports (including network, audio to MIDI, etc.)
hw_midi_src_ports = []
# List of hardware MIDI destination ports (including network, etc.)
hw_midi_dst_ports = []
hw_audio_dst_ports = []			# List of physical audio output ports
sidechain_map = {}				# Map of all audio target port names to use as sidechain inputs, indexed by jack client regex
sidechain_ports = []			# List of currently active audio destination port names not to autoroute, e.g. sidechain inputs
alsa_audio_srcs = {}			# Map of alsa_in processes, indexed by alsa device name
alsa_audio_dests = {}			# Map of alsa_out processes, indexed by alsa device name

# These variables are initialized in the init() function. These are "example values".
max_num_devs = 16     			# Max number of MIDI devices
max_num_chains = 16  		 	# Max number of chains
devices_in = []       			# List of MIDI input devices
devices_in_mode = []  			# List of MIDI input devices modes
devices_out = []      			# List of MIDI output devices
devices_out_name = []           # List of MIDI output devices names

# zyn_routed_* are used to avoid changing routes made by other jack clients
# Map of lists of audio sources routed by zynautoconnect, indexed by destination
zyn_routed_audio = {}
# Map of lists of MIDI sources routed by zynautoconnect, indexed by destination
zyn_routed_midi = {}

# Processors sending control feedback (connected to zynmidirouter:ctrl_in)
ctrl_fb_procs = []

# Map of user friendly names indexed by device uid (alias[0])
midi_port_names = {}

# External MIDI clock device to sync
ext_clock_zmip = -1
ext_clock_device_name = None

# List of MIDI output ports to which to send MIDI clock
midi_clock_output_ports = []

# List of MIDI zmips not feeding zynseq
zynseq_input_exclude_ports = []


ASOUND_DIR = "/proc/asound"
ALSA_SEQ_CLIENTS = "/proc/asound/seq/clients"


def get_pipewire_audio_device():
    """Get the ALSA card PipeWire drives (pipewire-jack has no jackd process)

    returns : Card id of the default ALSA sink, else of the first ALSA sink, or "" if none
    """

    try:
        objects = json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout)
    except:
        return ""
    default_sink = None
    sinks = []
    for obj in objects:
        try:
            if obj.get("type") == "PipeWire:Interface:Metadata" and obj["props"].get("metadata.name") == "default":
                for item in obj.get("metadata") or []:
                    if item.get("key") == "default.audio.sink":
                        default_sink = item["value"]["name"]
            elif obj.get("type") == "PipeWire:Interface:Node":
                props = obj["info"]["props"]
                card = props.get("api.alsa.pcm.card", props.get("alsa.card"))
                if props.get("media.class") == "Audio/Sink" and card is not None:
                    sinks.append((props.get("node.name"), card))
        except:
            pass
    sinks.sort(key=lambda sink: sink[0] != default_sink)
    for name, card in sinks:
        try:
            with open(f"{ASOUND_DIR}/card{int(card)}/id") as f:
                return f.read().strip()
        except:
            pass
    return ""


def get_jack_audio_device():
    """Get the ALSA card the JACK server drives

    returns : Card id (e.g. "Dummy"), from the "hw:" argument of jackd's command line or, with no jackd
    (PipeWire), from PipeWire's ALSA sink; "" if not found
    """

    device = ""
    jackd = False
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if 'jackd' in proc.info['name']:
                jackd = True
                cmdline = proc.info['cmdline']
                for param in cmdline:
                    if param.startswith("hw:"):
                        device = param[3:]
                        break
        except:
            pass
    if not jackd:
        device = get_pipewire_audio_device()
    return device


# Get the main jack audio device
jack_audio_device = get_jack_audio_device()

# ------------------------------------------------------------------------------

# MIDI port helper functions


def get_port_friendly_name(uid):
    """Get port friendly name

    uid : Port uid (alias 2)
    returns : Friendly name or None if not set
    """

    if uid in midi_port_names:
        return midi_port_names[uid]
    return None


def set_port_friendly_name(port, friendly_name=None):
    """Set the friendly name for a JACK port

    port : JACK port object
    friendly_name : New friendly name (optional) Default:Reset to ALSA name
    """

    global midi_port_names

    if len(port.aliases) < 1:
        return

    try:
        alias1 = port.aliases[0]
        if not friendly_name:
            # Reset name
            if alias1 in midi_port_names:
                midi_port_names.pop(alias1)
            alias1, friendly_name = build_midi_port_name(port)
        else:
            midi_port_names[alias1] = friendly_name
        while len(port.aliases) > 1:
            port.unset_alias(port.aliases[1])
        port.set_alias(friendly_name)
    except:
        pass


def get_ports(name, is_input=None):
    return jclient.get_ports(name, is_input=is_input)

def get_a2m_ports():
    """ Returns list of audio to midi (port name, title)"""

    ports = []
    for processor in chain_manager.get_processors(type="Audio Effect"):
        jackname = processor.get_jackname()
        if jackname:
            proc_ports = jclient.get_ports(jackname, is_midi=True, is_output=True)
            if proc_ports:
                title = processor.chain.title
                if not title:
                    title = f"Chain {chain_manager.get_chain_index(processor.chain.chain_id) + 1}"
                ports.append((proc_ports[0].name, f"{title} {processor.name}"))
    return ports

def dev_in_2_dev_out(zmip):
    """Get index of output devices from its input device index

    zmip : Input port index
    returns : Output port index or None if not found
    """

    try:
        name = devices_in[zmip].aliases[0]
        if name == "ttymidi:MIDI_in":
            name = "ttymidi:MIDI_out"
        else:
            name = name.replace("IN", "OUT")
        for i, port in enumerate(devices_out):
            if port.aliases[0] == name:
                return i
    except:
        return None


def set_midi_port_names(port_names):
    """Set port friendly names from map

    port_names - Map of friendly names indexed by uid
    """

    global midi_port_names
    midi_port_names = port_names.copy()
    for port in hw_midi_src_ports + hw_midi_dst_ports:
        try:
            port.aliases[1] = port_names[port.aliases[0]]
        except:
            pass


def get_port_aliases(midi_port):
    """Get port alias for a MIDI port

    midi_port : Jack MIDI port
    returns : List of aliases or port name if alias not set
    """

    try:
        return midi_port.aliases[0], midi_port.aliases[1]
    except:
        return midi_port.name, midi_port.name


def get_port_from_name(name):
    """Get a JACK port from its name

    name : Port name
    returns : JACK port or None if not found
    """

    try:
        return jclient.get_port_by_name(name)
    except:
        return None


def get_midi_in_uid(idev):
    """Get the UID of an input port
    idev - Index of ZMIP port
    returns - Port UID (aliases[0]) or None if not connected
    """

    try:
        return devices_in[idev].aliases[0]
    except:
        return None


def get_midi_in_devid(idev):
    """Get the ALSA name of the port connected to ZMIP port

    idev : Index of ZMIP port
    returns : ALSA name or None if not found
    """

    try:
        return devices_in[idev].aliases[0].split('/', 1)[1]
    except:
        return None


def get_midi_out_dev(idev):
    """Get the jack port connected from ZMOP port

    idev : Index of ZMOP port
    returns : Jack port or None if not found
    """

    try:
        return devices_out[idev]
    except:
        return None


def get_midi_in_devid_by_uid(uid, mapped=False):
    """Get the index of the ZMIP connected to physical input

    uid : The uid name of the port (jack alias [0])
    mapped : True to use physical port mapping
    """

    for devices in (devices_in, devices_out):
        for i, port in enumerate(devices):
            try:
                if mapped:
                    if port.aliases[0] == uid:
                        return i
                else:
                    uid_parts = uid.split('/', 1)
                    if len(uid_parts) > 1:
                        if uid_parts[1] == port.aliases[0].split('/', 1)[1]:
                            return i
                    elif port.aliases[0] == uid:
                        return i
            except:
                pass
    return None


def get_midi_in_dev_mode(idev):
    """Get mode for a midi input device

    returns: mode (1=ACTI, 0=MULTI, None if idev out of range)
    """
    if 0 <= idev < len(devices_in_mode):
        return devices_in_mode[idev]
    else:
        return None


def update_midi_in_dev_mode(idev):
    """Update mode cache for a midi input device

    idev : midi input device index
    """
    if 0 <= idev < len(devices_in_mode):
        devices_in_mode[idev] = lib_zyncore.zmip_get_flag_active_chain(idev)


def update_midi_in_dev_mode_all():
    """Update mode cache for all midi input devices"""

    for idev in range(len(devices_in_mode)):
        devices_in_mode[idev] = lib_zyncore.zmip_get_flag_active_chain(idev)


def reset_midi_in_dev_all():
    """Set all MIDI input devices to Active Chain mode, SysEx disabled and route to all chains (except the audio to MIDI converter)"""

    for zmip in range(len(devices_in_mode)):
        lib_zyncore.zmip_set_flag_active_chain(zmip, 1)
        lib_zyncore.zmip_set_flag_sysex(zmip, 0)
        devices_in_mode[zmip] = 1
        route = 0 if is_audio2midi_zmip(zmip) else 1
        for zmop in range(16):
            lib_zyncore.zmop_set_route_from(zmop, zmip, route)


def is_audio2midi_zmip(zmip):
    """Check if a MIDI input device (zmip) is an output of the audio to MIDI converter. These are not routed to
    chains by default: an output is only analysed (costs CPU) while routed to a chain."""

    try:
        return devices_in[zmip].aliases[0] in AUDIO2MIDI_UIDS
    except:
        return False


def get_audio2midi_zmips():
    """List of the zmip of each audio to MIDI converter output (None if the port doesn't exist)"""

    zmips = [None] * len(AUDIO2MIDI_UIDS)
    for zmip, dev in enumerate(devices_in):
        try:
            zmips[AUDIO2MIDI_UIDS.index(dev.aliases[0])] = zmip
        except:
            pass
    return zmips


# ------------------------------------------------------------------------------
# Audio port helpers

def update_system_audio_aliases():
    """Give the system audio ports the alias "<card> <n>" (e.g. "CODEC 1"), the name the audio input and output
    screens show beside each port

    Under jack2 it comes from jackd's own alias ("alsa_pcm:hw:<card>:..."). pipewire-jack gives the ports no
    aliases, so under PipeWire it comes from the card PipeWire drives (jack_audio_device).
    """

    for dir in (False, True):
        if jack_is_pipewire:
            # PipeWire's own system:monitor_<n> ports are not physical and jack2 has none: no alias
            ports = jclient.get_ports("system:", is_audio=True, is_input=dir, is_output=not dir, is_physical=True)
            for i, port in enumerate(ports):
                if jack_audio_device and not port.aliases:
                    port.set_alias(f"{jack_audio_device} {i + 1}")
            continue
        ports = jclient.get_ports("system:", is_audio=True, is_input=dir, is_output=not dir)
        for i, port in enumerate(ports):
            if port.aliases:
                parts = port.aliases[0].split(":")
                if len(parts) != 4 or parts[0] != "alsa_pcm" and parts[1] != "hw":
                    continue
                alias = f"{parts[2]} {i + 1}"
                for a in port.aliases:
                    port.unset_alias(a)
                port.set_alias(alias)


def add_sidechain_ports(jackname):
    """Add ports that should be treated as sidechain inputs

    jackname : Jack client name of processor
    """

    client_name = jackname[:-3]
    if client_name in sidechain_map:
        for port_name in sidechain_map[client_name]:
            if f"{jackname}:{port_name}" not in sidechain_ports:
                sidechain_ports.append(f"{jackname}:{port_name}")


def remove_sidechain_ports(jackname):
    """Removes ports that are treated as sidechain inputs

    jackname : Jack client name of processor"""

    if not jackname:
        return
    client_name = jackname[:-3]
    if client_name in sidechain_map:
        for port_name in sidechain_map[client_name]:
            try:
                sidechain_ports.remove(f"{jackname}:{port_name}")
            except:
                pass


def get_sidechain_portnames(jackname=None):
    """Get list of sidechain input port names for a given jack client

    jackname : Name of jack client (Default: Get sidechain inputs for all processors)
    returns : List of jack port names
    """

    if jackname is None:
        return sidechain_ports.copy()
    result = []
    for portname in sidechain_ports:
        try:
            if portname.split(':')[0] == jackname:
                result.append(portname)
        except:
            pass
    return result

# ------------------------------------------------------------------------------

def request_audio_connect(fast=False):
    """Request audio connection graph refresh

    fast : True for fast update (default=False to trigger on next 2s cycle
    """

    # if paused_flag:
    # return
    if fast:
        audio_autoconnect()
    else:
        global deferred_audio_connect
        deferred_audio_connect = True


def request_midi_connect(fast=False):
    """Request MIDI connection graph refresh

    fast : True for fast update (default=False to trigger on next 2s cycle
    """

    # if paused_flag:
    # return
    if fast:
        update_hw_midi_ports()
        midi_autoconnect()
    else:
        global deferred_midi_connect
        deferred_midi_connect = True


def find_usb_gadget_device():
    for devid in ["fe980000", "1000480000"]:
        if os.path.isdir(f"/sys/bus/platform/devices/{devid}.usb/gadget.0"):
            return devid
    return None


def is_host_usb_connected():
    """Check if the USB host (e.g. USB-Type B connection) is connected

    returns : True if connected to USB host (not necessarily a MIDI port!)
    """

    usb_gadget_devid = find_usb_gadget_device()
    if usb_gadget_devid:
        try:
            with open(f"/sys/bus/platform/devices/{usb_gadget_devid}.usb/udc/{usb_gadget_devid}.usb/state") as f:
                if f.read() != "configured\n":
                    return False
            with open(f"/sys/class/udc/{usb_gadget_devid}.usb/device/gadget.0/suspended") as f:
                if f.read() == "1\n":
                    return False
        except:
            return False
        return True
    return False


def add_hw_port(port):
    """Add a hardware port to the global list

    port - Jack port object to add
    returns - True if added, i.e. list has changed
    """

    global hw_midi_src_ports, hw_midi_dst_ports
    if port.is_input and port not in hw_midi_dst_ports:
        hw_midi_dst_ports.append(port)
        return True
    elif port.is_output and port not in hw_midi_src_ports:
        hw_midi_src_ports.append(port)
        return True
    return False


def remove_hw_port(port):
    """Remove a hardware port from the global list

    port - Jack port object to remove
    returns - True if removed, i.e. list has changed
    """

    global hw_midi_src_ports, hw_midi_dst_ports
    if port.is_input and port in hw_midi_dst_ports:
        hw_midi_dst_ports.remove(port)
        return True
    elif port.is_output and port in hw_midi_src_ports:
        hw_midi_src_ports.remove(port)
        return True
    return False

# MIDI clock input management

def set_ext_clock_zmip(idev):
    global ext_clock_zmip, ext_clock_device_name
    ext_clock_zmip = idev
    try:
        ext_clock_device_name = devices_in[idev].aliases[0]
    except:
        pass
    request_midi_connect()

def get_ext_clock_zmip():
    return ext_clock_zmip

def set_ext_clock_device_name(devname):
    global ext_clock_zmip, ext_clock_device_name
    ext_clock_zmip = -1
    ext_clock_device_name = devname
    request_midi_connect()

def get_ext_clock_device_name():
    return ext_clock_device_name

# MIDI clock outputs management

def set_midi_clock_output_zmop(izmop, send):
    global midi_clock_output_ports
    port_name = devices_out[izmop].aliases[0]
    if send:
        if port_name not in midi_clock_output_ports:
            midi_clock_output_ports.append(port_name)
            request_midi_connect()
    else:
        if port_name in midi_clock_output_ports:
            midi_clock_output_ports.remove(port_name)
            request_midi_connect()

def toggle_midi_clock_output_zmop(izmop):
    global midi_clock_output_ports
    port_name = devices_out[izmop].aliases[0]
    if port_name in midi_clock_output_ports:
        midi_clock_output_ports.remove(port_name)
    else:
        midi_clock_output_ports.append(port_name)
    request_midi_connect()

def set_midi_clock_output_ports(port_names):
    global midi_clock_output_ports
    if not port_names:
        midi_clock_output_ports = []
    else:
        midi_clock_output_ports = port_names
    request_midi_connect()

def get_midi_clock_output_ports():
    return midi_clock_output_ports

# Zynseq inputs management

def set_zynseq_input_zmop(izmop, enable):
    global zynseq_input_exclude_ports
    port_name = devices_in[izmop].aliases[0]
    if enable and port_name in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.remove(port_name)
        request_midi_connect()
    elif not enable and port_name not in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.append(port_name)
        request_midi_connect()

def toggle_zynseq_input_zmop(izmop):
    global zynseq_input_exclude_ports
    port_name = devices_in[izmop].aliases[0]
    if port_name in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.remove(port_name)
    else:
        zynseq_input_exclude_ports.append(port_name)
    request_midi_connect()

def set_zynseq_exclude_ports(port_names):
    global zynseq_input_exclude_ports
    if not port_names:
        zynseq_input_exclude_ports = []
    else:
        zynseq_input_exclude_ports = port_names
    request_midi_connect()

def get_zynseq_exclude_ports():
    return zynseq_input_exclude_ports

# MIDI routing

def update_hw_midi_ports(force=False):
    """Update lists of external (hardware) source and destination MIDI ports

    force - True to force update of port names / aliases
    returns - True if changed since last call
    """

    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        return _update_hw_midi_ports(force)
    finally:
        release_lock()


def _update_hw_midi_ports(force):
    """update_hw_midi_ports() body: the caller holds the mutex lock"""

    global hw_midi_src_ports, hw_midi_dst_ports

    # -----------------------------------------------------------
    # Get Input/Output MIDI Ports:
    #  - sources including physical inputs are jack outputs
    #  - destinations including physical outputs are jack inputs
    # -----------------------------------------------------------

    hw_port_fingerprint = hw_midi_src_ports + hw_midi_dst_ports

    # List of physical MIDI source ports
    hw_midi_src_ports = jclient.get_ports(
        is_output=True, is_physical=True, is_midi=True)

    # List of physical MIDI destination ports
    hw_midi_dst_ports = jclient.get_ports(
        is_input=True, is_physical=True, is_midi=True)

    # Treat some virtual MIDI ports as hardware
    for port_name in ("QmidiNet:in", "jackrtpmidid:rtpmidi_in", "jacknetumpd:netump_in", "RtMidiIn Client:TouchOSC Bridge", "ZynMaster:midi_in", "ZynMidiRouter:seq_in"):
        try:
            ports = jclient.get_ports(port_name, is_midi=True, is_input=True)
            hw_midi_dst_ports += ports
        except:
            pass
    for port_name in ("QmidiNet:out", "jackrtpmidid:rtpmidi_out", "jacknetumpd:netump_out", "RtMidiOut Client:TouchOSC Bridge", f"{AUDIO2MIDI_CLIENT}:midi_out"):  # (regex: all converter outputs)
        try:
            ports = jclient.get_ports(port_name, is_midi=True, is_output=True)
            hw_midi_src_ports += ports
        except:
            pass

    update = False
    host_usb_connected = is_host_usb_connected()
    fingerprint = hw_port_fingerprint.copy()
    for port in hw_midi_src_ports + hw_midi_dst_ports:
        if port.name.startswith(("a2j:Midi Through", "Midi-Bridge:Midi Through")):
            remove_hw_port(port)
        elif (port.name.startswith("Midi-Bridge:f_midi") or len(port.aliases) > 0 and port.aliases[0].startswith("USB:f_midi")) and not host_usb_connected:
            if len(port.aliases) < 2:
                # jack2 finds the gadget by the uid it gives it at the first cycle, so its ports always carry their
                # names (webconf shows "USB HOST"): name them here too
                update_midi_port_aliases(port)
            remove_hw_port(port)
        elif port not in hw_port_fingerprint or force:
            update_midi_port_aliases(port)
            update = True
        else:
            fingerprint.remove(port)
            # A port re-registered quickly (e.g. its client restarted within one
            # autoconnect cycle) may reuse the JACK port slot, so it compares equal
            # to the old port but has lost its aliases: set them again.
            if len(port.aliases) < 2:
                update_midi_port_aliases(port)
                update = True
    update |= len(fingerprint) != 0
    if jack_is_pipewire:
        publish_pipewire_port_names()

    return update


def midi_autoconnect():
    """Connect all expected MIDI routes"""

    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        _midi_autoconnect()
    finally:
        release_lock()


def _midi_autoconnect():
    """midi_autoconnect() body: the caller holds the mutex lock"""

    global deferred_midi_connect
    deferred_midi_connect = False

    # logger.info("ZynAutoConnect: MIDI ...")
    global zyn_routed_midi, ext_clock_zmip

    new_idev = []  # List of newly detected input ports

    # Create graph of required chain routes as sets of sources indexed by destination
    required_routes = {}
    all_midi_dst = jclient.get_ports(is_input=True, is_midi=True)
    for dst in all_midi_dst:
        required_routes[dst.name] = set()

    # Connect MIDI Input Devices to ZynMidiRouter ports (zmips)
    busy_idevs = []
    for hwsp in hw_midi_src_ports:
        devnum = None
        # logger.debug("Connecting MIDI Input {}".format(hwsp))
        try:
            # Device is already registered, takes the number
            devnum = devices_in.index(hwsp)
        except:
            # else register it, taking the first free port
            for i in range(max_num_devs):
                if devices_in[i] is None:
                    devnum = i
                    devices_in[devnum] = hwsp
                    new_idev.append(i)
                    logger.debug(f"Connected MIDI-in device {devnum}: {hwsp.name}")
                    break
        if devnum is not None:
            busy_idevs.append(devnum)

            # Enable external MIDI-clock sync for the configured device
            if ext_clock_device_name and devices_in[devnum].aliases and devices_in[devnum].aliases[0] == ext_clock_device_name:
                ext_clock_zmip = devnum

            # Try to connect ctrldev driver's RT MIDI processor between input device and zmip
            try:
                driver = state_manager.ctrldev_manager.drivers[devnum]
            except:
                driver = None
            if driver and driver.midiproc:
                mpjn = driver.midiproc_jackname
                logger.debug(f"Found a ctrldev MIDI processor for zmip {devnum} => {mpjn}")
                try:
                    required_routes[f"ZynMidiRouter:dev{devnum}_in"].add(f"{mpjn}:out_1")
                    required_routes[f"{mpjn}:in_1"].add(hwsp.name)
                    continue
                except:
                    pass
            # else => Connect input device to zmip directly
            required_routes[f"ZynMidiRouter:dev{devnum}_in"].add(hwsp.name)

    for i in range(0, max_num_devs):
        # Delete disconnected input devices from list and unload driver
        if i not in busy_idevs and devices_in[i] is not None:
            logger.debug(f"Disconnected MIDI-in device {i}: {devices_in[i].name}")
            if is_audio2midi_zmip(i):
                state_manager.forget_audio2midi_port(i, devices_in[i].aliases[0])
            devices_in[i] = None
            # Disable external MIDI clock sync when device is disconnected
            if ext_clock_zmip == i:
                ext_clock_zmip = -1
            # Unload device drivers
            state_manager.ctrldev_manager.unload_driver(i)
            state_manager.ctrldev_manager.forget_identity(i)

    # Connect MIDI Output Devices
    busy_odevs = []
    for hwdp in hw_midi_dst_ports:
        devnum = None
        # logger.debug("Connecting MIDI Output {}".format(hwdp))
        try:
            # if the device is already registered, takes the number
            devnum = devices_out.index(hwdp)
        except:
            # else register it, taking the first free port
            for i in range(max_num_devs):
                if devices_out[i] is None:
                    devnum = i
                    devices_out[devnum] = hwdp
                    devices_out_name[devnum] = hwdp.aliases[0]
                    logger.debug(f"Connected MIDI-out device {devnum}: {hwdp.name}")
                    break
        if devnum is not None:
            required_routes[hwdp.name].add(f"ZynMidiRouter:dev{devnum}_out")
            busy_odevs.append(devnum)

    # Delete disconnected output devices from list
    for i in range(0, max_num_devs):
        if i not in busy_odevs and devices_out[i] is not None:
            logger.debug(f"Disconnected MIDI-out device {i}: {devices_out[i].name}")
            devices_out[i] = None
            devices_out_name[i] = None

    # Chain MIDI routing
    # TODO: Handle processors with multiple MIDI ports
    for chain_id, chain in chain_manager.chains.items():
        # Add chain internal routes
        routes = chain_manager.get_chain_midi_routing(chain_id)
        for dst in list(routes):
            if isinstance(dst, int):
                # Destination is a chain
                route = routes.pop(dst)
                dst_chain = chain_manager.get_chain(dst)
                if dst_chain:
                    if dst_chain.midi_slots:
                        for proc in dst_chain.midi_slots[0]:
                            routes[proc.engine.get_jackname()] = route
                    elif dst_chain.synth_slots:
                        proc = dst_chain.synth_slots[0][0]
                        routes[proc.engine.get_jackname()] = route

        for dst_name in routes:
            dst_ports = jclient.get_ports(re.escape(dst_name), is_input=True, is_midi=True)
            if not dst_ports:
                # Try to get destiny port by alias
                try:
                    dst_ports = [jclient.get_port_by_name(dst_name)]
                except:
                    pass
            if dst_ports:
                for src_name in routes[dst_name]:
                    src_ports = jclient.get_ports(src_name, is_output=True, is_midi=True)
                    if src_ports:
                        required_routes[dst_ports[0].name].add(src_ports[0].name)

        if chain.is_midi():
            # Add chain MIDI outputs => Route chain's MIDI output to other chains
            if chain.midi_thru:
                dests = []
                for out in chain.midi_out:
                    if out in chain_manager.chains:
                        chain_midi_first_procs = chain_manager.get_processors(out, "MIDI Tool", 0)
                        if not chain_midi_first_procs:
                            chain_midi_first_procs = chain_manager.get_processors(out, "Synth", 0)
                        for processor in chain_midi_first_procs:
                            for dst in jclient.get_ports(processor.get_jackname(True), is_midi=True, is_input=True):
                                dests.append(dst.name)
                    else:
                        pass
                        # dests.append(out)
                # ... from last MIDI processor (MIDI2MIDI)
                if chain.midi_slots:
                    for processor in chain.midi_slots[-1]:
                        proc_jack_name = processor.get_jackname(True)
                        if proc_jack_name:
                            src_ports = jclient.get_ports(proc_jack_name, is_midi=True, is_output=True)
                            if src_ports:
                                for dst in dests:
                                    required_routes[dst].add(src_ports[0].name)
                # ... from an audio2MIDI processor
                for slot in chain.audio_slots:
                    for processor in slot:
                        proc_jack_name = processor.get_jackname(True)
                        if proc_jack_name:
                            src_ports = jclient.get_ports(proc_jack_name, is_midi=True, is_output=True)
                            if src_ports:
                                for dst in dests:
                                    required_routes[dst].add(src_ports[0].name)

            # Add MIDI router outputs => Connects zmop to chain's input
            src_ports = []
            for port_name in chain.midi_in:
                src_ports += jclient.get_ports(port_name, is_midi=True, is_output=True)
            if src_ports:
                # Connect to first slot, excluding clippy
                procs = chain.get_processors(type="MIDI Tool", slot=0)
                if not procs:
                    procs = chain.get_processors(type="Synth", slot=0)
                for dst_proc in procs:
                    if dst_proc.eng_code == "CL":
                        continue
                    dst_ports = jclient.get_ports(dst_proc.get_jackname(True), is_midi=True, is_input=True)
                    if dst_ports:
                        for src in src_ports:
                            dst = dst_ports[0]
                            required_routes[dst.name].add(src.name)

    # Add zynseq to MIDI input devices
    idev = state_manager.get_zmip_step_index()
    if devices_in[idev] is None:
        src_ports = jclient.get_ports("zynseq:output", is_midi=True, is_output=True)
        if src_ports:
            devices_in[idev] = src_ports[0]
            update_midi_port_aliases(src_ports[0])
    # Connect zynseq output to ZynMidiRouter:step_in
    required_routes["ZynMidiRouter:step_in"].add("zynseq:output")

    # Connect ZynMidiRouter:step_out to zynseq input
    required_routes["zynseq:input"].add("ZynMidiRouter:step_out")
    # Route/unroute the devices from zmop_step as configured in zynseq_input_exclude_ports
    for idev, port in enumerate(devices_in):
        if idev >= max_num_devs:
            break
        if port:
            if port.aliases and port.aliases[0] in zynseq_input_exclude_ports:
                lib_zyncore.zmop_set_route_from(state_manager.get_zmop_step_index(), idev, 0)
            else:
                lib_zyncore.zmop_set_route_from(state_manager.get_zmop_step_index(), idev, 1)

    # This doesn't work well!
    # Reverted to old behavior: ZynMidiRouter:step_out => zynseq:input
    # Connect zynseq to selected input devices
    """
    for idev, port in enumerate(devices_in):
        if idev >= max_num_devs:
            break
        if port and port.aliases[0] not in zynseq_input_exclude_ports:
            try:
                required_routes["zynseq:input"].add(port.name)
            except:
                logger.warning(f"Unable to connect '{port}' to Zynseq")
    """

    # Connect MIDI clock output to selected MIDI output devices
    if midi_clock_output_ports:
        for idev, port in enumerate(devices_out):
            if port and port.aliases and port.aliases[0] in midi_clock_output_ports:
                try:
                    required_routes[port.name].add("zynseq:clock")
                except:
                    logger.warning(f"Unable to connect MIDI clock to '{port}'")

    # Connect zynseq clock input
    if 0 <= ext_clock_zmip <= len(devices_in) and devices_in[ext_clock_zmip]:
        required_routes["zynseq:clock_in"] = {devices_in[ext_clock_zmip].name}
    else:
        ext_clock_zmip = -1

    # Add SMF player to MIDI input devices
    idev = state_manager.get_zmip_seq_index()
    if devices_in[idev] is None:
        src_ports = jclient.get_ports("zynsmf:midi_out", is_midi=True, is_output=True)
        if src_ports:
            devices_in[idev] = src_ports[0]
            update_midi_port_aliases(src_ports[0])
    # Connect zynsmf output to ZynMidiRouter:seq_in
    required_routes["ZynMidiRouter:seq_in"].add("zynsmf:midi_out")

    # Connect chain's MIDI output to zynsmf input => Implement chain selection to record from zynsmf?
    for i in range(max_num_chains):
        required_routes["zynsmf:midi_in"].add(f"ZynMidiRouter:ch{i}_out")

    # Add CV/Gate to MIDI input devices
    idev = state_manager.get_zmip_int_index()
    if devices_in[idev] is None:
        devices_in[idev] = fake_port("CV/Gate")

    # Add engine's controller-feedback to ZynMidiRouter:ctrl_in
    # Each engine sending controller feedback should use a different zmip
    # Only setBfree is using this, so we have just one: "ctrl_in"
    for proc in chain_manager.processors.values():
        try:
            if proc.engine.options["ctrl_fb"]:
                ports = jclient.get_ports(proc.get_jackname(True), is_midi=True, is_output=True)
                required_routes["ZynMidiRouter:ctrl_in"].add(ports[0].name)
                ctrl_fb_procs.append(proc)
                # logger.debug(f"Routed controller feedback from {proc.get_jackname(True)}")
        except Exception as e:
            # logger.error(f"Can't route controller feedback from {proc.get_name()} => {e}")
            pass

    # Remove from control feedback list those processors removed from chains
    for i, proc in enumerate(ctrl_fb_procs):
        if proc.id not in chain_manager.processors:
            del ctrl_fb_procs[i]

    # Connect ZynMidiRouter:step_out to ZynthStep input
    #required_routes["zynseq:input"].add("ZynMidiRouter:step_out")

    # Connect ZynMidiRouter:ctrl_out to enabled MIDI-FB ports (MIDI-Controller FeedBack)
    # TODO => We need a new mechanism for this!! Or simply use the ctrldev drivers
    # for port in hw_midi_dst_ports:
    # if get_port_aliases(port)[0] in zynthian_gui_config.enabled_midi_fb_ports:
    # required_routes[port.name].add("ZynMidiRouter:ctrl_out")

    # Remove mod-ui routes
    for dst in list(required_routes.keys()):
        if dst.startswith("effect_"):
            required_routes.pop(dst)
    # Workaround for mod-host auto routing
    try:
        port = jclient.get_port_by_name("mod-host:midi_in")
        current_routes = jclient.get_all_connections(port)
        for src in current_routes:
            if not src.name.startswith("ZynMidiRouter"):
                jclient.disconnect(src, port)
    except:
        pass

    # Connect and disconnect routes
    for dst, sources in required_routes.items():
        if dst not in zyn_routed_midi:
            zyn_routed_midi[dst] = []
        try:
            current_routes = jclient.get_all_connections(dst)
        except Exception as e:
            current_routes = []
            logger.warning(e)
        for src in current_routes:
            if src.name in sources:
                sources.remove(src.name)
                continue
            if src.name in zyn_routed_midi[dst]:
                try:
                    jclient.disconnect(src, dst)
                except:
                    pass
                zyn_routed_midi[dst].remove(src.name)
        for src in sources:
            try:
                jclient.connect(src, dst)
                zyn_routed_midi[dst].append(src)
            except:
                pass

    # Connect clippy
    for port in jclient.get_ports("clippy", is_midi=True, is_input=True):
        try:
            jclient.connect("zynseq:clippy", port)
        except:
            pass  # Don't care about already connected ports

    # Reapply existing config (e.g. device connected after startup or autoload new drivers
    midi_capture_state = {}
    for i in new_idev:
        try:
            uid = devices_in[i].aliases[0]
            state = state_manager.zs3['zs3-0']['midi_capture'][uid]
            try:
                state = state_manager.zs3[state_manager.last_zs3_id]['midi_capture'][uid]
            except:
                pass # Only load last state if it exists, else use zs3-0
            midi_capture_state[uid] = state
        except:
            state_manager.ctrldev_manager.load_driver(i)
    if midi_capture_state:
        state_manager.set_midi_capture_state(midi_capture_state)
    # Audio to MIDI converter outputs are routed only as configured (not to every chain by default)
    for i in new_idev:
        if is_audio2midi_zmip(i):
            uid = devices_in[i].aliases[0]
            state_manager.restore_audio2midi_port(i, uid, uid in midi_capture_state)
    # Only the converter outputs routed to chains are analysed
    state_manager.update_audio2midi_outputs()


def audio_autoconnect():
    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        _audio_autoconnect()
    finally:
        release_lock()


def _audio_autoconnect():
    """audio_autoconnect() body: the caller holds the mutex lock"""

    global deferred_audio_connect
    deferred_audio_connect = False

    # Workaround for mod-monitor auto routing
    for port in hw_audio_dst_ports:
        for i in range(1, 3):
            try:
                jclient.disconnect(f"mod-monitor:out_{i}", port)
            except:
                pass

    # Create graph of required chain routes as sets of sources indexed by destination
    required_routes = {}

    all_audio_dst = jclient.get_ports(is_input=True, is_audio=True)
    for dst in all_audio_dst:
        required_routes[dst.name] = set()

    # Chain audio routing
    for chain_id in chain_manager.chains:
        chain = chain_manager.get_chain(chain_id)
        if not chain.is_audio():
            continue
        routes = chain_manager.get_chain_audio_routing(chain_id)
        for dst in list(routes):
            if isinstance(dst, int):
                # Destination is a chain
                route = routes.pop(dst)
                dst_chain = chain_manager.get_chain(dst)
                if dst_chain:
                    if dst_chain.is_synth():
                        proc = dst_chain.synth_slots[0][0]
                        if proc.type == "Special":
                            routes[proc.get_jackname()] = route
                    else:
                        for proc in chain_manager.chains[dst].audio_slots[0]:
                            #TODO: Handle empty chain
                            jackname = proc.get_jackname()
                            if jackname.startswith("zynmixer"):
                                jackname += f":input_{proc.mixer_chan:02d}"
                            routes[jackname] = route
        for dst in routes:
            if dst in sidechain_ports:
                # This is an exact match so we do want to route exactly this
                dst_ports = jclient.get_ports(f"^{dst}$", is_input=True, is_audio=True)
            else:
                # This may be a client name that will return all input ports, including side-chain inputs
                dst_ports = jclient.get_ports(dst, is_input=True, is_audio=True)
                # Remove side-chain (no route) destinations
                for port in list(dst_ports):
                    if port.name in sidechain_ports:
                        dst_ports.remove(port)
            dst_count = len(dst_ports)

            for src_name in routes[dst]:
                src_ports = jclient.get_ports(src_name, is_output=True, is_audio=True)
                # Auto mono/stereo routing
                source_count = len(src_ports)
                if source_count and dst_count:
                    for i in range(min(2, max(source_count, dst_count))):
                        src = src_ports[min(i, source_count - 1)]
                        dst = dst_ports[min(i, dst_count - 1)]
                        required_routes[dst.name].add(src.name)

    try:
        # Connect metronome to aux
        required_routes["zynmixer_bus:input_01a"].add("zynseq:metronome")
        required_routes["zynmixer_bus:input_01b"].add("zynseq:metronome")

        # Connect solo trunk
        required_routes[f"zynmixer_bus:solo_a"].add("zynmixer_chan:solo_a")
        required_routes[f"zynmixer_bus:solo_b"].add("zynmixer_chan:solo_b")

        # Connect PFL
        required_routes[f"zynmixer_bus:pfl_in_a"].add("zynmixer_chan:pfl_out_a")
        required_routes[f"zynmixer_bus:pfl_in_b"].add("zynmixer_chan:pfl_out_b")
        try:
            outs = zynthian_gui_config.pfl_output.split("+")
            if len(outs) == 1:
                outs.append(outs[0])
            hw_ports = get_hw_audio_dst_ports()
            required_routes[hw_ports[int(outs[0])-1].name].add("zynmixer_bus:pfl_out_a")
            required_routes[hw_ports[int(outs[1])-1].name].add("zynmixer_bus:pfl_out_b")
        except:
            pass

        # Connect global audio player to aux
        if state_manager.audio_player and state_manager.audio_player.jackname:
            ports = jclient.get_ports(state_manager.audio_player.jackname, is_output=True, is_audio=True)
            required_routes["zynmixer_bus:input_01a"].add(ports[0].name)
            required_routes["zynmixer_bus:input_01b"].add(ports[1].name)
    except Exception as e:
        logger.warning(e)

    # Connect audio inputs to the audio to MIDI converter inputs (mixed into each). Not connected by default: a
    # converter input only analyses audio while connected.
    capture_ports = None
    for a2m_input, audio_in in zip(AUDIO2MIDI_INPUTS, state_manager.audio2midi_in):
        if a2m_input in required_routes:
            if capture_ports is None:
                capture_ports = get_audio_capture_ports()
            for i in audio_in:
                try:
                    required_routes[a2m_input].add(capture_ports[i - 1].name)
                except:
                    pass

    # Remove mod-ui routes
    for dst in list(required_routes.keys()):
        if dst.startswith("mod-monitor:"):
            required_routes.pop(dst)

    # Replicate main output to headphones
    hp_ports = jclient.get_ports("Headphones:playback", is_input=True, is_audio=True)
    if len(hp_ports) >= 2:
        required_routes[hp_ports[0].name] = required_routes[hw_audio_dst_ports[0].name]
        required_routes[hp_ports[1].name] = required_routes[hw_audio_dst_ports[1].name]

    # Enable zynmixer internal normalised routes and remove corresponding jack graph connections
    if "zynmixer_bus:input_00a" in required_routes and "zynmixer_bus:input_00b" in required_routes:
        for chan in range(2, state_manager.zynmixer_bus.MAX_NUM_CHANNELS):
            bus_route_a = f"zynmixer_bus:output_{chan:02d}a"
            bus_route_b = f"zynmixer_bus:output_{chan:02d}b"
            if bus_route_a in required_routes["zynmixer_bus:input_00a"] and bus_route_b in required_routes["zynmixer_bus:input_00b"]:
                required_routes["zynmixer_bus:input_00a"].remove(bus_route_a)
                required_routes["zynmixer_bus:input_00b"].remove(bus_route_b)
                state_manager.zynmixer_bus.normalise(chan, 1)
            else:
                state_manager.zynmixer_bus.normalise(chan, 0)

    # Connect and disconnect routes
    for dst, sources in required_routes.items():
        if dst not in zyn_routed_audio:
            zyn_routed_audio[dst] = sources
        else:
            zyn_routed_audio[dst] = zyn_routed_audio[dst].union(sources)
        try:
            current_routes = jclient.get_all_connections(dst)
        except Exception as e:
            current_routes = []
            logger.warning(e)
        for src in current_routes:
            if src.name in sources:
                continue
            if src.name in zyn_routed_audio[dst]:
                try:
                    jclient.disconnect(src.name, dst)
                except:
                    pass
                zyn_routed_audio[dst].remove(src.name)
        for src in sources:
            try:
                jclient.connect(src, dst)
                zyn_routed_audio[dst].append(src.name)
            except:
                pass


def get_hw_audio_dst_ports():
    ports = jclient.get_ports("system:playback", is_input=True, is_audio=True, is_physical=True)
    if jack_audio_device == "Dummy":
        # Remove first two ports
        for port in list(ports):
            if port.name in ["system:playback_1", "system:playback_2"]:
                ports.remove(port)
    return ports + jclient.get_ports("zynaout", is_input=True, is_audio=True)


def update_hw_audio_ports():
    global alsa_audio_srcs, alsa_audio_dests

    dirty = False
    if zynthian_gui_config.hotplug_audio_enabled:
        # Add new devices
        for device in get_alsa_audio_devices(True, "hotplug"):
            if device not in zynthian_gui_config.disabled_audio_out:
                dirty |= start_alsa_out(device)
        for device in get_alsa_audio_devices(False, "hotplug"):
            if device not in zynthian_gui_config.disabled_audio_in:
                dirty |= start_alsa_in(device)

        # Remove disconnected devices
        for device in list(alsa_audio_srcs):
            try:
                while True:
                    # Flush all messages or remove device
                    proc = alsa_audio_srcs[device]
                    line = proc.readline()
                    if line.startswith("err"):
                        proc.terminate()
                        alsa_audio_srcs.pop(device)
                        dirty = True
                        break
                    elif not line:
                        break
            except:
                continue
        for device in list(alsa_audio_dests):
            try:
                while True:
                    # Flush all messages or remove device
                    proc = alsa_audio_dests[device]
                    line = proc.readline()
                    if line.startswith("err"):
                        proc.terminate()
                        alsa_audio_dests.pop(device)
                        dirty = True
                        break
                    elif not line:
                        break
            except:
                continue
    if dirty:
        # Rebuild chain audio routes
        try:
            sleep(0.5) # Have to wait for jack to finish registering ports
            for chain in chain_manager.chains.values():
                chain.rebuild_audio_graph()
        except Exception as e:
            logger.error(e)

    return dirty


def enable_hotplug():
    zynthian_gui_config.hotplug_audio_enabled = 1
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO": str(zynthian_gui_config.hotplug_audio_enabled)}, True)
    update_hw_audio_ports()
    audio_autoconnect()


def disable_hotplug():
    zynthian_gui_config.hotplug_audio_enabled = 0
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO": str(zynthian_gui_config.hotplug_audio_enabled)}, True)
    stop_all_alsa_in_out()


def enable_audio_input_device(device, enable=True):
    if enable:
        if start_alsa_in(device):
            if device in zynthian_gui_config.disabled_audio_in:
                zynthian_gui_config.disabled_audio_in.remove(device)
            audio_autoconnect()
    else:
        stop_alsa_in(device)
        if device not in zynthian_gui_config.disabled_audio_in:
            zynthian_gui_config.disabled_audio_in.append(device)
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO_DISABLED_IN": ",".join(zynthian_gui_config.disabled_audio_in)}, True)


def enable_audio_output_device(device, enable=True):
    if enable:
        if start_alsa_out(device):
            if device in zynthian_gui_config.disabled_audio_out:
                zynthian_gui_config.disabled_audio_out.remove(device)
            audio_autoconnect()
    else:
        stop_alsa_out(device)
        if device not in zynthian_gui_config.disabled_audio_out:
            zynthian_gui_config.disabled_audio_out.append(device)
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO_DISABLED_OUT": ",".join(zynthian_gui_config.disabled_audio_out)}, True)


def get_alsa_audio_devices(playback, filter):
    devices = []
    for card in alsaaudio.pcms(alsaaudio.PCM_PLAYBACK if playback else alsaaudio.PCM_CAPTURE):
        if card == jack_audio_device:
            continue
        if card.startswith("hw:"):
            device = card[8:card.find(",")]
            if device == "Dummy" or device == jack_audio_device:
                continue
            if playback:
                if filter == "hotplug" and zynthian_gui_config.tts_enabled and device == zynthian_gui_config.tts_soundcard:
                    continue
                elif filter == "tts" and zynthian_gui_config.hotplug_audio_enabled and device not in zynthian_gui_config.disabled_audio_out:
                    continue
            devices.append(device)
    return devices

def start_alsa_in(device):
    global alsa_audio_srcs
    if device in alsa_audio_srcs:
        return False
    proc = pexpect.spawn(f"alsa_in -d hw:{device} -j zynain_{device}", encoding="utf-8", timeout=0.1)
    if proc.exitstatus:
        return False
    alsa_audio_srcs[device] = proc
    for i in range(10):
        ports = jclient.get_ports(f"zynain_{device}")
        if ports:
            for i, port in enumerate(ports):
                port.set_alias(f"{device} {i + 1}")
            return True
        sleep(0.1)
    logger.warning(f"Failed to set {device} aliases")
    return True


def stop_alsa_in(device):
    global alsa_audio_srcs
    if device not in alsa_audio_srcs:
        return False
    alsa_audio_srcs[device].terminate()
    alsa_audio_srcs.pop(device)
    return True


def start_alsa_out(device):
    global alsa_audio_dests
    if device in alsa_audio_dests:
        return False
    proc = pexpect.spawn(f"alsa_out -d hw:{device} -j zynaout_{device}", encoding="utf-8", timeout=0.1)
    if proc.exitstatus:
        return False
    alsa_audio_dests[device] = proc
    for i in range(10):
        ports = jclient.get_ports(f"zynaout_{device}")
        if ports:
            for i, port in enumerate(ports):
                port.set_alias(f"{device} {i + 1}")
            return True
        sleep(0.1)
    logger.warning(f"Failed to set {device} aliases")
    return True


def stop_alsa_out(device):
    global alsa_audio_dests
    if device not in alsa_audio_dests:
        return False
    alsa_audio_dests[device].terminate()
    alsa_audio_dests.pop(device)
    return True


def stop_all_alsa_in_out():
    for device in get_alsa_audio_devices(False, "hotplug"):
        stop_alsa_in(device)
    for device in get_alsa_audio_devices(True, "hotplug"):
        stop_alsa_out(device)


# Connect mixer to the ffmpeg recorder
def audio_connect_ffmpeg(timeout=2.0):
    t = 0
    while t < timeout:
        try:
            # TODO: Do we want post fader, post effects feed?
            #  => It's just for recording video tutorials, but if the recorded video is about post-fader effects ...
            jclient.connect("zynmixer_bus:output_00a", "ffmpeg:input_1")
            jclient.connect("zynmixer_bus:output_00b", "ffmpeg:input_2")
            return
        except:
            sleep(0.1)
            t += 0.1


def get_audio_capture_ports():
    """Get list of hardware audio inputs"""

    ports = jclient.get_ports("system", is_output=True, is_audio=True, is_physical=True)
    if jack_audio_device == "Dummy":
        # Remove first two ports
        for port in list(ports):
            if port.name in ["system:capture_1", "system:capture_2"]:
                ports.remove(port)
    return ports + jclient.get_ports("zynain", is_output=True, is_audio=True)


def usb_gadget_midi_name(port):
    """The uid and friendly name of the USB gadget's (f_midi) MIDI port, the same under jack2 and PipeWire

    port - JACK port object
    returns - (uid, friendly name): "USB:f_midi OUT 1 IN 1" for the port that receives from the USB host,
              "USB:f_midi IN 1 OUT 1" for the one that sends to it (the uids jack2 has always given them)
    """

    if port.is_output:
        return "USB:f_midi OUT 1 IN 1", "USB HOST"
    return "USB:f_midi IN 1 OUT 1", "USB HOST"


# PipeWire's ALSA MIDI ports (Midi-Bridge): {JACK port name: (ALSA card or None, sequencer client, sequencer port)}
midi_bridge_ports = {}


def get_midi_bridge_ports():
    """Read PipeWire's ALSA MIDI ports (its Midi-Bridge node) from pw-dump

    returns - {JACK port name: (ALSA card number or None, ALSA sequencer client, ALSA sequencer port)}
    """

    try:
        objects = json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout)
    except:
        return {}
    bridges = {}
    for obj in objects:
        try:
            if obj.get("type") == "PipeWire:Interface:Node" and obj["info"]["props"].get("factory.name") == "api.alsa.seq.bridge":
                bridges[obj["id"]] = obj["info"]["props"]["node.name"]
        except:
            pass
    ports = {}
    for obj in objects:
        try:
            if obj.get("type") != "PipeWire:Interface:Port":
                continue
            props = obj["info"]["props"]
            node = bridges.get(props.get("node.id"))
            path = re.match(r"alsa:seq:[^:]*:client_(\d+):(capture|playback)_(\d+)$", props.get("object.path", ""))
            if node is None or path is None:
                continue
            card = props.get("api.alsa.card")
            ports[f"{node}:{props['port.name']}"] = (None if card is None else int(card), int(path[1]), int(path[3]))
        except:
            pass
    return ports


def get_alsa_seq_names():
    """Read the ALSA sequencer's client and port names

    returns - {(client, port): (client name, port name)}
    """

    names = {}
    client = None
    try:
        with open(ALSA_SEQ_CLIENTS) as f:
            for line in f:
                match = re.match(r'Client\s+(\d+) : "(.*)" \[', line)
                if match:
                    client = (int(match[1]), match[2])
                    continue
                match = re.match(r'\s+Port\s+(\d+) : "(.*)" \(', line)
                if match and client:
                    names[(client[0], int(match[1]))] = (client[1], match[2])
    except:
        pass
    return names


def get_midi_bridge_port(name):
    """The ALSA card and sequencer address of one of PipeWire's ALSA MIDI ports

    name - JACK port name ("Midi-Bridge:...")
    returns - (ALSA card number or None, sequencer client, sequencer port), or None if unknown
    """

    global midi_bridge_ports
    if name not in midi_bridge_ports:
        midi_bridge_ports = get_midi_bridge_ports()
    return midi_bridge_ports.get(name)


def a2j_port_name(client, port, is_capture):
    """The name a2jmidid gives the JACK port of an ALSA sequencer port (without its "a2j:" client name)

    client - ALSA sequencer client
    port - ALSA sequencer port
    is_capture - True for the port that receives from ALSA (a JACK output)
    returns - "<client name> [<client>] (capture|playback): [<port>] <port name>", or None if the port is unknown
    """

    try:
        client_name, port_name = get_alsa_seq_names()[(client, port)]
    except KeyError:
        return None
    name = f"{client_name} [{client}] ({'capture' if is_capture else 'playback'}): [{port}] {port_name}"
    # a2jmidid replaces any character JACK does not take in a port name with a space
    return re.sub(r"[^A-Za-z0-9/_:()\[\]-]", " ", name)


class jack2_raw_midi_port:
    """A PipeWire ALSA MIDI port as jackd -X raw names it: the alias "in-hw-<card>-<device>-<subdevice>-<name>"
    ("out-hw-..." for a playback port), so that build_midi_port_name gives it jack2's uid"""

    def __init__(self, port, card, seq_port):
        self.name = port.name
        self.shortname = port.shortname
        self.is_input = port.is_input
        self.is_output = port.is_output
        # The ALSA sequencer port of a card's rawmidi subdevice is device * 32 + subdevice
        self.aliases = [f"{'in' if port.is_output else 'out'}-hw-{card}-{seq_port // 32}-{seq_port % 32}-{port.shortname}"]


def build_midi_port_name(port):
    """Get default uid and friendly name for a port

    port - Jack port object
    returns - Tuple (uid, name)
    """

    if port is None:
        return "", ""
    if port.name.startswith("ttymidi:MIDI"):
        return port.name, "DIN-5 MIDI"
    elif port.name.startswith("ZynMaster"):
        return port.name, "CV/Gate"
    elif port.name.startswith("zynseq"):
        return port.name, "Step Sequencer"
    elif port.name.startswith("zynsmf"):
        return port.name, "MIDI player"
    elif port.name.startswith("ZynMidiRouter:seq_in"):
        return port.name, "Router Feedback"
    elif port.name.startswith("jackmidiola"):
        return port.name, "DMX"
    elif port.name.startswith("jacknetumpd:netump_"):
        ep_name = jack.get_property(port.uuid, "UMPEndpointName")
        if ep_name:
            ep_name = ep_name[0].decode("utf-8")
            return f"NET:ump_{port.name[19:]}/{ep_name}", ep_name
        return f"NET:ump_{port.name[19:]}", "Network MIDI 2.0"
    elif port.name.startswith("jackrtpmidid:rtpmidi_"):
        return f"NET:rtp_{port.name[21:]}", "RTP MIDI"
    elif port.name.startswith("QmidiNet:"):
        return f"NET:qmidi_{port.name[9:]}", "QmidiNet"
    elif port.name.endswith(" Client:TouchOSC Bridge"):
        return f"NET:touchosc_{port.name.split()[0][6:]}", "TouchOSC"
    elif port.name in AUDIO2MIDI_PORTS:
        output = AUDIO2MIDI_PORTS.index(port.name)
        return AUDIO2MIDI_UIDS[output], f"Audio \u2794 MIDI {output + 1}"
    elif port.name.startswith("BLE_MIDI:"):
        return port.aliases[0], port.aliases[1]
    elif port.name.startswith("Midi-Bridge:") and not isinstance(port, jack2_raw_midi_port):
        # PipeWire's ALSA MIDI ports. jack2 gets a USB card's ports from jackd -X raw and every other ALSA MIDI port
        # from a2jmidid: give each the uid and name it has under jack2, so its saved settings follow it.
        seq = get_midi_bridge_port(port.name)
        if seq:
            card, client, seq_port = seq
            if card is not None and (os.path.isfile(f"{ASOUND_DIR}/card{card}/usbbus") or
                                     port.name.startswith("Midi-Bridge:f_midi")):
                return build_midi_port_name(jack2_raw_midi_port(port, card, seq_port))
            name = a2j_port_name(client, seq_port, port.is_output)
            if name:
                return f"a2j:{name}", name
        # "Midi-Bridge:<ALSA port name> (capture|playback)"
        port_name = re.sub(r" \((capture|playback)\)$", "", port.name[12:])
        if port_name.startswith("f_midi"):
            return usb_gadget_midi_name(port)
        return f"ALSA:{port_name} {'IN' if port.is_output else 'OUT'} 1", port_name

    idx = 0

    if port.aliases and (port.aliases[0].startswith("in-hw-") or port.aliases[0].startswith("out-hw-")):
        # Uninitiated port
        try:
            # USB ports
            io, hw, card, slot, idx, port_name = port.aliases[0].split('-', 5)
            with open(f"/proc/asound/card{card}/midi0", "r") as f:
                config = f.readlines()
                port_name = config[0].strip()
                n_inputs = 0
                n_outputs = 0
                for line in config:
                    if line.startswith("Input"):
                        n_inputs += 1
                    elif line.startswith("Output"):
                        n_outputs += 1
            if port_name == "f_midi":
                return usb_gadget_midi_name(port)
            else:
                with open(f"/proc/asound/card{card}/usbbus", "r") as f:
                    usbbus = f.readline()
                tmp = re.findall(r'\d+', usbbus)
                bus = int(tmp[0])
                address = int(tmp[1])
                usb_port_nos = usb.core.find(
                    bus=bus, address=address).port_numbers
                uid = f"{bus}"
                for i in usb_port_nos:
                    uid += f".{i}"
                uid = f"USB:{uid}/{port_name}"
                if port.is_input and n_inputs > 1:
                    port_name = f"{port_name} {int(idx) + 1}"
                elif port.is_output and n_outputs > 1:
                    port_name = f"{port_name} {int(idx) + 1}"

        except:
            uid = port.name
        if port.is_input:
            uid += f" OUT {int(idx) + 1}"
        else:
            uid += f" IN {int(idx) + 1}"
        return uid, port_name
    elif len(port.aliases) > 1:
        return port.aliases[0], port.aliases[1]
    elif len(port.aliases) > 0:
        return port.aliases[0], port.shortname
    else:
        return port.name, port.shortname


def get_port_friendly_names():
    return midi_port_names


def get_alsa_seq_client_jackname(client_name, client):
    """Regular expression for the JACK MIDI ports of an ALSA sequencer client (e.g. Pure Data's)

    client_name - ALSA sequencer client name
    client - ALSA sequencer client number
    returns - jack2: a2jmidid's ports, "<client name> [<client>] ..."; PipeWire: its Midi-Bridge ports
    """

    if jack_is_pipewire:
        global midi_bridge_ports
        midi_bridge_ports = get_midi_bridge_ports()
        names = [name for name, seq in midi_bridge_ports.items() if seq[1] == client]
        if names:
            return "^(" + "|".join(re.escape(name) for name in names) + ")$"
    return f"{client_name} \\[{client}\\]"


def update_midi_port_aliases(port):
    """Set the uid and friendly name of port in aliases 0 & 1

    port - JACK port object
    returns - True if port aliases have changed
    """

    try:
        alias1, alias2 = (build_midi_port_name(port))
        if len(port.aliases) == 2 and port.aliases[0] == alias1 and port.aliases[1] == alias2:
            return False

        # Clear current aliases - blunt!
        for alias in port.aliases:
            port.unset_alias(alias)

        # Set aliases
        port.set_alias(alias1)
        if alias1 in midi_port_names:  # User defined names
            port.set_alias(midi_port_names[alias1])
        else:
            if alias2:
                port.set_alias(alias2)
            else:
                port.set_alias(alias1)
    except:
        #logger.warning(f"Unable to set alias for port {port.name}")
        # Do the trick for pw-jack
        port.aliases = [alias1, alias2]
        return True
    return True


def autoconnect():
    """Connect expected routes and disconnect unexpected routes"""
    update_hw_midi_ports()
    midi_autoconnect()
    audio_autoconnect()


def get_hw_src_ports():
    return hw_midi_src_ports


def get_hw_dst_ports():
    return hw_midi_dst_ports


def auto_connect_thread():
    """Thread to run autoconnect, checking if physical (hardware) interfaces have changed, e.g. USB plug"""

    deferred_timeout = 2  # Period to run deferred connect (in seconds)
    # Delay between loop cycles (in seconds) - allows faster exit from thread
    deferred_inc = 0.1
    deferred_count = 5  # Run at startup
    do_audio = False
    do_midi = False

    while not exit_flag:
        if not paused_flag:
            try:
                if deferred_count > deferred_timeout:
                    deferred_count = 0
                    # Check if hardware MIDI ports changed, e.g. USB inserted/removed
                    if update_hw_midi_ports():
                        do_midi = True
                    # Check if requested to run midi connect (slow)
                    if deferred_midi_connect:
                        do_midi = True
                    # Check if dynamic (hot-plug) audio changed
                    if update_hw_audio_ports():
                        do_audio = True
                    # Check if requested to run audio connect (slow)
                    if deferred_audio_connect:
                        do_audio = True

                if do_midi:
                    midi_autoconnect()
                    do_midi = False

                if do_audio:
                    audio_autoconnect()
                    do_audio = False

            except Exception as err:
                #logger.error(err)
                logging.exception(traceback.format_exc())

        sleep(deferred_inc)
        deferred_count += deferred_inc


def acquire_lock():
    """Acquire mutex lock

    Returns : True on success or False if lock not available
    """

    # if log_level==logging.DEBUG:
    # calframe = inspect.getouterframes(inspect.currentframe(), 2)
    # logger.debug("Waiting for lock, requested from '{}'...".format(format(calframe[1][3])))
    try:
        lock.acquire()
    except:
        return False
    # logger.debug("... lock acquired!!")
    return True


def release_lock():
    """Release mutex lock"""

    # if log_level==logging.DEBUG:
    # calframe = inspect.getouterframes(inspect.currentframe(), 2)
    # logger.debug("Lock released from '{}'".format(calframe[1][3]))
    try:
        lock.release()
    except:
        logger.warning("Attempted to release unlocked mutex")


def init():
    global num_devs_in, num_devs_out, max_num_devs, max_num_chains
    global devices_in, devices_out, devices_out_name

    num_devs_in = state_manager.get_num_midi_devs_in()
    num_devs_out = state_manager.get_num_midi_devs_out()
    max_num_devs = state_manager.get_max_num_midi_devs()
    max_num_chains = state_manager.get_num_zmop_chains()

    logger.info(f"Initializing {num_devs_in} slots for MIDI input devices")
    while len(devices_in) < num_devs_in:
        devices_in.append(None)
    while len(devices_in_mode) < num_devs_in:
        devices_in_mode.append(None)
    logger.info(f"Initializing {num_devs_out} slots for MIDI output devices")
    while len(devices_out) < num_devs_out:
        devices_out.append(None)
        devices_out_name.append(None)

    update_midi_in_dev_mode_all()
    update_system_audio_aliases()


def start(sm):
    """Initialise autoconnect and start MIDI port checker

    sm : State manager object
    """

    global exit_flag, jclient, thread, lock, chain_manager, state_manager, hw_audio_dst_ports, sidechain_map

    if jclient:
        return  # Already started

    exit_flag = False
    state_manager = sm
    chain_manager = sm.chain_manager

    try:
        jclient = jack.Client("Zynthian_autoconnect")
        jclient.set_xrun_callback(cb_jack_xrun)
        jclient.set_property_change_callback(cb_jack_property_change)
        jclient.activate()
    except Exception as e:
        logger.error(f"Can't connect with Jack Audio Server ({e})")

    init()

    # Get System Playback Ports
    hw_audio_dst_ports = get_hw_audio_dst_ports()
    try:
        with open(f"{zynconf.config_dir}/sidechain.json", "r") as file:
            sidechain_map = json.load(file)
    except Exception as e:
        logger.error(f"Can't load sidechain map ({e})")

    # Create Lock object (Mutex) to avoid concurrence problems. The UI main thread takes it (e.g. chain
    # routing changes) while the autoconnect thread may reach UI code holding it: MainLoopLock avoids deadlocks.
    lock = MainLoopLock(reentrant=False)

    # Start port change checking thread
    thread = Thread(target=auto_connect_thread, args=())
    thread.daemon = True  # thread dies with the program
    thread.name = "Autoconnect"
    thread.start()


def stop():
    """Reset state and stop autoconnect thread"""

    global exit_flag, jclient, thread, lock, hw_audio_dst_ports
    exit_flag = True
    if thread:
        thread.join()
        thread = None

    if acquire_lock():
        release_lock()
        lock = None

    hw_audio_dst_ports = []

    stop_all_alsa_in_out()

    if jclient:
        jclient.deactivate()
        jclient = None


def pause():
    global paused_flag
    paused_flag = True


def resume():
    global paused_flag
    paused_flag = False


def is_running():
    """Check if autoconnect thread is running

    Returns : True if running"""

    global thread
    if thread:
        return thread.is_alive()
    return False

def reset_xruns():
    """Reset the xrun counter"""

    global xruns
    xruns = 0

def cb_jack_xrun(delayed_usecs: float):
    """Jack xrun callback

    delayed_usecs : Period of delay caused by last jack xrun
    """

    if not state_manager.power_save_mode and not paused_flag:
        global xruns
        xruns += 1
        logger.warning(f"Jack Audio XRUN! =>count: {xruns}, delay: {delayed_usecs}us")
        if delayed_usecs:
            state_manager.status_xrun = 2
        else:
            state_manager.status_xrun = 1


def cb_jack_property_change(subject, key, change):
    """Jack property change callback

    subject : Jack object UUID
    key : Property name
    change : Property change (created, changed, deleted)
    """

    if key != "UMPEndpointName":
        return
    if change not in (jack.PROPERTY_CREATED, jack.PROPERTY_DELETED):
        return

    logger.debug(f"UMP Endpoint change")
    netump_out_ports = jclient.get_ports("jacknetumpd", is_midi=True, is_output=True)
    for port in netump_out_ports:
        update_midi_port_aliases(port)
    request_midi_connect(False)


def get_jackd_cpu_load():
    """Get the JACK CPU load"""

    return jclient.cpu_load()


def get_jackd_samplerate():
    """Get JACK samplerate"""

    return jclient.samplerate


def get_jackd_blocksize():
    """Get JACK block size"""

    return jclient.blocksize


# ------------------------------------------------------------------------------
