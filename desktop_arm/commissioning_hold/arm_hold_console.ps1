param([switch]$SmokeTest)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'hold_protocol.ps1')
. (Join-Path $PSScriptRoot 'factory_pose.ps1')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$script:port=$null;$script:connected=$false;$script:busy=$false
$idleText='OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 1'
$script:s=ConvertFrom-HoldStatus $idleText
$script:events=[System.Collections.Generic.List[object]]::new()
$form=[Windows.Forms.Form]::new()
$form.Text='桌面机械臂 · 原厂参考姿态 / 六轴保持 V2.1'
$form.Size=[Drawing.Size]::new(1180,830);$form.MinimumSize=[Drawing.Size]::new(1000,650);$form.AutoScroll=$true;$form.AutoScrollMinSize=[Drawing.Size]::new(1150,770)
$form.StartPosition='CenterScreen'
$form.Font=[Drawing.Font]::new('Microsoft YaHei UI',10)
$form.BackColor=[Drawing.Color]::FromArgb(246,248,251)
function Label([string]$text,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Label]::new();$c.Text=$text;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
function Button([string]$text,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Button]::new();$c.Text=$text;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
$title=Label '六轴机械臂 / 位置保持与手动调整' 20 12 780 35
$title.Font=[Drawing.Font]::new('Microsoft YaHei UI',17,[Drawing.FontStyle]::Bold)
$statusLabel=Label '未连接 · 无输出' 825 22 310 28
$null=Label '持续发送目标脉宽，不代表测得位置。断线或停止会卸力；必须使用独立支撑，勿依赖舵机防坠。' 20 54 1130 26
$null=Label '串口' 20 92 60 26
$ports=[Windows.Forms.ComboBox]::new();$ports.DropDownStyle='DropDownList';$ports.Location=[Drawing.Point]::new(80,90);$ports.Size=[Drawing.Size]::new(110,30);$form.Controls.Add($ports)
$refresh=Button '刷新' 200 88 75 34
$connect=Button '连接' 285 88 92 34
$disconnect=Button '断开' 387 88 90 34
$null=Label '步长 μs' 505 92 80 28
$step=[Windows.Forms.NumericUpDown]::new();$step.Minimum=5;$step.Maximum=25;$step.Increment=5;$step.Value=10;$step.Location=[Drawing.Point]::new(587,90);$step.Size=[Drawing.Size]::new(65,30);$form.Controls.Add($step)
$stop=Button '全部卸力 / STOP' 935 85 200 38
$stop.BackColor=[Drawing.Color]::FromArgb(180,42,42);$stop.ForeColor=[Drawing.Color]::White
$ready=[Windows.Forms.CheckBox]::new();$ready.Text='已支撑整臂、清空工作区、核对供电和共地，并可立即切断外部电源。首次启用各轴可能较大转动。';$ready.Location=[Drawing.Point]::new(20,135);$ready.Size=[Drawing.Size]::new(1125,27);$form.Controls.Add($ready)
$null=Label '同时保持上限' 20 173 125 27
$limit=[Windows.Forms.NumericUpDown]::new();$limit.Minimum=1;$limit.Maximum=6;$limit.Value=1;$limit.Location=[Drawing.Point]::new(150,170);$limit.Size=[Drawing.Size]::new(65,30);$form.Controls.Add($limit)
$applyLimit=Button '设置上限' 225 168 105 33
$null=Label '默认1轴；仅在确认电源、配电和舵机额定值足够时提高。5V/3A全轴能力未验证。' 345 173 785 28
$poseNext=Button '原厂姿态 · 下一步' 20 207 210 34
$poseInfo=Label '原厂参考 0/6 · 未连接' 245 212 650 30
$poseSave=Button '保存当前姿态' 930 207 205 34
$headers=@(@('关节 / 引脚',20,200),@('原厂参考',228,100),@('保持目标',340,120),@('新目标 μs',467,120),@('调整目标',610,158),@('手动动作',780,110),@('释放',900,95),@('记录',1005,130))
foreach($h in $headers){$l=Label $h[0] $h[1] 254 $h[2] 25;$l.Font=[Drawing.Font]::new('Microsoft YaHei UI',10,[Drawing.FontStyle]::Bold)}
$script:rows=@()
foreach($a in $script:ArmAxes){
 $y=287+$a.Id*48
 $null=Label "$($a.Name) · D$($a.Pin) · $($a.Wire)" 20 ($y+5) 200 30
 $null=Label "$($a.Home) μs" 228 ($y+5) 100 30
 $current=Label '已释放' 340 ($y+5) 120 30
 $target=[Windows.Forms.NumericUpDown]::new();$target.Minimum=0;$target.Maximum=9999;$target.Value=$a.Home;$target.Location=[Drawing.Point]::new(467,$y);$target.Size=[Drawing.Size]::new(120,32);$form.Controls.Add($target)
 $minus=Button '−' 610 $y 70 33;$plus=Button '+' 690 $y 70 33
 $send=Button '启用保持' 780 $y 110 33;$release=Button '卸力' 900 $y 95 33;$mark=Button '记录观察' 1005 $y 130 33
 foreach($b in @($minus,$plus,$send,$release,$mark)){$b.Tag=$a.Id}
 $script:rows+=([pscustomobject]@{Current=$current;Target=$target;Minus=$minus;Plus=$plus;Send=$send;Release=$release;Mark=$mark})
}
$null=Label '现场观察备注（姿态、方向、下垂、异响等；非测量反馈）' 20 577 900 25
$note=[Windows.Forms.TextBox]::new();$note.Location=[Drawing.Point]::new(20,604);$note.Size=[Drawing.Size]::new(890,30);$form.Controls.Add($note)
$save=Button '导出记录' 930 601 205 34
$log=[Windows.Forms.TextBox]::new();$log.Multiline=$true;$log.ReadOnly=$true;$log.ScrollBars='Vertical';$log.Location=[Drawing.Point]::new(20,647);$log.Size=[Drawing.Size]::new(1115,95);$form.Controls.Add($log)
$null=Label '异常立即物理断电。所有卸力操作都可能导致关节下落。控制台冻结/断线约4秒后停止输出。' 20 752 1130 26
$timer=[Windows.Forms.Timer]::new();$timer.Interval=500
function Log([string]$line){$log.AppendText(("{0:HH:mm:ss}  {1}" -f (Get-Date),$line)+[Environment]::NewLine)}
function Record([string]$kind,[int]$axis,[int]$target,[string]$comment){$script:events.Add([ordered]@{time=(Get-Date).ToString('o');kind=$kind;axis=$axis;target_us=$target;note=$comment})}
function Exchange([string]$cmd){
 if($null -eq $script:port -or !$script:port.IsOpen){throw 'Serial not connected'}
 $script:port.WriteLine($cmd);$r=$script:port.ReadLine().TrimEnd("`r")
 if($cmd -notin @('PING','STATUS')){Log "$cmd => $r"}
 return $r
}
function Refresh-Ports{
 $ports.Items.Clear();foreach($p in [IO.Ports.SerialPort]::GetPortNames()){[void]$ports.Items.Add($p)}
 if($ports.Items.Contains('COM9')){$ports.SelectedItem='COM9'}elseif($ports.Items.Count){$ports.SelectedIndex=0}
}
function Update-UI{
 $statusLabel.Text=if($script:connected){"已连接 · 保持 $($script:s.Count)/$($script:s.Cap) 轴"}else{'未连接 · 无输出'}
 $refresh.Enabled=!$script:connected -and !$script:busy
 $connect.Enabled=$refresh.Enabled -and $null -ne $ports.SelectedItem
 $ports.Enabled=$refresh.Enabled
 $disconnect.Enabled=$script:connected -and !$script:busy
 $stop.Enabled=$script:connected -and !$script:busy
 $ready.Enabled=$script:connected -and !$script:busy -and $script:s.Mask -eq 0
 $limit.Enabled=$script:connected -and !$script:busy -and $script:s.Mask -eq 0
 $applyLimit.Enabled=$limit.Enabled -and $ready.Checked
 for($i=0;$i -lt 6;$i++){
  $a=$script:ArmAxes[$i];$r=$script:rows[$i];$p=$script:s.Last[$i]
  $r.Current.Text=if($p){"$p μs · 保持"}else{'已释放'}
  $r.Current.ForeColor=if($p){[Drawing.Color]::FromArgb(10,112,78)}else{[Drawing.Color]::DimGray}
  $r.Target.Minimum=0;$r.Target.Maximum=9999
  if(!$p){$lo=$a.Home;$hi=$a.Home}else{$lo=[Math]::Max($a.Lo,$p-25);$hi=[Math]::Min($a.Hi,$p+25)}
  $r.Target.Value=[Math]::Max($lo,[Math]::Min($hi,[int]$r.Target.Value))
  $r.Target.Minimum=$lo;$r.Target.Maximum=$hi
  $r.Target.Enabled=$script:connected -and !$script:busy -and $ready.Checked -and ($p -ne 0)
  $r.Minus.Enabled=$r.Target.Enabled;$r.Plus.Enabled=$r.Target.Enabled
  $r.Send.Text=if($p){'应用目标'}else{'启用保持'}
  $r.Send.Enabled=$script:connected -and !$script:busy -and $ready.Checked -and ($p -ne 0 -or $script:s.Count -lt $script:s.Cap)
  $r.Release.Enabled=$script:connected -and !$script:busy -and ($p -ne 0)
  $r.Mark.Enabled=$r.Release.Enabled
 }
 $p=Get-FactoryPosePlan $script:s ([int]$step.Value)
 $desc=switch($p.Kind){
  'ENABLE' {"下一步：$($script:ArmAxes[$p.Axis].Name) → $($p.Target) μs"}
  'ADJUST' {"下一步：$($script:ArmAxes[$p.Axis].Name) → $($p.Target) μs"}
  'CAPACITY' {'达到保持上限；不再启用其它轴'}
  'COMPLETE' {'六轴参考目标均已发送；实际姿态需现场观察'}
 }
 $poseInfo.Text="原厂参考 $($p.Done)/6 · $desc"
 if(!$script:connected){$poseInfo.Text='原厂参考 0/6 · 未连接'}
 $poseNext.Enabled=$script:connected -and !$script:busy -and $ready.Checked -and $p.Kind -in @('ENABLE','ADJUST')
 $poseSave.Enabled=$script:connected -and !$script:busy -and $script:s.Mask -eq 63
 $save.Enabled=(!$script:busy -and $script:s.Mask -eq 0 -and $script:events.Count -gt 0)
}
function Close-Port{
 $timer.Stop()
 $ready.Checked=$false
 if($null -ne $script:port){
  if($script:port.IsOpen){try{$null=Exchange 'STOP'}catch{Log '停止结果未知，立即物理断电'};try{$script:port.Close()}catch{}}
  $script:port.Dispose();$script:port=$null
 }
 $script:connected=$false;$script:s=ConvertFrom-HoldStatus $idleText;$limit.Value=1
 Update-UI
}
function Fault([string]$msg){Log $msg;Record 'fault' -1 0 $msg;Close-Port;[void][Windows.Forms.MessageBox]::Show($form,'控制状态异常，已尝试卸力并断开；立即确认机械支撑与物理断电。不要自动重试。','故障','OK','Warning')}
$timer.Add_Tick({
 if(!$script:connected -or $script:busy){return}
 $script:busy=$true
 try{
  if((Exchange 'PING') -cne 'OK PING'){throw 'Heartbeat failed'}
  Assert-HoldStatus (ConvertFrom-HoldStatus (Exchange 'STATUS')) $script:s
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
})
$refresh.Add_Click({Refresh-Ports;Update-UI})
$ports.Add_SelectedIndexChanged({Update-UI})
$ready.Add_CheckedChanged({Update-UI})
$connect.Add_Click({
 if($script:connected -or $null -eq $ports.SelectedItem){return}
 if([Windows.Forms.MessageBox]::Show($form,'确认外部5V已断开且整臂已有独立支撑？串口打开会复位Nano。','连接确认','YesNo','Warning') -ne 'Yes'){return}
 $script:busy=$true;Update-UI
 try{
  $script:port=[IO.Ports.SerialPort]::new([string]$ports.SelectedItem,115200,[IO.Ports.Parity]::None,8,[IO.Ports.StopBits]::One)
  $script:port.ReadTimeout=650;$script:port.WriteTimeout=650;$script:port.NewLine="`n";$script:port.DtrEnable=$true
  $script:port.Open();Start-Sleep -Milliseconds 2500;$script:port.DiscardInBuffer()
  if((Exchange 'INFO') -cne 'OK NANO_ARM_MANUAL V2 HOLD'){throw 'V2 firmware required'}
  $script:s=ConvertFrom-HoldStatus (Exchange 'STATUS')
  Assert-HoldStatus $script:s (ConvertFrom-HoldStatus $idleText)
  if((Exchange 'PING') -cne 'OK PING'){throw 'Heartbeat failed'}
  $script:connected=$true;$timer.Start();Record 'connected' -1 0 'No output';Log '连接成功，默认仅允许1轴保持。'
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
})
$disconnect.Add_Click({Close-Port})
$stop.Add_Click({
 $script:busy=$true;Update-UI
 try{
  if((Exchange 'STOP') -cne 'OK STOP'){throw 'STOP not acknowledged'}
  $script:s=ConvertFrom-HoldStatus (Exchange 'STATUS');Assert-HoldStatus $script:s (ConvertFrom-HoldStatus $idleText)
  $limit.Value=1;$ready.Checked=$false;Record 'stop' -1 0 'All outputs released';Log '全部卸力；确保机械臂已支撑。'
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
})
$applyLimit.Add_Click({
 if(!$ready.Checked -or $script:s.Mask -ne 0 -or $script:busy){return}
 $n=[int]$limit.Value
 if($n -gt 1 -and [Windows.Forms.MessageBox]::Show($form,"只有已按舵机额定/堵转电流确认电源和配电容量足够，才允许提高到 $n 轴。现有3A不能视作已验证。确认？",'供电确认','YesNo','Warning') -ne 'Yes'){return}
 $script:busy=$true;Update-UI
 try{$script:s=Invoke-HoldLimit {param($c) Exchange $c} $n $script:s;Record 'limit' -1 $n 'Operator authorization, not measured power capacity'}
 catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
})
foreach($r in $script:rows){
 $r.Minus.Add_Click({param($sender,$e);$r=$script:rows[[int]$sender.Tag];$r.Target.Value=[Math]::Max($r.Target.Minimum,$r.Target.Value-$step.Value)})
 $r.Plus.Add_Click({param($sender,$e);$r=$script:rows[[int]$sender.Tag];$r.Target.Value=[Math]::Min($r.Target.Maximum,$r.Target.Value+$step.Value)})
 $r.Send.Add_Click({
  param($sender,$e)
  if(!$script:connected -or !$ready.Checked -or $script:busy){return}
  $i=[int]$sender.Tag;$v=[int]$script:rows[$i].Target.Value
  if(!$script:s.Last[$i] -and $script:s.Count -ge $script:s.Cap){return}
  $script:busy=$true;Update-UI
  try{$script:s=Invoke-HoldStep {param($c) Exchange $c} $i $v $script:s;Record 'hold_target' $i $v 'Command acknowledged, not measured angle';Log '保持已启用/更新；观察负载、嗡鸣和发热。'}
  catch{Fault $_.Exception.Message}
  finally{$script:busy=$false;Update-UI}
 })
 $r.Release.Add_Click({
  param($sender,$e)
  $i=[int]$sender.Tag
  if(!$script:connected -or $script:busy -or !$script:s.Last[$i]){return}
  $script:busy=$true;Update-UI
  try{$script:s=Invoke-HoldRelease {param($c) Exchange $c} $i $script:s;Record 'release' $i 0 'Output released';Log '该轴已卸力。'}
  catch{Fault $_.Exception.Message}
  finally{$script:busy=$false;Update-UI}
 })
 $r.Mark.Add_Click({
  param($sender,$e)
  $i=[int]$sender.Tag
  if(!$script:connected -or !$script:s.Last[$i]){return}
  if([string]::IsNullOrWhiteSpace($note.Text)){Log '请先填写观察备注';return}
  Record 'operator_observation' $i $script:s.Last[$i] $note.Text;$note.Clear();Log '已记录现场观察'
 })
}
$step.Add_ValueChanged({Update-UI})
$poseNext.Add_Click({
 if(!$script:connected -or !$ready.Checked -or $script:busy){return}
 $p=Get-FactoryPosePlan $script:s ([int]$step.Value)
 if($p.Kind -notin @('ENABLE','ADJUST')){return}
 $i=$p.Axis;$v=$p.Target
 # One explicit local click = one command. No automatic timer-driven movement.
 $script:busy=$true;Update-UI
 try{
  $script:s=Invoke-HoldStep {param($c) Exchange $c} $i $v $script:s
  Record 'factory_reference_step' $i $v 'Operator-triggered; command acknowledged, not position feedback'
  Log "原厂参考步骤完成：$($script:ArmAxes[$i].Name) $v μs；观察实际姿态后再点下一步。"
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
})
$poseSave.Add_Click({
 if(!$script:connected -or $script:busy -or $script:s.Mask -ne 63){return}
 try{
  $snap=New-PoseSnapshot $script:s $note.Text
  # In-memory capture is immediate; export through the existing dialog only after release.
  $script:events.Add([ordered]@{time=(Get-Date).ToString('o');kind='pose_snapshot';pose=$snap})
  Log '已记录六轴保持目标；卸力后可导出JSON。不是实测轴角，不允许自动回放。'
 }catch{Log $_.Exception.Message}
 Update-UI
})
$save.Add_Click({
 if($script:s.Mask){return}
 $dlg=[Windows.Forms.SaveFileDialog]::new();$dlg.Filter='JSON (*.json)|*.json';$dlg.FileName="arm-hold-$(Get-Date -Format yyyyMMdd-HHmmss).json"
 if($dlg.ShowDialog($form) -eq 'OK'){[IO.File]::WriteAllText($dlg.FileName,([ordered]@{schema='manual_arm_hold_v2';physical_gate='CLOSED';events=$script:events}|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false));Log '已保存'}
 $dlg.Dispose()
})
$form.Add_FormClosing({Close-Port})
Refresh-Ports;Update-UI
if($SmokeTest){
 if($script:rows.Count -ne 6 -or @($script:rows|Where-Object {$_.Send.Enabled -or $_.Release.Enabled}).Count -ne 0 -or $script:connected -or $timer.Enabled -or $poseNext.Enabled -or $poseSave.Enabled){throw 'Smoke test failed'}
 $timer.Dispose();$form.Dispose();'PASS V2 WinForms six rows, all motion disabled, timer stopped';return
}
[void]$form.ShowDialog();$timer.Dispose();$form.Dispose()
