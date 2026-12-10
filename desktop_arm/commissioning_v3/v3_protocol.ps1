# V3 host protocol, also used by the real-sketch PC simulator.
$script:V3Axes=@(
 [pscustomobject]@{Id=0;Name='转台';Pin=5;FactoryLo=510;HardLo=544;HardHi=1200;Home=625;StartLo=550;StartHi=740}
 [pscustomobject]@{Id=1;Name='第一关节';Pin=11;FactoryLo=650;HardLo=650;HardHi=1400;Home=1191;StartLo=1066;StartHi=1316}
 [pscustomobject]@{Id=2;Name='第二关节';Pin=6;FactoryLo=650;HardLo=650;HardHi=1400;Home=983;StartLo=858;StartHi=1108}
 [pscustomobject]@{Id=3;Name='第三关节';Pin=8;FactoryLo=650;HardLo=650;HardHi=1400;Home=1129;StartLo=1004;StartHi=1254}
 [pscustomobject]@{Id=4;Name='第四关节';Pin=12;FactoryLo=800;HardLo=800;HardHi=1290;Home=1045;StartLo=922;StartHi=1167}
 [pscustomobject]@{Id=5;Name='夹爪';Pin=10;FactoryLo=700;HardLo=700;HardHi=1290;Home=896;StartLo=749;StartHi=1044}
)
function New-V3Default {
 [pscustomobject]@{Mask=0;Cap=1;Moving=-1;Armed=0;Speed=2;Pos=[int[]]@(0,0,0,0,0,0);Goal=[int[]]@(0,0,0,0,0,0);Lo=[int[]]@($script:V3Axes.StartLo);Hi=[int[]]@($script:V3Axes.StartHi);Ref=[int[]]@($script:V3Axes.Home);Count=0}
}
function Copy-V3State($s){
 [pscustomobject]@{Mask=$s.Mask;Cap=$s.Cap;Moving=$s.Moving;Armed=$s.Armed;Speed=$s.Speed;Pos=[int[]]$s.Pos.Clone();Goal=[int[]]$s.Goal.Clone();Lo=[int[]]$s.Lo.Clone();Hi=[int[]]$s.Hi.Clone();Ref=[int[]]$s.Ref.Clone();Count=$s.Count}
}
function Read-V3Status([string]$line){
 $six='((?:[0-9]{1,4} ){5}[0-9]{1,4})'
 $rx='^OK STATUS MASK ([0-9]{1,2}) CAP ([1-6]) MOV (-1|[0-5]) ARM ([01]) SPEED ([1-5]) POS '+$six+' GOAL '+$six+' LO '+$six+' HI '+$six+' REF '+$six+'$'
 if($line -cnotmatch $rx){throw "Malformed STATUS: $line"}
 $s=[pscustomobject]@{Mask=[int]$Matches[1];Cap=[int]$Matches[2];Moving=[int]$Matches[3];Armed=[int]$Matches[4];Speed=[int]$Matches[5];Pos=[int[]]($Matches[6].Split(' '));Goal=[int[]]($Matches[7].Split(' '));Lo=[int[]]($Matches[8].Split(' '));Hi=[int[]]($Matches[9].Split(' '));Ref=[int[]]($Matches[10].Split(' '));Count=0}
 if($s.Mask -gt 63){throw 'Invalid active mask'}
 $moving=-1
 foreach($a in $script:V3Axes){
  $i=$a.Id
  if($s.Lo[$i] -lt $a.HardLo -or $s.Hi[$i] -gt $a.HardHi -or $s.Lo[$i] -ge $s.Hi[$i] -or $s.Ref[$i] -lt $s.Lo[$i] -or $s.Ref[$i] -gt $s.Hi[$i]){throw 'Invalid calibration state'}
  if($s.Mask -band (1 -shl $i)){
   $s.Count++
   if($s.Pos[$i] -lt $s.Lo[$i] -or $s.Pos[$i] -gt $s.Hi[$i] -or $s.Goal[$i] -lt $s.Lo[$i] -or $s.Goal[$i] -gt $s.Hi[$i]){throw 'Invalid active position/goal'}
   if($s.Pos[$i] -ne $s.Goal[$i]){if($moving -ne -1){throw 'Multiple moving axes'};$moving=$i}
  }elseif($s.Pos[$i] -ne 0 -or $s.Goal[$i] -ne 0){throw 'Inactive output not zero'}
 }
 if($s.Count -gt $s.Cap -or $s.Moving -ne $moving -or ($s.Armed -and $s.Moving -ne -1)){throw 'Inconsistent state'}
 return $s
}
function Assert-V3State($actual,$expected){
 if($actual.Armed -or $actual.Mask -ne $expected.Mask -or $actual.Cap -ne $expected.Cap -or $actual.Speed -ne $expected.Speed){throw 'Controller state changed'}
 foreach($key in @('Lo','Hi','Ref','Goal')){
  if(($actual.$key -join ',') -cne ($expected.$key -join ',')){throw "Unexpected $key"}
 }
 for($i=0;$i -lt 6;$i++){
  $from=$expected.Pos[$i];$to=$expected.Goal[$i];$p=$actual.Pos[$i]
  if($p -lt [Math]::Min($from,$to) -or $p -gt [Math]::Max($from,$to)){throw 'Unexpected output progression'}
 }
}
function Confirm-V3([scriptblock]$x,[string]$command,[string]$reply){
 $r=& $x $command
 if($r -cne $reply){throw "$command failed: $r"}
}
function Sync-V3([scriptblock]$x,$expected){
 Confirm-V3 $x 'PING' 'OK PING'
 $s=Read-V3Status (& $x 'STATUS')
 Assert-V3State $s $expected
 return $s
}
function Invoke-V3([scriptblock]$x,$expected,[string]$kind,[int]$axis=-1,[int]$value=0,[int]$low=0,[int]$high=0){
 try{
  if($kind -ceq 'STOP'){
   Confirm-V3 $x 'STOP' 'OK STOP'
   $s=Read-V3Status (& $x 'STATUS');Assert-V3State $s (New-V3Default)
   return $s
  }
  $s=Sync-V3 $x $expected
  $next=Copy-V3State $s
  if($kind -ceq 'HALT'){
   Confirm-V3 $x 'HALT' 'OK HALT'
   $r=Read-V3Status (& $x 'STATUS')
   if($r.Moving -ne -1){throw 'HALT not settled'}
   for($i=0;$i -lt 6;$i++){
    if($r.Pos[$i] -lt [Math]::Min($s.Pos[$i],$s.Goal[$i]) -or $r.Pos[$i] -gt [Math]::Max($s.Pos[$i],$s.Goal[$i])){throw 'HALT output outside prior path'}
    $next.Goal[$i]=$next.Pos[$i]=$r.Pos[$i]
   }
   Assert-V3State $r $next;return $r
  }
  if($s.Moving -ne -1){throw 'Wait for ramp or HALT first'}
  if($kind -in @('MOVE','WIDEN','RANGE','RELEASE') -and ($axis -lt 0 -or $axis -gt 5)){throw 'Invalid axis'}
  switch -CaseSensitive ($kind){
   'MOVE' {
    if($value -lt $s.Lo[$axis] -or $value -gt $s.Hi[$axis]){throw 'Outside current window'}
    if(!$s.Pos[$axis]){
     if($value -ne $s.Ref[$axis] -or $s.Count -ge $s.Cap){throw 'First reference or capacity'}
     $next.Pos[$axis]=$value;$next.Mask=$s.Mask -bor (1 -shl $axis)
    }
    $next.Goal[$axis]=$value
    Confirm-V3 $x "ARM $axis $value" 'OK ARM'
    Confirm-V3 $x 'GO' 'OK GO'
   }
   'WIDEN' {
    if(!$s.Pos[$axis] -or $value -notin @(0,1)){throw 'Invalid widening'}
    $a=$script:V3Axes[$axis]
    if($value -eq 0){
     if($s.Pos[$axis] -ne $s.Lo[$axis] -or $s.Lo[$axis] -eq $a.HardLo){throw 'Not at expandable low boundary'}
     $next.Lo[$axis]=[Math]::Max($a.HardLo,$s.Lo[$axis]-25)
    }else{
     if($s.Pos[$axis] -ne $s.Hi[$axis] -or $s.Hi[$axis] -eq $a.HardHi){throw 'Not at expandable high boundary'}
     $next.Hi[$axis]=[Math]::Min($a.HardHi,$s.Hi[$axis]+25)
    }
    Confirm-V3 $x "WIDEN $axis $value" 'OK WIDEN'
   }
   'RANGE' {
    $a=$script:V3Axes[$axis]
    if($s.Mask -or $low -lt $a.HardLo -or $high -gt $a.HardHi -or $low -ge $high -or $value -lt $low -or $value -gt $high){throw 'Invalid verified range or axes active'}
    $next.Lo[$axis]=$low;$next.Hi[$axis]=$high;$next.Ref[$axis]=$value
    Confirm-V3 $x "RANGE $axis $low $high $value" 'OK RANGE'
   }
   'LIMIT' {
    if($s.Mask -or $value -lt 1 -or $value -gt 6){throw 'Invalid capacity'}
    $next.Cap=$value;Confirm-V3 $x "LIMIT $value" 'OK LIMIT'
   }
   'SPEED' {
    if($value -lt 1 -or $value -gt 5){throw 'Invalid speed'}
    $next.Speed=$value;Confirm-V3 $x "SPEED $value" 'OK SPEED'
   }
   'RELEASE' {
    if(!$s.Pos[$axis]){throw 'Already released'}
    $next.Pos[$axis]=$next.Goal[$axis]=0;$next.Mask=$s.Mask -band (-bnot (1 -shl $axis))
    Confirm-V3 $x "RELEASE $axis" 'OK RELEASE'
   }
   default {throw 'Invalid operation'}
  }
  $r=Read-V3Status (& $x 'STATUS');Assert-V3State $r $next;return $r
 }catch{
  try{$null=& $x 'STOP'}catch{}
  throw
 }
}
function Get-V3JogTarget($s,[int]$axis,[int]$direction){
 if($axis -lt 0 -or $axis -gt 5 -or $direction -notin @(-1,1) -or !$s.Pos[$axis] -or $s.Moving -ne -1){throw 'Jog unavailable'}
 $d=5*$s.Speed*$direction
 return [int][Math]::Max($s.Lo[$axis],[Math]::Min($s.Hi[$axis],$s.Pos[$axis]+$d))
}
function New-V3Simulator([string]$exe){
 if(!(Test-Path -LiteralPath $exe)){throw 'Simulator executable missing'}
 $pi=[Diagnostics.ProcessStartInfo]::new($exe);$pi.UseShellExecute=$false;$pi.CreateNoWindow=$true;$pi.RedirectStandardInput=$true;$pi.RedirectStandardOutput=$true
 $p=[Diagnostics.Process]::Start($pi)
 try{
  $task=$p.StandardOutput.ReadLineAsync()
  if(!$task.Wait(2000) -or $task.Result -cne 'READY NANO_ARM_CONTROL V3 IDLE'){throw 'Simulator handshake failed'}
  return $p
 }catch{if(!$p.HasExited){$p.Kill()};$p.Dispose();throw}
}
function Send-V3Simulator($p,[string]$command){
 if($p.HasExited){throw 'Simulator exited'}
 $p.StandardInput.WriteLine($command);$p.StandardInput.Flush()
 $task=$p.StandardOutput.ReadLineAsync()
 if(!$task.Wait(1500) -or $null -eq $task.Result){throw 'Simulator response timeout'}
 return [string]$task.Result
}
function Close-V3Simulator($p){
 if($null -eq $p){return}
 try{$p.StandardInput.Close();if(!$p.WaitForExit(500)){$p.Kill();$p.WaitForExit()}}finally{$p.Dispose()}
}
