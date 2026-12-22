Target amd64-unicode
!include "FileFunc.nsh"
!include "LogicLib.nsh"
Name "Tatami Replay"
OutFile "${OUTPUT}"
Icon "${ICON_FILE}"
RequestExecutionLevel user
SilentInstall silent
AutoCloseWindow true
ShowInstDetails nevershow
SetCompressor zlib
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "Tatami Replay"
VIAddVersionKey /LANG=1033 "FileDescription" "Tatami Replay desktop launcher"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "2026 Tatami Replay contributors"
Var Params
Var Mutex
Section
 System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\TatamiReplay.Desktop") p .r0 ?e'
 Pop $1
 StrCpy $Mutex $0
 ${If} $1 = 183
   MessageBox MB_OK|MB_ICONINFORMATION "Tatami Replay is already running. Switch to its existing window."
   Quit
 ${EndIf}
 ${GetParameters} $Params
 SetOutPath "$EXEDIR\payload-${VERSION}"
 ClearErrors
 ExecWait '"$EXEDIR\payload-${VERSION}\runtime\pythonw.exe" -B "$EXEDIR\payload-${VERSION}\launch.pyw" $Params' $2
 ${If} ${Errors}
   MessageBox MB_OK|MB_ICONSTOP "Cannot start the bundled runtime. Extract the full portable ZIP or reinstall Tatami Replay."
   StrCpy $2 1
 ${EndIf}
 System::Call 'kernel32::CloseHandle(p $Mutex)'
 SetErrorLevel $2
SectionEnd
