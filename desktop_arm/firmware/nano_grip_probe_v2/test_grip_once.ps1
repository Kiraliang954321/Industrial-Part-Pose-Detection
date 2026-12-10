# Local operator only. One D10 burst. Never retry automatically.
$ErrorActionPreference = 'Stop'
$device = pnputil /enum-devices /connected /instanceid 'USB\VID_1A86&PID_7523\6&1c21cc97&0&3'
if (($device -join "`n") -notmatch 'USB-SERIAL CH340 \(COM9\)') {
    throw 'Expected Nano on COM9 not found. No movement command sent.'
}
Write-Host 'First assembled-gripper trial: unknown mechanical position.'
Write-Host 'Clear the jaws and gears. Keep hands away. Have the 5V power cutoff ready.'
$s = [System.IO.Ports.SerialPort]::new('COM9',115200,[System.IO.Ports.Parity]::None,8,[System.IO.Ports.StopBits]::One)
$s.ReadTimeout = 800
$s.WriteTimeout = 800
$s.NewLine = "`n"
$s.DtrEnable = $true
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
    Check-Line 'INFO' 'OK NANO_GRIP_PROBE V2 D10 BENCH_ONLY'
    Check-Line 'STATUS' 'OK STATUS IDLE LAST_US 0 ATTACHED 0'
    $answer = Read-Host 'Keep clear. Type RUN and press Enter for ONE 896us / 300ms burst (anything else cancels)'
    if ($answer -cne 'RUN') {
        Write-Host 'Cancelled. No movement command sent.'
        return
    }
    Check-Line 'STATUS' 'OK STATUS IDLE LAST_US 0 ATTACHED 0'
    Check-Line 'ARM' 'OK ARM'
    $attempted = $true
    Check-Line 'PULSE 896' 'OK PULSE'
    Start-Sleep -Milliseconds 450
    Check-Line 'STATUS' 'OK STATUS IDLE LAST_US 896 ATTACHED 0'
    Write-Host 'One command completed. Switch off the 5V servo supply now.'
    Write-Host 'Do not run again until the result is reviewed.'
} catch {
    if ($attempted) {
        Write-Warning 'A motion command may have executed. Cut the external 5V supply immediately. Do not retry.'
    }
    throw
} finally {
    if ($s.IsOpen) {
        try { $s.WriteLine('STOP') } catch {}
        $s.Close()
    }
    $s.Dispose()
}
