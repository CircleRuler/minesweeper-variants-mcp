# Offline, no CRT or SDK. Run from any directory with PowerShell.
param([string]$LLVM = "C:/Program Files/UnityEditor/2022.3.62f1c1/Editor/Data/PlaybackEngines/WebGLSupport/BuildTools/Emscripten/llvm", [string]$Output = "$PSScriptRoot/fastcore.dll")
$ErrorActionPreference = "Stop"
$obj = [IO.Path]::ChangeExtension($Output,".obj")
& "$LLVM/clang.exe" --target=x86_64-pc-windows-msvc -std=c11 -O3 -ffreestanding -fno-builtin -fno-stack-protector -c "$PSScriptRoot/fastcore.c" -o $obj
if ($LASTEXITCODE) { throw "clang failed: $LASTEXITCODE" }
& "$LLVM/lld.exe" -flavor link /dll /noentry /nodefaultlib /machine:x64 /timestamp:0 "/out:$Output" $obj
if ($LASTEXITCODE) { throw "lld failed: $LASTEXITCODE" }
Get-FileHash -Algorithm SHA256 -LiteralPath $Output
