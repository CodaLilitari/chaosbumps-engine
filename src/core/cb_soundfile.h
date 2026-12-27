/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Local one-shot replacements, see doc/restoring-sound.md. Never used on the audio thread. */
#ifndef CB_SOUNDFILE_H
#define CB_SOUNDFILE_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CB_SOUND_RATE 44100
#define CB_SOUND_SECONDS 20
typedef struct { short *pcm; unsigned frames; } cb_soundfile;

/* The same CRC-32 as in a ZIP file, for identification and accidental damage. */
static uint32_t sound_crc(const unsigned char *p, size_t n)
{
    static const uint32_t t[16] = {
        0, 0x1db71064, 0x3b6e20c8, 0x26d930ac, 0x76dc4190, 0x6b6b51f4, 0x4db26158, 0x5005713c,
        0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c, 0x9b64c2b0, 0x86d3d2d4, 0xa00ae278, 0xbdbdf21c};
    uint32_t crc = 0xffffffff;
    while (n--) {
        crc ^= *p++;
        crc = (crc >> 4) ^ t[crc & 15];
        crc = (crc >> 4) ^ t[crc & 15];
    }
    return ~crc;
}

static uint32_t sound_u32(const unsigned char *p)
{
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* Only a canonical, length-matched PCM WAV with a final cbid chunk. Sizes are
 * derived from the original buffer. No filenames or allocation sizes from a file. */
static cb_soundfile sound_load(const char *path, uint32_t id, unsigned frames, unsigned rate, unsigned ch)
{
    cb_soundfile result = {0};
    unsigned char h[44], tail[16];
    if (!path[0] || ch < 1 || ch > 2 || rate < 8000 || rate > CB_SOUND_RATE || !frames || frames > rate * CB_SOUND_SECONDS)
        return result;
    FILE *f = fopen(path, "rb");
    if (!f) return result;
    unsigned n = (unsigned)(((uint64_t)frames * CB_SOUND_RATE + rate / 2) / rate);
    unsigned bytes = n * ch * 2;
    if (fread(h, 1, 44, f) == 44 && !memcmp(h, "RIFF", 4) && sound_u32(h + 4) == 52 + bytes &&
        !memcmp(h + 8, "WAVEfmt ", 8) && sound_u32(h + 16) == 16 && sound_u32(h + 20) == 1 + (ch << 16) &&
        sound_u32(h + 24) == CB_SOUND_RATE && sound_u32(h + 28) == CB_SOUND_RATE * ch * 2 &&
        sound_u32(h + 32) == (16u << 16) + ch * 2 && !memcmp(h + 36, "data", 4) && sound_u32(h + 40) == bytes) {
        short *pcm = malloc(bytes);
        if (pcm && fread(pcm, 1, bytes, f) == bytes && fread(tail, 1, 16, f) == 16 && fgetc(f) == EOF && !ferror(f) &&
            !memcmp(tail, "cbid", 4) && sound_u32(tail + 4) == 8 && sound_u32(tail + 8) == id &&
            sound_u32(tail + 12) == sound_crc((const unsigned char *)pcm, bytes)) {
            result.pcm = pcm;
            result.frames = n;
        } else free(pcm);
    }
    fclose(f);
    return result;
}
#endif
