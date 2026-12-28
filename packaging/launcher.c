/* The program inside Mechdraw.app. It runs `mechdraw.desktop` with the Python of the application in this very process, so that the Dock, the menu bar
   and the Activity Monitor show Mechdraw with its own icon, and not Python. Built by build_mac.py. */
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failed(PyStatus status) {
    if (PyStatus_IsExit(status)) return status.exitcode;
    Py_ExitStatusException(status);
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], here[PATH_MAX], python[PATH_MAX + 64];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, here)) return 70;
    for (int i = 0; i < 2; i++) *strrchr(here, '/') = 0;                 /* …/Contents/MacOS/Mechdraw → …/Contents */
    snprintf(python, sizeof python, "%s/Resources/python/bin/python3", here);

    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);                                /* settings for some other Python on this computer do not matter here */
    pre.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return failed(status);

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 0;
    config.write_bytecode = 0;                                           /* nothing is written into the application */
    config.install_signal_handlers = 1;
    status = PyConfig_SetBytesString(&config, &config.program_name, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.executable, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.run_module, "mechdraw.desktop");
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return failed(status);
    return Py_RunMain();
}
