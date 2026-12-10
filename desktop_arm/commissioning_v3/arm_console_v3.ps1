param([switch]$SmokeTest,[switch]$SimulationTest)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'v3_protocol.ps1')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$simExe='E:\ArduinoNano\Build\nano-arm-control-v3-20261206\sim_controller.exe'
$script:st=New-V3Default
$script:serial=$null;$script:sim=$null;$script:connected=$false;$script:real=$false;$script:busy=$false
$script:jogAxis=-1;$script:jogDirection=0;$script:jogButton=$null;$script:haltPending=$false
$script:clock=[Diagnostics.Stopwatch]::StartNew();$script:lastTick=0
$script:records=[Collections.Generic.List[object]]::new()
$script:profiles=@{};$script:reverse=[bool[]]@($false,$false,$false,$false,$false,$false)
$script:uiSync=$false
$form=[Windows.Forms.Form]::new()
$form.Text='桌面机械臂 V3 · 手动控制与行程标定'
$form.Size=[Drawing.Size]::new(1370,905);$form.MinimumSize=[Drawing.Size]::new(1040,670)
$form.AutoScroll=$true;$form.AutoScrollMinSize=[Drawing.Size]::new(1330,860)
$form.StartPosition='CenterScreen';$form.Font=[Drawing.Font]::new('Microsoft YaHei UI',10)
$form.BackColor=[Drawing.Color]::FromArgb(246,248,251)
function Label([string]$t,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Label]::new();$c.Text=$t;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
function Button([string]$t,[int]$x,[int]$y,[int]$w,[int]$h){
 $c=[Windows.Forms.Button]::new();$c.Text=$t;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,$h);$form.Controls.Add($c);return $c
}
function Number([int]$x,[int]$y,[int]$w,[int]$lo,[int]$hi,[int]$v){
 $c=[Windows.Forms.NumericUpDown]::new();$c.Minimum=$lo;$c.Maximum=$hi;$c.Value=$v;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,30);$form.Controls.Add($c);return $c
}
function Combo([int]$x,[int]$y,[int]$w,[string[]]$items){
 $c=[Windows.Forms.ComboBox]::new();$c.DropDownStyle='DropDownList';$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,30);$c.Items.AddRange($items);if($items.Count){$c.SelectedIndex=0};$form.Controls.Add($c);return $c
}
function CheckBox([string]$t,[int]$x,[int]$y,[int]$w){
 $c=[Windows.Forms.CheckBox]::new();$c.Text=$t;$c.Location=[Drawing.Point]::new($x,$y);$c.Size=[Drawing.Size]::new($w,27);$form.Controls.Add($c);return $c
}
$title=Label '六轴机械臂 / V3' 20 12 690 38
$title.Font=[Drawing.Font]::new('Microsoft YaHei UI',19,[Drawing.FontStyle]::Bold)
$stateLabel=Label '未连接 · 默认离线模拟' 850 22 460 27
$null=Label '目标编辑与输出分离；原厂映射不是机械安全行程。首次启用仍可能大幅转动。实机需独立支撑、空载和合格供电。' 20 54 1290 25
$mode=Combo 20 88 160 @('离线模拟','真实 Nano / COM9')
$connect=Button '连接' 190 86 94 34
$disconnect=Button '断开' 294 86 90 34
$null=Label '保持轴数上限' 400 93 120 26
$cap=Number 520 88 60 1 6 1;$capApply=Button '设置' 588 86 70 34
$null=Label '指令速度 μs/s' 674 93 120 26
$speed=Combo 800 88 90 @('50','100','150','200','250');$speed.SelectedIndex=1
$speedApply=Button '设置' 897 86 70 34
$halt=Button '停止移动 · 保持' 980 85 165 38
$stop=Button '全部卸力' 1155 85 155 38
$stop.BackColor=[Drawing.Color]::FromArgb(176,48,48);$stop.ForeColor=[Drawing.Color]::White
$ready=CheckBox '现场准备完成（实机：独立支撑、手远离机构、供电与配电容量已确认，可立即断电）' 20 132 1110
$null=Label '滑块 / 数字仅编辑目标；点「应用」才移动。已保持的轴可按住 + / − 连续微调，松开停止。' 20 163 1285 26
$headers=@(@('关节 / 引脚',20,150),@('原厂映射 μs',170,130),@('当前允许窗口',305,130),@('输出 / 目标 μs',440,170),@('目标滑块',615,265),@('目标',885,82),@('应用',980,90),@('按住点动',1080,135),@('释放',1225,85))
foreach($h in $headers){$l=Label $h[0] $h[1] 197 $h[2] 27;$l.Font=[Drawing.Font]::new('Microsoft YaHei UI',10,[Drawing.FontStyle]::Bold)}
$script:rows=@()
foreach($a in $script:V3Axes){
 $y=231+48*$a.Id
 $null=Label "$($a.Name) · D$($a.Pin)" 20 ($y+5) 148 28
 $null=Label "$($a.FactoryLo)–$($a.HardHi)" 170 ($y+5) 130 28
 $window=Label "$($a.StartLo)–$($a.StartHi)" 305 ($y+5) 130 28
 $out=Label '未启用' 440 ($y+5) 170 28
 $bar=[Windows.Forms.TrackBar]::new();$bar.Minimum=$a.StartLo;$bar.Maximum=$a.StartHi;$bar.Value=$a.Home;$bar.TickStyle='None';$bar.SmallChange=1;$bar.LargeChange=10;$bar.Location=[Drawing.Point]::new(610,$y);$bar.Size=[Drawing.Size]::new(270,38);$bar.Tag=$a.Id;$form.Controls.Add($bar)
 $num=Number 885 $y 82 $a.StartLo $a.StartHi $a.Home;$num.Tag=$a.Id
 $send=Button '启用' 980 $y 90 34;$send.Tag=$a.Id
 $minus=Button '−' 1080 $y 60 34;$minus.Tag=@($a.Id,-1)
 $plus=Button '+' 1147 $y 60 34;$plus.Tag=@($a.Id,1)
 $rel=Button '卸力' 1225 $y 85 34;$rel.Tag=$a.Id
 $script:rows+=([pscustomobject]@{Window=$window;Out=$out;Bar=$bar;Num=$num;Send=$send;Minus=$minus;Plus=$plus;Release=$rel})
}
$calTitle=Label '独立关节标定 / 配置' 20 522 420 30
$calTitle.Font=[Drawing.Font]::new('Microsoft YaHei UI',13,[Drawing.FontStyle]::Bold)
$axisPick=Combo 20 558 170 @($script:V3Axes|ForEach-Object {"$($_.Name) · D$($_.Pin)"})
$lowExtend=Button '低端 +25范围' 205 556 137 33
$highExtend=Button '高端 +25范围' 352 556 137 33
$copyWindow=Button '复制窗口/参考' 499 556 150 33
$currentRef=Button '当前输出作参考' 659 556 150 33
$confirmEdge=CheckBox '已观察无阻挡，可继续探索' 826 560 460
$null=Label '已验证下限' 20 610 100 25
$editLo=Number 122 605 83 544 1400 550
$null=Label '上限' 215 610 55 25
$editHi=Number 271 605 83 544 1400 740
$null=Label '参考/零点' 365 610 100 25
$editRef=Number 468 605 83 544 1400 625
$reverseJog=CheckBox '反转 + / −' 563 606 140
$confirmRange=CheckBox '范围与参考已实际核验' 710 606 230
$applyRange=Button '应用已验证标定' 960 603 165 35
$factoryDraft=Button '原厂值草稿' 1135 603 175 35
$note=Label '扩展窗口不等于验证端点；在当前位置到达边界且无异常后才扩展。自定义标定只能在全部卸力时应用。' 20 648 1290 28
$pose=Button '记录当前六轴姿态' 20 687 190 35
$export=Button '导出记录/标定' 220 687 180 35
$import=Button '导入标定草稿' 410 687 175 35
$null=Label '姿态/观察备注' 600 694 130 26
$memo=[Windows.Forms.TextBox]::new();$memo.Location=[Drawing.Point]::new(733,690);$memo.Size=[Drawing.Size]::new(577,30);$form.Controls.Add($memo)
$log=[Windows.Forms.TextBox]::new();$log.Multiline=$true;$log.ReadOnly=$true;$log.ScrollBars='Vertical';$log.Location=[Drawing.Point]::new(20,736);$log.Size=[Drawing.Size]::new(1290,97);$form.Controls.Add($log)
$null=Label 'HALT 保持当前输出；STOP/断线/故障会卸力，可能下落。任何嗡鸣、碰撞或发热立即物理断电。' 20 840 1290 26
$timer=[Windows.Forms.Timer]::new();$timer.Interval=100
function Log([string]$t){$log.AppendText(("{0:HH:mm:ss}  {1}" -f (Get-Date),$t)+[Environment]::NewLine)}
function Record([string]$kind,$data){
 $script:records.Add([ordered]@{time=(Get-Date).ToString('o');mode=if($script:real){'hardware'}else{'simulation'};kind=$kind;data=$data})
}
function Exchange([string]$c){
 if($null -ne $script:sim){$r=Send-V3Simulator $script:sim $c}
 elseif($null -ne $script:serial -and $script:serial.IsOpen){$script:serial.WriteLine($c);$r=$script:serial.ReadLine().TrimEnd("`r")}
 else{throw 'Not connected'}
 if($c -notin @('STATUS','PING') -and !$c.StartsWith('SIM_TICK ')){Log "$c => $r"}
 return $r
}
function Advance-Sim {
 if($null -ne $script:sim){
  $now=$script:clock.ElapsedMilliseconds
  $delta=[int][Math]::Min(10000,[Math]::Max(0,$now-$script:lastTick));$script:lastTick=$now
  if($delta){Confirm-V3 {param($c) Exchange $c} "SIM_TICK $delta" 'OK SIM_TICK'}
 }
}
function Set-RowTarget([int]$i,[int]$v){
 $r=$script:rows[$i];$v=[Math]::Max($script:st.Lo[$i],[Math]::Min($script:st.Hi[$i],$v))
 $old=$script:uiSync;$script:uiSync=$true
 try{$r.Bar.Value=$v;$r.Num.Value=$v}finally{$script:uiSync=$old}
}
function Load-Editor([int]$i,[switch]$Factory,[switch]$Current){
 $a=$script:V3Axes[$i]
 if($Factory){$l=$a.StartLo;$h=$a.StartHi;$r=$a.Home;$rev=$false}
 elseif(!$Current -and $script:profiles.ContainsKey($i)){
  $p=$script:profiles[$i];$l=$p.lo_us;$h=$p.hi_us;$r=$p.ref_us;$rev=$p.reverse_jog
 }else{$l=$script:st.Lo[$i];$h=$script:st.Hi[$i];$r=$script:st.Ref[$i];$rev=$script:reverse[$i]}
 $editLo.Value=$l;$editHi.Value=$h;$editRef.Value=$r;$reverseJog.Checked=$rev;$confirmRange.Checked=$false
}
function Update-UI{
 $script:uiSync=$true
 try{
  $m=if($script:real){'实机'}else{'模拟'}
  $stateLabel.Text=if($script:connected){"$m · 保持 $($script:st.Count)/$($script:st.Cap) · "+$(if($script:st.Moving -ge 0){"$($script:V3Axes[$script:st.Moving].Name) 调整中"}else{'待命'})}else{'未连接 · 无输出'}
  $base=$script:connected -and !$script:busy
  $free=$base -and $script:st.Moving -eq -1 -and $script:jogAxis -lt 0
  $permit=$free -and $ready.Checked
  $mode.Enabled=!$script:connected -and !$script:busy
  $connect.Enabled=$mode.Enabled;$disconnect.Enabled=$base
  $ready.Enabled=$free -and !$script:st.Mask
  $cap.Enabled=$free -and !$script:st.Mask;$capApply.Enabled=$permit -and !$script:st.Mask
  $speed.Enabled=$free;$speedApply.Enabled=$permit
  $halt.Enabled=$base;$stop.Enabled=$base
  for($i=0;$i -lt 6;$i++){
   $r=$script:rows[$i];$p=$script:st.Pos[$i];$l=$script:st.Lo[$i];$h=$script:st.Hi[$i]
   $r.Window.Text="$l–$h";$r.Out.Text=if($p){"$p / $($script:st.Goal[$i])"}else{'未启用'}
   $r.Out.ForeColor=if($p){[Drawing.Color]::FromArgb(12,105,77)}else{[Drawing.Color]::DimGray}
   if($r.Bar.Minimum -ne $l -or $r.Bar.Maximum -ne $h){
    $v=[Math]::Max($l,[Math]::Min($h,[int]$r.Num.Value))
    $r.Bar.Minimum=0;$r.Bar.Maximum=9999;$r.Bar.Value=$v;$r.Bar.Minimum=$l;$r.Bar.Maximum=$h
    $r.Num.Minimum=0;$r.Num.Maximum=9999;$r.Num.Value=$v;$r.Num.Minimum=$l;$r.Num.Maximum=$h
   }
   if(!$p){Set-RowTarget $i $script:st.Ref[$i]}
   $r.Bar.Enabled=$permit -and ($p -ne 0);$r.Num.Enabled=$r.Bar.Enabled
   $r.Send.Text=if($p){'应用'}else{'启用'}
   $r.Send.Enabled=$permit -and ($p -ne 0 -or $script:st.Count -lt $script:st.Cap)
   # Keep the captured jog button enabled through its own ramp.
   $r.Minus.Enabled=($permit -and ($p -ne 0)) -or ($base -and $script:jogAxis -eq $i -and $script:jogButton -eq $r.Minus)
   $r.Plus.Enabled=($permit -and ($p -ne 0)) -or ($base -and $script:jogAxis -eq $i -and $script:jogButton -eq $r.Plus)
   $r.Release.Enabled=$free -and ($p -ne 0)
  }
  $i=$axisPick.SelectedIndex
  if($i -ge 0){
   $a=$script:V3Axes[$i]
   $lowExtend.Enabled=$permit -and $confirmEdge.Checked -and $script:st.Pos[$i] -eq $script:st.Lo[$i] -and $script:st.Lo[$i] -gt $a.HardLo
   $highExtend.Enabled=$permit -and $confirmEdge.Checked -and $script:st.Pos[$i] -eq $script:st.Hi[$i] -and $script:st.Hi[$i] -lt $a.HardHi
   $currentRef.Enabled=$free -and ($script:st.Pos[$i] -ne 0)
  }
  $applyRange.Enabled=$permit -and !$script:st.Mask -and $confirmRange.Checked
  $pose.Enabled=$free -and $script:st.Mask -eq 63
  $export.Enabled=!$script:busy -and !$script:st.Mask -and $script:records.Count -gt 0
  $import.Enabled=$free -and !$script:st.Mask
 }finally{$script:uiSync=$false}
}
function Clear-Jog{
 $b=$script:jogButton;$script:jogAxis=-1;$script:jogDirection=0;$script:jogButton=$null
 if($null -ne $b -and $b.Capture){$b.Capture=$false}
}
function Close-Connection{
 $timer.Stop();Clear-Jog;$script:haltPending=$false
 if($script:connected){
  try{Confirm-V3 {param($c) Exchange $c} 'STOP' 'OK STOP'}catch{Log 'STOP未确认；实机必须物理断电。'}
 }
 if($null -ne $script:serial){try{$script:serial.Close()}catch{};$script:serial.Dispose();$script:serial=$null}
 if($null -ne $script:sim){try{Close-V3Simulator $script:sim}catch{Log $_.Exception.Message};$script:sim=$null}
 $script:connected=$false;$script:st=New-V3Default;$script:reverse=[bool[]]@($false,$false,$false,$false,$false,$false)
 $ready.Checked=$false;$cap.Value=1;$speed.SelectedIndex=1;$confirmEdge.Checked=$false;$confirmRange.Checked=$false
 Update-UI
}
function Fault([string]$m){Log "故障：$m";Record 'fault' $m;Close-Connection;Log '已尝试停止并断开；不得自动重试。实机需支撑及断电。'}
function Run-Operation([string]$kind,[int]$i=-1,[int]$v=0,[int]$l=0,[int]$h=0){
 if(!$script:connected -or $script:busy){return $false}
 $script:busy=$true
 try{
  Advance-Sim
  $script:st=Invoke-V3 {param($c) Exchange $c} $script:st $kind $i $v $l $h
  Record $kind ([ordered]@{axis=$i;value=$v;lo=$l;hi=$h;output_us=[int[]]$script:st.Pos.Clone();goal_us=[int[]]$script:st.Goal.Clone()})
  if($kind -eq 'HALT'){for($j=0;$j -lt 6;$j++){if($script:st.Pos[$j]){Set-RowTarget $j $script:st.Pos[$j]}}}
  if($kind -eq 'STOP'){$ready.Checked=$false;$cap.Value=1;$speed.SelectedIndex=1;$confirmEdge.Checked=$false;$confirmRange.Checked=$false;$script:reverse=[bool[]]@($false,$false,$false,$false,$false,$false)}
  return $true
 }catch{Fault $_.Exception.Message;return $false}
 finally{$script:busy=$false;Update-UI}
}
function End-Jog{
 if($script:jogAxis -lt 0){return}
 Clear-Jog
 if($script:connected){if($script:busy){$script:haltPending=$true}else{$null=Run-Operation 'HALT'}}
}
function Open-Connection([bool]$realMode){
 $script:real=$realMode;$script:busy=$true
 try{
  # Do not mix real and simulated records/profile drafts.
  $script:profiles=@{};$script:records.Clear();$script:reverse=[bool[]]@($false,$false,$false,$false,$false,$false)
  if($realMode){
   $dev=pnputil /enum-devices /connected /instanceid 'USB\VID_1A86&PID_7523\6&1c21cc97&0&3'
   if(($dev -join "`n") -notmatch 'USB-SERIAL CH340 \(COM9\)'){throw 'Expected Nano not found on COM9'}
   $script:serial=[IO.Ports.SerialPort]::new('COM9',115200,[IO.Ports.Parity]::None,8,[IO.Ports.StopBits]::One)
   $script:serial.ReadTimeout=650;$script:serial.WriteTimeout=650;$script:serial.NewLine="`n";$script:serial.DtrEnable=$true
   $script:serial.Open();Start-Sleep -Milliseconds 2500;$script:serial.DiscardInBuffer()
  }else{$script:sim=New-V3Simulator $simExe;$script:lastTick=$script:clock.ElapsedMilliseconds}
  Confirm-V3 {param($c) Exchange $c} 'INFO' 'OK NANO_ARM_CONTROL V3'
  $script:st=Sync-V3 {param($c) Exchange $c} (New-V3Default)
  $script:connected=$true;Record 'connected' 'No motion';Load-Editor $axisPick.SelectedIndex -Current
  $timer.Start();Log $(if($realMode){'实机已连接，默认全释放。'}else{'同源固件模拟器已连接，不访问串口。'})
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false;Update-UI}
}
$timer.Add_Tick({
 if(!$script:connected -or $script:busy){return}
 $script:busy=$true
 try{
  Advance-Sim;$script:st=Sync-V3 {param($c) Exchange $c} $script:st
 }catch{Fault $_.Exception.Message}
 finally{$script:busy=$false}
 if($script:connected){
  if($script:haltPending){$script:haltPending=$false;$null=Run-Operation 'HALT'}
  elseif($script:jogAxis -ge 0){
   if($null -eq $script:jogButton -or !$script:jogButton.Capture -or !([Windows.Forms.Control]::MouseButtons -band [Windows.Forms.MouseButtons]::Left) -or [Windows.Forms.Form]::ActiveForm -ne $form){End-Jog}
   elseif($script:st.Moving -eq -1){
    $i=$script:jogAxis;$v=Get-V3JogTarget $script:st $i $script:jogDirection
    if($v -ne $script:st.Pos[$i]){$null=Run-Operation 'MOVE' $i $v;Set-RowTarget $i $v}
   }
  }
  Update-UI
 }
})
$connect.Add_Click({
 if($script:connected){return}
 $realMode=$mode.SelectedIndex -eq 1
 if($realMode -and [Windows.Forms.MessageBox]::Show($form,'确认外部5V已断开、机械臂已独立支撑、旧控制台已关闭？连接会复位Nano。','实机连接','YesNo','Warning') -ne 'Yes'){return}
 Open-Connection $realMode
})
$disconnect.Add_Click({Close-Connection})
$halt.Add_Click({Clear-Jog;$null=Run-Operation 'HALT'})
$stop.Add_Click({Clear-Jog;$null=Run-Operation 'STOP'})
$ready.Add_CheckedChanged({Update-UI})
$capApply.Add_Click({
 if(!$ready.Checked -or $script:st.Mask){return}
 $n=[int]$cap.Value
 if($script:real -and $n -gt 1 -and [Windows.Forms.MessageBox]::Show($form,"已根据舵机额定/堵转电流、配电和导线确认可同时保持 $n 轴？现有5V3A未验证。",'供电确认','YesNo','Warning') -ne 'Yes'){return}
 $null=Run-Operation 'LIMIT' -1 $n
})
$speedApply.Add_Click({if($ready.Checked){$null=Run-Operation 'SPEED' -1 ($speed.SelectedIndex+1)}})
foreach($r in $script:rows){
 $r.Bar.Add_ValueChanged({param($sender,$e);if(!$script:uiSync){Set-RowTarget ([int]$sender.Tag) ([int]$sender.Value)}})
 $r.Num.Add_ValueChanged({param($sender,$e);if(!$script:uiSync){Set-RowTarget ([int]$sender.Tag) ([int]$sender.Value)}})
 $r.Send.Add_Click({
  param($sender,$e)
  if(!$ready.Checked -or !$script:connected -or $script:st.Moving -ne -1 -or $script:jogAxis -ge 0){return}
  $i=[int]$sender.Tag;$v=if($script:st.Pos[$i]){[int]$script:rows[$i].Num.Value}else{$script:st.Ref[$i]}
  $null=Run-Operation 'MOVE' $i $v
 })
 $r.Release.Add_Click({param($sender,$e);$null=Run-Operation 'RELEASE' ([int]$sender.Tag)})
 foreach($b in @($r.Minus,$r.Plus)){
  $b.Add_MouseDown({
   param($sender,$e)
   if($e.Button -ne [Windows.Forms.MouseButtons]::Left -or !$ready.Checked -or !$script:connected -or $script:busy -or $script:st.Moving -ne -1 -or $script:jogAxis -ge 0){return}
   $i=[int]$sender.Tag[0]
   if(!$script:st.Pos[$i]){return}
   $script:jogAxis=$i;$script:jogDirection=[int]$sender.Tag[1]*$(if($script:reverse[$i]){-1}else{1})
   $script:jogButton=$sender;$sender.Capture=$true
  })
  $b.Add_MouseUp({End-Jog})
  $b.Add_MouseCaptureChanged({param($sender,$e);if($script:jogButton -eq $sender -and !$sender.Capture){End-Jog}})
  $b.Add_MouseLeave({param($sender,$e);if($script:jogButton -eq $sender){End-Jog}})
 }
}
$form.Add_Deactivate({End-Jog})
$axisPick.Add_SelectedIndexChanged({if($axisPick.SelectedIndex -ge 0){Load-Editor $axisPick.SelectedIndex;$confirmEdge.Checked=$false;Update-UI}})
$confirmEdge.Add_CheckedChanged({Update-UI});$confirmRange.Add_CheckedChanged({Update-UI})
foreach($n in @($editLo,$editHi,$editRef)){$n.Add_ValueChanged({$confirmRange.Checked=$false})}
$reverseJog.Add_CheckedChanged({$confirmRange.Checked=$false})
$copyWindow.Add_Click({Load-Editor $axisPick.SelectedIndex -Current})
$currentRef.Add_Click({$i=$axisPick.SelectedIndex;if($script:st.Pos[$i]){Load-Editor $i -Current;$editRef.Value=$script:st.Pos[$i]}})
$factoryDraft.Add_Click({Load-Editor $axisPick.SelectedIndex -Factory})
$lowExtend.Add_Click({if($confirmEdge.Checked -and $ready.Checked){$null=Run-Operation 'WIDEN' $axisPick.SelectedIndex 0;$confirmEdge.Checked=$false}})
$highExtend.Add_Click({if($confirmEdge.Checked -and $ready.Checked){$null=Run-Operation 'WIDEN' $axisPick.SelectedIndex 1;$confirmEdge.Checked=$false}})
$applyRange.Add_Click({
 if(!$ready.Checked -or !$confirmRange.Checked -or $script:st.Mask){return}
 $i=$axisPick.SelectedIndex;$l=[int]$editLo.Value;$h=[int]$editHi.Value;$v=[int]$editRef.Value;$a=$script:V3Axes[$i]
 if($l -lt $a.HardLo -or $h -gt $a.HardHi -or $l -ge $h -or $v -lt $l -or $v -gt $h){Log '标定数值无效：需在原厂/库边界内且下限 < 上限、参考在范围内。';return}
 if(Run-Operation 'RANGE' $i $v $l $h){
  $script:reverse[$i]=$reverseJog.Checked
  $script:profiles[$i]=[ordered]@{axis=$i;lo_us=$l;hi_us=$h;ref_us=$v;reverse_jog=$reverseJog.Checked;source='operator_confirmed';time=(Get-Date).ToString('o')}
  Record 'calibration' $script:profiles[$i];$confirmRange.Checked=$false;Log '已应用人工确认的标定；不代表测量验证。'
 }
})
$pose.Add_Click({
 if(!$script:connected -or $script:st.Mask -ne 63 -or $script:st.Moving -ne -1){return}
 Record 'pose' ([ordered]@{targets_us=[int[]]$script:st.Pos.Clone();note=$memo.Text;automatic_replay=$false});Log '已记录当前六轴输出目标；不代表实测角度。'
})
$export.Add_Click({
 if($script:st.Mask){return}
 $dlg=[Windows.Forms.SaveFileDialog]::new();$dlg.Filter='JSON (*.json)|*.json';$dlg.FileName="arm-v3-$(Get-Date -Format yyyyMMdd-HHmmss).json";$dlg.OverwritePrompt=$true
 try{
  if($dlg.ShowDialog($form) -eq 'OK'){
   $obj=[ordered]@{schema='arm_control_v3';mode=if($script:real){'hardware'}else{'simulation'};physical_gate='CLOSED';profiles=@($script:profiles.Values);records=$script:records;note='Command targets only; no measured angle; no automatic replay'}
   [IO.File]::WriteAllText($dlg.FileName,($obj|ConvertTo-Json -Depth 10),[Text.UTF8Encoding]::new($false));Log "已保存 $($dlg.FileName)"
  }
 }finally{$dlg.Dispose()}
})
$import.Add_Click({
 if(!$script:connected -or $script:st.Mask){return}
 $dlg=[Windows.Forms.OpenFileDialog]::new();$dlg.Filter='JSON (*.json)|*.json'
 try{
  if($dlg.ShowDialog($form) -ne 'OK'){return}
  if((Get-Item -LiteralPath $dlg.FileName).Length -gt 2MB){throw 'Profile too large'}
  $obj=Get-Content -LiteralPath $dlg.FileName -Raw|ConvertFrom-Json -AsHashtable
  $m=if($script:real){'hardware'}else{'simulation'}
  if($obj.schema -cne 'arm_control_v3' -or $obj.mode -cne $m){throw '标定版本或模式不匹配；不能将模拟标定用于实机'}
  $draft=@{}
  foreach($p in @($obj.profiles)){
   if($null -eq $p){continue}
   $i=[int]$p.axis
   if($i -lt 0 -or $i -gt 5 -or $draft.ContainsKey($i) -or $p.source -cne 'operator_confirmed' -or $p.reverse_jog -isnot [bool]){throw 'Invalid profile'}
   $l=[int]$p.lo_us;$h=[int]$p.hi_us;$v=[int]$p.ref_us;$a=$script:V3Axes[$i]
   if($l -lt $a.HardLo -or $h -gt $a.HardHi -or $l -ge $h -or $v -lt $l -or $v -gt $h){throw 'Invalid calibration bounds'}
   $draft[$i]=[ordered]@{axis=$i;lo_us=$l;hi_us=$h;ref_us=$v;reverse_jog=[bool]$p.reverse_jog;source='operator_confirmed';time=$p.time}
  }
  $script:profiles=$draft;Load-Editor $axisPick.SelectedIndex;Log '已载入标定草稿，尚未写入控制器；逐轴确认后应用。'
 }catch{Log "导入失败：$($_.Exception.Message)"}
 finally{$dlg.Dispose();Update-UI}
})
$form.Add_FormClosing({Close-Connection})
Update-UI
if($SmokeTest -or $SimulationTest){
 if($script:rows.Count -ne 6 -or $script:connected -or $timer.Enabled -or $mode.SelectedIndex -ne 0 -or @($script:rows|Where-Object {$_.Send.Enabled -or $_.Bar.Enabled -or $_.Plus.Enabled -or $_.Release.Enabled}).Count){throw 'UI startup not safe'}
 if($SimulationTest){
  Open-Connection $false
  if(!$script:connected -or $null -ne $script:serial -or $null -eq $script:sim){throw 'Simulation connection failed'}
  $ready.Checked=$true
  if(!(Run-Operation 'RANGE' 1 1000 650 1400)){throw 'UI range failed'}
  if(!(Run-Operation 'MOVE' 1 1000)){throw 'UI enable failed'}
  if(!$script:rows[1].Bar.Enabled -or $script:rows[1].Bar.Minimum -ne 650 -or $script:rows[1].Bar.Maximum -ne 1400 -or $script:rows[2].Send.Enabled){throw 'UI range/cap mismatch'}
  $script:rows[1].Bar.Value=1300
  if($script:rows[1].Num.Value -ne 1300 -or $script:st.Pos[1] -ne 1000){throw 'Slider must stage only'}
  if(!(Run-Operation 'MOVE' 1 1300)){throw 'UI move failed'}
  if($script:st.Goal[1] -ne 1300 -or $script:st.Moving -ne 1){throw 'UI move state mismatch'}
  if(!(Run-Operation 'HALT') -or $script:st.Moving -ne -1 -or $script:st.Mask -ne 2){throw 'UI halt failed'}
  if(!(Run-Operation 'STOP') -or $script:st.Mask -ne 0){throw 'UI stop failed'}
  Close-Connection
  'PASS V3 WinForms + same-sketch simulator: staged slider, full configured range, hold cap, HALT, STOP; no serial'
 }else{'PASS V3 WinForms initial state: simulator default, motion disabled'}
 $timer.Dispose();$form.Dispose();return
}
[void]$form.ShowDialog();$timer.Dispose();$form.Dispose()
