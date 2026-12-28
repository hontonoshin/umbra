/* Umbra.exe: starts app\umbra.py with the Python that is shipped next to it. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <windows.h>

int WINAPI wWinMain(HINSTANCE self, HINSTANCE previous, PWSTR line, int show)
{
    static wchar_t script[32768];
    wchar_t *args[64], *cut;
    int i, n = 0;

    GetModuleFileNameW(NULL, script, 32700);
    for (i = 0; i < 2; i++)
        if ((cut = wcsrchr(script, L'\\')))
            *cut = 0;
    wcscat(script, L"\\app\\umbra.py");
    args[n++] = __wargv[0];
    args[n++] = L"-E";
    args[n++] = L"-s";
    args[n++] = L"-B";
    args[n++] = script;
    for (i = 1; i < __argc && n < 64; i++)
        args[n++] = __wargv[i];
    return Py_Main(n, args);
}
