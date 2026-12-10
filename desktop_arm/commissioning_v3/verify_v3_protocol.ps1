$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'v3_protocol.ps1')
$script:checks=0
function Check($v,$msg){if(!$v){throw $msg};$script:checks++}
function Reject([scriptblock]$b){$failed=$false;try{&$b|Out-Null}catch{$failed=$true};Check $failed 'Expected rejection'}
$exe='E:\ArduinoNano\Build\nano-arm-control-v3-20261206\sim_controller.exe'
$p=New-V3Simulator $exe
$script:cmds=[Collections.Generic.List[string]]::new()
$x={param($c)$script:cmds.Add($c);Send-V3Simulator $p $c}
function Advance($s,[int]$ms){Confirm-V3 $x "SIM_TICK $ms" 'OK SIM_TICK';Sync-V3 $x $s}
try{
 Confirm-V3 $x 'INFO' 'OK NANO_ARM_CONTROL V3'
 $s=Sync-V3 $x (New-V3Default)
 Check ($s.Mask -eq 0 -and $s.Cap -eq 1) 'Reset'
 $s=Invoke-V3 $x $s 'RANGE' 1 1000 650 1400
 Check ($s.Ref[1] -eq 1000 -and $s.Mask -eq 0) 'Set reference without motion'
 $s=Invoke-V3 $x $s 'LIMIT' -1 6
 $s=Invoke-V3 $x $s 'SPEED' -1 5
 foreach($a in $script:V3Axes){$s=Invoke-V3 $x $s 'MOVE' $a.Id $s.Ref[$a.Id]}
 Check ($s.Count -eq 6) 'Six active'
 $s=Invoke-V3 $x $s 'MOVE' 1 1400
 Check ($s.Pos[1] -eq 1000 -and $s.Goal[1] -eq 1400 -and $s.Moving -eq 1) 'Goal vs output'
 $s=Advance $s 1000
 Check ($s.Pos[1] -eq 1250 -and $s.Pos[2] -eq 983) 'Ramp and independent holds'
 $s=Invoke-V3 $x $s 'HALT'
 Check ($s.Goal[1] -eq 1250 -and $s.Pos[1] -eq 1250 -and $s.Mask -eq 63 -and $s.Moving -eq -1) 'HALT hold'
 Check ((Get-V3JogTarget $s 1 1) -eq 1275 -and (Get-V3JogTarget $s 1 -1) -eq 1225) 'Bounded jog'
 for($n=0;$n -lt 8;$n++){
  $target=Get-V3JogTarget $s 1 -1
  $s=Invoke-V3 $x $s 'MOVE' 1 $target
  $s=Advance $s 100
  Check ($s.Pos[1] -eq $target -and $s.Moving -eq -1) 'Continuous jog step'
 }
 $s=Invoke-V3 $x $s 'RELEASE' 1
 Check (!$s.Pos[1] -and $s.Mask -eq 61) 'Release one'
 $s=Invoke-V3 $x $s 'STOP'
 Check ($s.Mask -eq 0 -and $s.Ref[1] -eq 1191 -and $s.Hi[1] -eq 1316) 'Stop resets'
 $s=Invoke-V3 $x $s 'MOVE' 0 625
 $s=Invoke-V3 $x $s 'MOVE' 0 740
 $s=Advance $s 1200
 Check ($s.Pos[0] -eq 740) 'Edge reached'
 $s=Invoke-V3 $x $s 'WIDEN' 0 1
 Check ($s.Hi[0] -eq 765 -and $s.Pos[0] -eq 740) 'Widen no move'
 $s=Invoke-V3 $x $s 'MOVE' 0 765
 $s=Advance $s 250
 Check ($s.Pos[0] -eq 764) '20ms timing'
 $s=Advance $s 20
 Check ($s.Pos[0] -eq 765) 'No overshoot'
 $script:cmds.Clear()
 Reject {Invoke-V3 $x $s 'MOVE' 0 1200}
 Check ('GO' -notin $script:cmds -and $script:cmds[-1] -eq 'STOP') 'Invalid request no motion'
 $s=Read-V3Status (&$x 'STATUS');Assert-V3State $s (New-V3Default)
 $s=Invoke-V3 $x $s 'MOVE' 2 983
 Confirm-V3 $x 'SIM_TICK 4000' 'OK SIM_TICK'
 Reject {Sync-V3 $x $s}
 $s=Read-V3Status (&$x 'STATUS')
 Check ($s.Mask -eq 0) 'Lease expired'
 $s=Invoke-V3 $x $s 'MOVE' 5 896
 $script:failed=$false
 $fault={param($c)
  $script:cmds.Add($c)
  if($c -ceq 'GO'){$null=Send-V3Simulator $p $c;throw 'Simulated lost GO ACK'}
  Send-V3Simulator $p $c
 }
 $script:cmds.Clear()
 Reject {Invoke-V3 $fault $s 'MOVE' 5 996}
 Check (@($script:cmds|Where-Object {$_ -eq 'GO'}).Count -eq 1 -and $script:cmds[-1] -eq 'STOP') 'No uncertain GO retry'
 Check ((Read-V3Status (&$x 'STATUS')).Mask -eq 0) 'Stop on uncertainty'
 Reject {Read-V3Status 'OK STATUS MASK 0'}
 "PASS $script:checks end-to-end V3 host/sketch-simulator assertions; no serial access"
}finally{Close-V3Simulator $p}
