# Factory reference pose helper. No device access on import.
# Source: factory-joint-parameters.json recovered from original Nano flash (2026-12-05).
$script:FactoryReference=@(
 [pscustomobject]@{Id=0;Pin=5;Us=625;LogicalDeg=30}
 [pscustomobject]@{Id=1;Pin=11;Us=1191;LogicalDeg=130}
 [pscustomobject]@{Id=2;Pin=6;Us=983;LogicalDeg=80}
 [pscustomobject]@{Id=3;Pin=8;Us=1129;LogicalDeg=115}
 [pscustomobject]@{Id=4;Pin=12;Us=1045;LogicalDeg=90}
 [pscustomobject]@{Id=5;Pin=10;Us=896;LogicalDeg=60}
)
function Get-FactoryPosePlan($Status,[int]$Step=25){
 if($Step -lt 1 -or $Step -gt 25){throw 'Invalid step'}
 if($Status.Mode -ceq 'ARMED'){throw 'Controller already armed'}
 $done=0
 foreach($a in $script:FactoryReference){
  if(($Status.Mask -band (1 -shl $a.Id)) -and $Status.Last[$a.Id] -eq $a.Us){$done++}
 }
 if($done -eq 6){return [pscustomobject]@{Done=$done;Kind='COMPLETE';Axis=-1;Target=0}}
 # First adjust already-held axes, then attach the next released axis in factory table order.
 # This is a candidate command, not a collision-checked trajectory.
 foreach($a in $script:FactoryReference){
  $p=$Status.Last[$a.Id]
  if($p -ne 0 -and $p -ne $a.Us){
   $v=$p+[Math]::Sign($a.Us-$p)*[Math]::Min($Step,[Math]::Abs($a.Us-$p))
   return [pscustomobject]@{Done=$done;Kind='ADJUST';Axis=$a.Id;Target=$v}
  }
 }
 if($Status.Count -ge $Status.Cap){return [pscustomobject]@{Done=$done;Kind='CAPACITY';Axis=-1;Target=0}}
 foreach($a in $script:FactoryReference){
  if(!$Status.Last[$a.Id]){return [pscustomobject]@{Done=$done;Kind='ENABLE';Axis=$a.Id;Target=$a.Us}}
 }
 throw 'Inconsistent pose state'
}
function New-PoseSnapshot($Status,[string]$Note){
 if($Status.Mode -cne 'HOLDING' -or $Status.Mask -ne 63 -or $Status.Count -ne 6){throw 'A complete held target set is required'}
 [ordered]@{schema='arm_pose_reference_v1';captured_at=(Get-Date).ToString('o');physical_gate='CLOSED';source='operator-reviewed commanded targets, no measured position feedback';targets_us=[int[]]$Status.Last.Clone();mask=$Status.Mask;note=$Note;automatic_replay_allowed=$false}
}
