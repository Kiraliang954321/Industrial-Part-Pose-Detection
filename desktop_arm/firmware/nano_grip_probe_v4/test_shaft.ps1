# Only for the physically isolated servo shaft. Never use with gears connected.
$ErrorActionPreference='Stop'
$device=pnputil /enum-devices /connected /instanceid 'USB\VID_1A86&PID_7523\6&1c21cc97&0&3'
if(($device -join "`n") -notmatch 'USB-SERIAL CH340 \(COM9\)'){throw 'Expected Nano COM9 not found'}
$s=[System.IO.Ports.SerialPort]::new('COM9',115200,[System.IO.Ports.Parity]::None,8,[System.IO.Ports.StopBits]::One)
$s.ReadTimeout=1000;$s.WriteTimeout=1000;$s.NewLine="`n";$s.DtrEnable=$true
$attempted=$false
$results=[System.Collections.Generic.List[object]]::new()
function Check-Line([string]$cmd,[string]$expected){
    $s.WriteLine($cmd)
    $r=$s.ReadLine().TrimEnd("`r")
    Write-Host "$cmd => $r"
    if($r -cne $expected){throw 'Unexpected response; do not retry.'}
}
try{
    $s.Open();Start-Sleep -Milliseconds 2500;$s.DiscardInBuffer()
    Check-Line 'INFO' 'OK NANO_GRIP_PROBE V4 D10 SHAFT_ONLY'
    Check-Line 'STATUS' 'OK STATUS IDLE LAST_US 0 ATTACHED 0'
    Write-Host 'Test only the free servo shaft. Gears/horn must be disengaged from jaws.'
    Write-Host 'Keep hands clear, secure the servo, keep 5V cutoff ready.'
    if((Read-Host 'Confirm shaft free and 5V on. Type READY, anything else cancels') -cne 'READY'){return}
    $last=0
    foreach($target in @(896,996,896,796,896)){
        Write-Host "Next: $target us, one 300ms command. Observe shaft from same viewpoint."
        if((Read-Host 'Type RUN for this one command, anything else stops') -cne 'RUN'){break}
        Check-Line 'STATUS' "OK STATUS IDLE LAST_US $last ATTACHED 0"
        Check-Line 'ARM' 'OK ARM'
        $attempted=$true
        Check-Line "PULSE $target" 'OK PULSE'
        Start-Sleep -Milliseconds 450
        Check-Line 'STATUS' "OK STATUS IDLE LAST_US $target ATTACHED 0"
        $last=$target
        $observed=Read-Host 'CW=clockwise, CCW=counterclockwise, STILL=no visible movement; anything else stops. Cut power immediately if jam/buzz/heat'
        $results.Add([ordered]@{target_us=$target;observation=$observed})
        if($observed -cnotin @('CW','CCW','STILL')){break}
    }
}catch{
    if($attempted){Write-Warning 'A command may have executed. Cut 5V, do not retry.'}
    throw
}finally{
    if($s.IsOpen){try{$s.WriteLine('STOP')}catch{};$s.Close()}
    $s.Dispose()
    Write-Host 'Switch off 5V now.'
    if($results.Count -gt 0){
        Write-Host 'Observed results:'
        $results | ForEach-Object {Write-Host "$($_.target_us) us: $($_.observation)"}
    }
}
