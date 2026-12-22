param(
    [string]$OutDir = "$PSScriptRoot\build"
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$objDir = Join-Path $OutDir 'obj'
New-Item -ItemType Directory -Force -Path $objDir | Out-Null
$gpp = (Get-Command g++ -ErrorAction SilentlyContinue).Source
if (-not $gpp) { throw 'g++ not found in PATH (MinGW-w64 / llvm-mingw required)' }
$sources = @(
    "$PSScriptRoot\src\main.cpp",
    "$PSScriptRoot\src\protocol.cpp",
    "$PSScriptRoot\src\extra_codecs.cpp",
    "$PSScriptRoot\src\codecs_standard_series.cpp",
    "$PSScriptRoot\src\codecs_standard_lists.cpp",
    "$PSScriptRoot\src\codecs_standard_info.cpp",
    "$PSScriptRoot\src\codecs_mac_series.cpp",
    "$PSScriptRoot\src\codecs_mac_quotes.cpp",
    "$PSScriptRoot\src\codecs_ex_series.cpp",
    "$PSScriptRoot\src\codecs_ex_lists.cpp",
    "$PSScriptRoot\src\store.cpp",
    "$PSScriptRoot\src\upstream.cpp",
    "$PSScriptRoot\src\service.cpp",
    "$PSScriptRoot\third_party\miniz\miniz.c",
    "$PSScriptRoot\third_party\miniz\miniz_tdef.c",
    "$PSScriptRoot\third_party\miniz\miniz_tinfl.c"
)
# Compile one translation unit per fresh compiler process. LLVM 22's Sema can
# crash when many large TUs are submitted to one driver invocation.
$objects = @()
foreach ($src in $sources) {
    $obj = Join-Path $objDir ((Split-Path $src -Leaf) + '.o')
    & $gpp -O2 -std=c++17 -I "$PSScriptRoot\third_party\duckdb" -I "$PSScriptRoot\third_party\miniz" -c $src -o $obj
    if ($LASTEXITCODE -ne 0) { throw "g++ compile failed for $src ($LASTEXITCODE)" }
    $objects += $obj
}
& $gpp @objects -lws2_32 -o "$OutDir\tdx_server.exe"
if ($LASTEXITCODE -ne 0) { throw "g++ link failed ($LASTEXITCODE)" }
$dllSrc = "$PSScriptRoot\third_party\duckdb\duckdb.dll"
$dllDst = "$OutDir\duckdb.dll"
if (Test-Path $dllSrc) {
    Copy-Item $dllSrc $dllDst -Force
} elseif (Test-Path $dllDst) {
    Write-Host "using existing $dllDst"
} else {
    throw "duckdb.dll not found; place it at $dllDst"
}
Write-Host "built $OutDir\tdx_server.exe (+ duckdb.dll)"
