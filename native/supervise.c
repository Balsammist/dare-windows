/* Do not allow a network child or its transports to survive their owner. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>
#include <wchar.h>

int wmain(int argc, wchar_t **argv) {
    if (argc != 4 || !*argv[2] || !*argv[3]) return 2;
    wchar_t *end;
    DWORD pid = wcstoul(argv[1], &end, 10);
    if (!pid || *end) return 2;
    HANDLE parent = OpenProcess(SYNCHRONIZE, FALSE, pid);
    HANDLE job = CreateJobObjectW(NULL, NULL);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    DWORD result = 2;
    PROCESS_INFORMATION proc = {0};
    STARTUPINFOW startup = {.cb = sizeof(startup)};
    if (!parent || !job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                                    &limits, sizeof(limits))) goto done;
    if (WaitForSingleObject(parent, 0) != WAIT_TIMEOUT) goto done;
    if (!CreateProcessW(argv[2], argv[3], NULL, NULL, FALSE,
                        CREATE_SUSPENDED | CREATE_NO_WINDOW, NULL, NULL, &startup, &proc))
        goto done;
    if (!AssignProcessToJobObject(job, proc.hProcess) || ResumeThread(proc.hThread) == (DWORD)-1) {
        TerminateProcess(proc.hProcess, 2);
    } else {
        HANDLE events[] = {parent, proc.hProcess};
        if (WaitForMultipleObjects(2, events, FALSE, INFINITE) == WAIT_OBJECT_0 + 1)
            GetExitCodeProcess(proc.hProcess, &result);
    }
    TerminateJobObject(job, result);
    WaitForSingleObject(proc.hProcess, INFINITE);
    CloseHandle(proc.hThread);
    CloseHandle(proc.hProcess);
done:
    if (job) CloseHandle(job);
    if (parent) CloseHandle(parent);
    return (int)result;
}
