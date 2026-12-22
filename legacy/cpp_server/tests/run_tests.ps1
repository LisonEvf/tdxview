$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$gpp = (Get-Command g++ -ErrorAction SilentlyContinue).Source
if (-not $gpp) { throw 'g++ not found in PATH' }
New-Item -ItemType Directory -Force "$root\build" | Out-Null
# Build the server itself first: the end-to-end tests below must run against
# the binary produced by the current sources, not a stale copy.
& "$root\build.ps1"
if ($LASTEXITCODE -ne 0) { throw "server build failed ($LASTEXITCODE)" }
& $gpp -O2 -std=c++17 -I "$root\src" "$PSScriptRoot\protocol_tests.cpp" "$root\src\protocol.cpp" -o "$root\build\protocol_tests.exe"
if ($LASTEXITCODE -ne 0) { throw "protocol test build failed ($LASTEXITCODE)" }
& "$root\build\protocol_tests.exe"
if ($LASTEXITCODE -ne 0) { throw "protocol tests failed ($LASTEXITCODE)" }

# Four numeric-series codecs over real captures (KLine, TickChart,
# HistoryTickChart, HistoryOrders).  Includes fixtures for the two tick
# families that have no ops.raw_payload rows.
& $gpp -O2 -std=c++17 -I "$root\src" "$PSScriptRoot\core_protocol_samples.cpp" `
    "$root\src\protocol.cpp" -o "$root\build\core_protocol_samples.exe"
if ($LASTEXITCODE -ne 0) { throw "core protocol sample test build failed ($LASTEXITCODE)" }
python "$PSScriptRoot\core_protocol_samples.py"
if ($LASTEXITCODE -ne 0) { throw "core protocol sample tests failed ($LASTEXITCODE)" }

# Generic protocol-document codecs: registry plus roundtrip of captured bodies.
$codecSources = @(Get-ChildItem "$root\src\codecs_*.cpp" | ForEach-Object { $_.FullName })
& $gpp -O0 -std=c++17 -I "$root\src" "$PSScriptRoot\extra_codec_tests.cpp" `
    "$root\src\protocol.cpp" "$root\src\extra_codecs.cpp" @codecSources `
    -o "$root\build\extra_codec_tests.exe"
if ($LASTEXITCODE -ne 0) { throw "extra codec test build failed ($LASTEXITCODE)" }
$registry = & "$root\build\extra_codec_tests.exe" --list
if ($LASTEXITCODE -ne 0) { throw "extra codec registry failed ($LASTEXITCODE)" }
if ($registry[-1] -ne 'extra codecs: 54') { throw "unexpected codec registry: $($registry[-1])" }
# Use the normal Python with duckdb installed (the project tools require it).
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'python not found in PATH' }
python "$PSScriptRoot\extra_protocol_samples.py"
if ($LASTEXITCODE -ne 0) { throw "extra protocol sample tests failed ($LASTEXITCODE)" }
python "$PSScriptRoot\integration_test.py"
if ($LASTEXITCODE -ne 0) { throw "integration test failed ($LASTEXITCODE)" }
python "$PSScriptRoot\..\..\tools\verify_history_orders_canonical.py" --sample 1000
if ($LASTEXITCODE -ne 0) { throw "canonical HistoryOrders verification failed ($LASTEXITCODE)" }
