# 声波测距工作台

电脑锚点可与另一台电脑或安卓手机通过扬声器和麦克风测距，通过局域网 TCP 交换控制消息和测量数据。两种设备组合都支持 BeepBeep、FAR、串行和流水线完整测距，以及完整测距后用相位追踪更新距离。

## 安装与启动

需要 Python 3.12 环境。在项目根目录打开终端，安装依赖后进入 `code` 目录。

```powershell
python -m pip install -r requirments.txt
cd code
```

`tk` 提供图形界面所需的 Tkinter。运行 `python -m ui` 可选择「课堂展示」或「实验记录」。测距由独立的命令行进程执行。

## 双机使用

1. 两台笔记本接入同一局域网。在各自的 `code` 目录运行 `python -m sounddevice` 查看设备编号。每台电脑的录放设备须使用同一种 Windows 音频接口。
2. B 端运行 `python -m experiment anchor --rounds 15 --record trial-01.jsonl`，可加 `--input-device` 和 `--output-device` 指定设备。默认监听 TCP 端口 `8765`。
3. A 端运行 `python -m experiment target --host 192.168.1.23`，将地址换成 B 的局域网 IP。设备选项填写 A 本机的编号。

A 连接后自动采用 B 的测距方法、距离更新模式、信号参数和采样率。固定锚点 B 先发声，移动设备 A 收到后回发。B 汇总两端的时间间隔、计算距离，并把结果同步给 A。

开启相位追踪时，A 在收到 B 的指令后将双频导频接在声波应答后。B 录音并计算相位变化，把每次距离更新同步给 A。课堂展示版显示距离和有效刷新率，实验记录版支持统计和 CSV 导出。

两台设备须运行同一版本的程序。

## 手机端开发

手机作为移动目标 A。电脑命令用 `anchor --target-device android`，手机 App 填电脑的 WLAN IPv4 地址和 TCP 端口。测距方法、采样率和更新模式由锚点下发。安装 0.4.0 或更新的 APK。[小米手机端联调](android/README.md)

## 展示与实验记录

课堂版可试用「开始测距」。在 `code` 目录运行 `python -m ui --mode classroom`，点击按钮后再让手机连接电脑的 WLAN IPv4 地址和端口 `8765`。按钮使用安卓目标、WASAPI 9 + 8 分流录放、0.8 秒检波超时和 15 轮串行 BeepBeep。新记录保存为 `code/trial-classroom-*.jsonl`，终端会继续显示逐轮结果。课堂窗口可以关闭，命令行进程仍会继续测距。

排查课堂按钮启动后的 B 扫频漏检时，在 `code` 目录运行 `python -m ui --mode classroom --debug-b`。在课堂窗口点击「开始测距」，再从手机发起测距。每次点击生成一个独立的 `code/b-ui-debug/trial-classroom-*` 目录，终端会打印路径。等终端出现 `B audio debug saved`，目录中就有 B 的参考 WAV、本轮麦克风录音、实际送入 B 检测器的最后一段录音，以及记录搜索时序、采集状态和离线候选峰的 `rounds.jsonl`。诊断使用当前测距会话的音频流，文件写入与离线检波在会话结束后执行。

课堂诊断模式下可以选择 15 轮或 45 轮。定位重新开流时的漏检时，在同一个窗口先连续测 45 轮，再切到 15 轮测三组。每组都等诊断保存完成后再从电脑和手机启动下一组。按运行顺序记下终端打印的四个诊断目录名。

从 `code` 目录打开两个 PowerShell 窗口。第一个窗口手动启动测距，以下用安卓手机、WASAPI 9 + 8 和 15 轮串行 BeepBeep 作示例。

```powershell
python -m experiment anchor --target-device android --method BeepBeep --scheduling serial --input-device 9 --output-device 8 --chirp-timeout 0.8 --rounds 15 --record trial-01.jsonl
```

第二个窗口打开课堂展示。它读取记录文件，也可以在文件创建前开始等待。

```powershell
python -m ui --mode classroom --file trial-01.jsonl
```

手机随后连接锚点。终端打印距离时，课堂展示同步更新距离和有效刷新率。关闭展示窗口后，PowerShell 里的测距可以继续；可用手机的「停止测距」或在测距终端按 `Ctrl+C` 结束。

测量结束后，运行 `python -m ui --mode experiment --file trial-01.jsonl`，填写实验条件，再点击「导入已结束的记录」。可以导出逐轮和摘要 CSV。每轮新实验使用新的文件名，测距程序会保留同名的已有记录。

## 检查电脑能否自录 B 扫频

在 `code` 目录运行下面的命令。电脑通过正式测距所用的双工流播放和录制 B 扫频，手机无需连接。

```powershell
python -m experiment.probe_b --input-device 9 --output-device 8 --rounds 5
```

每轮显示在线检出、整段重检和最强相关峰的匹配度与位置。参考扫频和录音保存在 `code/b-self-probe/`。检出的时刻相对于录音搜索起点，包含音频缓冲延迟。

要试用 WASAPI 麦克风 9 和 MME 扬声器 3，在测距命令中加 `--audio-mode split` 并将 `--output-device` 改为 `3`。`split` 分别打开录音流和播放流，可以为两者选择不同的 Windows 音频接口。默认的 `duplex` 使用一条双工流。`probe_b` 也接受这组参数。

## 自录距离校准

自录距离是每台设备自己的扬声器到录音所用麦克风的直线距离。启动锚点时，用 `--a-self-m` 和 `--b-self-m` 填入脚本输出的两个值。

**尺量法**适合能辨认扬声器和麦克风位置的设备。在 `code` 目录运行，按提示输入两台设备各自的厘米数，脚本会输出要填的米数。也可直接传入数值，例如 `--a-cm 18.2 --b-cm 21.5`。

```powershell
python -m experiment.calibrate_self ruler
```

**双机参考距离法**可用实际声波测量对当前设备组合做校准。让两台设备静止并相对摆放，用卷尺分别量 A 扬声器到 B 麦克风、B 扬声器到 A 麦克风的直线距离，取平均作为参考距离。在 B 的 `code` 目录运行以下命令，将 `1.50` 换成实测的米数。

```powershell
python -m experiment.calibrate_self reference --reference-m 1.50
```

然后在 A 的 `code` 目录运行 `python -m experiment target --host 192.168.1.23`，将地址换成 B 的局域网 IP。A 会自动采用脚本的测距设置。若要固定设备，可在两台机器各用 `python -m sounddevice` 查询编号，再给对应命令加 `--input-device` 和 `--output-device`。

B 默认尝试 12 轮，使用有效读数的中位数估计两端**等效自录距离之和**，再均分为两个可填值。测距公式只使用这两个值的和。用这种方式得到的参数适用于当前设备组合和配置，记录误差时请用另一组距离验证。

## 代码结构

- `code/audio` 负责录音、播放和信号生成。
- `code/ranging` 实现到达时间检测、距离计算和相位追踪。
- `code/session` 负责双端通信，`code/experiment` 编排测距流程。
- `code/metrics` 负责数据统计和 CSV 导出，`code/ui` 提供图形界面。

如需运行无需音频硬件的回归测试，在 `code` 目录执行 `python -m unittest discover -s tests`。
