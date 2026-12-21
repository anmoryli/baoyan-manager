; 保研全流程管理 —— 单文件启动器（NSIS）。
;
; 双击后：首次运行把程序解包到 %LOCALAPPDATA%\保研全流程管理\app-<版本>（显示进度），然后启动；
; 再次双击时发现已解包就直接启动。数据保存在 %APPDATA%\保研全流程管理，与 EXE 的位置无关，
; 升级或移动 EXE 后仍然可以访问。
;
; 只使用 NSIS 内置指令（不依赖插件），尽量减少在未知 Windows 环境里出问题的可能。
; 由 build/package_win.sh 在 Linux 容器里用 makensis 编译。

Unicode true
!define APPNAME "保研全流程管理"
!define APPVERSION "1.0.0"
!ifndef PAYLOAD
  !define PAYLOAD "/work/win-unpacked"
!endif
!ifndef OUTFILE
  !define OUTFILE "/work/dist/byq-setup.exe"
!endif
!define ROOTDIR "$LOCALAPPDATA\保研全流程管理"

Name "${APPNAME} ${APPVERSION}"
OutFile "${OUTFILE}"
!ifdef UIROOT
  Icon "..\..\electron\build\icon.ico"
!else
  Icon "/work/icons/icon.ico"
!endif
RequestExecutionLevel user
SetCompressor zlib
ShowInstDetails nevershow
AutoCloseWindow true
BrandingText " "

!include "MUI2.nsh"
!include "FileFunc.nsh"
!define MUI_ABORTWARNING
!define MUI_TEXT_INSTALLING "正在解包程序文件，请稍候…"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
!ifdef UIROOT
  ; 同版本的界面更新单独解包，保留原有安装。
  StrCpy $INSTDIR "${ROOTDIR}\desktop-${UIHASH}"
  ; 优先复用本机缓存，系统盘放不下时改在程序旁解包。
  ${IfNot} ${FileExists} "$INSTDIR\.ok"
    ${GetRoot} "$LOCALAPPDATA" $0
    ${DriveSpace} "$0" "/D=F /S=M" $1
    ${If} $1 < 1250
      StrCpy $INSTDIR "$EXEDIR\.baoyan-${UIHASH}"
    ${EndIf}
  ${EndIf}
!else
  StrCpy $INSTDIR "${ROOTDIR}\app-${APPVERSION}"
!endif
  IfFileExists "$INSTDIR\.ok" 0 extract
    ; 已经解包过：直接启动
    Exec '"$INSTDIR\baoyan-app.exe"'
    Quit
  extract:
FunctionEnd

Section
  SetOutPath "$INSTDIR"
!ifdef UIROOT
!ifdef SHELLFILE
  File /r /x static /x ai_api.json /x __pycache__ /x app.asar "${PAYLOAD}\*"
  SetOutPath "$INSTDIR\resources"
  File /oname=app.asar "${SHELLFILE}"
!else
  File /r /x static /x ai_api.json /x __pycache__ "${PAYLOAD}\*"
!endif
  SetOutPath "$INSTDIR\resources\static"
  File /r "${UIROOT}\*"
  ; 随包只交付代码和手册，密钥由运行机器或服务端管理。
  SetOutPath "$INSTDIR\resources\backend\app\byq\services"
  File "..\..\backend\byq\services\notice_feed.py"
  File "..\..\backend\byq\services\growth.py"
  File "..\..\backend\byq\services\backup.py"
  File "..\..\backend\byq\services\assistant_runtime.py"
  File "..\..\backend\byq\services\assistant_workflow.py"
  File "..\..\backend\byq\services\assistant_bundle.py"
  File "..\..\backend\byq\services\official_lookup.py"
  File "..\..\backend\byq\services\profile_extract.py"
  File "..\..\backend\byq\services\assistant_context.py"
  File "..\..\backend\byq\services\assistant_writer.py"
  File "..\..\backend\byq\services\memory_index.py"
  File "..\..\backend\byq\services\assistant_stream.py"
  File "..\..\backend\byq\services\assistant_tools.py"
  File "..\..\backend\byq\services\model_profiles.py"
  File "..\..\backend\byq\services\memory.py"
  File "..\..\backend\byq\services\mcp_client.py"
  File "..\..\backend\byq\services\growth_import.py"
  File "..\..\backend\byq\services\growth_advisor.py"
  File "..\..\backend\byq\services\study.py"
  File "..\..\backend\byq\services\transcript.py"
  File "..\..\backend\byq\services\transcript_headers.py"
  File "..\..\backend\byq\services\transcript_layouts.py"
  File "..\..\backend\byq\services\transcript_audit.py"
  File "..\..\backend\byq\services\national.py"
  File "..\..\backend\byq\services\desktop_catalog.py"
  File "..\..\backend\byq\services\recommended.py"
  File "..\..\backend\byq\services\desktop_notices.py"
  File "..\..\backend\byq\services\sync.py"
  File "..\..\backend\byq\services\devices.py"
  File "..\..\backend\byq\services\device_identity.py"
  File "..\..\backend\byq\services\reminders.py"
  File "..\..\backend\byq\services\agent.py"
  File "..\..\backend\byq\services\positioning.py"
  File "..\..\backend\byq\services\conditions.py"
  File "..\..\backend\byq\services\llm.py"
  File "..\..\backend\byq\services\model_transport.py"
  File "..\..\backend\byq\services\notices.py"
  File "..\..\backend\byq\services\scraper.py"
  SetOutPath "$INSTDIR\resources\backend\app\byq\data"
  File "..\..\backend\byq\data\sources.json"
  File "..\..\backend\byq\data\double_first.json"
  File "..\..\backend\byq\data\universities.json"
  ; 正式发布把服务端公钥封进安装包，联调包可由管理员另行安装。
!if /FileExists "..\..\backend\byq\data\device-server.pem"
  File "..\..\backend\byq\data\device-server.pem"
!endif
  SetOutPath "$INSTDIR\resources\backend\app\byq\api"
  File "..\..\backend\byq\api\privacy_api.py"
  File "..\..\backend\byq\api\growth_api.py"
  File "..\..\backend\byq\api\assistant_api.py"
  File "..\..\backend\byq\api\models_api.py"
  File "..\..\backend\byq\api\memory_api.py"
  File "..\..\backend\byq\api\mcp_api.py"
  File "..\..\backend\byq\api\import_api.py"
  File "..\..\backend\byq\api\projects_api.py"
  File "..\..\backend\byq\api\study_api.py"
  File "..\..\backend\byq\api\notices_api.py"
  File "..\..\backend\byq\api\ai_api.py"
  SetOutPath "$INSTDIR\resources\backend\app\byq"
  File "..\..\backend\byq\app.py"
  File "..\..\backend\byq\db.py"
  File "..\..\backend\byq\__main__.py"
  SetOutPath "$INSTDIR\resources\manual"
  File "..\..\resources\manual\manual.json"
  SetOutPath "$INSTDIR"
!else
  File /r "${PAYLOAD}/*"
!endif

  ; 解包标记（存在即表示可以跳过解包直接启动）
  FileOpen $0 "$INSTDIR\.ok" w
  FileWrite $0 "version=${APPVERSION}$\r$\n"
  FileClose $0

!ifndef UIROOT
  ; 清理旧版本的解包目录
  FindFirst $0 $1 "${ROOTDIR}\app-*"
  loop:
    StrCmp $1 "" done
    StrCmp $1 "app-${APPVERSION}" next
    ClearErrors
    RMDir /r "${ROOTDIR}\$1"
  next:
    FindNext $0 $1
    Goto loop
  done:
  FindClose $0
!endif

  Exec '"$INSTDIR\baoyan-app.exe"'
SectionEnd
