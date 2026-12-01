/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Audio Clip Player Library
 *
 * Audio clip player definitions
 *
 * Copyright (C) 2025-2026 Brian Walton <riban@zynthian.org>
 *                         Fernando Moyano <jofemodo@zynthian.org>
 *
 * ******************************************************************
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation; either version 2 of
 * the License, or any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * For a full copy of the GNU General Public License see the LICENSE.txt file.
 *
 * ******************************************************************
 */

#include <stdint.h> // Provides fixed width integer defininitions

#define MAX_CLIPS 127   // Maximum quantity of clips per player/channel
#define MIN_FRAMES 4096 // Minimum quantity of frames to allow in audio files

enum STATE {
    STATE_IDLE,     // Not ready for use
    STATE_LOAD,     // Load new file into preload cache
    STATE_READY,    // Cached, ready for use
    STATE_STARTING, // Switch sndfile
    STATE_PLAYING,  // Buffer in use for playback (may be from preload or ring buffer)
    STATE_STOPPING,  // Fade to avoid stop clitch
    STATE_SYNCYNG,
    STATE_COUNT
};

enum ERROR {
    ERROR_SUCCESS,      // No error
    ERROR_EXISTS,       // Already exists
    ERROR_RANGE,        // Parameter out of range
    ERROR_CREATE,       // Cannot create object
    ERROR_PORT,         // Cannot create port
    ERROR_OPEN,         // Error opening file
    ERROR_SAMPLERATE,   // Wrong samplerate
    ERROR_ACTIVATE,     // Cannot activate jack
    ERROR_SRC,          // Error during samplerate conversion
    ERROR_STRETCH,      // Error during time stretch
    ERROR_NULL,         // Null pointer error
};

enum MIDI_COMMANDS {
    MIDI_NOTE_OFF   = 0x80,
    MIDI_NOTE_ON    = 0x90,
    MIDI_CC         = 0xb0,
    MIDI_POLYTOUCH  = 0xa0,
    MIDI_PROGRAM    = 0xc0,
    MIDI_AFTERTOUCH = 0xd0,
    MIDI_PITCHBEND  = 0xe0
};

// ***Function declarations***

/** @brief Change tempo (timestretch) of all loaded clips with tempo_lock flag set to False
    @param  tempo New tempo to recalculate timestretch
*/
void changeTempo(float tempo);

/** @brief Change clip tempo (timestretch)
    @param  channel MIDI channel
    @param  id Clip index
    @param  tempo New tempo to recalculate timestretch
*/
void changeClipTempo(uint8_t channel, uint8_t id, float tempo);

/** @brief Set IDLE_STATE in players that need to rewarp
*/
void idlePlayers();

/** @brief Set clip's tempo_lock flag
    @param  channel MIDI channel
    @param  id Clip index
    @param  tempo_lock When set, ignore global tempo changes => changeTempo()
*/
void changeClipTempoLock(uint8_t channel, uint8_t id, uint8_t tempo_lock);

/** @brief  Get the next available clip
    @param  channel MIDI channel
    @retval uint8_t Clip ID (MIDI note) or 0 on error
*/
uint8_t getFreeClip(uint8_t channel);

/** @brief  Load a file into a player
    @param  channel MIDI channel
    @param  note MIDI note to trigger clip or 0 for next available
    @param  path Full (or relative) path and filename
    @param  nbeats Total number of beats in sample file
    @param  start Start frame
    @param  end End frame
    @param  quality Re-sample quality
    @param  tempo Tempo in BPM to calculate timestratch (0 = no timestretch)
    @param  tempo_lock When set, ignore global tempo changes => changeTempo()
    @retval uint8_t Clip ID (MIDI note) or 0 on error
*/
uint8_t loadClip(uint8_t channel, uint8_t note, const char* path, uint16_t nbeats,
                 uint32_t start, uint32_t end, uint8_t quality, float tempo,
                 uint8_t tempo_lock);

/** @brief  Unload a file from a player
    @param  channel MIDI channel
    @param  note MIDI note to trigger clip
    @retval uint8_t Error code
*/
uint8_t unloadClip(uint8_t channel, uint8_t note);

/** @brief  Create a new clip player
    @brief  channel MIDI channel for new player or 255 for next available channel
    @retval uint8_t Channel number or 255 on error
*/
uint8_t addPlayer(uint8_t channel);

/** @brief  Remove a clip player
    @param  channel MIDI channel
    @retval uint8_t Error code
*/
uint8_t removePlayer(uint8_t channel);

/** @brief  Idle Player
    @param  channel MIDI channel
    @param  clip Index of clip to insert
    @retval uint8_t Error code
*/
uint8_t idlePlayerClip(uint8_t channel, uint8_t clip);

//!@todo Remove clip manipulation (insert, remove, swap).

/** @brief  Insert clip
    @param  channel MIDI channel
    @param  clip Index of clip to insert
    @retval uint8_t Error code
    @note   Moves existing clips up. Fails if no room.
*/
uint8_t insertClip(uint8_t channel, uint8_t clip);

/** @brief  Remove clip
    @param  channel MIDI channel
    @param  clip Index of clip to remove
    @retval uint8_t Error code
    @note   Moves existing clips down.
*/
uint8_t removeClip(uint8_t channel, uint8_t clip);

/** @brief  Nudge (move) a clip one position
    @param  channel MIDI channel
    @param  clip Index of clip
    @param  forward True to move the clip forward
    @retval uint8_t Error code
*/
uint8_t nudgeClip(uint8_t channel, uint8_t clip, uint8_t forward);

/** @brief  Return file path of loaded clip
    @param  channel MIDI channel
    @param  clip Index of clip
    @retval const char[]  Pointer to string
*/
const char * getClipPath(uint8_t channel, uint8_t clip);

/** @brief  Return number of frames of loaded clip
    @param  channel MIDI channel
    @param  clip Index of clip
    @retval uint32_t Number of frames
*/
uint32_t getClipFrames(uint8_t channel, uint8_t clip);

/** @brief  Return the tempo (BPM) of loaded clip
    @param  channel MIDI channel
    @param  clip Index of clip
    @retval float Tempo in BPM
*/
float getClipTempo(uint8_t channel, uint8_t clip);

/** @brief  Return number of beats of loaded clip
    @param  channel MIDI channel
    @param  clip Index of clip
    @retval uint16_t Number of beats
*/
uint16_t getClipBeats(uint8_t channel, uint8_t clip);

/** @brief  Set clip gain
    @param  channel MIDI channel
    @param  id Clip index
    @param  gain Gain factor (dB)
    @retval uint8_t Error code
*/
uint8_t setGain(uint8_t channel, uint8_t id, float gain);

/** @brief  Get clip gain
    @param  channel MIDI channel
    @param  id Clip index
    @retval float Gain factor (dB)
*/
float getGain(uint8_t channel, uint8_t id);

//!@todo Remove cropping.

/** @brief  Set clip start offset
    @param  channel MIDI channel
    @param  id Clip index
    @param  start Start offset in frames
    @retval uint8_t Error code
*/
uint8_t setStart(uint8_t channel, uint8_t id, uint32_t start);

/** @brief  Get clip start offset
    @param  channel MIDI channel
    @param  id Clip index
    @retval uint32_t Start offset in frames
*/
uint32_t getStart(uint8_t channel, uint8_t id);

/** @brief  Set clip end offset
    @param  channel MIDI channel
    @param  id Clip index
    @param  end End offset in frames
    @retval uint8_t Error code
*/
uint8_t setEnd(uint8_t channel, uint8_t id, uint32_t end);

/** @brief  Get clip end offset
    @param  channel MIDI channel
    @param  id Clip index
    @retval uint32_t End offset in frames
*/
uint32_t getEnd(uint8_t channel, uint8_t id);

/** @brief  Get the samplerate of a file
    @param  path Full path and filename
    @retval uint32_t Samplerate in frames per second or 0z0ero on error
*/
uint32_t getFileSamplerate(const char* path);

/** @brief  Get the quantity of frames in a file
    @param  path Full path and filename
    @retval uint32_t Duration in frames or 0 on error
*/
uint32_t getFileFrames(const char* path);

/** @brief  Write sample data to file
    @param  dst_path Full path and filename of file to create
    @param  *data[] Array of deinterleaved (per-channel) sample data
    @param samplerate Sample rate
    @param channels Number of channels in data array
    @param frames Number of frames in data array
    @retval int Error code
*/
int saveFile(const char* dst_path, float *data[], int samplerate, int channels, uint32_t frames);
