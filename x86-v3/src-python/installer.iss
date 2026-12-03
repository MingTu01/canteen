; =============================================================================
; 企业智慧食堂终端 - Inno Setup 安装包脚本
; =============================================================================
; 用途:将 PyInstaller 产物(dist/canteen-terminal/)打包为正式的 EXE 安装包
;
; 安装包功能:
;   1. 安装终端程序到 C:\Program Files\CanteenTerminal\
;   2. 自动安装 CH375 读卡器驱动(调用 pnputil)
;   3. 创建开始菜单快捷方式 + 桌面快捷方式
;   4. 设置开机自启(可选)
;   5. 提供完整的卸载程序(卸载时还原驱动)
;
; 打包前置条件:
;   1. 已安装 Inno Setup 6+(https://jrsoftware.org/isdl.php)
;   2. 已运行 PyInstaller 生成 dist/canteen-terminal/ 目录
;   3. 已将 CH375 驱动文件放入 src-python/drivers/ 目录
;
; 打包命令(Inno Setup 安装目录下有 ISCC.exe):
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
;
; 产物:
;   output/CanteenTerminal-Setup-<版本号>.exe  (正式安装包)
; =============================================================================
#define MyAppName "企业智慧食堂终端"
#define MyAppNameEn "CanteenTerminal"
; 版本号默认值;build_installer.py 会从 VERSIONS.json 读取并通过 /DMyAppVersion 覆盖
; V2 低配优化版:独立版本号 2.0.0(大于主线 1.0.x,避免在线更新覆盖回旧版)
#ifndef MyAppVersion
  #define MyAppVersion "2.0.1"
#endif
#define MyAppPublisher "Enterprise Canteen System"
#define MyAppExeName "canteen-terminal.exe"

[Setup]
; 应用基本信息
AppId={{B7C3E8A1-2026-4F8D-9085-21XYZCYANTEN}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://canteen.908521.xyz
AppSupportURL=https://canteen.908521.xyz
AppUpdatesURL=https://canteen.908521.xyz

; 安装目录(32 位系统装到 Program Files,64 位装到 Program Files)
; {autopf} 会自动根据系统位数选择 Program Files 或 Program Files (x86)
DefaultDirName={autopf}\{#MyAppNameEn}
DefaultGroupName={#MyAppName}

; 输出配置
OutputDir=output
OutputBaseFilename=CanteenTerminal-Setup-{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes

; 兼容 Win7 SP1 / Win8 / Win10 / Win11 的 32 位和 64 位系统
; 不限制 ArchitecturesAllowed,允许在 x86 和 x64 系统上安装
; 64 位系统上以 64 位模式安装(可获得更好的性能),32 位系统自动降级为 32 位模式
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x86compatible x64compatible

; 安装包外观
SetupIconFile=terminal_icon.ico
WizardSmallImageFile=wizard-small.bmp
WizardImageFile=wizard-large.bmp
UninstallDisplayIcon={app}\terminal_icon.ico
UninstallDisplayName={#MyAppName}

; 权限要求(需要管理员权限安装驱动)
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog

; 安装向导语言
ShowLanguageDialog=no
LanguageDetectionMethod=none

; 禁用"安装完成后运行"(读卡器程序需要单实例,避免冲突)
DisableReadyPage=no
DisableProgramGroupPage=no

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "附加选项:"; Flags: checkedonce
Name: "startup"; Description: "开机自动启动"; GroupDescription: "附加选项:"; Flags: unchecked

[InstallDelete]
; web/ 是纯前端构建产物,不含任何用户数据。每次安装/升级前先清空,杜绝 Vite
; hash 换代产生的旧 chunk 累积 —— 实测某现场安装目录的 web/assets 里累积了
; 20 代 OrderSelect-*.js、19 代 DateSidebar-*.js、186 个 MiSans 字体(woff2),
; 共约 700 个当前版本不再引用的文件(约 12MB),而且每次启动都会被扫入。
; 根因:[Files] 用 ignoreversion 只覆盖**同名**文件,旧 hash 的 chunk 原样留存;
;       而 [UninstallDelete] 也没覆盖 {app}\web。于是每升级一次就多累一代。
; ⚠️ 只删 {app}\web(前端产物),绝不触碰 {app}\data(用户配置与设备绑定信息)。
Type: filesandordirs; Name: "{app}\web\assets"
Type: files;           Name: "{app}\web\index.html"

[Files]
; 主程序目录(PyInstaller onedir 产物,递归打包)
; 包含 canteen-terminal.exe(主程序)与 watchdog.exe(守护进程,由 canteen-terminal.spec 一并构建)
Source: "dist\canteen-terminal\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

; 图标文件(打包到安装目录,供快捷方式和卸载程序使用)
Source: "terminal_icon.ico"; DestDir: "{app}"; Flags: ignoreversion

; CH375 驱动清理脚本(卸载时勾选"移除驱动"才执行)
; 保留在安装目录直至卸载结束,不能加 deleteafterinstall,否则卸载时脚本已不存在
Source: "remove_ch375_driver.cmd"; DestDir: "{app}"; Flags: ignoreversion

; VC++ 2015-2022 x86 运行库(内含 Universal CRT)
; Win7 没有内置 UCRT(api-ms-win-crt-*.dll),python38.dll/Qt5 全家都依赖它,
; 缺失时终端报"丢失 api-ms-win-xxx.dll"+"python38.dll LoadLibrary 失败"。
; 安装时静默执行(已装过则秒过);放 {tmp} 安装完自动清理。
Source: "redist\vc_redist.x86.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

; CH375 驱动文件(只打包 INF/SYS/CAT/DLL,排除易被安全软件误报的第三方 EXE)
; 驱动安装由系统自带 pnputil 完成,不依赖第三方安装程序
; 注意:不加 Check: DriverFilesExist,因为该函数检查目标路径,首次安装时文件未复制会返回 false
Source: "drivers\*"; DestDir: "{app}\drivers"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "SETUP.EXE,DRVSETUP64.exe"

[Icons]
; 开始菜单快捷方式(使用食堂主题图标)
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\terminal_icon.ico"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"; IconFilename: "{app}\terminal_icon.ico"

; 桌面快捷方式(可选,使用食堂主题图标)
Name: "{commondesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\terminal_icon.ico"; Tasks: desktopicon

; 开机自启(可选,注册到"开始菜单-启动"目录)
; 自启目标为 watchdog.exe(守护进程)而非终端主程序:
;   watchdog 启动后自动拉起 canteen-terminal.exe 并持续监控,崩溃时自动重启,
;   实现 7×24 不间断运行。若改为"直接自启主程序 + 同时自启 watchdog",开机时
;   双方都会尝试启动主程序,触发单实例 Mutex 冲突并弹出"已在运行"提示框。
;   桌面/开始菜单快捷方式仍指向主程序,供手动启动/调试使用。
Name: "{commonstartup}\{#MyAppName}"; Filename: "{app}\watchdog.exe"; IconFilename: "{app}\terminal_icon.ico"; Tasks: startup

[Run]
; 安装 VC++ x86 运行库(含 Universal CRT,Win7 必需,必须最先执行)
; /quiet 静默安装,/norestart 不重启;已装过或 Win10/11 自带则秒过。
; 退出码 3010(成功但需重启)为正常情况,Inno 不检查 [Run] 退出码。
Filename: "{tmp}\vc_redist.x86.exe"; Parameters: "/install /quiet /norestart"; \
    StatusMsg: "正在安装 VC++ 运行库(Windows 7 必需)..."; \
    Flags: runhidden waituntilterminated

; 安装 CH375 读卡器驱动 - 只使用系统自带 pnputil(不会触发安全软件拦截)
; 兼容 Win7/8/8.1(旧语法 -a)和 Win10/11(新语法 /add-driver /install)
; 先尝试新语法,失败则回退到旧语法,确保各版本 Windows 均可安装
Filename: "{cmd}"; Parameters: "/c pnputil /add-driver ""{app}\drivers\CH375WDM.INF"" /install 2>nul || pnputil -a ""{app}\drivers\CH375WDM.INF"""; \
    StatusMsg: "正在安装 CH375 读卡器驱动..."; \
    Flags: runhidden waituntilterminated; \
    Check: DriverFilesExist

; 注:CH375 驱动的移除不再通过 [UninstallRun] 执行,而是在卸载向导的
; 自定义页面(见 [Code])中由用户勾选后,于 usUninstall 阶段调用 remove_ch375_driver.cmd。
; 这样能保证"默认不勾选 + 充分提示"。

; 安装完成后启动终端(先拉起 watchdog,由它拉起主程序)。
;
; ★ 这条是"在线升级自动打开"的关键:
;   自启项({commonstartup} 快捷方式)只在**用户登录时**生效,而静默升级不会伴随
;   登录;Setup 的 InitializeSetup 又会 taskkill 掉 watchdog 与主程序。
;   缺了这一步,升级装完终端就一直黑屏,必须人工重启或重新登录 —— 现场表现就是
;   "点了升级之后机器再也没起来"。
;
; 图形化安装:显示在完成页(勾选项);
; 静默安装(在线升级):postinstall + skipifsilent 会被整体跳过,
;   由 [Code] 的 CurStepChanged(ssPostInstall) 用 ExecAsOriginalUser 兜底。
;
; ★ 必须带 `--resume`:
;   在线升级前终端会写 exit.flag(让 watchdog 别把它拉回来抢文件),而安装程序的
;   InitializeSetup 又抢先 taskkill 了 watchdog ⇒ **没人删这个标记**。若不带
;   --resume,新拉起的 watchdog 第一次巡检就命中"正常退出标记"并自杀退出,
;   终端永远不回来(2026-09-26 真机两次升级均如此,watchdog.log 有原样记录)。
;   --resume 让 watchdog 自己先清标记再接管。
Filename: "{app}\watchdog.exe"; Parameters: "--resume"; Description: "立即启动终端"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 清理安装目录残留(旧版可能在安装目录下留有 data/config.json,或运行时写入的 qt.conf)
; 注:PyInstaller 6.x 布局在 _internal\ 下,5.x(Python 3.7/Win7 兼容)平铺于 {app}\PyQt5\
Type: filesandordirs; Name: "{app}\data"
Type: filesandordirs; Name: "{app}\config.json"
Type: filesandordirs; Name: "{app}\qt.conf"
Type: filesandordirs; Name: "{app}\PyQt5\Qt5\bin\qt.conf"
Type: filesandordirs; Name: "{app}\_internal\PyQt5\Qt5\bin\qt.conf"
; 清理驱动移除脚本(卸载完成后不再需要)
Type: files; Name: "{app}\remove_ch375_driver.cmd"
; 前端构建产物目录(纯静态资源,不含用户数据;与 [InstallDelete] 呼应)
Type: filesandordirs; Name: "{app}\web"

[Code]
// =============================================================================
// 全局变量:卸载时是否移除驱动(由 InitializeUninstall 中的 MsgBox 询问)
// =============================================================================
var
    RemoveDriverOnUninstall: Boolean;

// =============================================================================
// 自定义函数:检测 drivers 目录是否有驱动 INF 文件
// =============================================================================
function DriverFilesExist(): Boolean;
var
    InfPath: String;
begin
    InfPath := ExpandConstant('{app}\drivers\CH375WDM.INF');
    Result := FileExists(InfPath);
end;

// 安装初始化:关闭正在运行的终端进程(覆盖安装时文件被占用会失败)
// 同时备份用户配置(升级安装时旧版卸载程序会清理配置,需先备份安装后再恢复)
var
    ConfigBackupPath: String;

// 备份当前安装用户的 CanteenTerminal 用户数据到系统临时目录。
//
// 只备份"丢了就要重新绑定/重新配置"的**扁平小文件**,不做整目录递归复制,
// 也不遍历 C:\Users\* 全目录树(遍历到 junction/符号链接目录会在 InitializeSetup
// 阶段触发 Inno 的"Runtime Error")。
//
// ★ 2026-09-26 实测(工具:同目录下用 Inno 6.7.3 做的同 AppId 覆盖安装实验):
//   **新版 Setup 静默覆盖安装时,并不会自动运行旧版卸载程序** ——
//   实测旧版 uninstall 的 CurUninstallStepChanged 一次都没触发,
//   %APPDATA%\CanteenTerminal 与 %LOCALAPPDATA%\CanteenTerminal 原样保留。
//   因此"升级会导致终端掉绑定"的说法不成立(绑定信息在 localStorage,
//   属于 %LOCALAPPDATA%\CanteenTerminal\data,不会被升级碰到)。
//
//   这套备份/恢复仍然保留,作为**兜底**:一旦现场出现
//   "旧版以非管理员模式安装、新版以管理员模式安装"之类的安装模式不一致,
//   Inno 会先移除旧版安装,那时这些文件就真的会被清掉。
//   代价只有几十毫秒,而丢失 token.bin 的代价是现场停机重新绑定。
//
// 备份内容:
//   config.json — 服务器地址等核心配置
//   token.bin   — DPAPI 加密的终端绑定凭据(丢了必须重新绑定!)
procedure BackupUserConfig();
var
    SrcDir, SrcFile, DestFile: String;
begin
    // 用 GetTempDir()(系统临时目录)而非 {tmp} 常量:{tmp} 在 InitializeSetup 阶段
    // 可能尚未就绪,ExpandConstant 会抛运行时错误(Runtime Error at 32:54)。
    ConfigBackupPath := GetTempDir() + '\CanteenTerminalConfigBackup';
    ForceDirectories(ConfigBackupPath);
    SrcDir := ExpandConstant('{userappdata}\CanteenTerminal');

    SrcFile := SrcDir + '\config.json';
    if FileExists(SrcFile) then
    begin
        DestFile := ConfigBackupPath + '\config.json';
        try
            FileCopy(SrcFile, DestFile, True);
        except
            // 备份失败不阻断安装:仅打印并继续,避免此处抛运行时错误
            Log('BackupUserConfig: 备份 config.json 失败');
        end;
    end;

    SrcFile := SrcDir + '\token.bin';
    if FileExists(SrcFile) then
    begin
        DestFile := ConfigBackupPath + '\token.bin';
        try
            FileCopy(SrcFile, DestFile, True);
        except
            Log('BackupUserConfig: 备份 token.bin 失败');
        end;
    end;
end;

// 恢复之前备份的用户数据(仅当目标文件不存在时恢复,避免覆盖新版写入的内容)
procedure RestoreUserConfig();
var
    SrcFile, DestFile, UserConfigDir: String;
begin
    if ConfigBackupPath = '' then
        Exit;
    UserConfigDir := ExpandConstant('{userappdata}\CanteenTerminal');
    try
        ForceDirectories(UserConfigDir);
        SrcFile := ConfigBackupPath + '\config.json';
        DestFile := UserConfigDir + '\config.json';
        if FileExists(SrcFile) and (not FileExists(DestFile)) then
            FileCopy(SrcFile, DestFile, True);
        SrcFile := ConfigBackupPath + '\token.bin';
        DestFile := UserConfigDir + '\token.bin';
        if FileExists(SrcFile) and (not FileExists(DestFile)) then
            FileCopy(SrcFile, DestFile, True);
    except
        Log('RestoreUserConfig: 恢复用户配置失败');
    end;
end;

function InitializeSetup(): Boolean;
var
    ResultCode: Integer;
begin
    // 先关闭守护进程,避免其在主进程被结束后自动重启主进程(导致文件占用)
    Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im watchdog.exe',
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // 再关闭正在运行的终端进程,避免其占用 config.json 导致备份失败
    Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im canteen-terminal.exe',
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(1000);
    // 升级安装时旧版卸载程序会清理用户配置,先备份以便安装后恢复
    BackupUserConfig();
    Result := True;
end;

// 安装完成后恢复备份的配置,并在静默安装(在线升级)时把终端重新拉起来。
procedure CurStepChanged(CurStep: TSetupStep);
var
    ResultCode: Integer;
    Started: Boolean;      // 是否成功拉起 watchdog(用于最终兜底判断)
begin
    if CurStep = ssPostInstall then
    begin
        RestoreUserConfig();
        if ConfigBackupPath <> '' then
            DelTree(ConfigBackupPath, True, True, True);

        // ★ 在线升级"自动打开"的兜底路径。
        //   静默安装(/VERYSILENT)不显示完成页,[Run] 段里带 postinstall +
        //   skipifsilent 的启动项会被整体跳过 —— 这里显式补一次,
        //   否则升级装完终端不回来(Setup 的 InitializeSetup 已经把 watchdog
        //   和主程序都 taskkill 掉了,自启项又只在登录时生效)。
        //
        //   用 ExecAsOriginalUser:以"启动 Setup 的那个用户"身份运行而不是
        //   提权后的管理员令牌 —— 读卡器/浏览器不该以管理员身份常驻。
        //   拿不到原用户令牌时(例如 Setup 本身就是管理员命令行起的)退化为当前用户。
        //
        // ★★ 参数必须是 `--resume`(2026-09-26 真机事故后的修正):
        //   升级前终端写过 exit.flag,而 watchdog 已被 taskkill、没机会自删标记。
        //   裸启动 watchdog 会让它第一次巡检就自杀退出(日志原样:
        //   "检测到正常退出标记,watchdog 退出"),终端永远不回来。
        //   --resume 令 watchdog 先清掉遗留标记再接管。
        if WizardSilent() then
        begin
            Started := False;
            if ExecAsOriginalUser(ExpandConstant('{app}\watchdog.exe'), '--resume',
                                  ExpandConstant('{app}'), SW_HIDE, False, ResultCode) then
                Started := True
            else
            begin
                Log('ExecAsOriginalUser(watchdog --resume) 失败,改用当前用户启动');
                if Exec(ExpandConstant('{app}\watchdog.exe'), '--resume',
                        ExpandConstant('{app}'), SW_HIDE, False, ResultCode) then
                    Started := True;
            end;

            // 最终兜底:watchdog 起不来(被安全软件拦、文件被占用等)时直接拉起主程序,
            // 至少让终端回到用户面前 —— 没有守护总比黑屏好。
            if not Started then
            begin
                Log('watchdog 启动失败,直接启动主程序 canteen-terminal.exe');
                ExecAsOriginalUser(ExpandConstant('{app}\canteen-terminal.exe'), '',
                                   ExpandConstant('{app}'), SW_SHOWNORMAL, False, ResultCode);
            end;
        end;
    end;
end;

// =============================================================================
// 卸载初始化:先关闭正在运行的终端进程,询问是否移除驱动
// =============================================================================
// 关键:如果终端还在运行,目录里的 PyQt5 DLL / QtWebEngineProcess.exe
// 会被进程占用,Inno Setup 无法删除这些文件,导致整个安装目录残留。
// 必须在卸载文件之前(taskkill)关闭进程,并等待文件句柄释放。
//
// 注意:Inno Setup 不允许在卸载阶段调用 CreateCustomPage(会报
// "Cannot call CreateCustomPage function during Uninstall" 运行时错误)。
// 改用 MsgBox 询问用户是否移除 CH375 驱动。
function InitializeUninstall(): Boolean;
var
    ResultCode: Integer;
    Msg: String;
begin
    // 先关闭守护进程,避免其在主进程被结束后自动重启主进程(导致卸载文件被占用)
    Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im watchdog.exe',
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // 再强制结束终端进程(不存在时 taskkill 返回非零,忽略即可)
    Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im canteen-terminal.exe',
         '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // 等待 Windows 释放文件句柄(DLL 卸载有延迟)
    Sleep(1500);

    // 询问是否移除 CH375 驱动(默认不勾选 = 默认保留)
    RemoveDriverOnUninstall := False;
    Msg := '是否同时移除 CH375 读卡器驱动?'#13#10#13#10 +
           '强烈建议保留此驱动,除非您确定不再需要该读卡器设备。'#13#10#13#10 +
           '【风险提示】'#13#10 +
           '  · 移除驱动后,本终端及其他依赖 CH375 驱动的读卡设备将无法刷卡!'#13#10 +
           '  · 若其他软件或设备仍在使用该驱动,其读卡功能会立即失效。'#13#10 +
           '  · 如需恢复,需重新安装本终端或手动重新安装驱动。'#13#10#13#10 +
           '点击"是"移除驱动,点击"否"保留驱动(推荐)。';
    // 用 SuppressibleMsgBox 而不是 MsgBox:
    //   /SUPPRESSMSGBOXES 对 MsgBox **无效**,只对 SuppressibleMsgBox 生效。
    //   脚本化/静默卸载(/VERYSILENT)时,普通 MsgBox 会一直挂在屏幕上等人点,
    //   整个卸载流程永久卡死。默认应答取 IDNO = 保留驱动(安全侧)。
    if SuppressibleMsgBox(Msg, mbConfirmation, MB_YESNO, IDNO) = IDYES then
    begin
        // 二次确认(移除驱动是不可逆操作)
        if SuppressibleMsgBox('确定要移除 CH375 驱动吗?此操作不可撤销!',
                              mbConfirmation, MB_YESNO, IDNO) = IDYES then
            RemoveDriverOnUninstall := True;
    end;

    Result := True;
end;

// =============================================================================
// 卸载向导:不再需要 NextButtonClick(自定义页面已移除,改用 InitializeUninstall
// 中的 MsgBox 询问驱动移除)
// =============================================================================

// =============================================================================
// 卸载时清理所有用户数据(配置、缓存、QtWebEngine 持久化数据)
// =============================================================================
// 数据存放位置(见 config.py / main.py):
//   %APPDATA%\CanteenTerminal\config.json          — 配置文件(server_url 等)
//   %LOCALAPPDATA%\CanteenTerminal\                — QtWebEngine 持久化数据 +
//     terminal.log 日志文件
//     (data/LocalStorage/IndexedDB/Cookies/Network State/GPUCache 等)
//
// 问题:旧版本卸载只清理"执行卸载的当前用户"的数据。若终端被多个 Windows
// 用户使用过,其他用户目录下的 config.json 与 %LOCALAPPDATA%\CanteenTerminal
// 缓存会一直残留在磁盘上,所谓"卸载清不干净"。
// 解决:遍历 C:\Users\* 下所有用户配置目录,逐一清理,确保彻底。
// =============================================================================

// 清理单个用户目录下的 CanteenTerminal 数据(配置 AppData + 缓存 LocalAppData)
procedure CleanUserCanteenData(const UserProfileDir: String);
var
    AppDataDir: String;
    LocalAppDataDir: String;
begin
    AppDataDir := UserProfileDir + '\AppData\Roaming\CanteenTerminal';
    LocalAppDataDir := UserProfileDir + '\AppData\Local\CanteenTerminal';
    if DirExists(AppDataDir) then
        DelTree(AppDataDir, True, True, True);
    if DirExists(LocalAppDataDir) then
        DelTree(LocalAppDataDir, True, True, True);
end;

// 清理所有用户配置目录下的残留数据(含当前用户)
procedure CleanAllUsersData();
var
    ProfilesDir, UserProfileDir: String;
    FindRec: TFindRec;
begin
    ProfilesDir := ExpandConstant('{sd}\Users');
    if not DirExists(ProfilesDir) then
        Exit;

    if FindFirst(ProfilesDir + '\*', FindRec) then
    begin
        try
            repeat
                if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
                begin
                    if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
                    begin
                        UserProfileDir := ProfilesDir + '\' + FindRec.Name;
                        CleanUserCanteenData(UserProfileDir);
                    end;
                end;
            until not FindNext(FindRec);
        finally
            FindClose(FindRec);
        end;
    end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
    ResultCode: Integer;
begin
    // usUninstall:卸载文件之前触发,此时 {app}\remove_ch375_driver.cmd 仍存在
    if CurUninstallStep = usUninstall then
    begin
        // 用户在 InitializeUninstall 中确认移除驱动
        if RemoveDriverOnUninstall then
        begin
            // 显示脚本窗口,让用户看到驱动清理过程(充足提示)
            Exec(ExpandConstant('{app}\remove_ch375_driver.cmd'), '',
                 '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
        end;
    end
    else if CurUninstallStep = usPostUninstall then
    begin
        // 清理系统上所有用户目录下的残留数据(含当前用户,真正彻底)
        // 注:卸载阶段 {userlocalappdata} 常量不可用(Inno Setup 限制),
        // CleanAllUsersData 已遍历 C:\Users\* 所有用户(含当前用户),无需单独清理当前用户
        CleanAllUsersData();
    end;
end;
