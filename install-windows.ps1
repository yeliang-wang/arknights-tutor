#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$WithSpeech,
    [switch]$DesktopShortcut
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw '此安装入口面向 Windows 11 x64。'
}

$uvExe = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $uvExe) {
    throw '未找到 uv。请先按 docs\install.md 安装 uv，再打开新的 PowerShell 窗口。'
}

$previousEnvironment = $env:UV_PROJECT_ENVIRONMENT
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($required in @('uv.lock', 'pyproject.toml', 'src\battle_coach\__main__.py', 'launch-windows.cmd')) {
        if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
            throw "源码目录缺少 $required，请完整解压项目后重试。"
        }
    }
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot '.venv'
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    Write-Host '正在按锁文件准备本项目的 Python 3.12 环境…'
    & $uvExe.Source sync --locked --python 3.12 --managed-python
    if ($LASTEXITCODE -ne 0) { throw '项目依赖同步失败，请检查上方 uv 的错误信息。' }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw '未找到项目的 Python 解释器。'
    }
    & $python -I -c 'import sys, sysconfig; sys.exit(0 if sys.version_info[:2] == (3,12) and sysconfig.get_platform() == sys.argv[1] else 1)' win-amd64
    if ($LASTEXITCODE -ne 0) { throw '请使用 Windows x64 版 Python 3.12。' }
    & $python -I -c 'import PySide6.QtWidgets, numpy, sherpa_onnx, windows_capture, rapidocr_onnxruntime, cryptography'
    if ($LASTEXITCODE -ne 0) { throw '本地组件检查失败，请检查上方报告的缺失组件。' }

    if ($DesktopShortcut) {
        $desktop = [Environment]::GetFolderPath('DesktopDirectory')
        if (-not $desktop) { throw '未找到桌面目录。仍可双击 launch-windows.cmd。' }
        $linkPath = Join-Path $desktop '副官.lnk'
        if (Test-Path -LiteralPath $linkPath) {
            Write-Warning '桌面已存在同名快捷方式，保留原文件。'
        } else {
            $shell = New-Object -ComObject WScript.Shell
            $link = $shell.CreateShortcut($linkPath)
            $link.TargetPath = Join-Path $PSScriptRoot 'launch-windows.cmd'
            $link.WorkingDirectory = $PSScriptRoot
            $link.Description = '启动副官 · 本地教学'
            $link.Save()
        }
    }

    if ($WithSpeech) {
        Write-Host '正在安装并校验本地语音识别模型…'
        & $python -I 'tools\speech_model.py'
        if ($LASTEXITCODE -ne 0) { throw '语音模型未安装。文字功能仍可用，请查看 docs\speech.md。' }
        & $python -I 'tools\speech_model.py' --check
        if ($LASTEXITCODE -ne 0) { throw '语音模型校验失败，请查看 docs\speech.md。' }
    }
    Write-Host '安装完成。双击 launch-windows.cmd 启动副官。'
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $previousEnvironment
    Pop-Location
}
