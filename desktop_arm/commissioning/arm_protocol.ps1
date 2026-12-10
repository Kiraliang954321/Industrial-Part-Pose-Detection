# Shared manual-console protocol. No serial access on import.
$script:ArmAxes=@(
 [pscustomobject]@{Id=0;Name='转台';Pin=5;Wire='短橙';Home=625;Lo=550;Hi=740}
 [pscustomobject]@{Id=1;Name='第一关节';Pin=11;Wire='短蓝';Home=1191;Lo=1066;Hi=1316}
 [pscustomobject]@{Id=2;Name='第二关节';Pin=6;Wire='黄色';Home=983;Lo=858;Hi=1108}
 [pscustomobject]@{Id=3;Name='第三关节';Pin=8;Wire='绿色';Home=1129;Lo=1004;Hi=1254}
 [pscustomobject]@{Id=4;Name='第四关节';Pin=12;Wire='长蓝';Home=1045;Lo=922;Hi=1167}
 [pscustomobject]@{Id=5;Name='夹爪';Pin=10;Wire='长橙';Home=896;Lo=749;Hi=1044}
)
function ConvertFrom-ArmStatus([string]$Response) {
 if($Response -cnotmatch '^OK STATUS (IDLE|ARMED|PULSING) LAST ((?:[0-9]+ ){5}[0-9]+) ATTACHED ([01])$'){throw "Invalid status: $Response"}
 $mode=$Matches[1];$attached=[int]$Matches[3];$last=[int[]]($Matches[2].Split(' '))
 if(($mode -ceq 'PULSING') -ne ($attached -eq 1)){throw 'Inconsistent attached state'}
 for($i=0;$i -lt 6;$i++){
   $a=$script:ArmAxes[$i]
   if($last[$i] -ne 0 -and ($last[$i] -lt $a.Lo -or $last[$i] -gt $a.Hi)){throw 'Invalid target history'}
 }
 [pscustomobject]@{Mode=$mode;Last=$last;Attached=$attached}
}
function Assert-ArmTarget([int]$Axis,[int]$Target,[int[]]$Last){
 if($Axis -lt 0 -or $Axis -gt 5 -or $Last.Count -ne 6){throw 'Invalid axis/history'}
 $a=$script:ArmAxes[$Axis];$prev=$Last[$Axis]
 if($Target -lt $a.Lo -or $Target -gt $a.Hi){throw 'Target outside firmware window'}
 if($prev -eq 0 -and $Target -ne $a.Home){throw 'First command must use reference target'}
 if($prev -ne 0 -and [Math]::Abs($Target-$prev) -gt 25){throw 'Step exceeds 25 us'}
}
function Assert-ArmIdle($Status,[int[]]$Expected){
 if($Status.Mode -cne 'IDLE' -or $Status.Attached -ne 0 -or ($Status.Last -join ',') -cne ($Expected -join ',')){throw 'Unexpected state/history; do not retry'}
}
function Invoke-ArmStep([scriptblock]$Exchange,[int]$Axis,[int]$Target,[int[]]$Expected,[scriptblock]$Wait={Start-Sleep -Milliseconds 450}){
 Assert-ArmTarget $Axis $Target $Expected
 try{
   Assert-ArmIdle (ConvertFrom-ArmStatus (& $Exchange 'STATUS')) $Expected
   if((& $Exchange "ARM $Axis $Target") -cne "OK ARM $Axis $Target"){throw 'ARM refused'}
   if((& $Exchange 'GO') -cne "OK GO $Axis $Target"){throw 'GO result uncertain; cut power'}
   & $Wait
   $next=[int[]]$Expected.Clone();$next[$Axis]=$Target
   $status=ConvertFrom-ArmStatus (& $Exchange 'STATUS')
   Assert-ArmIdle $status $next
   return $status
 }catch{
   try{$null=& $Exchange 'STOP'}catch{}
   throw
 }
}
