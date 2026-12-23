#requires -Version 5.1
<#
.SYNOPSIS
    章法 · 叙事要素审校台 —— 一键构建脚本（构建前端 web/dist + 打包 Windows 单文件 exe）。

.DESCRIPTION
    1. 用 Node + pnpm 安装前端依赖并构建 web/dist；
    2. 用 PyInstaller 打包两套负载：
       - release\章法-pyinstaller.exe —— PyInstaller --onefile 原件（契约要求的单文件 exe）；
       - release\章法.exe —— 单文件自解压启动器（C# SFX，内嵌 --onedir 负载 zhangfa_core）。
         原因：PyInstaller onefile 的引导程序在 %TEMP% 里建 _MEI 目录时使用“仅当前用户”的
         显式 DACL（不继承父目录 ACE），在受限沙箱里不可写 → Failed to extract
         VCRUNTIME140.dll: Permission denied。SFX 改用 .NET ZipFile 解压到普通可写临时目录
         （%TEMP%\ZhangfaRuntime\v<ver>）再拉起 zhangfa_core.exe，沙箱内外都能直接运行。
    3. 加 -SmokeTest 时，打包后用 release\章法.exe --no-window 起真实 HTTP 做一次冒烟
       （health / bootstrap / 静态首页 / 真实引擎 check / 导出 / 端口释放）。

    依赖：Node 22+、pnpm、Python 3.12 + PyInstaller（python -m PyInstaller）。
    默认优先使用 DSH 运行时自带的 Node/pnpm（无需改 PATH），也会在 PATH 里查找 node/pnpm。
    可用环境变量覆盖：ZHANGFA_NODE、ZHANGFA_PNPM_CJS、ZHANGFA_PYTHON，
    或参数 -Python <python.exe>。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1 -SkipFrontend -SkipInstall -SmokeTest
#>
[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [switch]$SkipFrontend,
    [switch]$SkipExe,
    [switch]$SmokeTest,
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

$WebDir = Join-Path $Root 'web'
$DistDir = Join-Path $WebDir 'dist'
$ReleaseDir = Join-Path $Root 'release'
$ExePath = Join-Path $ReleaseDir '章法.exe'                      # SFX 单文件（主产物）
$OneFileExePath = Join-Path $ReleaseDir '章法-pyinstaller.exe'   # PyInstaller --onefile 原件
$PyiWork = Join-Path $Root 'build\pyinstaller'
$PyiCoreWork = Join-Path $Root 'build\pyinstaller-core'
$SfxWork = Join-Path $Root 'build\sfx'
$SfxSource = Join-Path $Root 'packaging\sfx\Program.cs'
$script:CoreDir = $null
$script:SfxOk = $false

$script:Tool = $null

function Write-Step([string]$Text) {
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Test-FreePort([int]$Port) {
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne(300)) { return $true }
        $client.EndConnect($iar)
        return $false
    } catch {
        return $true
    } finally {
        if ($client) { try { $client.Close() } catch { } }
    }
}

function Stop-ProcessTree([int]$ProcessId) {
    # PyInstaller onefile 会由引导进程再拉起真正跑 Python 的子进程，必须整棵树结束。
    try {
        & taskkill.exe /PID $ProcessId /T /F 2>&1 | Out-Null
    } catch { }
}

# ---------------------------------------------------------------------------
# 工具链解析：Node + pnpm
# ---------------------------------------------------------------------------
function Resolve-Toolchain {
    $nodeCandidates = New-Object System.Collections.Generic.List[string]

    if ($env:ZHANGFA_NODE) { $nodeCandidates.Add($env:ZHANGFA_NODE) }
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    if ($nodeCmd -and $nodeCmd.Source) { $nodeCandidates.Add($nodeCmd.Source) }

    $depsDirs = New-Object System.Collections.Generic.List[string]
    if ($env:ZHANGFA_RUNTIME_DEPS) { $depsDirs.Add($env:ZHANGFA_RUNTIME_DEPS) }
    if ($env:DSH_INSTALL_DIR) {
        # DSH_INSTALL_DIR 形如 <安装根>\resources\app.asar\dsh\node_modules\@deepseek-ai\dsh
        $inst = $env:DSH_INSTALL_DIR
        $idx = $inst.LastIndexOf('\resources\', [System.StringComparison]::OrdinalIgnoreCase)
        if ($idx -gt 0) {
            $depsDirs.Add((Join-Path $inst.Substring(0, $idx) 'resources\runtime\primary-runtime\dependencies'))
        }
    }
    foreach ($deps in $depsDirs) {
        $candidate = Join-Path $deps 'node\bin\node.exe'
        if (Test-Path -LiteralPath $candidate) { $nodeCandidates.Add($candidate) }
    }

    $nodeExe = $null
    foreach ($cand in $nodeCandidates) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { $nodeExe = $cand; break }
    }
    if (-not $nodeExe) {
        throw '未找到 Node.js。请安装 Node 22+ 并加入 PATH，或设置环境变量 ZHANGFA_NODE 指向 node.exe。'
    }

    # pnpm：1) 显式环境变量；2) 与 node 同级的 bundled pnpm；3) PATH 中的 pnpm；4) 已知 bundled 目录。
    $pnpmCandidates = New-Object System.Collections.Generic.List[string]
    if ($env:ZHANGFA_PNPM_CJS) { $pnpmCandidates.Add($env:ZHANGFA_PNPM_CJS) }
    $nodeRoot = Split-Path -Parent (Split-Path -Parent $nodeExe)
    $depsRoot = Split-Path -Parent $nodeRoot
    if ($depsRoot) { $pnpmCandidates.Add((Join-Path $depsRoot 'pnpm\bin\pnpm.cjs')) }

    $pnpmCjs = $null
    foreach ($cand in $pnpmCandidates) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { $pnpmCjs = $cand; break }
    }

    $pnpmCmd = $null
    if (-not $pnpmCjs) {
        foreach ($name in @('pnpm.cmd', 'pnpm.exe', 'pnpm')) {
            $pc = Get-Command $name -ErrorAction SilentlyContinue
            if ($pc -and $pc.Source) { $pnpmCmd = $pc.Source; break }
        }
    }
    if (-not $pnpmCjs -and -not $pnpmCmd) {
        foreach ($deps in $depsDirs) {
            $cand = Join-Path $deps 'pnpm\bin\pnpm.cjs'
            if (Test-Path -LiteralPath $cand) { $pnpmCjs = $cand; break }
        }
    }
    if (-not $pnpmCjs -and -not $pnpmCmd) {
        throw '未找到 pnpm。请安装 pnpm 并加入 PATH，或设置环境变量 ZHANGFA_PNPM_CJS 指向 pnpm.cjs。'
    }

    return @{ NodeExe = $nodeExe; PnpmCjs = $pnpmCjs; PnpmCmd = $pnpmCmd }
}

function Invoke-Pnpm {
    param([Parameter(Mandatory = $true)][string[]]$PnpmArgs)
    $tool = $script:Tool
    Write-Host ("  > pnpm " + ($PnpmArgs -join ' ')) -ForegroundColor DarkGray
    if ($tool.PnpmCjs) { & $tool.NodeExe $tool.PnpmCjs @PnpmArgs }
    else { & $tool.PnpmCmd @PnpmArgs }
    if ($LASTEXITCODE -ne 0) {
        throw "pnpm $($PnpmArgs -join ' ') 失败（退出码 $LASTEXITCODE）。"
    }
}

function Invoke-FrontendBuild {
    if (-not (Test-Path -LiteralPath (Join-Path $WebDir 'package.json'))) {
        throw "未找到 $WebDir\package.json。"
    }
    $script:Tool = Resolve-Toolchain
    Write-Host "  Node : $($script:Tool.NodeExe)" -ForegroundColor DarkGray
    if ($script:Tool.PnpmCjs) { Write-Host "  pnpm : $($script:Tool.PnpmCjs)" -ForegroundColor DarkGray }
    else { Write-Host "  pnpm : $($script:Tool.PnpmCmd)" -ForegroundColor DarkGray }

    # pnpm 拉起 package.json 脚本（tsc -b && vite build）时，脚本里的 `node` 需要在 PATH 中：
    # 我们优先用 bundled node，但它的 bin 目录不一定在 PATH 里，这里临时补上（结束后还原）。
    $nodeDir = Split-Path -Parent $script:Tool.NodeExe
    $oldPath = $env:PATH
    if ($nodeDir) { $env:PATH = "$nodeDir;$oldPath" }

    Push-Location -LiteralPath $WebDir
    try {
        if (-not $SkipInstall) {
            Write-Step '安装前端依赖（pnpm install）'
            Invoke-Pnpm @('install')
        } else {
            Write-Host '已跳过 pnpm install（-SkipInstall）。'
        }
        if (-not $SkipFrontend) {
            Write-Step '构建前端（pnpm build -> web/dist）'
            Invoke-Pnpm @('build')
        } else {
            Write-Host '已跳过 pnpm build（-SkipFrontend），沿用现有 web/dist。'
        }
    } finally {
        Pop-Location
        $env:PATH = $oldPath
    }
}

function Assert-FrontendDist {
    $index = Join-Path $DistDir 'index.html'
    if (-not (Test-Path -LiteralPath $index)) {
        throw "前端构建产物缺失：$index。请先运行构建（不要加 -SkipFrontend），或确认 web 前端已构建。"
    }
    $sum = (Get-ChildItem -LiteralPath $DistDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
    if (-not $sum) { $sum = 0 }
    Write-Host ("前端产物就绪：{0}（{1:N0} 字节）" -f $DistDir, $sum) -ForegroundColor Green
}

# ---------------------------------------------------------------------------
# 工具链解析：Python + PyInstaller
# ---------------------------------------------------------------------------
function Resolve-PythonWithPyInstaller {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($Python) { $candidates.Add($Python) }
    if ($env:ZHANGFA_PYTHON) { $candidates.Add($env:ZHANGFA_PYTHON) }

    # DSH 运行时自带的 bundled Python（无需另行安装；PATH 里的 python 只作兜底）。
    $runtimeDeps = New-Object System.Collections.Generic.List[string]
    if ($env:ZHANGFA_RUNTIME_DEPS) { $runtimeDeps.Add($env:ZHANGFA_RUNTIME_DEPS) }
    if ($env:DSH_INSTALL_DIR) {
        $inst = $env:DSH_INSTALL_DIR
        $idx = $inst.LastIndexOf('\resources\', [System.StringComparison]::OrdinalIgnoreCase)
        if ($idx -gt 0) {
            $runtimeDeps.Add((Join-Path $inst.Substring(0, $idx) 'resources\runtime\primary-runtime\dependencies'))
        }
    }
    if ($env:DSH_HOME) {
        $runtimeDeps.Add((Join-Path $env:DSH_HOME 'dsh-runtimes\dsh-primary-runtime\dependencies'))
    }
    foreach ($deps in $runtimeDeps) {
        $candPy = Join-Path $deps 'python\python.exe'
        if (Test-Path -LiteralPath $candPy) { $candidates.Add($candPy) }
    }

    $pc = Get-Command python -ErrorAction SilentlyContinue
    if ($pc -and $pc.Source) { $candidates.Add($pc.Source) }

    # bundled Python 默认不带 PyInstaller；本仓库把 PyInstaller 及其纯 Python 依赖离线放在
    # vendor\pyinstaller（来自预装环境，无需联网 pip）。有就挂到 PYTHONPATH 上。
    $vendorPyi = Join-Path $Root 'vendor\pyinstaller'
    if (Test-Path -LiteralPath (Join-Path $vendorPyi 'PyInstaller')) {
        if ($env:PYTHONPATH) { $env:PYTHONPATH = "$vendorPyi;$env:PYTHONPATH" } else { $env:PYTHONPATH = $vendorPyi }
        Write-Host "  离线 PyInstaller 依赖：$vendorPyi" -ForegroundColor DarkGray
    }

    foreach ($cand in $candidates) {
        if (-not $cand) { continue }
        if (-not (Test-Path -LiteralPath $cand)) { continue }
        & $cand -m PyInstaller --version 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return $cand }
    }
    throw '未找到可用的 Python + PyInstaller。请先执行 `python -m pip install pyinstaller`，或把 PyInstaller 依赖放到 vendor\pyinstaller，或设置 ZHANGFA_PYTHON / 传入 -Python 指向装有 PyInstaller 的 python.exe。'
}

function Get-ProjectVersion {
    $init = Join-Path $Root 'backend\__init__.py'
    if (Test-Path -LiteralPath $init) {
        $m = Select-String -LiteralPath $init -Pattern 'APP_VERSION\s*=\s*["'']([^"'']+)["'']' | Select-Object -First 1
        if ($m -and $m.Matches.Count -gt 0) { return $m.Matches[0].Groups[1].Value }
    }
    return '0.0.0'
}

function Invoke-OneFileBuild {
    param([Parameter(Mandatory = $true)][string]$Py)

    Write-Step '打包 PyInstaller onefile 原件（release\章法-pyinstaller.exe）'
    # --add-data 的源路径用绝对路径，避免受 --specpath 影响；目标位置为 _MEIPASS/web/dist。
    $dataArg = "$DistDir;web/dist"
    # 七维标注与受控词表都是运行时数据；漏掉会让 --no-window 的 /api/bootstrap 直接 500。
    $annotationsArg = "$Root\backend\taxonomy_annotations.json;backend"
    $registryArg = "$Root\backend\taxonomy_registry.json;backend"
    $pyiArgs = @(
        '-m', 'PyInstaller',
        '--noconfirm', '--clean', '--onefile', '--noconsole',
        '--name', '章法-pyinstaller',
        '--distpath', $ReleaseDir,
        '--workpath', $PyiWork,
        '--specpath', $PyiWork,
        '--paths', $Root,
        '--add-data', $dataArg,
        '--add-data', $annotationsArg,
        '--add-data', $registryArg,
        '--hidden-import', 'backend.engine',
        '--hidden-import', 'backend.samples',
        '--hidden-import', 'backend.lexicon_seed',
        (Join-Path $Root 'app.py')
    )
    & $Py @pyiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller onefile 打包失败（退出码 $LASTEXITCODE）。"
    }
    if (-not (Test-Path -LiteralPath $OneFileExePath)) {
        throw "打包命令结束但未找到产物：$OneFileExePath"
    }
    Write-Host ("  onefile 原件：{0}（{1:N2} MB）" -f $OneFileExePath, ((Get-Item -LiteralPath $OneFileExePath).Length / 1MB)) -ForegroundColor DarkGray
}

function Invoke-CoreDirBuild {
    param([Parameter(Mandatory = $true)][string]$Py)

    Write-Step '打包 PyInstaller onedir 负载（供 SFX 启动器内嵌）'
    $dataArg = "$DistDir;web/dist"
    $annotationsArg = "$Root\backend\taxonomy_annotations.json;backend"
    $registryArg = "$Root\backend\taxonomy_registry.json;backend"
    $pyiArgs = @(
        '-m', 'PyInstaller',
        '--noconfirm', '--clean', '--onedir', '--noconsole',
        '--name', 'zhangfa_core',
        '--distpath', (Join-Path $PyiCoreWork 'dist'),
        '--workpath', (Join-Path $PyiCoreWork 'work'),
        '--specpath', (Join-Path $PyiCoreWork 'spec'),
        '--paths', $Root,
        '--add-data', $dataArg,
        '--add-data', $annotationsArg,
        '--add-data', $registryArg,
        '--hidden-import', 'backend.engine',
        '--hidden-import', 'backend.samples',
        '--hidden-import', 'backend.lexicon_seed',
        (Join-Path $Root 'app.py')
    )
    & $Py @pyiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller onedir 打包失败（退出码 $LASTEXITCODE）。"
    }
    $coreExe = Join-Path $PyiCoreWork 'dist\zhangfa_core\zhangfa_core.exe'
    if (-not (Test-Path -LiteralPath $coreExe)) {
        throw "打包命令结束但未找到 onedir 产物：$coreExe"
    }
    $script:CoreDir = Split-Path -Parent $coreExe
    Write-Host ("  onedir 负载：{0}（{1:N1} MB）" -f $script:CoreDir, ((Get-ChildItem -LiteralPath $script:CoreDir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB)) -ForegroundColor DarkGray
}

function Resolve-Csc {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($env:WINDIR) { $candidates.Add((Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe')) }
    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { return $cand }
    }
    return $null
}

function Invoke-SfxBuild {
    if (-not $script:CoreDir -or -not (Test-Path -LiteralPath $script:CoreDir)) {
        throw '缺少 onedir 负载目录，无法构建 SFX 启动器。'
    }
    if (-not (Test-Path -LiteralPath $SfxSource)) { throw "缺少 SFX 启动器源码：$SfxSource" }
    $csc = Resolve-Csc
    if (-not $csc) {
        Write-Host '  未找到 .NET Framework csc.exe：跳过 SFX，release\章法.exe 改用 PyInstaller onefile 副本。' -ForegroundColor Yellow
        Copy-Item -LiteralPath $OneFileExePath -Destination $ExePath -Force
        return
    }
    Write-Step '构建单文件自解压启动器（C# SFX → release\章法.exe）'
    New-Item -ItemType Directory -Force -Path $SfxWork | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zipPath = Join-Path $SfxWork 'zhangfa_core_payload.zip'
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    [System.IO.Compression.ZipFile]::CreateFromDirectory($script:CoreDir, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
    $hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.Substring(0, 8).ToLowerInvariant()
    $version = Get-ProjectVersion
    $buildInfo = Join-Path $SfxWork 'BuildInfo.g.cs'
    Set-Content -LiteralPath $buildInfo -Encoding ASCII -Value ("namespace ZhangfaSfx {{ internal static class BuildInfo {{ public const string Version = `"{0}-{1}`"; }} }}" -f $version, $hash)

    $outTmp = Join-Path $SfxWork '章法.exe'
    if (Test-Path -LiteralPath $outTmp) { Remove-Item -LiteralPath $outTmp -Force }
    & $csc /nologo /target:winexe /optimize+ "/out:$outTmp" "/resource:$zipPath,ZhangfaPayload.zip" /r:System.dll /r:System.Core.dll /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /codepage:65001 $SfxSource $buildInfo
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $outTmp)) {
        throw "csc 编译 SFX 启动器失败（退出码 $LASTEXITCODE）。"
    }
    Move-Item -LiteralPath $outTmp -Destination $ExePath -Force
    $script:SfxOk = $true
    Write-Host ("  SFX 负载 zip：{0:N2} MB（sha256 {1}…）" -f ((Get-Item -LiteralPath $zipPath).Length / 1MB), $hash) -ForegroundColor DarkGray
}

function Invoke-ExeBuild {
    $required = @('app.py', 'backend\__init__.py', 'backend\server.py', 'backend\storage.py', 'backend\engine.py', 'backend\samples.py')
    foreach ($rel in $required) {
        if (-not (Test-Path -LiteralPath (Join-Path $Root $rel))) {
            throw "缺少构建所需文件：$rel。请等待对应模块就绪后再打包。"
        }
    }

    $py = Resolve-PythonWithPyInstaller
    $pyiVersion = (& $py -m PyInstaller --version 2>$null | Select-Object -Last 1)
    Write-Host "  Python : $py（PyInstaller $pyiVersion）" -ForegroundColor DarkGray

    New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
    New-Item -ItemType Directory -Force -Path $PyiWork | Out-Null
    New-Item -ItemType Directory -Force -Path $PyiCoreWork | Out-Null

    # 1) 契约要求的 PyInstaller onefile 原件
    Invoke-OneFileBuild -Py $py
    # 2) onedir 冻结负载（用于在受限沙箱也能跑的 SFX）
    Invoke-CoreDirBuild -Py $py
    # 3) 单文件自解压启动器 → release\章法.exe
    Invoke-SfxBuild
    # 4) Windows 完整性标签：某些工作区（如 DSH）会给文件打 Low Mandatory Label，
    #    生成的 exe 与它启动的 Edge 会一起被降权，渲染器无法创建 lowbox 令牌而黑屏。
    #    发布树统一设为 Medium，保证双击能看到界面、也能写默认数据目录。
    Repair-ReleaseIntegrity

    Write-Host ''
    if ($script:SfxOk) {
        Write-Host ("exe    : {0}（单文件 SFX 启动器，推荐）" -f $ExePath) -ForegroundColor Green
    } else {
        Write-Host ("exe    : {0}（PyInstaller onefile 副本）" -f $ExePath) -ForegroundColor Green
    }
    $fi = Get-Item -LiteralPath $ExePath
    $hash = (Get-FileHash -LiteralPath $ExePath -Algorithm SHA256).Hash
    Write-Host ("大小   : {0:N2} MB（{1:N0} 字节）" -f ($fi.Length / 1MB), $fi.Length)
    Write-Host ("SHA256 : {0}" -f $hash)
    Write-Host ("时间   : {0:yyyy-MM-dd HH:mm:ss}" -f $fi.LastWriteTime)
    if (Test-Path -LiteralPath $OneFileExePath) {
        $of = Get-Item -LiteralPath $OneFileExePath
        Write-Host ("原件   : {0}（{1:N2} MB，PyInstaller onefile）" -f $OneFileExePath, ($of.Length / 1MB)) -ForegroundColor DarkGray
    }
}

function Repair-ReleaseIntegrity {
    $icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
    if (-not (Test-Path -LiteralPath $icacls) -or -not (Test-Path -LiteralPath $ReleaseDir)) {
        Write-Host '完整性标签: 未找到 icacls 或 release 目录，跳过。' -ForegroundColor Yellow
        return
    }
    try {
        & $icacls $ReleaseDir /setintegritylevel '(OI)(CI)M' /T /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "警告：无法为 release 设置 Medium 完整性标签（icacls 退出码 $LASTEXITCODE）；如遇空白窗口请参考 README 7.4。" -ForegroundColor Yellow
            return
        }
        Write-Host '完整性标签: release 目录树已设为 Medium（避免低完整性工作区导致窗口空白）。' -ForegroundColor Green
    } catch {
        Write-Host ("警告：设置完整性标签失败：{0}" -f $_.Exception.Message) -ForegroundColor Yellow
    }
}

# ---------------------------------------------------------------------------
# 可选：release\章法.exe --no-window 真实 HTTP 冒烟
# ---------------------------------------------------------------------------
function Invoke-ExeSmokeTest {
    if (-not (Test-Path -LiteralPath $ExePath)) {
        throw "未找到 $ExePath，无法做 exe 冒烟。请先去掉 -SkipExe 完成打包。"
    }
    Write-Step 'exe 冒烟（--no-window + 真实 HTTP）'
    $listener = New-Object System.Net.Sockets.TcpListener((
        [System.Net.IPAddress]::Loopback), 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()

    # 刻意放在项目工作区而不是 %TEMP%：受限沙箱里派生子进程往往写不了用户 Temp，
    # 这样 SFX 的回退链路（用户 Temp → LocalAppData → --data-dir 下 .runtime）也能被真实覆盖；
    # 正常桌面双击时仍优先使用 %TEMP%\ZhangfaRuntime。
    $smokeDir = Join-Path $Root (".tmp_smoke-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $smokeDir | Out-Null
    $proc = $null
    try {
        $argLine = "--no-window --port $port --data-dir `"$smokeDir`""
        # 注意：不要用 Start-Process -PassThru —— Windows PowerShell 5.1 对 GUI 子系统 exe 会等
        # “输入空闲”，而 SFX 启动器只是等子进程退出、不跑消息循环，会被误判为永不空闲而挂住。
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $ExePath
        $psi.Arguments = $argLine
        $psi.UseShellExecute = $false
        $psi.WorkingDirectory = $Root
        $proc = [System.Diagnostics.Process]::Start($psi)
        $base = "http://127.0.0.1:$port"
        $health = $null
        for ($i = 0; $i -lt 120; $i++) {
            Start-Sleep -Milliseconds 250
            if ($proc.HasExited) { break }
            try {
                $health = Invoke-RestMethod -Uri "$base/api/health" -TimeoutSec 1
                if ($health.ok) { break }
            } catch { }
        }
        if (-not $health -or -not $health.ok) {
            $state = '仍在运行但未就绪'
            if ($proc.HasExited) { $state = "已退出，退出码 $($proc.ExitCode)" }
            throw "exe 未在 30 秒内通过 /api/health（$state）。日志：$smokeDir\app.log"
        }
        $boot = Invoke-RestMethod -Uri "$base/api/bootstrap" -TimeoutSec 5
        if (-not $boot.project -or $null -eq $boot.lexicon -or $null -eq $boot.reports) { throw '/api/bootstrap 返回结构不完整。' }
        $index = Invoke-WebRequest -Uri "$base/" -UseBasicParsing -TimeoutSec 5
        if ($index.StatusCode -ne 200 -or $index.Content -notmatch '<div[^>]+id=["'']root["'']') { throw '静态首页校验失败（未返回含 #root 的 index.html）。' }
        Write-Host ("  /api/health  ok（name={0} version={1}）" -f $health.name, $health.version) -ForegroundColor Green
        Write-Host ("  /api/bootstrap ok（lexicon={0} reports={1} version={2}）" -f $boot.lexicon.Count, $boot.reports.Count, $boot.meta.version) -ForegroundColor Green
        Write-Host '  静态首页 GET / 200（含 #root）' -ForegroundColor Green

        # 真实引擎审校 + 导出（端到端）
        $article = [string]$boot.project.article
        if (-not $article.Trim()) {
            $boot.project | Add-Member -NotePropertyName article -NotePropertyValue '他说：“今天天气不错，我们一起去公园吧。”她笑了笑，说：“好啊！”' -Force
        }
        $checkJson = @{ project = $boot.project } | ConvertTo-Json -Depth 40 -Compress
        # v1.0.1 起所有变更端点都要带 If-Match（取自 bootstrap 的 revision）。
        $checkHeaders = @{ 'If-Match' = '"' + [string]$boot.revision + '"' }
        $checkRes = Invoke-RestMethod -Uri "$base/api/check" -Method Post -Headers $checkHeaders -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($checkJson)) -TimeoutSec 30
        if (-not $checkRes.report -or -not $checkRes.report.id) { throw '/api/check 未返回带 id 的审校报告。' }
        $expJson = @{ reportId = $checkRes.report.id; format = 'md' } | ConvertTo-Json -Compress
        $expRes = Invoke-RestMethod -Uri "$base/api/export" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($expJson)) -TimeoutSec 30
        if (-not $expRes.path -or -not (Test-Path -LiteralPath $expRes.path)) { throw '/api/export 未生成导出文件。' }
        Write-Host ("  /api/check   ok（report={0}，issues={1}，revision={2}）" -f $checkRes.report.id, @($checkRes.report.issues).Count, $checkRes.revision) -ForegroundColor Green
        Write-Host ("  /api/export  ok（{0}）" -f (Split-Path -Leaf $expRes.path)) -ForegroundColor Green
    } finally {
        if ($proc -and -not $proc.HasExited) {
            Stop-ProcessTree $proc.Id
            try { $proc.WaitForExit(8000) | Out-Null } catch { }
        }
        $freed = $false
        for ($i = 0; $i -lt 50; $i++) {
            if (Test-FreePort $port) { $freed = $true; break }
            Start-Sleep -Milliseconds 100
        }
        if (-not $freed) {
            Write-Host "  警告：exe 停止后端口 $port 仍被占用。" -ForegroundColor Yellow
        } else {
            Write-Host "  已停止 exe 进程树，端口 $port 已释放。" -ForegroundColor Green
        }
        Remove-Item -LiteralPath $smokeDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host 'exe 冒烟通过。' -ForegroundColor Green
}

# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
try {
    Write-Host '章法 · 叙事要素审校台 —— 构建' -ForegroundColor Cyan
    Write-Host "项目目录：$Root"

    if ($SkipInstall -and $SkipFrontend) {
        Write-Host '已跳过前端依赖安装与构建（-SkipInstall -SkipFrontend），沿用现有 web/dist。'
    } else {
        Invoke-FrontendBuild
    }
    Assert-FrontendDist

    if ($SkipExe) {
        Write-Host '已跳过 exe 打包（-SkipExe）。'
    } else {
        Invoke-ExeBuild
    }

    if ($SmokeTest) {
        Invoke-ExeSmokeTest
    }

    Write-Host ''
    Write-Host '构建完成。' -ForegroundColor Green
    if (Test-Path -LiteralPath $ExePath) {
        $fi = Get-Item -LiteralPath $ExePath
        Write-Host ("  产物：{0}（{1:N2} MB）" -f $ExePath, ($fi.Length / 1MB))
        Write-Host ("  启动：`"{0}`"" -f $ExePath)
    }
    exit 0
} catch {
    Write-Host ''
    Write-Host ("构建失败：{0}" -f $_.Exception.Message) -ForegroundColor Red
    exit 1
}
