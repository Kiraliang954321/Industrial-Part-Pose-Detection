param([switch]$SmokeTest)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'arm_protocol.ps1')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$script:port=$null
$script:last=[int[]]@(0,0,0,0,0,0)
$script:events=[System.Collections.Generic.List[object]]::new()
$script:connected=$false
$script:busy=$false
$form=[Windows.Forms.Form]::new()
$form.Text='桌面机械臂 · 六轴调试控制台 V1'
$form.Size=[Drawing.Size]::new(1080,735)
$form.MinimumSize=[Drawing.Size]::new(1080,735)
$form.StartPosition='CenterScreen'
$form.Font=[Drawing.Font]::new('Microsoft YaHei UI',10)
$form.BackColor=[Drawing.Color]::FromArgb(246,248,251)
function Label([string]$text,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Label]::new();$c.Text=$text;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
function Button([string]$text,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Button]::new();$c.Text=$text;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
$title=Label '六轴机械臂  /  现场手动调试' 20 15 700 32
$title.Font=[Drawing.Font]::new('Microsoft YaHei UI',17,[Drawing.FontStyle]::Bold)
$statusLabel=Label '未连接 · 无动作' 795 22 240 25
$null=Label '先断开5V舵机电源再连接。每次只控制一个关节；首个参考位置可能产生较大运动。' 20 54 1020 26
$null=Label '串口' 20 92 65 28
$ports=[Windows.Forms.ComboBox]::new()
$ports.DropDownStyle='DropDownList';$ports.Location=[Drawing.Point]::new(83,90);$ports.Size=[Drawing.Size]::new(110,30);$form.Controls.Add($ports)
$refresh=Button '刷新' 200 88 76 33
$connect=Button '连接' 284 88 92 33
$disconnect=Button '断开' 384 88 85 33
$stop=Button '停止输出' 885 85 150 37
$stop.BackColor=[Drawing.Color]::FromArgb(180,42,42);$stop.ForeColor=[Drawing.Color]::White
$null=Label '步长 μs' 525 92 85 26
$step=[Windows.Forms.NumericUpDown]::new();$step.Minimum=5;$step.Maximum=25;$step.Increment=5;$step.Value=25;$step.Location=[Drawing.Point]::new(617,90);$step.Size=[Drawing.Size]::new(70,30);$form.Controls.Add($step)
$ready=[Windows.Forms.CheckBox]::new()
$ready.Text='现场已确认供电能力、共地、机构支撑与活动空间，手远离关节，可快速断电。'
$ready.Location=[Drawing.Point]::new(20,135);$ready.Size=[Drawing.Size]::new(1000,27);$form.Controls.Add($ready)
$headers=@(@('关节 / 引脚',20,200),@('原厂参考',228,110),@('最后指令',350,110),@('目标 μs',475,100),@('调整目标（不运动）',590,210),@('实际动作',810,105),@('标定记录',925,110))
foreach($h in $headers){$l=Label $h[0] $h[1] 175 $h[2] 27;$l.Font=[Drawing.Font]::new('Microsoft YaHei UI',10,[Drawing.FontStyle]::Bold)}
$script:rows=@()
foreach($a in $script:ArmAxes){
 $y=207+$a.Id*48
 $null=Label "$($a.Name) · D$($a.Pin) · $($a.Wire)" 20 ($y+5) 200 32
 $null=Label "$($a.Home) μs" 228 ($y+5) 110 30
 $current=Label '未知' 350 ($y+5) 110 30
 $target=[Windows.Forms.NumericUpDown]::new()
 $target.Minimum=0;$target.Maximum=9999;$target.Value=$a.Home;$target.Location=[Drawing.Point]::new(475,$y);$target.Size=[Drawing.Size]::new(100,33);$form.Controls.Add($target)
 $minus=Button '−' 590 $y 75 33
 $plus=Button '+' 674 $y 75 33
 $send=Button '点动一次' 810 $y 105 33
 $mark=Button '记录观察' 925 $y 110 33
 $minus.Tag=$a.Id;$plus.Tag=$a.Id;$send.Tag=$a.Id;$mark.Tag=$a.Id
 $script:rows+=([pscustomobject]@{Current=$current;Target=$target;Minus=$minus;Plus=$plus;Send=$send;Mark=$mark})
}
$noteLabel=Label '观察备注（方向、间隙、位置；不是机械安全限位）' 20 500 640 23
$note=[Windows.Forms.TextBox]::new();$note.Location=[Drawing.Point]::new(20,527);$note.Size=[Drawing.Size]::new(790,29);$form.Controls.Add($note)
$save=Button '导出调试记录' 830 524 205 35
$log=[Windows.Forms.TextBox]::new()
$log.Multiline=$true;$log.ReadOnly=$true;$log.ScrollBars='Vertical';$log.Location=[Drawing.Point]::new(20,570);$log.Size=[Drawing.Size]::new(1015,82);$form.Controls.Add($log)
$null=Label '软件 STOP 不等于断电。无位置反馈；末次请求值不代表轴角。禁止自动多轴动作。' 20 660 1020 24
function Log([string]$line){$log.AppendText(("{0:HH:mm:ss}  {1}" -f (Get-Date),$line)+[Environment]::NewLine)}
function Event-Record([string]$kind,[int]$axis,[int]$value,[string]$comment){
 $script:events.Add([ordered]@{time=(Get-Date).ToString('o');kind=$kind;axis=$axis;target_us=$value;note=$comment})
}
function Exchange([string]$cmd){
 if($null -eq $script:port -or !$script:port.IsOpen){throw 'Serial not connected'}
 $script:port.WriteLine($cmd)
 $r=$script:port.ReadLine().TrimEnd("`r")
 Log "$cmd => $r"
 return $r
}
function Refresh-Ports{
 $ports.Items.Clear()
 foreach($p in [IO.Ports.SerialPort]::GetPortNames()){[void]$ports.Items.Add($p)}
 if($ports.Items.Contains('COM9')){$ports.SelectedItem='COM9'}elseif($ports.Items.Count){$ports.SelectedIndex=0}
}
function Update-UI{
 $statusLabel.Text=if($script:connected){'已连接 · 手动模式'}else{'未连接 · 无动作'}
 $connect.Enabled=!$script:connected -and !$script:busy -and $null -ne $ports.SelectedItem
 $refresh.Enabled=!$script:connected -and !$script:busy
 $ports.Enabled=!$script:connected -and !$script:busy
 $disconnect.Enabled=$script:connected -and !$script:busy
 $ready.Enabled=$script:connected -and !$script:busy
 $stop.Enabled=$script:connected -and !$script:busy
 for($i=0;$i -lt 6;$i++){
  $a=$script:ArmAxes[$i];$r=$script:rows[$i];$p=$script:last[$i]
  $r.Current.Text=if($p){ "$p μs" }else{'未知'}
  $r.Target.Minimum=0;$r.Target.Maximum=9999
  if(!$p){$lo=$a.Home;$hi=$a.Home}else{$lo=[Math]::Max($a.Lo,$p-25);$hi=[Math]::Min($a.Hi,$p+25)}
  $r.Target.Value=[Math]::Max($lo,[Math]::Min($hi,[int]$r.Target.Value))
  $r.Target.Minimum=$lo;$r.Target.Maximum=$hi
  $r.Target.Enabled=$script:connected -and !$script:busy -and $ready.Checked -and ($p -ne 0)
  $r.Minus.Enabled=$r.Target.Enabled;$r.Plus.Enabled=$r.Target.Enabled
  $r.Send.Enabled=$script:connected -and !$script:busy -and $ready.Checked
  $r.Mark.Enabled=$script:connected -and !$script:busy -and ($p -ne 0)
 }
 $save.Enabled=(!$script:busy -and $script:events.Count -gt 0)
}
function Disconnect-Arm{
 $ready.Checked=$false
 if($null -ne $script:port){
  if($script:port.IsOpen){try{$null=Exchange 'STOP'}catch{Log '停止结果未知，请切断5V电源'};try{$script:port.Close()}catch{}}
  $script:port.Dispose();$script:port=$null
 }
 $script:connected=$false;$script:last=[int[]]@(0,0,0,0,0,0)
 Update-UI
}
function Show-Problem([string]$message){
 [void][Windows.Forms.MessageBox]::Show($form,$message,'停止调试',[Windows.Forms.MessageBoxButtons]::OK,[Windows.Forms.MessageBoxIcon]::Warning)
}
$refresh.Add_Click({Refresh-Ports;Update-UI})
$ports.Add_SelectedIndexChanged({Update-UI})
$ready.Add_CheckedChanged({Update-UI})
$connect.Add_Click({
 if($script:connected -or $null -eq $ports.SelectedItem){return}
 if([Windows.Forms.MessageBox]::Show($form,'确认外部5V舵机电源已经断开？连接串口会使Nano复位。','连接确认','YesNo','Warning') -ne 'Yes'){return}
 $script:busy=$true;Update-UI
 try{
  $script:port=[IO.Ports.SerialPort]::new([string]$ports.SelectedItem,115200,[IO.Ports.Parity]::None,8,[IO.Ports.StopBits]::One)
  $script:port.ReadTimeout=700;$script:port.WriteTimeout=700;$script:port.NewLine="`n";$script:port.DtrEnable=$true
  $script:port.Open();Start-Sleep -Milliseconds 2500;$script:port.DiscardInBuffer()
  if((Exchange 'INFO') -cne 'OK NANO_ARM_MANUAL V1 SIX_AXIS'){throw '固件版本不匹配'}
  $s=ConvertFrom-ArmStatus (Exchange 'STATUS');Assert-ArmIdle $s ([int[]]@(0,0,0,0,0,0))
  $script:last=$s.Last;$script:connected=$true;Event-Record 'connected' -1 0 'No motion'
  Log '连接成功，默认无输出。所有位置未知。'
 }catch{Log $_.Exception.Message;Disconnect-Arm;Show-Problem '连接失败或固件不匹配，保持外部电源断开。'}
 finally{$script:busy=$false;Update-UI}
})
$disconnect.Add_Click({Disconnect-Arm})
$stop.Add_Click({
 $ready.Checked=$false
 try{
  if((Exchange 'STOP') -cne 'OK STOP'){throw 'STOP未确认'}
  Log '已停止控制信号；需要紧急停止时直接切断5V。'
 }catch{Disconnect-Arm;Show-Problem '停止状态未确认，请立即切断外部5V。'}
 Update-UI
})
foreach($r in $script:rows){
 $r.Minus.Add_Click({param($sender,$e);$r=$script:rows[[int]$sender.Tag];$r.Target.Value=[Math]::Max($r.Target.Minimum,$r.Target.Value-$step.Value)})
 $r.Plus.Add_Click({param($sender,$e);$r=$script:rows[[int]$sender.Tag];$r.Target.Value=[Math]::Min($r.Target.Maximum,$r.Target.Value+$step.Value)})
 $r.Mark.Add_Click({
  param($sender,$e)
  $i=[int]$sender.Tag
  if(!$script:connected -or !$script:last[$i]){return}
  if([string]::IsNullOrWhiteSpace($note.Text)){Show-Problem '请填写实际观察备注，再记录。';return}
  Event-Record 'operator_observation' $i $script:last[$i] $note.Text
  Log "已记录 $($script:ArmAxes[$i].Name)：$($note.Text)";$note.Clear();Update-UI
 })
 $r.Send.Add_Click({
  param($sender,$e)
  if(!$script:connected -or !$ready.Checked -or $script:busy){return}
  $i=[int]$sender.Tag;$a=$script:ArmAxes[$i];$v=[int]$script:rows[$i].Target.Value
  if(!$script:last[$i]){
   $m="首次控制 $($a.Name)（D$($a.Pin)）：参考值 $v μs，实际位置未知，可能突然较大转动。只有已支撑、卸载且不会碰撞时才执行。继续？"
   if([Windows.Forms.MessageBox]::Show($form,$m,'首次动作确认','YesNo','Warning') -ne 'Yes'){return}
  }
  $script:busy=$true;Update-UI
  try{
   $s=Invoke-ArmStep {param($c) Exchange $c} $i $v $script:last
   $script:last=$s.Last
   Event-Record 'command_acknowledged' $i $v 'Not measured position'
   $response=[Windows.Forms.MessageBox]::Show($form,'本次指令已经结束。现场确认没有卡顿、碰撞、异常嗡鸣或发热？若有异常请立即切断5V。','观察确认','YesNo','Warning')
   if($response -ne 'Yes'){$ready.Checked=$false;$null=Exchange 'STOP';Event-Record 'operator_stop' $i $v 'Observation not confirmed'}
   else{Event-Record 'operator_no_anomaly_report' $i $v 'No visible anomaly reported; not position feedback'}
  }catch{
   Log $_.Exception.Message;Event-Record 'fault' $i $v $_.Exception.Message
   Disconnect-Arm;Show-Problem '指令结果不确定，请立即切断5V；不要重试。'
  }finally{$script:busy=$false;Update-UI}
 })
}
$save.Add_Click({
 $dlg=[Windows.Forms.SaveFileDialog]::new();$dlg.Filter='JSON files (*.json)|*.json';$dlg.FileName="arm-observations-$(Get-Date -Format yyyyMMdd-HHmmss).json";$dlg.OverwritePrompt=$true
 if($dlg.ShowDialog($form) -eq 'OK'){
  $out=[ordered]@{schema='manual_arm_observations_v1';physical_gate='CLOSED';notes='Commands and operator observations only, not measured positions or safety limits';axes=$script:ArmAxes;events=$script:events}
  [IO.File]::WriteAllText($dlg.FileName,($out|ConvertTo-Json -Depth 10),[Text.UTF8Encoding]::new($false));Log "已导出 $($dlg.FileName)"
 }
 $dlg.Dispose()
})
$form.Add_FormClosing({Disconnect-Arm})
Refresh-Ports;Update-UI
if($SmokeTest){
 if($script:rows.Count -ne 6 -or @($script:rows|Where-Object {$_.Send.Enabled}).Count -ne 0 -or $script:connected){throw 'UI smoke test failed'}
 $form.Dispose();'PASS WinForms construction: six rows, all motion buttons disabled, no serial opened'
 return
}
[void]$form.ShowDialog()
$form.Dispose()
