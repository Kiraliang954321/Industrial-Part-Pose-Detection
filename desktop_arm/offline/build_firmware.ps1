param(
    [string]$Cli = 'arduino-cli',
    [string]$CliConfig,
    [string]$Out
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if (!$Out) { $Out = Join-Path $project ('runs/arm-station/avr-' + [guid]::NewGuid().ToString('N').Substring(0,8)) }
if (Test-Path -LiteralPath $Out) { throw 'Choose a new output directory' }
$argsList = @()
if ($CliConfig) { $argsList += @('--config-file', (Resolve-Path -LiteralPath $CliConfig).Path) }
& $Cli @argsList compile --fqbn 'arduino:avr:nano:cpu=atmega328' --output-dir $Out (Join-Path $project 'desktop_arm/firmware/nano_arm_control_v3')
if ($LASTEXITCODE -ne 0) { throw 'AVR compile failed' }
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Out 'nano_arm_control_v3.ino.hex') | Format-List
