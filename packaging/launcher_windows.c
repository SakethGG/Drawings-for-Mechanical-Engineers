/* The program Mechdraw.exe. It runs `mechdraw.desktop` with the Python of the application in this very process, so that the taskbar and the Task Manager
   show Mechdraw with its own icon, and not Python. Built by build_windows.py. */
#define UNICODE
#define _CRT_SECURE_NO_WARNINGS
#include <Python.h>
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

#if PY_VERSION_HEX >> 16 != 0x030D
#error The name of the library below belongs to Python 3.13
#endif

static wchar_t here[32768], file[32768 + 64];

static int failed(const wchar_t *why) {
    wchar_t text[1200];
    _snwprintf(text, 1199, L"Mechdraw could not start: %ls.\n\nInstall it again. That does not touch your drawings.", why);
    text[1199] = 0;
    MessageBoxW(NULL, text, L"Mechdraw", MB_ICONERROR | MB_SETFOREGROUND);
    return 70;
}

static int python_failed(PyStatus status) {
    wchar_t why[1000] = L"Python does not run";
    if (PyStatus_IsExit(status)) return status.exitcode;
    if (status.err_msg) MultiByteToWideChar(CP_UTF8, 0, status.err_msg, -1, why, 1000);
    return failed(why);
}

int WINAPI wWinMain(HINSTANCE self, HINSTANCE unused, wchar_t *line, int show) {
    DWORD n = GetModuleFileNameW(NULL, here, 32768);
    if (!n || n >= 32768) return failed(L"the folder of the program is not known");
    *wcsrchr(here, L'\\') = 0;
    swprintf(file, 32832, L"%ls\\python", here);
    AddDllDirectory(file);                                               /* Microsoft's C++ runtime for the packages lies next to Python */
    swprintf(file, 32832, L"%ls\\python\\python313.dll", here);
    if (!LoadLibraryExW(file, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS))        /* all calls below find it by its name */
        return failed(L"the file python\\python313.dll is missing or damaged");
    swprintf(file, 32832, L"%ls\\python\\python.exe", here);             /* what other programs are started with */

    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);                                /* settings for some other Python on this computer do not matter here */
    pre.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return python_failed(status);

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 0;
    config.write_bytecode = 0;                                           /* nothing is written into the application */
    config.install_signal_handlers = 1;
    status = PyConfig_SetString(&config, &config.program_name, file);
    if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.executable, file);
    if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.run_module, L"mechdraw.desktop");
    if (!PyStatus_Exception(status)) status = PyConfig_SetArgv(&config, __argc, __wargv);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return python_failed(status);
    return Py_RunMain();
}
