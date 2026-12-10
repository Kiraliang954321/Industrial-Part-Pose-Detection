param(
  [string]$Port = 'COM9',
  [switch]$ConfirmDisconnected,
  [string]$ReportPath
)
$ErrorActionPreference = 'Stop'
if (-not $ConfirmDisconnected) {
  throw 'Unplug servo signal and external power first. This test emits unloaded D10 pulses.'
}
if ($ReportPath -and (Test-Path -LiteralPath $ReportPath)) { throw 'Report already exists' }
$s = [System.IO.Ports.SerialPort]::new($Port,115200,[System.IO.Ports.Parity]::None,8,[System.IO.Ports.StopBits]::One)
$s.ReadTimeout=1800; $s.WriteTimeout=1800; $s.NewLine="`n"; $s.DtrEnable=$true
$checks=[System.Collections.Generic.List[object]]::new()
function Check([string]$command,[string]$expect) {
  $s.WriteLine($command)
  $actual=$s.ReadLine().TrimEnd("`r")
  if($actual -ne $expect){throw "Command '$command': expected '$expect', got '$actual'"}
  $checks.Add([ordered]@{command=$command;response=$actual;pass=$true})
}
function Status([string]$mode,[int]$last,[int]$attached){
  Check 'STATUS' "OK STATUS $mode LAST_US $last ATTACHED $attached"
}
function Burst([int]$target){
  Check 'ARM' 'OK ARM'
  Check "PULSE $target" 'OK PULSE'
  Status 'PULSING' $target 1
  Start-Sleep -Milliseconds 420
  Status 'IDLE' $target 0
}
try {
  $s.Open()
  Start-Sleep -Milliseconds 2500
  $s.DiscardInBuffer()
  Check 'INFO' 'OK NANO_GRIP_PROBE V1 D10 BENCH_ONLY'
  Status 'IDLE' 0 0
  Check 'PULSE 1500' 'ERR NOT_ARMED'
  Check 'ARM' 'OK ARM'
  Status 'ARMED' 0 0
  Check 'PULSE 1510' 'ERR FIRST_CENTER'
  Status 'IDLE' 0 0
  Check 'ARM' 'OK ARM'
  Start-Sleep -Milliseconds 5200
  Status 'IDLE' 0 0
  Check 'PULSE 1500' 'ERR NOT_ARMED'
  Burst 1500
  Check 'PULSE 1500' 'ERR NOT_ARMED'
  Check 'ARM' 'OK ARM'
  Check 'PULSE 1530' 'ERR STEP_LIMIT'
  Status 'IDLE' 1500 0
  Check 'ARM' 'OK ARM'
  Check 'PULSE 1501' 'ERR RANGE'
  Check 'ARM' 'OK ARM'
  Check 'PULSE 9999' 'ERR RANGE'
  Check 'ARM' 'OK ARM'
  Check 'PULSE -100' 'ERR BAD_PULSE'
  foreach($v in @(1510,1520,1530,1540,1550)){Burst $v}
  Check 'ARM' 'OK ARM'
  Check 'PULSE 1560' 'ERR RANGE'
  Status 'IDLE' 1550 0
  Check 'ARM' 'OK ARM'
  Check 'PULSE 1540' 'OK PULSE'
  Check 'STOP' 'OK STOP'
  Status 'IDLE' 1540 0
  Check 'ARM' 'OK ARM'
  Check ('x'*50) 'ERR BAD_LINE'
  Status 'IDLE' 1540 0
  Check 'ARM' 'OK ARM'
  Check 'NOPE' 'ERR UNKNOWN_COMMAND'
  Status 'IDLE' 1540 0
  Check 'STOP' 'OK STOP'
  $report=[ordered]@{port=$Port;pass=$true;checks=$checks.Count;scope='USB only, disconnected signal and servo power; firmware-reported states, not measured waveform';physical_motion_tested=$false;physical_gate='CLOSED';details=$checks}
  $json=$report|ConvertTo-Json -Depth 6
  if($ReportPath){[IO.File]::WriteAllText($ReportPath,$json,[Text.UTF8Encoding]::new($false))}
  Write-Output "PASS $($checks.Count) serial checks"
}finally{
  if($s.IsOpen){try{$s.WriteLine('STOP')}catch{};$s.Close()}
  $s.Dispose()
}
