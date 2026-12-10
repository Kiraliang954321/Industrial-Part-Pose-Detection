# Local deadband diagnostic only. Manually authorized single steps; stop at first movement.
$ErrorActionPreference = 'Stop'
$device = pnputil /enum-devices /connected /instanceid 'USB\VID_1A86&PID_7523\6&1c21cc97&0&3'
if (($device -join "`n") -notmatch 'USB-SERIAL CH340 \(COM9\)') {
    throw 'Expected Nano on COM9 not found.'
}
$s = [System.IO.Ports.SerialPort]::new('COM9',115200,[System.IO.Ports.Parity]::None,8,[System.IO.Ports.StopBits]::One)
$s.ReadTimeout = 800
$s.WriteTimeout = 800
$s.NewLine = "`n"
$s.DtrEnable = $true
$target = 896
$last = 0
$direction = 0
$attempted = $false
function Check-Line([string]$command,[string]$expected) {
    $s.WriteLine($command)
    $response = $s.ReadLine().TrimEnd("`r")
    Write-Host "$command => $response"
    if ($response -cne $expected) { throw "Unexpected response to $command. Do not retry." }
}
try {
    $s.Open()
    Start-Sleep -Milliseconds 2500
    $s.DiscardInBuffer()
    Check-Line 'INFO' 'OK NANO_GRIP_PROBE V3 D10 BENCH_ONLY'
    Check-Line 'STATUS' 'OK STATUS IDLE LAST_US 0 ATTACHED 0'
    Write-Host 'Only start if the previously observed closed position is unchanged and the prior trials had no abnormal sound, heat or mechanical strain.'
    Write-Host 'Secure the arm, clear the jaws/gears, keep hands away and have the 5V cutoff ready.'
    if ((Read-Host 'Turn on 5V only when ready. Type READY if all conditions are met (else cancel)') -cne 'READY') {return}
    while ($true) {
        Write-Host "Last requested reference: $target us (not position feedback)."
        $choice = Read-Host 'Type + or - for ONE 10us jog; anything else exits'
        if ($choice -ceq '+') {$step=10}
        elseif ($choice -ceq '-') {$step=-10}
        else {break}
        if ($direction -ne 0 -and $step -ne $direction) {
            Write-Warning 'Direction reversal is not allowed in a diagnostic session.'
            break
        }
        $next=$target+$step
        if ($next -lt 866 -or $next -gt 926) {
            Write-Warning 'Initial software window reached. No pulse sent.'
            break
        }
        Write-Host "Next target: $next us / one 300ms burst."
        if ((Read-Host 'Hands clear? Type RUN to trigger this single movement') -cne 'RUN') {break}
        Check-Line 'STATUS' "OK STATUS IDLE LAST_US $last ATTACHED 0"
        Check-Line 'ARM' 'OK ARM'
        $attempted=$true
        Check-Line "PULSE $next" 'OK PULSE'
        Start-Sleep -Milliseconds 450
        Check-Line 'STATUS' "OK STATUS IDLE LAST_US $next ATTACHED 0"
        $last=$next
        $target=$next
        Write-Host 'If jammed, buzzing or vibrating, cut external power immediately.'
        $observed=Read-Host 'Type OPEN if opened smoothly (finish); STILL only if no movement AND no noise, strain or other anomaly; anything else stops'
        if ($observed -ceq 'OPEN') {
            Write-Host "Opening direction observed at $target us. Stop and report."
            break
        }
        if ($observed -cne 'STILL') {
            Write-Host 'Stopped. Cut the 5V supply. Report the result; do not repeat or restart.'
            break
        }
        # Lack of visible movement does not prove lack of load. Only one further
        # manually authorized 10us step is possible, within the original window.
        $direction=$step
        if ($target -eq 866 -or $target -eq 926) {
            Write-Host 'Reached the initial window without visible opening. Stop and report; do not expand the range.'
            break
        }
    }
} catch {
    if ($attempted) {Write-Warning 'Motion may have occurred. Cut external power immediately; do not retry.'}
    throw
} finally {
    if ($s.IsOpen) {
        try {$s.WriteLine('STOP')} catch {}
        $s.Close()
    }
    $s.Dispose()
    Write-Host 'Switch off the external 5V supply. Do not restart unless the initial position is re-established and reviewed.'
}
