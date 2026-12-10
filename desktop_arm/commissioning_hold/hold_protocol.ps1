# Hold console protocol; no serial access on import.
. (Join-Path $PSScriptRoot '../commissioning/arm_protocol.ps1')
function ConvertFrom-HoldStatus([string]$Response){
 if($Response -cnotmatch '^OK STATUS (IDLE|ARMED|HOLDING) LAST ((?:[0-9]+ ){5}[0-9]+) MASK ([0-9]+) LIMIT ([1-6])$'){throw "Invalid hold status: $Response"}
 $mode=$Matches[1];$last=[int[]]($Matches[2].Split(' '));$mask=[int]$Matches[3];$cap=[int]$Matches[4]
 if($mask -gt 63){throw 'Invalid mask'}
 if(($mode -ceq 'IDLE' -and $mask -ne 0) -or ($mode -ceq 'HOLDING' -and $mask -eq 0)){throw 'Inconsistent state'}
 $count=0
 for($i=0;$i -lt 6;$i++){
  $on=($mask -band (1 -shl $i)) -ne 0
  $a=$script:ArmAxes[$i]
  if($on){$count++;if($last[$i] -lt $a.Lo -or $last[$i] -gt $a.Hi){throw 'Invalid active target'}}
  elseif($last[$i] -ne 0){throw 'Inactive target must be zero'}
 }
 if($count -gt $cap){throw 'Active count exceeds limit'}
 [pscustomobject]@{Mode=$mode;Last=$last;Mask=$mask;Cap=$cap;Count=$count}
}
function Assert-HoldStatus($Actual,$Expected){
 if($Actual.Mode -ceq 'ARMED' -or $Actual.Mask -ne $Expected.Mask -or $Actual.Cap -ne $Expected.Cap -or ($Actual.Last -join ',') -cne ($Expected.Last -join ',')){throw 'Unexpected controller state; do not retry'}
}
function Invoke-HoldStep([scriptblock]$Exchange,[int]$Axis,[int]$Target,$Expected){
 Assert-ArmTarget $Axis $Target $Expected.Last
 if(!$Expected.Last[$Axis] -and $Expected.Count -ge $Expected.Cap){throw 'Hold count limit'}
 try{
  if((& $Exchange 'PING') -cne 'OK PING'){throw 'Heartbeat failed'}
  Assert-HoldStatus (ConvertFrom-HoldStatus (& $Exchange 'STATUS')) $Expected
  if((& $Exchange "ARM $Axis $Target") -cne "OK ARM $Axis $Target"){throw 'ARM refused'}
  if((& $Exchange 'GO') -cne "OK GO $Axis $Target"){throw 'GO result uncertain'}
  $next=[int[]]$Expected.Last.Clone();$next[$Axis]=$Target
  $actual=ConvertFrom-HoldStatus (& $Exchange 'STATUS')
  Assert-HoldStatus $actual ([pscustomobject]@{Last=$next;Mask=($Expected.Mask -bor (1 -shl $Axis));Cap=$Expected.Cap})
  return $actual
 }catch{try{$null=& $Exchange 'STOP'}catch{};throw}
}
function Invoke-HoldRelease([scriptblock]$Exchange,[int]$Axis,$Expected){
 if($Axis -lt 0 -or $Axis -gt 5 -or !$Expected.Last[$Axis]){throw 'Axis not active'}
 try{
  if((& $Exchange 'PING') -cne 'OK PING'){throw 'Heartbeat failed'}
  Assert-HoldStatus (ConvertFrom-HoldStatus (& $Exchange 'STATUS')) $Expected
  if((& $Exchange "RELEASE $Axis") -cne "OK RELEASE $Axis"){throw 'Release failed'}
  $next=[int[]]$Expected.Last.Clone();$next[$Axis]=0
  $actual=ConvertFrom-HoldStatus (& $Exchange 'STATUS')
  Assert-HoldStatus $actual ([pscustomobject]@{Last=$next;Mask=($Expected.Mask -band (-bnot (1 -shl $Axis)));Cap=$Expected.Cap})
  return $actual
 }catch{try{$null=& $Exchange 'STOP'}catch{};throw}
}
function Invoke-HoldLimit([scriptblock]$Exchange,[int]$Limit,$Expected){
 if($Limit -lt 1 -or $Limit -gt 6 -or $Expected.Mask){throw 'Limit can only change while released'}
 try{
  if((& $Exchange 'PING') -cne 'OK PING'){throw 'Heartbeat failed'}
  Assert-HoldStatus (ConvertFrom-HoldStatus (& $Exchange 'STATUS')) $Expected
  if((& $Exchange "LIMIT $Limit") -cne "OK LIMIT $Limit"){throw 'Limit refused'}
  $s=ConvertFrom-HoldStatus (& $Exchange 'STATUS')
  Assert-HoldStatus $s ([pscustomobject]@{Last=$Expected.Last;Mask=0;Cap=$Limit})
  return $s
 }catch{try{$null=& $Exchange 'STOP'}catch{};throw}
}
