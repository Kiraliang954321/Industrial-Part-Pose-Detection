$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'hold_protocol.ps1')
$script:count=0
function Assert($ok,$msg){if(!$ok){throw $msg};$script:count++}
function Reject([scriptblock]$code){$failed=$false;try{&$code|Out-Null}catch{$failed=$true};Assert $failed 'Expected rejection'}
$zero=[int[]]@(0,0,0,0,0,0)
$idle=ConvertFrom-HoldStatus 'OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 1'
Assert ($idle.Count -eq 0 -and $idle.Cap -eq 1) 'Idle parsing'
foreach($bad in @(
 'OK STATUS IDLE LAST 625 0 0 0 0 0 MASK 1 LIMIT 1',
 'OK STATUS HOLDING LAST 0 0 0 0 0 0 MASK 0 LIMIT 1',
 'OK STATUS HOLDING LAST 0 0 0 0 0 0 MASK 1 LIMIT 1',
 'OK STATUS HOLDING LAST 625 1191 0 0 0 0 MASK 3 LIMIT 1',
 'OK STATUS HOLDING LAST 625 0 0 0 0 896 MASK 1 LIMIT 6',
 'OK STATUS HOLDING LAST 500 0 0 0 0 0 MASK 1 LIMIT 1',
 'OK STATUS HOLDING LAST 625 0 0 0 0 0 MASK 64 LIMIT 6'
)){Reject {ConvertFrom-HoldStatus $bad}}
$script:fakeLast=[int[]]$zero.Clone();$script:fakeMask=0;$script:fakeCap=1;$script:pending=$null
$script:commands=[System.Collections.Generic.List[string]]::new()
$script:fail=''
$exchange={
 param([string]$c)
 $script:commands.Add($c)
 if($c -eq 'PING'){return 'OK PING'}
 if($c -eq 'STATUS'){
  $mode=if($script:fakeMask){'HOLDING'}else{'IDLE'}
  return "OK STATUS $mode LAST $($script:fakeLast -join ' ') MASK $script:fakeMask LIMIT $script:fakeCap"
 }
 if($c -match '^LIMIT ([1-6])$'){$script:fakeCap=[int]$Matches[1];return "OK $c"}
 if($c -match '^ARM ([0-5]) ([0-9]+)$'){
  if($script:fail -eq 'arm'){return 'ERR RANGE'}
  $script:pending=@([int]$Matches[1],[int]$Matches[2]);return "OK $c"
 }
 if($c -eq 'GO'){
  if($script:fail -eq 'go'){throw 'simulated timeout'}
  $i=$script:pending[0];$v=$script:pending[1]
  $script:fakeLast[$i]=$v;$script:fakeMask=$script:fakeMask -bor (1 -shl $i)
  $script:pending=$null
  return "OK GO $i $v"
 }
 if($c -match '^RELEASE ([0-5])$'){
  $i=[int]$Matches[1];$script:fakeLast[$i]=0;$script:fakeMask=$script:fakeMask -band (-bnot (1 -shl $i))
  return "OK $c"
 }
 if($c -eq 'STOP'){$script:fakeMask=0;$script:fakeCap=1;$script:fakeLast=[int[]]@(0,0,0,0,0,0);$script:pending=$null;return 'OK STOP'}
 throw "Unexpected $c"
}
$s=Invoke-HoldStep $exchange 1 1191 $idle
Assert ($s.Count -eq 1 -and $s.Mask -eq 2 -and $s.Last[1] -eq 1191) 'Single hold'
$before=$script:commands.Count
Reject {Invoke-HoldStep $exchange 2 983 $s}
Assert ($script:commands.Count -eq $before) 'Second hold should not transmit with default cap'
Reject {Invoke-HoldLimit $exchange 6 $s}
$s=Invoke-HoldStep $exchange 1 1201 $s
Assert ($s.Mask -eq 2 -and $s.Last[1] -eq 1201) 'Update target'
Reject {Invoke-HoldStep $exchange 1 1250 $s}
$s=Invoke-HoldRelease $exchange 1 $s
Assert ($s.Mask -eq 0 -and $s.Last[1] -eq 0) 'Release clears history'
Reject {Invoke-HoldStep $exchange 1 1201 $s}
$s=Invoke-HoldLimit $exchange 6 $s
Assert ($s.Cap -eq 6 -and $s.Mask -eq 0) 'Limit alone no output'
foreach($a in $script:ArmAxes){
 $s=Invoke-HoldStep $exchange $a.Id $a.Home $s
 Assert ($s.Last[$a.Id] -eq $a.Home) 'Correct target'
}
Assert ($s.Mask -eq 63 -and $s.Count -eq 6) 'Six holds'
$s=Invoke-HoldStep $exchange 2 993 $s
Assert ($s.Last[2] -eq 993 -and $s.Last[1] -eq 1191 -and $s.Mask -eq 63) 'Other axes preserved'
$s=Invoke-HoldRelease $exchange 2 $s
Assert ($s.Mask -eq 59 -and $s.Last[1] -eq 1191) 'Release one'
$script:fail='arm'
$script:commands.Clear()
Reject {Invoke-HoldStep $exchange 2 983 $s}
Assert (($script:commands -join ',') -eq 'PING,STATUS,ARM 2 983,STOP') 'ARM failure must stop without GO'
$script:fail='go'
$script:commands.Clear()
Reject {Invoke-HoldStep $exchange 0 625 $idle}
Assert (($script:commands -join ',') -eq 'PING,STATUS,ARM 0 625,GO,STOP') 'GO timeout must stop without retry'
$script:fail=''
$script:commands.Clear()
$stale=[pscustomobject]@{Mask=2;Last=[int[]]@(0,1191,0,0,0,0);Cap=1;Count=1}
Reject {Invoke-HoldStep $exchange 1 1191 $stale}
Assert (($script:commands -join ',') -eq 'PING,STATUS,STOP') 'Lost state detected before motion'
"PASS $script:count hold protocol assertions; no serial access"
