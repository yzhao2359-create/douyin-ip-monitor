# Windows 任务计划部署

使用系统任务计划反复执行 `python monitor.py --once`，与常驻模式二选一。

## 1. 先验证单次运行

在 PowerShell 中进入项目目录并激活虚拟环境后执行：

```powershell
python .\monitor.py --once
```

确认 `logs/monitor.log` 中没有异常，且数据库里出现记录。

## 2. 创建计划任务

把下面命令中的路径替换为实际路径（PowerShell）：

```powershell
$python = "C:\path\to\douyin-ip-monitor\venv\Scripts\python.exe"
$script = "C:\path\to\douyin-ip-monitor\monitor.py"
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $script + '" --once')
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 60)
Register-ScheduledTask -TaskName "DouyinIPMonitor" -Action $action -Trigger $trigger -Description "抖音公开IP属地定时检查" -Force
```

查看与手动测试：

```powershell
Get-ScheduledTask -TaskName DouyinIPMonitor | Select-Object TaskName,State
Start-ScheduledTask -TaskName DouyinIPMonitor
```

删除任务：

```powershell
Unregister-ScheduledTask -TaskName DouyinIPMonitor -Confirm:$false
```

## 注意事项

- 任务运行账户需能访问项目目录及 `state/browser_state.json`。
- 建议间隔 ≥ 60 分钟，避免触发平台风控。
- 若改用常驻模式（`python monitor.py`），请不要同时启用此计划任务，以免重复检查。
