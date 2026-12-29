#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE self, HINSTANCE previous, PWSTR args, int show) {
    (void)self; (void)previous; (void)args; (void)show;
    static wchar_t root[32768], exe[32768], cmd[32768];
    DWORD n=GetModuleFileNameW(NULL,root,32768);
    if (!n || n>=16000) return 1;
    wchar_t *sep=wcsrchr(root,L'\\');
    if (!sep) return 1;
    wcscpy(sep,L"\\runtime");
    swprintf(exe,32768,L"%ls\\bin\\pythonw.exe",root);
    swprintf(cmd,32768,L"\"%ls\" -I -B -X utf8 \"%ls\\preview.py\"",exe,root);
    if (wcscmp(args,L"--login")==0) wcscat(cmd,L" --login");
    STARTUPINFOW si={.cb=sizeof(si)};
    PROCESS_INFORMATION pi={0};
    if (CreateProcessW(exe,cmd,NULL,NULL,FALSE,0,NULL,root,&si,&pi)) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        return 0;
    }
    MessageBoxW(NULL,L"Cannot start Dare. Keep the runtime folder next to Dare.exe.",L"Dare",MB_OK|MB_ICONERROR);
    return 1;
}
