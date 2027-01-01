# Builds engines\tiny from pinned official sources (Apache-2.0). Needs git and Rust (x86_64-pc-windows-gnu or -msvc).
param([string]$Cargo = "cargo")
$ErrorActionPreference = "Stop"
$commit = "caecfc07cc1ebc5cc13337642ae7641c56455a6d"   # github.com/dkaraush/tinyasr
$models = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/e536ec4abc61625b162a37275b9bdb6b23c1cc5d/models"
$files = @{ "ko.tzf" = "90628502ceb88b0d06f7d47a0d01f2a2c5be7ff5df940050c8a58837396a24f0"
            "silero_vad.onnx" = "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13" }
$out = Join-Path (Split-Path $PSScriptRoot) "engines\tiny"
$work = Join-Path $env:PUBLIC "mn-tinyasr"   # the GNU linker cannot write to non-ASCII paths
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $out, $work | Out-Null
function Invoke-Step([scriptblock]$Step) { & $Step; if ($LASTEXITCODE) { throw "failed: $Step" } }
$env:GIT_LFS_SKIP_SMUDGE = "1"
Invoke-Step { git clone -q --filter=blob:none --no-checkout https://github.com/dkaraush/tinyasr.git $work\src }
Invoke-Step { git -C $work\src sparse-checkout set --no-cone /src/ /include/ /Cargo.toml /LICENSE /README.md }
Invoke-Step { git -C $work\src -c advice.detachedHead=false checkout -q $commit }
Push-Location $work\src
try { Invoke-Step { & $Cargo rustc -q --release --features c-api --crate-type cdylib --target-dir $work\target } } finally { Pop-Location }
Copy-Item $work\target\release\tinyasr.dll, $work\src\LICENSE $out
foreach ($name in $files.Keys) {
  $gz = Join-Path $work "$name.gz"
  (New-Object Net.WebClient).DownloadFile("$models/$name.gz", $gz)
  if ((Get-FileHash $gz -Algorithm SHA256).Hash -ne $files[$name]) { throw "checksum mismatch: $name" }
  $in = New-Object IO.Compression.GZipStream([IO.File]::OpenRead($gz), [IO.Compression.CompressionMode]::Decompress)
  $file = [IO.File]::Create((Join-Path $out $name)); $in.CopyTo($file); $file.Close(); $in.Close()
}
Remove-Item -Recurse -Force $work
Get-ChildItem $out
