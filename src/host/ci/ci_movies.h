/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Optional silent H.264 track. Included by ci_smack.c only. The game's Smacker decoder
 * remains the clock and handles all input, audio, palette changes and game surfaces. */
#ifndef CI_MOVIES_H
#define CI_MOVIES_H
#define COBJMACROS
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#pragma comment(lib, "mfuuid.lib")

typedef struct ci_movie {
    HMODULE com, plat, read;
    int uninit, started;
    void (WINAPI *uninitialize)(void);
    HRESULT (WINAPI *shutdown)(void);
    IMFSourceReader *reader;
    DWORD width, height, next, rows;
    unsigned visible, decoded;
    LONG pitch;
    LONGLONG ticks;
    BYTE *rgb[2];
} ci_movie;

static DWORD movie_crc(DWORD crc, const BYTE *p, DWORD n)
{
    DWORD table[256];
    for (DWORD i = 0; i < 256; ++i) {
        DWORD t = i;
        for (int j = 0; j < 8; ++j) t = (t >> 1) ^ ((t & 1) ? 0xedb88320 : 0);
        table[i] = t;
    }
    while (n--) crc = table[(BYTE)(crc ^ *p++)] ^ (crc >> 8);
    return crc;
}

static void movie_close(ci_movie *m)
{
    if (!m) return;
    ci_present_movie(m, NULL, 0, 0);
    if (m->reader) IMFSourceReader_Release(m->reader);
    if (m->started) m->shutdown();
    if (m->uninit) m->uninitialize();
    if (m->read) FreeLibrary(m->read);
    if (m->plat) FreeLibrary(m->plat);
    if (m->com) FreeLibrary(m->com);
    free(m->rgb[0]);
    free(m->rgb[1]);
    free(m);
}

/* Last top-level MP4 atom is "free" followed by CBV1 and ten little-endian DWORDs.
 * Check both the source identity and the complete movie before requesting a decoder. */
static int movie_check(ci_movie *m, HANDLE f, const BYTE *smk, DWORD len, DWORD crc)
{
    DWORD hi = 0, n = GetFileSize(f, &hi), got, tail[13];
    if (hi || n <= sizeof tail || n > 0x40000000) return 0;
    n -= sizeof tail;
    if (SetFilePointer(f, (LONG)n, NULL, FILE_BEGIN) != n ||
        !ReadFile(f, tail, sizeof tail, &got, NULL) || got != sizeof tail ||
        memcmp(tail, "\0\0\0\x34" "freeCBV1", 12) || tail[3] != crc || tail[4] != len ||
        memcmp(tail + 5, smk + 4, 8) || memcmp(tail + 7, smk + 20, 4) ||
        memcmp(tail + 8, smk + 12, 8)) return 0;
    DWORD w = tail[10], h = tail[11];
    if (w < 640 || w > 1920 || h < 320 || h > 1440 || (w | h) & 1 ||
        w * tail[6] * ((tail[7] & 6) ? 2u : 1u) != h * tail[5]) return 0;
    LONG dt = (LONG)tail[9];
    if (!dt || dt < -50000 || dt > 500) return 0;
    m->ticks = dt < 0 ? -100LL * dt : 10000LL * dt;
    m->width = w; m->height = h;
    if (SetFilePointer(f, 0, NULL, FILE_BEGIN)) return 0;
    BYTE buf[32768];
    DWORD sum = ~0u;
    while (n) {
        DWORD k = min(n, sizeof buf);
        if (!ReadFile(f, buf, k, &got, NULL) || got != k) return 0;
        sum = movie_crc(sum, buf, k);
        n -= k;
    }
    return ~sum == tail[12];
}

static int movie_decoder(ci_movie *m, const wchar_t *path)
{
    /* The emulator uses these same binaries. No extra DLL import or COM setup
     * on an ordinary launch, or on machines without Media Foundation. */
    m->plat = LoadLibraryExW(L"mfplat.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!m->plat) return 0;
    m->com = LoadLibraryExW(L"ole32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    m->read = LoadLibraryExW(L"mfreadwrite.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!m->com || !m->read) return 0;
    HRESULT (WINAPI *init)(void *, DWORD) = (void *)GetProcAddress(m->com, "CoInitializeEx");
    m->uninitialize = (void *)GetProcAddress(m->com, "CoUninitialize");
    HRESULT (WINAPI *startup)(ULONG, DWORD) = (void *)GetProcAddress(m->plat, "MFStartup");
    m->shutdown = (void *)GetProcAddress(m->plat, "MFShutdown");
    HRESULT (WINAPI *attrs)(IMFAttributes **, UINT32) = (void *)GetProcAddress(m->plat, "MFCreateAttributes");
    HRESULT (WINAPI *type)(IMFMediaType **) = (void *)GetProcAddress(m->plat, "MFCreateMediaType");
    HRESULT (WINAPI *openurl)(LPCWSTR, IMFAttributes *, IMFSourceReader **) =
        (void *)GetProcAddress(m->read, "MFCreateSourceReaderFromURL");
    if (!init || !m->uninitialize || !startup || !m->shutdown || !attrs || !type || !openurl) return 0;
    HRESULT hr = init(NULL, COINIT_MULTITHREADED);
    if (FAILED(hr) && hr != RPC_E_CHANGED_MODE) return 0;
    m->uninit = SUCCEEDED(hr);
    if (FAILED(startup(MF_VERSION, MFSTARTUP_LITE))) return 0;
    m->started = 1;
    const DWORD stream = (DWORD)MF_SOURCE_READER_FIRST_VIDEO_STREAM;
    IMFAttributes *a = NULL;
    IMFMediaType *src = NULL, *out = NULL;
    GUID codec;
    UINT64 size = 0;
    int ok = SUCCEEDED(attrs(&a, 1)) &&
        SUCCEEDED(IMFAttributes_SetUINT32(a, &MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE)) &&
        SUCCEEDED(openurl(path, a, &m->reader)) &&
        SUCCEEDED(IMFSourceReader_GetNativeMediaType(m->reader, stream, 0, &src)) &&
        SUCCEEDED(IMFMediaType_GetGUID(src, &MF_MT_SUBTYPE, &codec)) && IsEqualGUID(&codec, &MFVideoFormat_H264) &&
        SUCCEEDED(IMFMediaType_GetUINT64(src, &MF_MT_FRAME_SIZE, &size)) &&
        (DWORD)(size >> 32) == m->width && (DWORD)size == m->height &&
        SUCCEEDED(type(&out)) && SUCCEEDED(IMFMediaType_SetGUID(out, &MF_MT_MAJOR_TYPE, &MFMediaType_Video)) &&
        SUCCEEDED(IMFMediaType_SetGUID(out, &MF_MT_SUBTYPE, &MFVideoFormat_RGB32)) &&
        SUCCEEDED(IMFSourceReader_SetCurrentMediaType(m->reader, stream, NULL, out));
    if (a) IMFAttributes_Release(a);
    if (out) IMFMediaType_Release(out);
    if (src) IMFMediaType_Release(src);
    return ok;
}

static ci_movie *movie_open(const BYTE *data, DWORD len)
{
    DWORD crc = ~movie_crc(~0u, data, len);
    char name[80], file[MAX_PATH] = {0}, path[MAX_PATH];
    WCHAR wide[MAX_PATH];
    _snprintf(name, sizeof name, "Movies\\%08lx-%lu.mp4", crc, len);
    ci_settings_file(name, file, sizeof file - 1);
    if (!file[0] || strlen(file) >= sizeof file - 2) return NULL;
    DWORD k = GetFullPathNameA(file, MAX_PATH, path, NULL);
    if (!k || k >= MAX_PATH || path[1] != ':' || !MultiByteToWideChar(CP_ACP, 0, path, -1, wide, MAX_PATH))
        return NULL;
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) return NULL;
    ci_movie *m = calloc(1, sizeof *m);
    int ok = m && movie_check(m, f, data, len, crc) && movie_decoder(m, wide);
    CloseHandle(f);
    if (ok) {
        for (int i = 0; i < 2; ++i)
            if (!(m->rgb[i] = malloc((size_t)m->width * m->height * 4))) ok = 0;
    }
    if (!ok) {
        lg("local movie: cannot use %s, keeping disc picture", name);
        movie_close(m);
        return NULL;
    }
    lg("local movie: %s, %lu x %lu", name, m->width, m->height);
    return m;
}

/* Some decoders confirm RGB32 on their very first sample. Check the actual
 * format on that notification rather than discarding a valid frame zero. */
static int movie_rgb(ci_movie *m)
{
    IMFMediaType *t = NULL;
    GUID fmt;
    UINT64 size = 0;
    UINT32 stride = 0, got = 0;
    MFVideoArea crop = {0};
    int ok = SUCCEEDED(IMFSourceReader_GetCurrentMediaType(m->reader,
                 (DWORD)MF_SOURCE_READER_FIRST_VIDEO_STREAM, &t)) &&
        SUCCEEDED(IMFMediaType_GetGUID(t, &MF_MT_SUBTYPE, &fmt)) && IsEqualGUID(&fmt, &MFVideoFormat_RGB32) &&
        SUCCEEDED(IMFMediaType_GetUINT64(t, &MF_MT_FRAME_SIZE, &size)) &&
        (DWORD)(size >> 32) == m->width && (DWORD)size >= m->height && (DWORD)size < m->height + 32 &&
        SUCCEEDED(IMFMediaType_GetUINT32(t, &MF_MT_DEFAULT_STRIDE, &stride)) &&
        ((LONG)stride == (LONG)m->width * 4 || (LONG)stride == -(LONG)m->width * 4);
    /* The H.264 decoder can return 1088 rows for a 1080 picture. Only use
     * the top-left display aperture if it is exactly the requested size. */
    if (ok && (DWORD)size != m->height)
        ok = SUCCEEDED(IMFMediaType_GetBlob(t, &MF_MT_MINIMUM_DISPLAY_APERTURE, (BYTE *)&crop, sizeof crop, &got)) &&
            got == sizeof crop && !crop.OffsetX.value && !crop.OffsetY.value && !crop.OffsetX.fract && !crop.OffsetY.fract &&
            (DWORD)crop.Area.cx == m->width && (DWORD)crop.Area.cy == m->height;
    if (ok) {
        m->pitch = (LONG)stride;
        m->rows = (DWORD)size;
    }
    if (t) IMFMediaType_Release(t);
    return ok;
}

/* Read once per game frame. A repeated call reuses the current picture. On a
 * seek, decode failure or timestamp mismatch return to the disc immediately.
 * The presenter reads only the published slot, never the one being filled. */
static int movie_decode(ci_movie *m, DWORD index)
{
    if (index == m->next) {
        IMFSample *sample = NULL;
        IMFMediaBuffer *buf = NULL;
        DWORD flags = 0, len = 0;
        LONGLONG when = 0;
        BYTE *bits = NULL;
        int ok = SUCCEEDED(IMFSourceReader_ReadSample(m->reader, (DWORD)MF_SOURCE_READER_FIRST_VIDEO_STREAM,
                    0, NULL, &flags, &when, &sample)) && sample &&
            !(flags & MF_SOURCE_READERF_ERROR) &&
            ((index && !(flags & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED)) || movie_rgb(m)) &&
            when >= m->ticks * index - 1000 && when <= m->ticks * index + 1000 &&
            SUCCEEDED(IMFSample_ConvertToContiguousBuffer(sample, &buf)) &&
            SUCCEEDED(IMFMediaBuffer_Lock(buf, &bits, NULL, &len));
        if (ok) {
            DWORD width = m->width * 4;
            ok = len == width * m->rows;
            if (ok) {
                m->decoded = m->visible ^ 1;
                BYTE *dst = m->rgb[m->decoded];
                if (m->pitch > 0) memcpy(dst, bits, width * m->height);
                else for (DWORD y = 0; y < m->height; ++y)
                    memcpy(dst + y * width, bits + (m->rows - y - 1) * width, width);
            }
            IMFMediaBuffer_Unlock(buf);
        }
        if (buf) IMFMediaBuffer_Release(buf);
        if (sample) IMFSample_Release(sample);
        if (!ok) return 0;
        m->next++;
    }
    return index + 1 == m->next;
}

static void movie_draw(ci_movie *m, int visible)
{
    m->visible = m->decoded;
    ci_present_movie(m, visible ? m->rgb[m->visible] : NULL, m->width, m->height);
}
#endif
