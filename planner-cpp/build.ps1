# 构建 planner_cli。找不到工具链时打印安装指引。
#   pwsh planner-cpp/build.ps1
#   pwsh planner-cpp/build.ps1 -Clean

param([switch]$Clean)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$build = Join-Path $here 'build'

$cmake = Get-Command cmake -ErrorAction SilentlyContinue
if (-not $cmake) {
    # 本机 Code::Blocks 自带 MinGW（g++/cmake/ninja），优先捡现成的
    $mingwBin = 'C:\Program Files\CodeBlocks\MinGW\bin'
    if (Test-Path (Join-Path $mingwBin 'cmake.exe')) {
        $env:PATH = $mingwBin + ';' + $env:PATH
        $cmake = Get-Command cmake -ErrorAction SilentlyContinue
        Write-Host "使用 Code::Blocks 自带的 MinGW 工具链: $mingwBin"
    }
}
if (-not $cmake) {
    Write-Host '找不到 cmake —— 这台机器还没有 C++ 工具链。' -ForegroundColor Red
    Write-Host ''
    Write-Host '任选一种安装（装完重开终端）：'
    Write-Host ''
    Write-Host '  A. Visual Studio 生成工具（MSVC，体积大但最稳，推荐）'
    Write-Host '     winget install Microsoft.VisualStudio.2022.BuildTools'
    Write-Host '     安装时勾选 "使用 C++ 的桌面开发"'
    Write-Host ''
    Write-Host '  B. LLVM + Ninja + CMake（体积小）'
    Write-Host '     winget install Kitware.CMake'
    Write-Host '     winget install LLVM.LLVM'
    Write-Host '     winget install Ninja-build.Ninja'
    Write-Host ''
    Write-Host '装完用 "cmake --version" 确认。'
    exit 1
}

if ($Clean -and (Test-Path $build)) {
    Write-Host "清理 $build"
    Remove-Item $build -Recurse -Force
}

$gen = @()
if (Get-Command ninja -ErrorAction SilentlyContinue) {
    $gen = @('-G', 'Ninja')
} else {
    Write-Host '未检测到 ninja，交给 CMake 选默认生成器（VS 生成器用 --config Release）。'
}

Write-Host "配置中..."
& cmake @gen -S $here -B $build -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "构建中..."
& cmake --build $build --config Release
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$exe = Join-Path $build 'planner_cli.exe'
if (-not (Test-Path $exe)) { $exe = Join-Path $build 'planner_cli' }
if (-not (Test-Path $exe)) {
    $found = Get-ChildItem -Path $build -Recurse -Filter 'planner_cli*' -File -ErrorAction SilentlyContinue |
             Select-Object -First 1
    if ($found) { $exe = $found.FullName }
}

Write-Host ''
Write-Host "构建完成: $exe" -ForegroundColor Green
Write-Host ''
Write-Host '下一步：'
Write-Host "  pwsh 里跑样例："
Write-Host "    `$OutputEncoding = New-Object System.Text.UTF8Encoding(`$false)"
Write-Host "    Get-Content tests\cases\01-depart-now.json -Raw -Encoding UTF8 | & '$exe' data\graph.sample.json"
Write-Host "  与参考实现比对："
Write-Host "    python tools/compare.py --exe '$exe'"
