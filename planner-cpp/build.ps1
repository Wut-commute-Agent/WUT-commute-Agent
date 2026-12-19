# 构建 planner_cli（静态链接，产出自包含 exe）。
#   pwsh planner-cpp/build.ps1
#   pwsh planner-cpp/build.ps1 -Clean
#
# 说明：Ninja/MinGW-make 在含中文的仓库路径（如 F:\智能体开发）下会报
# "Illegal byte sequence / FindFirstFileExA 失败"，所以把源码暂存到系统
# 临时目录编译，再把 exe 拷回仓库。全程一条命令，使用者无感。

param([switch]$Clean)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot                                            # planner-cpp 目录
$outDir = Join-Path $here 'build'                                # 最终产物目录
# 每次构建用独立暂存目录（带 PID）：两个人/两个终端同时构建时不会互相删文件
# （共用同一个目录曾导致 g++ 偶发 "internal compiler error: Segmentation fault"）。
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("wut-planner-build-" + $PID)

# 1) 工具链：优先捡本机 Code::Blocks 自带的 MinGW（g++/cmake/ninja 全有）
$mingwBin = 'C:\Program Files\CodeBlocks\MinGW\bin'
if ((Test-Path (Join-Path $mingwBin 'cmake.exe')) -and -not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    $env:PATH = $mingwBin + ';' + $env:PATH
    Write-Host "使用 Code::Blocks 自带的 MinGW 工具链: $mingwBin"
}
$cmake = Get-Command cmake -ErrorAction SilentlyContinue
if (-not $cmake) {
    Write-Host '找不到 cmake —— 这台机器还没有 C++ 工具链。' -ForegroundColor Red
    Write-Host ''
    Write-Host '任选一种安装（装完重开终端）：'
    Write-Host '  A. Visual Studio 生成工具（MSVC，体积大但最稳）'
    Write-Host '     winget install Microsoft.VisualStudio.2022.BuildTools'
    Write-Host '     安装时勾选 "使用 C++ 的桌面开发"'
    Write-Host '  B. LLVM + Ninja + CMake（体积小）'
    Write-Host '     winget install Kitware.CMake'
    Write-Host '     winget install LLVM.LLVM'
    Write-Host '     winget install Ninja-build.Ninja'
    exit 1
}

# 2) 暂存源码到临时目录（避开中文路径问题）
if ($Clean -and (Test-Path $outDir)) { Remove-Item $outDir -Recurse -Force }
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path (Join-Path $stage 'planner-cpp') -Force | Out-Null
Copy-Item (Join-Path $here 'CMakeLists.txt') (Join-Path $stage 'planner-cpp') -Force
Copy-Item (Join-Path $here 'src') (Join-Path $stage 'planner-cpp') -Recurse -Force
Copy-Item (Join-Path $here '..\third_party') $stage -Recurse -Force
Write-Host "源码暂存: $stage"

# 3) 编译（Ninja 优先，退回 MinGW Makefiles）
$genArgs = @('-G', 'Ninja')
if (-not (Get-Command ninja -ErrorAction SilentlyContinue)) {
    $genArgs = @('-G', 'MinGW Makefiles')
}
& cmake @genArgs -S (Join-Path $stage 'planner-cpp') -B (Join-Path $stage 'build') -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& cmake --build (Join-Path $stage 'build')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 4) 拷回产物
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
Copy-Item (Join-Path $stage 'build\planner_cli.exe') $outDir -Force
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue   # 成功后清掉本次暂存
Write-Host ''
Write-Host "构建完成: $outDir\planner_cli.exe" -ForegroundColor Green
Write-Host '（已静态链接，不依赖 MinGW 的 DLL，后端可直接 ProcessBuilder 调用）'
Write-Host ''
Write-Host '下一步：'
Write-Host "  python tools/verify_planner_consistency.py --exe '$outDir\planner_cli.exe'"
Write-Host '  python -m agent.cli "从鉴湖主楼到博学主楼，八点前到"'
