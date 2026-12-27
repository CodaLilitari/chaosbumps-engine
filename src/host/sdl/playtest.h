/* SPDX-License-Identifier: GPL-2.0-or-later */
/* HorrorLand's opt-in --playtest pipe. Read at most one command per picture, on the
 * player thread, including during pans, videos and mazes. Never block on a partial line. */
#ifndef _WIN32
#include <poll.h>
#include <unistd.h>
#endif

static int playtest_byte(char *c)
{
#ifdef _WIN32
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    DWORD n;
    if (!PeekNamedPipe(h, NULL, 0, NULL, &n, NULL)) return -1;
    if (!n) return 0;
    return ReadFile(h, c, 1, &n, NULL) && n == 1 ? 1 : -1;
#else
    struct pollfd fd = {STDIN_FILENO, POLLIN, 0};
    int ready = poll(&fd, 1, 0);
    if (ready <= 0) return ready;
    return read(STDIN_FILENO, c, 1) == 1 ? 1 : -1;
#endif
}

/* Keys read continuously by the panorama, tank and maze. Taps use the game's VK codes. */
static SDL_Scancode playtest_code(int vk)
{
    switch (vk) {
    case 16: return SDL_SCANCODE_LSHIFT;
    case 27: return SDL_SCANCODE_ESCAPE;
    case 32: return SDL_SCANCODE_SPACE;
    case 35: return SDL_SCANCODE_END;
    case 37: return SDL_SCANCODE_LEFT;
    case 38: return SDL_SCANCODE_UP;
    case 39: return SDL_SCANCODE_RIGHT;
    case 40: return SDL_SCANCODE_DOWN;
    case 'A': return SDL_SCANCODE_A;
    case 'D': return SDL_SCANCODE_D;
    case 'S': return SDL_SCANCODE_S;
    case 'W': return SDL_SCANCODE_W;
    default: return SDL_SCANCODE_UNKNOWN;
    }
}

static int playtest_action(app *a, const char *line)
{
    char op[16], tail;
    int x, y;
    if (!strcmp(line, "frame")) {
        SDL_Surface *s = SDL_CreateSurfaceFrom(W, H, SDL_PIXELFORMAT_XRGB8888, a->screen, W * 4);
        int ok = s && SDL_SaveBMP(s, a->playtest);
        SDL_DestroySurface(s);
        return ok;
    }
    if (sscanf(line, "%15s %3d %c", op, &x, &tail) == 2 && x > 0 && x <= 255) {
        if (!strcmp(op, "hold") || !strcmp(op, "release")) {
            SDL_Scancode k = playtest_code(x);
            if (!k) return 0;
            a->held[k] = !strcmp(op, "hold");
            return 1;
        }
        if (strcmp(op, "key")) return 0;
        if (a->in_maze) {
            if (x == 27 || x == 35) a->maze_input.keys |= CB_MK_QUIT;
            else if (x == 32) a->maze_input.keys |= CB_MK_ACTION;
            else if (x >= 37 && x <= 40) {
                static const unsigned arrows[] = {CB_MK_LEFT, CB_MK_UP, CB_MK_RIGHT, CB_MK_DOWN};
                a->maze_input.keys |= arrows[x - 37];
            } else if (x >= 'A' && x <= 'Z') a->maze_input.typed[0] = (char)(x + 'a' - 'A');
            else if (x >= '0' && x <= '9') a->maze_input.typed[0] = (char)x;
            else return 0;
        } else {
            if (a->ninq == 64) return 0;
            queue_input(a, CB_IN_KEY, x, 0);
        }
        return 1;
    }
    if (sscanf(line, "%15s %4d %4d %c", op, &x, &y, &tail) != 3 ||
        x < 0 || x >= W || y < 0 || y >= H) return 0;
    int click = !strcmp(op, "click");
    if (!click && strcmp(op, "hover")) return 0;
    if (a->in_maze) {
        a->maze_input.mx = x;
        a->maze_input.my = y;
        a->maze_input.keys |= CB_MK_MOUSE | (click ? CB_MK_ACTION : 0);
    } else {
        if (click && a->ninq == 64) return 0;
        cb_vm_pointer(a->vm, x, y);
        if (click) queue_input(a, CB_IN_CLICK, x, y);
    }
    return 1;
}

static void playtest_frame(app *a)
{
    static char line[80];
    static size_t used;
    static int invalid;
    for (int i = 0; i < 128; i++) {
        char c;
        int n = playtest_byte(&c);
        if (n < 0) a->quit = 1;
        if (n <= 0) return;
        if (c == '\n') {
            if (used && line[used - 1] == '\r') used--;
            line[used] = 0;
            if (!invalid && !strcmp(line, "close")) { a->quit = 1; return; }
            int ok = !invalid && playtest_action(a, line);
            fprintf(stderr, "playtest %s %llu\n", ok ? "ok" : "error", (unsigned long long)SDL_GetTicks());
            fflush(stderr);
            used = invalid = 0;
            return;
        }
        if (!c || used == sizeof line - 1) invalid = 1;
        else line[used++] = c;
    }
}
