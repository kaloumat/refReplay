Target amd64-unicode
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
Name "Tatami Replay ${VERSION}"
OutFile "${OUTPUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\TatamiReplay"
SetCompressor zlib
ShowInstDetails show
ShowUninstDetails show
BrandingText "Tatami Replay / Judo referee workstation"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "Tatami Replay"
VIAddVersionKey /LANG=1033 "FileDescription" "Tatami Replay Windows x64 setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "2026 Tatami Replay contributors"
!define MUI_ICON "${ICON_FILE}"
!define MUI_UNICON "${ICON_FILE}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\TatamiReplay.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${BUNDLE}/LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Function .onInit
 ${IfNot} ${RunningX64}
   MessageBox MB_OK|MB_ICONSTOP "This package requires 64-bit Windows on an x64-compatible PC."
   Abort
 ${EndIf}
 ${IfNot} ${AtLeastWin10}
   MessageBox MB_OK|MB_ICONSTOP "This package requires Windows 10 or Windows 11."
   Abort
 ${EndIf}
 System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\TatamiReplay.Desktop") p .r0'
 ${If} $0 != 0
   System::Call 'kernel32::CloseHandle(p r0)'
   MessageBox MB_OK|MB_ICONSTOP "Close Tatami Replay before installing or updating it."
   Abort
 ${EndIf}
FunctionEnd
Section "Tatami Replay (required)" App
 SectionIn RO
 SetShellVarContext current
 !include "${INSTALL_FILES}"
 WriteUninstaller "$INSTDIR\Uninstall.exe"
 CreateDirectory "$SMPROGRAMS\Tatami Replay"
 CreateShortcut "$SMPROGRAMS\Tatami Replay\Tatami Replay.lnk" "$INSTDIR\TatamiReplay.exe"
 CreateShortcut "$SMPROGRAMS\Tatami Replay\Runtime diagnostics.lnk" "$INSTDIR\Run diagnostics.cmd"
 CreateShortcut "$SMPROGRAMS\Tatami Replay\Uninstall.lnk" "$INSTDIR\Uninstall.exe"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "DisplayName" "Tatami Replay"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "DisplayVersion" "${VERSION}"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "Publisher" "Tatami Replay contributors"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "InstallLocation" "$INSTDIR"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "DisplayIcon" "$INSTDIR\TatamiReplay.exe"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
 WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "NoModify" 1
 WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay" "NoRepair" 1
SectionEnd
Section "Desktop shortcut" Desktop
 SetShellVarContext current
 CreateShortcut "$DESKTOP\Tatami Replay.lnk" "$INSTDIR\TatamiReplay.exe"
SectionEnd
Function un.onInit
 System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\TatamiReplay.Desktop") p .r0'
 ${If} $0 != 0
   System::Call 'kernel32::CloseHandle(p r0)'
   MessageBox MB_OK|MB_ICONSTOP "Close Tatami Replay before uninstalling it. Your recordings will be kept."
   Abort
 ${EndIf}
FunctionEnd
Section "Uninstall"
 SetShellVarContext current
 !include "${UNINSTALL_FILES}"
 Delete "$INSTDIR\Uninstall.exe"
 RMDir "$INSTDIR"
 Delete "$DESKTOP\Tatami Replay.lnk"
 Delete "$SMPROGRAMS\Tatami Replay\Tatami Replay.lnk"
 Delete "$SMPROGRAMS\Tatami Replay\Runtime diagnostics.lnk"
 Delete "$SMPROGRAMS\Tatami Replay\Uninstall.lnk"
 RMDir "$SMPROGRAMS\Tatami Replay"
 DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TatamiReplay"
SectionEnd
