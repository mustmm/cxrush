# cxrush 一键安装（Windows / PowerShell）
#
# 做什么：
#   1. 找一个能用的 Python（3.10+）。找不到就静默安装一个**当前用户**版本的官方 Python
#      （不需要管理员权限，也不改系统 PATH 之外的任何东西）。
#   2. 创建 .\.venv 并在里面装好依赖。
#   3. 打印下一步该跑什么。
#
# 用法（普通用户双击 install.bat 即可，等价于）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1

[CmdletBinding()]
param(
    [string]$PythonVersion = "3.12.8"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Say($msg) { Write-Host "  $msg" }
function Head($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

function Test-Python {
    param([string]$exe, [string[]]$prefix = @())
    try {
        $out = & $exe @prefix -c "import sys;print('%d.%d'%sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
        $parts = "$out".Trim().Split(".")
        if ([int]$parts[0] -lt 3) { return $null }
        if ([int]$parts[0] -eq 3 -and [int]$parts[1] -lt 10) { return $null }
        return "$out".Trim()
    } catch { return $null }
}

function Find-Python {
    # 1) PATH 上的
    foreach ($pair in @(@("python", @()), @("py", @("-3")), @("python3", @()))) {
        $ver = Test-Python -exe $pair[0] -prefix $pair[1]
        if ($ver) { return @{ exe = $pair[0]; prefix = $pair[1]; version = $ver } }
    }
    # 2) 装过但没进 PATH 的常见位置
    $probe = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe"),
        "C:\Python312\python.exe",
        "C:\Python311\python.exe"
    )
    foreach ($exe in $probe) {
        if (Test-Path $exe) {
            $ver = Test-Python -exe $exe
            if ($ver) { return @{ exe = $exe; prefix = @(); version = $ver } }
        }
    }
    return $null
}

Head "1/4 找 Python"
$py = Find-Python

if (-not $py) {
    Say "这台电脑还没装 Python，正在自动装一个（只装给你当前用户，不需要管理员权限）"
    $exeName = "python-$PythonVersion-amd64.exe"
    $installer = Join-Path $env:TEMP $exeName
    $url = "https://www.python.org/ftp/python/$PythonVersion/$exeName"
    Say "下载 $exeName …"
    Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
    Say "安装中（大约 1-3 分钟，请别关窗口）…"
    $args = @("/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_test=0", "Include_pip=1", "Include_launcher=1", "SimpleInstall=1")
    $proc = Start-Process -FilePath $installer -ArgumentList $args -Wait -PassThru
    if ($proc.ExitCode -ne 0) {
        throw "Python 安装失败（退出码 $($proc.ExitCode)）。可以手动去 python.org 装一个 3.12，再重跑本脚本。"
    }
    $py = Find-Python
    if (-not $py) {
        throw "Python 装完了但没找到。请手动去 python.org 下载安装（记得勾 Add python.exe to PATH），再重跑本脚本。"
    }
}

Say ("使用 Python {0}（{1}）" -f $py.version, $py.exe)

Head "2/4 创建虚拟环境"
$venvDir = Join-Path $Root ".venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    & $py.exe @($py.prefix) -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败。请确认 Python 是完整安装版（不是精简版）。" }
    Say "已创建 .venv"
} else {
    Say ".venv 已存在，跳过"
}

Head "3/4 安装依赖"
& $venvPy -m pip install --upgrade pip --disable-pip-version-check --quiet
if ($LASTEXITCODE -ne 0) { throw "pip 升级失败，检查网络或代理后重跑。" }
$req = Join-Path $Root "requirements.txt"
if (Test-Path $req) {
    & $venvPy -m pip install -r $req --disable-pip-version-check
} else {
    & $venvPy -m pip install -e . --disable-pip-version-check
}
if ($LASTEXITCODE -ne 0) { throw "依赖安装失败。常见原因：网络不稳（重跑本脚本即可）、或公司网络拦了 pypi。" }

Head "4/4 自检"
$env:PYTHONPATH = $Root
& $venvPy -m cxrush.cli doctor

Write-Host "`n  安装完成。" -ForegroundColor Green
Say "以后启动：双击 start.bat"
Say "第一次用会在网页里让你填学习通手机号 + 密码。"
