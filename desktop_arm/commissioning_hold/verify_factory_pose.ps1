$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'hold_protocol.ps1')
. (Join-Path $PSScriptRoot 'factory_pose.ps1')
$script:checks=0
function Check($v,$m){if(!$v){throw $m};$script:checks++}
function Reject([scriptblock]$b){$failed=$false;try{&$b|Out-Null}catch{$failed=$true};Check $failed 'Expected rejection'}
$expected=@(625,1191,983,1129,1045,896)
for($i=0;$i -lt 6;$i++){
 Check ($script:FactoryReference[$i].Us -eq $expected[$i] -and $script:FactoryReference[$i].Us -eq $script:ArmAxes[$i].Home -and $script:FactoryReference[$i].Pin -eq $script:ArmAxes[$i].Pin) 'Reference mismatch'
}
$s=ConvertFrom-HoldStatus 'OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 1'
$p=Get-FactoryPosePlan $s
Check ($p.Kind -eq 'ENABLE' -and $p.Axis -eq 0 -and $p.Target -eq 625 -and $p.Done -eq 0) 'First candidate'
$s=ConvertFrom-HoldStatus 'OK STATUS HOLDING LAST 625 0 0 0 0 0 MASK 1 LIMIT 1'
$p=Get-FactoryPosePlan $s
Check ($p.Kind -eq 'CAPACITY' -and $p.Done -eq 1) 'Cap respected'
$s=ConvertFrom-HoldStatus 'OK STATUS HOLDING LAST 650 0 0 0 0 0 MASK 1 LIMIT 1'
$p=Get-FactoryPosePlan $s 10
Check ($p.Kind -eq 'ADJUST' -and $p.Axis -eq 0 -and $p.Target -eq 640) 'Positive error adjustment'
$s=ConvertFrom-HoldStatus 'OK STATUS HOLDING LAST 620 0 0 0 0 0 MASK 1 LIMIT 1'
$p=Get-FactoryPosePlan $s 25
Check ($p.Target -eq 625) 'No overshoot'
Reject {Get-FactoryPosePlan $s 26}
Reject {Get-FactoryPosePlan (ConvertFrom-HoldStatus 'OK STATUS ARMED LAST 0 0 0 0 0 0 MASK 0 LIMIT 6')}
Reject {New-PoseSnapshot $s 'partial'}
# Exercise each candidate through the actual host protocol with a simulated controller.
$script:last=[int[]]@(0,0,0,0,0,0);$script:mask=0;$script:pending=$null;$script:cmds=[Collections.Generic.List[string]]::new()
$exchange={
 param([string]$c)
 $script:cmds.Add($c)
 if($c -eq 'PING'){return 'OK PING'}
 if($c -eq 'STATUS'){$mode=if($script:mask){'HOLDING'}else{'IDLE'};return "OK STATUS $mode LAST $($script:last -join ' ') MASK $script:mask LIMIT 6"}
 if($c -match '^ARM ([0-5]) ([0-9]+)$'){$script:pending=@([int]$Matches[1],[int]$Matches[2]);return "OK $c"}
 if($c -eq 'GO'){
  $i=$script:pending[0];$v=$script:pending[1]
  $script:last[$i]=$v;$script:mask=$script:mask -bor (1 -shl $i)
  return "OK GO $i $v"
 }
 if($c -eq 'STOP'){return 'OK STOP'}
 throw "Unexpected command $c"
}
$s=ConvertFrom-HoldStatus 'OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 6'
foreach($i in 0..5){
 $before=$script:cmds.Count
 $p=Get-FactoryPosePlan $s
 Check ($script:cmds.Count -eq $before) 'Preview must not transmit'
 Check ($p.Kind -eq 'ENABLE' -and $p.Axis -eq $i -and $p.Target -eq $expected[$i]) 'Factory sequence'
 $s=Invoke-HoldStep $exchange $p.Axis $p.Target $s
 Check ($s.Count -eq $i+1 -and $s.Last[$i] -eq $expected[$i]) 'One explicit step'
}
Check (@($script:cmds|Where-Object {$_ -eq 'GO'}).Count -eq 6) 'One GO per click'
$p=Get-FactoryPosePlan $s
Check ($p.Kind -eq 'COMPLETE' -and $p.Done -eq 6) 'Complete set'
$snap=New-PoseSnapshot $s 'simulated only'
Check (($snap.targets_us -join ',') -eq ($expected -join ',') -and !$snap.automatic_replay_allowed -and $snap.physical_gate -eq 'CLOSED') 'Snapshot boundaries'
$s.Last[0]=700
Check ($snap.targets_us[0] -eq 625) 'Snapshot independent copy'
"PASS $script:checks factory pose assertions; no serial access"
