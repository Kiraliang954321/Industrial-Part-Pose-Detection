param([switch]$VerifyOnly)
$ErrorActionPreference='Stop'
$build='E:\ArduinoNano\Build\nano-arm-control-v3-20261206\avr'
$hex='nano_arm_control_v3.ino.hex'
$factory='E:\ArduinoNano\Backup\nano-com9-20261205'
$av='E:\ArduinoNano\data\packages\arduino\tools\avrdude\8.0.0-arduino1\bin\avrdude.exe'
$conf='E:\ArduinoNano\data\packages\arduino\tools\avrdude\8.0.0-arduino1\etc\avrdude.conf'
if((Get-FileHash "$build\$hex").Hash -ne '8ED519A21852BEFD55924B950DF1EE9277F64B87FA95854F9F42FE154EB5E461'){throw 'Firmware checksum mismatch'}
foreach($f in @('factory-flash-1.bin','factory-flash-2.bin')){
 if((Get-FileHash "$factory\$f").Hash -ne 'B29935502FA77061C98EB2B66D56FE09E303709CD521D82B33A630FD87A064F0'){throw 'Original backup mismatch'}
}
if(!(Test-Path $av) -or !(Test-Path $conf)){throw 'Upload tools missing'}
if($VerifyOnly){'PASS installer prerequisites; no device access';return}
Write-Host '断开外部5V舵机电源，拔掉舵机信号线，保持 Nano USB 连接；关闭其他串口程序。'
if((Read-Host '确认已断电、信号已拔出后输入 FLASH') -cne 'FLASH'){'取消，未烧录';return}
$dev=pnputil /enum-devices /connected /instanceid 'USB\VID_1A86&PID_7523\6&1c21cc97&0&3'
if(($dev -join "`n") -notmatch 'USB-SERIAL CH340 \(COM9\)'){throw 'Expected Nano not on COM9'}
$report='E:\ArduinoNano\Backup\nano-arm-control-v3-'+(Get-Date -Format yyyyMMdd-HHmmss)
New-Item -ItemType Directory $report|Out-Null
Push-Location $build
try{
 & $av -C $conf -p m328p -c arduino -P COM9 -b 115200 -D -U "flash:w:${hex}:i" 2>&1|Tee-Object -FilePath "$report\upload.log"
 if($LASTEXITCODE -ne 0){throw 'Upload failed; keep 5V off; do not retry automatically'}
}finally{Pop-Location}
$s=[IO.Ports.SerialPort]::new('COM9',115200,[IO.Ports.Parity]::None,8,[IO.Ports.StopBits]::One)
$s.ReadTimeout=1500;$s.WriteTimeout=1500;$s.NewLine="`n";$s.DtrEnable=$true
$rows=[System.Collections.Generic.List[object]]::new()
try{
 $s.Open();Start-Sleep -Milliseconds 2500;$s.DiscardInBuffer()
 $expect=[ordered]@{INFO='OK NANO_ARM_CONTROL V3';STATUS='OK STATUS MASK 0 CAP 1 MOV -1 ARM 0 SPEED 2 POS 0 0 0 0 0 0 GOAL 0 0 0 0 0 0 LO 550 1066 858 1004 922 749 HI 740 1316 1108 1254 1167 1044 REF 625 1191 983 1129 1045 896';HALT='OK HALT';STOP='OK STOP'}
 foreach($cmd in $expect.Keys){
  $s.WriteLine($cmd);$r=$s.ReadLine().TrimEnd("`r");Write-Host "$cmd => $r"
  if($r -cne $expect[$cmd]){throw 'Idle check failed; keep 5V off'}
  $rows.Add([ordered]@{command=$cmd;response=$r})
 }
 $s.WriteLine('STATUS');if($s.ReadLine().TrimEnd("`r") -cne $expect.STATUS){throw 'Final idle check failed'}
}finally{if($s.IsOpen){try{$s.WriteLine('STOP')}catch{};$s.Close()};$s.Dispose()}
Push-Location $report
try{
 & $av -C $conf -p m328p -c arduino -P COM9 -b 115200 -n -A -U 'flash:r:readback.bin:r' 2>&1|Tee-Object -FilePath readback.log
 if($LASTEXITCODE -ne 0){throw 'Readback failed'}
 $a=[IO.File]::ReadAllBytes("$factory\factory-flash-1.bin");$b=[IO.File]::ReadAllBytes((Join-Path $report 'readback.bin'))
 if($a.Length -ne 32768 -or $b.Length -ne 32768){throw 'Unexpected readback size'}
 for($i=30720;$i -lt 32768;$i++){if($a[$i] -ne $b[$i]){throw 'Boot region changed'}}
 [ordered]@{idle_checks=$rows;final_idle=$true;boot_region_unchanged=$true;valid_motion_commands_sent=0;readback_sha256=(Get-FileHash readback.bin).Hash}|ConvertTo-Json -Depth 6|Set-Content 'verification.json' -Encoding utf8
}finally{Pop-Location}
Write-Host '安装完成，六轴均未输出。保持外部5V断开，拔掉USB后再接线。'
