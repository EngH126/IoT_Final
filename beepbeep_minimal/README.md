# 最小 BeepBeep 测距

电脑是固定锚节点 B，手机是目标 A。电脑发 50 ms 降频扫频，手机在收到后发升频扫频。电脑每轮保留一段完整的双工录音，在录完后匹配两种扫频，并用电脑与手机各自的采样间隔计算距离。TCP 负责启动每轮、交换采样间隔和同步结果。

采用 48 kHz 单声道录放，每轮记录 2 秒。以相关峰的位置计算 `(电脑采样间隔 - 手机采样间隔) / 48000 × 343 / 2`，再加上命令行指定的距离补偿。终端同时打印 B 自录峰和 A 回应峰，峰的位置以本轮电脑录音的起点为基准。

电脑自录的 B 扫频使用相关包络确定候选峰。以播放前的背景相关值和候选峰的突出程度筛选，在最强可靠峰之前 6 ms 内选最早的可靠峰。同一轮会话中，如果选出的 B 峰比上一有效 B 峰晚超过 1 ms，该轮标为 `anchor_b_late`，不输出距离。每次启动都重新建立参考，适应不同的录放设备和延迟。

## 运行

在仓库根目录 `final` 打开 PowerShell，使用原来的 `IoT_hw1` 环境。需要安装依赖时运行 `python -m pip install numpy scipy sounddevice`。

先做电脑自录测试，确认 9 号麦克风能录到 8 号扬声器的 B 扫频。这个命令会实际发声。

```powershell
conda activate IoT_hw1
python -m beepbeep_minimal.anchor --input-device 9 --output-device 8 --self-test --rounds 5
```

再启动手机和电脑的测距。手机继续使用 `IoT-Acoustic-v0.4.0.apk`，和电脑在同一个局域网。等电脑终端显示「等待手机连接」，在手机填电脑的 WLAN IPv4 地址和端口 `8765`，按「开始测距」。

```powershell
python -m beepbeep_minimal.anchor --input-device 9 --output-device 8 --rounds 15
```

先用零补偿在固定距离看有效轮数和峰值是否稳定。确认需要加 `0.04 m` 时，在上面的命令末尾加 `--distance-offset-m 0.04`。每条命令服务一轮手机会话，测完后退出。

需要复查选峰时，可以加 `--debug-dir beepbeep_minimal/diagnostics`。每次启动在该目录下新建 `trial-*` 子目录，保存每轮的原始 WAV 和 `rounds.jsonl`。后者包含 B 候选峰、背景相关值、实际采用的峰和失败原因。峰位以录音采样点为单位，除以 48 即为毫秒。
