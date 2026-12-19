/*
 * Drives mixer.c's JACK process callback at chosen period sizes, without a JACK server.
 *
 * This file is a minimal stand-in for libjack (the functions mixer.c calls) plus a main(). It is compiled
 * together with zynlibs/zynmixer/mixer.c (with -DMIXBUS for the mixbus library) by test_period_size.py.
 *
 * Why not a real server: a server decides when the size it reports and the size it runs differ, so a test on
 * one cannot choose the case. jackd2 changes the period with the process thread stopped and calls the buffer-size
 * callback first. PipeWire's JACK library (0.3.x) can report (jack_nframes_t)-1 to jack_get_buffer_size() before
 * the client is active and then runs the first period at the real quantum without a callback. Here the "server"
 * reports one size to jack_get_buffer_size() and runs periods of another, with the callback before, after the
 * first period, or never.
 *
 * Environment:
 *   HARNESS_REPORTED   size returned by jack_get_buffer_size() (and so seen by init())     default 256
 *   HARNESS_FRAMES     frames of every process cycle                                       default = REPORTED
 *   HARNESS_NOTIFY     "before": buffer-size callback before the first cycle (jackd2 ordering)
 *                      "late":   callback after the first cycle                               default "late"
 *                      "never":  no callback (PipeWire 0.3.x after an unusable reported size)
 *   HARNESS_SOLO       1: solo the first strip before running (channel mixer)               default 0
 *   HARNESS_CYCLES     process cycles to run                                               default 4
 *
 * Output (stdout): one line "out_a=<v> out_b=<v>" with the last sample of output_00a/b, then "done".
 * Input ports carry DC: 0.5 on every "...a" port, 0.25 on every "...b" port.
 */

#include <jack/jack.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mixer.h"

#define PORT_FRAMES 32768 // every port buffer is large enough for any period this harness runs
#define MAX_PORTS 512

struct _jack_port {
    char name[64];
    int input;
    float* buffer;
};

static struct _jack_port* g_ports[MAX_PORTS];
static int g_nports = 0;
static jack_nframes_t g_reported = 256;
static JackProcessCallback g_process = NULL;
static JackBufferSizeCallback g_bufsize = NULL;
static JackPortConnectCallback g_connect = NULL;
static jack_nframes_t g_frameTime = 0;
static int g_clientDummy;

static jack_nframes_t env_frames(const char* name, jack_nframes_t fallback) {
    const char* v = getenv(name);
    return v && *v ? (jack_nframes_t)strtoul(v, NULL, 10) : fallback;
}

/* ---- libjack stand-in ------------------------------------------------------------------------------- */
jack_client_t* jack_client_open(const char* name, jack_options_t options, jack_status_t* status, ...) {
    g_reported = env_frames("HARNESS_REPORTED", 256);
    if (status)
        *status = 0;
    return (jack_client_t*)&g_clientDummy;
}
int jack_client_close(jack_client_t* client) { return 0; }
int jack_activate(jack_client_t* client) { return 0; }
int jack_deactivate(jack_client_t* client) { return 0; }
char* jack_get_client_name(jack_client_t* client) { return "harness"; }
jack_nframes_t jack_get_sample_rate(jack_client_t* client) { return 48000; }
jack_nframes_t jack_get_buffer_size(jack_client_t* client) { return g_reported; }
jack_nframes_t jack_frame_time(const jack_client_t* client) { return g_frameTime += 1 << 20; }

int jack_set_process_callback(jack_client_t* client, JackProcessCallback cb, void* arg) {
    g_process = cb;
    return 0;
}
int jack_set_buffer_size_callback(jack_client_t* client, JackBufferSizeCallback cb, void* arg) {
    g_bufsize = cb;
    return 0;
}
int jack_set_sample_rate_callback(jack_client_t* client, JackSampleRateCallback cb, void* arg) { return 0; }
int jack_set_port_connect_callback(jack_client_t* client, JackPortConnectCallback cb, void* arg) {
    g_connect = cb;
    return 0;
}

jack_port_t* jack_port_register(jack_client_t* client, const char* name, const char* type, unsigned long flags,
                                unsigned long size) {
    if (g_nports >= MAX_PORTS)
        return NULL;
    struct _jack_port* p = calloc(1, sizeof(struct _jack_port));
    snprintf(p->name, sizeof(p->name), "%s", name);
    p->input = (flags & JackPortIsInput) != 0;
    p->buffer = calloc(PORT_FRAMES, sizeof(float));
    g_ports[g_nports++] = p;
    return p;
}
int jack_port_unregister(jack_client_t* client, jack_port_t* port) { return 0; }
int jack_port_connected(const jack_port_t* port) { return 1; }
void* jack_port_get_buffer(jack_port_t* port, jack_nframes_t frames) { return port->buffer; }

/* ---- driver ----------------------------------------------------------------------------------------- */
static struct _jack_port* find(const char* name) {
    for (int i = 0; i < g_nports; ++i)
        if (strcmp(g_ports[i]->name, name) == 0)
            return g_ports[i];
    return NULL;
}

static void cycle(jack_nframes_t frames) {
    for (int i = 0; i < g_nports; ++i) {
        struct _jack_port* p = g_ports[i];
        if (!p->input || strncmp(p->name, "input_", 6) != 0)
            continue;
        float dc = p->name[strlen(p->name) - 1] == 'a' ? 0.5f : 0.25f;
        for (jack_nframes_t f = 0; f < frames; ++f)
            p->buffer[f] = dc;
    }
    g_process(frames, NULL);
}

int main(void) {
    jack_nframes_t frames = env_frames("HARNESS_FRAMES", g_reported);
    jack_nframes_t cycles = env_frames("HARNESS_CYCLES", 4);
    const char* notify = getenv("HARNESS_NOTIFY");
    if (!notify || !*notify)
        notify = "late";
    if (frames > PORT_FRAMES || !g_process) {
        fprintf(stderr, "harness: bad setup\n");
        return 2;
    }

#ifndef MIXBUS
    if (addStrip() != 0) {
        fprintf(stderr, "harness: addStrip failed\n");
        return 2;
    }
#endif
    setLevel(0, 0.75f); // unity gain (a new strip starts with its fader position, not its gain)
#ifdef MIXBUS
    setLevel(1, 0.75f);
#endif
    g_connect(0, 0, 1, NULL); // every port reads as connected
    if (env_frames("HARNESS_SOLO", 0)) {
        setSolo(0, 1);
        cycle(g_reported); // a period at the reported size, with the strip soloed
    }

    if (strcmp(notify, "before") == 0 && g_bufsize)
        g_bufsize(frames, NULL);
    for (jack_nframes_t c = 0; c < cycles; ++c) {
        cycle(frames);
        if (c == 0 && strcmp(notify, "late") == 0 && g_bufsize)
            g_bufsize(frames, NULL);
    }

    struct _jack_port* a = find("output_00a");
    struct _jack_port* b = find("output_00b");
    printf("out_a=%.6f out_b=%.6f\n", a->buffer[frames - 1], b->buffer[frames - 1]);
    printf("done\n");
    fflush(stdout);
    return 0;
}
