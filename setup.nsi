Unicode true
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 32
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
Name "Dare"
OutFile "${WORK}\Release\Dare-Setup-x64.exe"
InstallDir "$PROGRAMFILES64\Dare"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DareModular"

!include "nsDialogs.nsh"
!include "FileFunc.nsh"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Установка Dare для Windows x64"
!define MUI_WELCOMEPAGE_TEXT "Выберите папку для установки Dare. Для установки Windows запросит права администратора.$\r$\n$\r$\nПеред обновлением закройте Dare через трей. Настройки и модули сохранятся.$\r$\n$\r$\nMihomo и Tor встроены в Dare. Tor, WARP и проверку YouTube можно настроить при первом запуске."
!insertmacro MUI_PAGE_WELCOME
Page custom FolderPage CheckFolder
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TEXT "Откройте Dare (Windows x64) из меню «Пуск». Настройки и обновления хранятся отдельно для каждого пользователя."
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Создать ярлык на рабочем столе"
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION desktopLink
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Function .onInit
  SetRegView 64
  SetShellVarContext all
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Требуется 64-разрядная Windows." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Var FolderInput
Var FolderName
Var FolderPreview
Function FolderPage
  !insertmacro MUI_HEADER_TEXT "Куда установить Dare?" "Выберите расположение и при желании измените имя папки."
  nsDialogs::Create 1018
  Pop $0
  ${GetParent} "$INSTDIR" $1
  ${GetFileName} "$INSTDIR" $2
  ${NSD_CreateLabel} 0 0 100% 11u "Расположение"
  Pop $0
  ${NSD_CreateText} 0 13u 74% 14u "$1"
  Pop $FolderInput
  ${NSD_CreateButton} 76% 12u 24% 16u "Обзор…"
  Pop $0
  ${NSD_OnClick} $0 BrowseFolder
  ${NSD_CreateLabel} 0 36u 100% 11u "Имя папки программы"
  Pop $0
  ${NSD_CreateText} 0 49u 100% 14u "$2"
  Pop $FolderName
  ${NSD_CreateLabel} 0 76u 100% 11u "Итоговый путь"
  Pop $0
  ${NSD_CreateLabel} 0 89u 100% 39u ""
  Pop $FolderPreview
  ${NSD_OnChange} $FolderInput RefreshPath
  ${NSD_OnChange} $FolderName RefreshPath
  Call ShowPath
  nsDialogs::Show
FunctionEnd

Function RefreshPath
  Pop $0
  Call ShowPath
FunctionEnd

Function ShowPath
  ${NSD_GetText} $FolderInput $1
  ${NSD_GetText} $FolderName $2
  StrCpy $3 $1 1 -1
  StrCmp $3 "\" 0 +2
  StrCpy $1 $1 -1
  StrCpy $3 "$1\$2"
  ${NSD_SetText} $FolderPreview "$3"
FunctionEnd

Function BrowseFolder
  Pop $0
  ${NSD_GetText} $FolderInput $1
  nsDialogs::SelectFolderDialog "Где создать папку Dare?" "$1"
  Pop $0
  StrCmp $0 error done
  ${NSD_SetText} $FolderInput "$0"
  done:
FunctionEnd

Function CheckFolder
  Call ShowPath
  StrCmp $1 "" reject
  StrCmp $2 "" reject
  StrCpy $4 $2 1 -1
  StrCmp $4 "." reject
  StrCmp $4 " " reject
  StrCpy $4 0
  StrCpy $6 ""
  basename:
    StrCpy $5 $2 1 $4
    StrCmp $5 "" reserved
    StrCmp $5 "." reserved
    StrCpy $6 "$6$5"
    IntOp $4 $4 + 1
    Goto basename
  reserved:
    StrCmp $6 "CON" reject
    StrCmp $6 "PRN" reject
    StrCmp $6 "AUX" reject
    StrCmp $6 "NUL" reject
    StrCmp $6 "COM1" reject
    StrCmp $6 "COM2" reject
    StrCmp $6 "COM3" reject
    StrCmp $6 "COM4" reject
    StrCmp $6 "COM5" reject
    StrCmp $6 "COM6" reject
    StrCmp $6 "COM7" reject
    StrCmp $6 "COM8" reject
    StrCmp $6 "COM9" reject
    StrCmp $6 "LPT1" reject
    StrCmp $6 "LPT2" reject
    StrCmp $6 "LPT3" reject
    StrCmp $6 "LPT4" reject
    StrCmp $6 "LPT5" reject
    StrCmp $6 "LPT6" reject
    StrCmp $6 "LPT7" reject
    StrCmp $6 "LPT8" reject
    StrCmp $6 "LPT9" reject
  StrCpy $4 0
  nextchar:
    StrCpy $5 $2 1 $4
    StrCmp $5 "" ok
    StrCmp $5 "\" reject
    StrCmp $5 "/" reject
    StrCmp $5 ":" reject
    StrCmp $5 "*" reject
    StrCmp $5 "?" reject
    StrCmp $5 "<" reject
    StrCmp $5 ">" reject
    StrCmp $5 "|" reject
    StrCmp $5 '$\"' reject
    IntOp $4 $4 + 1
    Goto nextchar
  ok:
  StrLen $4 $3
  IntCmp $4 150 +1 +1 reject
  System::Call 'kernel32::GetFullPathNameW(w r3, i 1024, w .r4, p 0) i .r5'
  StrCmp $5 0 reject
  StrCmp $4 $3 0 reject
  StrCpy $INSTDIR $3
  Call ValidateFolder
  Return
  reject:
  MessageBox MB_ICONEXCLAMATION "Укажите полный путь длиной до 150 символов и допустимое имя папки."
  Abort
FunctionEnd

Function ValidateFolder
  ; Do not install elevated binaries over a user-controlled portable tree.
  StrCpy $0 $INSTDIR 2 1
  StrCmp $0 ":\" 0 reject
  StrLen $0 $INSTDIR
  IntCmp $0 3 reject reject +1
  IfFileExists "$INSTDIR\portable.flag" reject 0
  IfFileExists "$INSTDIR\Uninstall.exe" 0 newfolder
  IfFileExists "$INSTDIR\machine.flag" 0 reject
  ReadRegStr $0 HKLM "${KEY}" "DisplayIcon"
  StrCmp $0 "$INSTDIR\Dare.exe" good reject
  newfolder:
  ClearErrors
  FindFirst $1 $2 "$INSTDIR\*"
  IfErrors good
  checknext:
    StrCmp $2 "" empty
    StrCmp $2 "." advance
    StrCmp $2 ".." advance
    FindClose $1
    Goto reject
  advance:
    FindNext $1 $2
    IfErrors empty checknext
  empty:
    FindClose $1
    ClearErrors
    Goto good
  reject:
    MessageBox MB_ICONEXCLAMATION "Выберите пустую папку или папку установленной версии Dare." /SD IDOK
    Abort
  good:
FunctionEnd

!include "Win\COM.nsh"
; Only remove shortcuts whose Shell Link target belongs to this installation.
!macro RemoveOwnedLink link
  ${If} ${FileExists} "${link}"
    !insertmacro ComHlpr_CreateInProcInstance ${CLSID_ShellLink} ${IID_IShellLink} r0 ""
    ${If} $0 P<> 0
      ${IUnknown::QueryInterface} $0 '("${IID_IPersistFile}",.r1)'
      ${If} $1 P<> 0
        ${IPersistFile::Load} $1 '("${link}",0).r2'
        ${If} $2 = 0
          ${IShellLink::GetPath} $0 '(.r3,1024,0,0).r2'
          ${If} $2 = 0
          ${AndIf} $3 == "$INSTDIR\Dare.exe"
            Delete "${link}"
          ${EndIf}
        ${EndIf}
        ${IUnknown::Release} $1 ""
      ${EndIf}
      ${IUnknown::Release} $0 ""
    ${EndIf}
  ${EndIf}
!macroend

Function desktopLink
  !insertmacro RemoveOwnedLink "$DESKTOP\Dare.lnk"
  IfFileExists "$DESKTOP\Dare.lnk" 0 +2
  Return
  CreateShortcut "$DESKTOP\Dare.lnk" "$INSTDIR\Dare.exe"
FunctionEnd

!macro checkClosed
  IfFileExists "$INSTDIR\runtime\bin\python314.dll" 0 closed
  ClearErrors
  FileOpen $0 "$INSTDIR\runtime\bin\python314.dll" a
  IfErrors busy
  FileClose $0
  Goto closed
  busy:
    MessageBox MB_ICONSTOP "Закройте Dare через трей и повторите операцию." /SD IDOK
    Abort
  closed:
!macroend

Section
  Call ValidateFolder
  !insertmacro checkClosed
  SetOutPath "$INSTDIR"
  File /r "${WORK}\Dare\*"
  WriteRegStr HKLM "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${KEY}" "Packages" "$EXEDIR\Modules"
  FileOpen $0 "$INSTDIR\machine.flag" w
  FileClose $0
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  !insertmacro RemoveOwnedLink "$SMPROGRAMS\Dare Modular.lnk"
  !insertmacro RemoveOwnedLink "$SMPROGRAMS\Dare (Windows x64).lnk"
  IfFileExists "$SMPROGRAMS\Dare (Windows x64).lnk" +2 0
  CreateShortcut "$SMPROGRAMS\Dare (Windows x64).lnk" "$INSTDIR\Dare.exe"
  WriteRegStr HKLM "${KEY}" "DisplayName" "Dare"
  WriteRegStr HKLM "${KEY}" "DisplayVersion" "0.7.0-beta.10"
  WriteRegStr HKLM "${KEY}" "DisplayIcon" "$INSTDIR\Dare.exe"
  WriteRegStr HKLM "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKLM "${KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetRegView 64
  SetShellVarContext all
  !insertmacro checkClosed
  ReadRegStr $9 HKLM "${KEY}" "InstallLocation"
  StrCmp $9 "$INSTDIR" 0 filesOnly
  !insertmacro RemoveOwnedLink "$DESKTOP\Dare.lnk"
  !insertmacro RemoveOwnedLink "$SMPROGRAMS\Dare (Windows x64).lnk"
  DeleteRegKey HKLM "${KEY}"
  filesOnly:
  Delete "$INSTDIR\machine.flag"
  !include "${WORK}\remove.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
