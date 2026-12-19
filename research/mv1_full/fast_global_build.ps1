# Build from public freestanding sources; no network, SDK or game.
param([string]$LLVM = "C:/Program Files/UnityEditor/2022.3.62f1c1/Editor/Data/PlaybackEngines/WebGLSupport/BuildTools/Emscripten/llvm")
$ErrorActionPreference = "Stop"
$o="$PSScriptRoot/fast_global_native.obj"
& "$LLVM/clang.exe" --target=x86_64-pc-windows-msvc -std=c11 -O3 -ffreestanding -fno-builtin -fno-stack-protector -c "$PSScriptRoot/fast_global_native.c" -o $o
if ($LASTEXITCODE) { throw "clang failed: $LASTEXITCODE" }
& "$LLVM/lld.exe" -flavor link /dll /noentry /nodefaultlib /machine:x64 /timestamp:0 "/out:$PSScriptRoot/fast_global_native.dll" $o
if ($LASTEXITCODE) { throw "lld failed: $LASTEXITCODE" }
Get-FileHash -Algorithm SHA256 -LiteralPath "$PSScriptRoot/fast_global_native.dll"
