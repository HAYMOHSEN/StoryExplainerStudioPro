/*
 * StoryExplainerStudio.exe - starts the bundled Python runtime and the app.
 *
 * Loads python313.dll from the program folder (never from PATH), then calls
 * Py_Main with isolated mode (-I), no bytecode writing (-B: the Store install
 * folder is read-only) and UTF-8 mode, running app\launch.py.
 * Built with MinGW-w64; no runtime DLLs of its own.
 */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

typedef int (*py_main_fn)(int, wchar_t **);

#define TITLE L"StoryExplainer Studio Pro"
#define BUF 32768

static void show_error(const wchar_t *text, DWORD code)
{
    wchar_t msg[2048];
    _snwprintf(msg, 2047, L"%ls\n\n(Code %lu)", text, (unsigned long)code);
    msg[2047] = 0;
    MessageBoxW(NULL, msg, TITLE, MB_OK | MB_ICONERROR);
}

/* A GUI program may inherit standard handles that are not usable (for example when another
 * program starts it). Python refuses to start with unusable handles, so point those at NUL. */
static void sanitize_std_handle(DWORD which, DWORD access)
{
    HANDLE h = GetStdHandle(which);
    if (h != NULL && h != INVALID_HANDLE_VALUE) {
        SetLastError(0);
        if (GetFileType(h) != FILE_TYPE_UNKNOWN || GetLastError() == NO_ERROR)
            return;
    }
    HANDLE nul = CreateFileW(L"NUL", access, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (nul != INVALID_HANDLE_VALUE)
        SetStdHandle(which, nul);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmdline, int show)
{
    (void)inst; (void)prev; (void)cmdline; (void)show;
    static wchar_t exe[BUF], dir[BUF], dll[BUF], script[BUF];
    DWORD n = GetModuleFileNameW(NULL, exe, BUF);
    if (n == 0 || n >= BUF) {
        show_error(L"The program folder could not be determined.", GetLastError());
        return 1;
    }
    wcscpy(dir, exe);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;

    sanitize_std_handle(STD_INPUT_HANDLE, GENERIC_READ);
    sanitize_std_handle(STD_OUTPUT_HANDLE, GENERIC_WRITE);
    sanitize_std_handle(STD_ERROR_HANDLE, GENERIC_WRITE);

    /* Only look for DLLs in the program folder and System32, never the current directory. */
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    SetDllDirectoryW(L"");

    _snwprintf(dll, BUF - 1, L"%ls\\python313.dll", dir);
    HMODULE py = LoadLibraryExW(dll, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!py) {
        show_error(L"A part of StoryExplainer Studio Pro is missing or damaged.\nPlease repair or reinstall the app from the Microsoft Store.", GetLastError());
        return 1;
    }
    py_main_fn py_main = (py_main_fn)GetProcAddress(py, "Py_Main");
    if (!py_main) {
        show_error(L"The app runtime is incompatible. Please reinstall the app.", GetLastError());
        return 1;
    }
    _snwprintf(script, BUF - 1, L"%ls\\app\\launch.py", dir);
    if (GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        show_error(L"The app files are missing. Please reinstall the app.", GetLastError());
        return 1;
    }

    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) {
        show_error(L"The command line could not be read.", GetLastError());
        return 1;
    }
    const int fixed = 6;
    wchar_t **args = (wchar_t **)calloc((size_t)(argc + fixed + 1), sizeof(wchar_t *));
    if (!args) {
        show_error(L"Not enough memory to start.", 0);
        return 1;
    }
    int k = 0;
    args[k++] = exe;
    args[k++] = L"-I";
    args[k++] = L"-B";
    args[k++] = L"-X";
    args[k++] = L"utf8";
    args[k++] = script;
    for (int i = 1; i < argc; i++) args[k++] = argv[i];
    args[k] = NULL;
    int rc = py_main(k, args);
    LocalFree(argv);
    free(args);
    return rc;
}
