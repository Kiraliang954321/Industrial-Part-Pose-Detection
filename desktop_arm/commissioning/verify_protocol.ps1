$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'arm_protocol.ps1')
$script:count=0
function Assert($value,$msg){if(!$value){throw $msg};$script:count++}
function Reject([scriptblock]$code){$failed=$false;try{&$code|Out-Null}catch{$failed=$true};Assert $failed 'Expected rejection'}
$zero=[int[]]@(0,0,0,0,0,0)
$s=ConvertFrom-ArmStatus 'OK STATUS IDLE LAST 0 0 0 0 0 0 ATTACHED 0'
Assert ($s.Mode -eq 'IDLE' -and $s.Last.Count -eq 6) 'Status parse'
Reject {ConvertFrom-ArmStatus 'OK STATUS IDLE LAST 0 0 0 0 0 0 ATTACHED 1'}
Reject {ConvertFrom-ArmStatus 'OK STATUS IDLE LAST 0 0 0 0 0 1500 ATTACHED 0'}
Reject {ConvertFrom-ArmStatus 'OK STATUS IDLE LAST 0 0 0 ATTACHED 0'}
foreach($a in $script:ArmAxes){
 Assert-ArmTarget $a.Id $a.Home $zero
 $script:count++
 Reject {Assert-ArmTarget $a.Id ($a.Home+1) $zero}
 Reject {Assert-ArmTarget $a.Id ($a.Hi+1) $zero}
}
$script:fakeHistory=[int[]]$zero.Clone();$script:pending=$null
$script:commands=[System.Collections.Generic.List[string]]::new()
$exchange={
 param($cmd)
 $script:commands.Add($cmd)
 if($cmd -eq 'STATUS'){return "OK STATUS IDLE LAST $($script:fakeHistory -join ' ') ATTACHED 0"}
 if($cmd -match '^ARM ([0-5]) ([0-9]+)$'){$script:pending=@([int]$Matches[1],[int]$Matches[2]);return "OK $cmd"}
 if($cmd -eq 'GO'){$script:fakeHistory[$script:pending[0]]=$script:pending[1];return "OK GO $($script:pending -join ' ')"}
 if($cmd -eq 'STOP'){return 'OK STOP'}
 throw 'Unexpected command'
}
$expected=[int[]]$zero.Clone()
foreach($a in $script:ArmAxes){
 $s=Invoke-ArmStep $exchange $a.Id $a.Home $expected {}
 $expected=$s.Last
 Assert ($expected[$a.Id] -eq $a.Home) 'Wrong axis history'
}
Assert (@($script:commands|Where-Object {$_ -eq 'GO'}).Count -eq 6) 'Expected one GO per manual command'
Reject {Invoke-ArmStep $exchange 5 950 $expected {}}
Assert (@($script:commands|Where-Object {$_ -eq 'GO'}).Count -eq 6) 'Out-of-range sent motion'
$script:faultCommands=[System.Collections.Generic.List[string]]::new()
$fault={param($cmd)$script:faultCommands.Add($cmd);if($cmd -eq 'STATUS'){return "OK STATUS IDLE LAST $($expected -join ' ') ATTACHED 0"};if($cmd -like 'ARM *'){return 'ERR RANGE'};if($cmd -eq 'STOP'){return 'OK STOP'};throw 'GO not allowed'}
Reject {Invoke-ArmStep $fault 5 906 $expected {}}
Assert (($script:faultCommands -join ',') -eq 'STATUS,ARM 5 906,STOP') 'ARM refusal did not stop'
$script:faultCommands.Clear()
$fault={param($cmd)$script:faultCommands.Add($cmd);if($cmd -eq 'STATUS'){return "OK STATUS IDLE LAST $($expected -join ' ') ATTACHED 0"};if($cmd -eq 'ARM 5 906'){return 'OK ARM 5 906'};if($cmd -eq 'GO'){throw 'simulated timeout'};if($cmd -eq 'STOP'){return 'OK STOP'}}
Reject {Invoke-ArmStep $fault 5 906 $expected {}}
Assert (($script:faultCommands -join ',') -eq 'STATUS,ARM 5 906,GO,STOP') 'Timeout not fail closed'
"PASS $script:count host protocol assertions; no serial access"
