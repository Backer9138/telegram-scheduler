# Build the portable Windows package for TelegramScheduler.
# Requirements: Windows x64, Python 3.10+ with requirements.txt installed
# (including PyInstaller).
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$root = Split-Path -Parent $PSScriptRoot
$version = '1.0.0'
$buildRoot = Join-Path $root 'build\pyinstaller'
$guiDist = Join-Path $buildRoot 'gui-dist'
$guiWork = Join-Path $buildRoot 'gui-work'
$cliDist = Join-Path $buildRoot 'cli-dist'
$cliWork = Join-Path $buildRoot 'cli-work'
$distRoot = Join-Path $root 'dist'
$distDir = Join-Path $distRoot 'TelegramScheduler'
$zipPath = Join-Path $distRoot "TelegramScheduler-Portable-v$version.zip"
$runner = Join-Path $PSScriptRoot 'pyinstaller_runner.py'
$logPath = Join-Path $root 'build_portable.log'
$py = if ($env:PYTHON_EXE) { $env:PYTHON_EXE } else { 'python' }

$uiaPath = Join-Path $root 'tg_uia.ps1'
$examplePath = Join-Path $root 'config.example.json'
$messagesPath = Join-Path $root 'messages'
$guiEntry = Join-Path $root 'tg_sched_gui_qt.py'
$cliEntry = Join-Path $root 'tg_sched.py'

function Invoke-Logged([string[]]$Arguments) {
  $oldPreference = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $output = & $py @Arguments 2>&1 | ForEach-Object { "$_" }
  $code = $LASTEXITCODE
  $ErrorActionPreference = $oldPreference
  $output | Tee-Object -FilePath $logPath -Append | Out-Host
  if ($code -ne 0) { throw "Command failed with exit code ${code}: $py $($Arguments -join ' ')" }
}

Set-Content -Path $logPath -Value "[build] $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -Encoding UTF8

Write-Host '[1/5] Clean old outputs'
foreach ($p in @($distDir, $zipPath, $buildRoot)) {
  if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
}

Write-Host '[2/5] Build CLI executable'
$cliArgs = @(
  $runner, '--noconfirm', '--clean', '--console',
  '--name', 'TelegramSchedulerCLI',
  '--distpath', $cliDist, '--workpath', $cliWork, '--specpath', $buildRoot,
  '--paths', $root,
  '--add-data', "$uiaPath;.",
  '--add-data', "$examplePath;.",
  '--add-data', "$messagesPath;messages",
  '--collect-data', 'tzdata',
  '--hidden-import', 'PIL.ImageGrab',
  '--exclude-module', 'PySide6',
  '--exclude-module', 'tkinter',
  '--exclude-module', '_tkinter',
  '--exclude-module', 'ttkbootstrap',
  $cliEntry
)
Invoke-Logged $cliArgs

Write-Host '[3/5] Build GUI executable'
$guiArgs = @(
  $runner, '--noconfirm', '--clean', '--windowed',
  '--name', 'TelegramScheduler',
  '--distpath', $guiDist, '--workpath', $guiWork, '--specpath', $buildRoot,
  '--paths', $root,
  '--add-data', "$uiaPath;.",
  '--add-data', "$examplePath;.",
  '--add-data', "$messagesPath;messages",
  '--collect-data', 'tzdata',
  '--hidden-import', 'PIL.ImageGrab',
  '--exclude-module', 'PySide6.QtNetwork',
  '--exclude-module', 'PySide6.QtNetworkAuth',
  '--exclude-module', 'tkinter',
  '--exclude-module', '_tkinter',
  '--exclude-module', 'ttkbootstrap',
  $guiEntry
)
Invoke-Logged $guiArgs

Write-Host '[4/5] Assemble portable folder'
New-Item -ItemType Directory -Path $distDir -Force | Out-Null
$builtGui = Join-Path $guiDist 'TelegramScheduler'
$builtCli = Join-Path $cliDist 'TelegramSchedulerCLI'
Copy-Item -Path (Join-Path $builtGui '*') -Destination $distDir -Recurse -Force
$distCli = Join-Path $distDir 'cli'
New-Item -ItemType Directory -Path $distCli -Force | Out-Null
Copy-Item -Path (Join-Path $builtCli '*') -Destination $distCli -Recurse -Force
foreach ($name in @('README.md', 'README.en.md', 'README.zh-CN.md', 'requirements.txt', 'config.example.json')) {
  Copy-Item -LiteralPath (Join-Path $root $name) -Destination (Join-Path $distDir $name) -Force
}
Copy-Item -LiteralPath $messagesPath -Destination (Join-Path $distDir 'messages') -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'screenshots') -Destination (Join-Path $distDir 'screenshots') -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'packaging\firewall_block.ps1') -Destination (Join-Path $distDir 'firewall_block.ps1') -Force

# Make sure no personal/runtime data is shipped.
$privateNames = @('config.json', 'state.json', 'ui_prefs.json', 'logs', 'logs-test', '.inspect-logs', '__pycache__')
foreach ($container in @($distDir, $distCli)) {
  foreach ($name in $privateNames) {
    $target = Join-Path $container $name
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
  }
}

# Remove Qt's generic TUIO touch-input plugin and its QtNetwork dependency. The
# plugin opens a QUdpSocket listener at startup, which makes Windows Firewall
# prompt even though TelegramScheduler itself never uses the network.
$networkOnlyFiles = @(
  (Join-Path $distDir '_internal\PySide6\plugins\generic\qtuiotouchplugin.dll'),
  (Join-Path $distDir '_internal\PySide6\Qt6Network.dll')
)
foreach ($target in $networkOnlyFiles) {
  if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force }
}

Write-Host '[5/5] Create portable ZIP'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zipCreated = $false
for ($attempt = 1; $attempt -le 15; $attempt++) {
  try {
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
      $distDir, $zipPath,
      [System.IO.Compression.CompressionLevel]::Optimal, $false)
    $zipCreated = $true
    break
  } catch {
    Write-Warning "ZIP attempt $attempt failed: $($_.Exception.Message)"
    Start-Sleep -Seconds 2
  }
}
if (-not $zipCreated) { throw "Could not create $zipPath (file may be locked by antivirus)" }

$zipFile = Get-Item -LiteralPath $zipPath
$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
Write-Host "Portable ZIP: $($zipFile.FullName)"
Write-Host "Size: $($zipFile.Length) bytes ($([math]::Round($zipFile.Length / 1MB, 1)) MB)"
Write-Host "SHA256: $hash"
