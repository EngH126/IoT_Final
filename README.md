# 声波测距工作台

电脑锚点可与另一台电脑或安卓手机通过扬声器和麦克风测距，通过局域网 TCP 交换控制消息和测量数据。两种设备组合都支持 BeepBeep、FAR、串行和流水线完整测距，以及完整测距后用相位追踪更新距离。

## 安装与启动

需要 Python 3.12 环境。在项目根目录打开终端，安装依赖后进入 `code` 目录。

```powershell
python -m pip install -r requirments.txt
cd code
```

`tk` 提供图形界面所需的 Tkinter。运行 `python -m ui` 可选择「课堂展示」或「实验记录」。也可用 `--mode classroom` 或 `--mode experiment` 直接进入。测距由独立的命令行进程执行。

## 双机使用

1. 两台笔记本接入同一局域网。在各自的 `code` 目录运行 `python -m sounddevice` 查看设备编号。每台电脑的录放设备须使用同一种 Windows 音频接口。
2. B 端运行 `python -m experiment anchor --rounds 15 --record recordings/trial-01.jsonl`，可加 `--input-device` 和 `--output-device` 指定设备。默认监听 TCP 端口 `8765`。
3. A 端运行 `python -m experiment target --host 192.168.1.23`，将地址换成 B 的局域网 IP。设备选项填写 A 本机的编号。

A 连接后自动采用 B 的测距方法、距离更新模式、信号参数和采样率。固定锚点 B 先发声，移动设备 A 收到后回发。B 汇总两端的时间间隔、计算距离，并把结果同步给 A。

开启相位追踪时，A 在收到 B 的指令后将双频导频接在声波应答后。B 录音并计算相位变化，把每次距离更新同步给 A。课堂展示版显示距离和有效刷新率。

两台设备须运行同一版本的程序。

## 手机端开发

手机作为移动目标 A。电脑命令用 `anchor --target-device android`，手机 App 填电脑的 WLAN IPv4 地址和 TCP 端口。测距方法、采样率和更新模式由锚点下发。安装 0.4.0 或更新的 APK。[小米手机端联调](android/README.md)

## 课堂展示

在 `code` 目录运行 `python -m ui --mode classroom` 打开课堂展示。锚节点 B 选择目标设备类型、麦克风和扬声器，在「测距参数」填写读数上限和自录距离，点击「开始监听」。安卓手机用原应用连接锚点。目标电脑选择「目标设备 A」，填写锚节点 IP 和端口，选择本机音频设备后点击「开始测距」。两台电脑各自选择支持全双工的同接口麦克风和扬声器。界面通过独立进程运行测距，自动显示结果，记录保存在 `code/recordings/trial-classroom-*.jsonl`。

锚节点可在「测距参数 → 测距模式」选择「相位追踪」。开始时保持目标静止。首次完整测距作为预热，后续连续三次有效距离的极差在 8 cm 以内时，取中位数作为距离基准。界面显示「相位追踪中」后可移动目标。已锁定的导频失锁后，若两次新完整测距与最后一个可信相位距离的极差在 3 cm 以内，就用两次新读数的平均值重建基准，否则走三轮定位流程。追踪窗口正常到期也走三轮定位。相位模式使用串行调度，默认上限为 1200 条读数，包含定位尝试和追踪读数。

排查课堂按钮启动后的 B 扫频漏检时，在 `code` 目录运行 `python -m ui --mode classroom --debug-b`。在课堂窗口点击「开始监听」，再从手机发起测距。每次点击生成一个独立的 `code/b-ui-debug/trial-classroom-*` 目录，终端会打印路径。等终端出现 `B audio debug saved`，目录中就有 B 的参考 WAV、本轮麦克风录音、实际送入 B 检测器的最后一段录音，以及记录搜索时序、采集状态和离线候选峰的 `rounds.jsonl`。诊断使用当前测距会话的音频流，文件写入与离线检波在会话结束后执行。

定位重新开流时的漏检时，在课堂诊断模式的「测距参数」中先填 45 轮连续测一组，再改成 15 轮测三组。每组都等诊断保存完成后再从电脑和手机启动下一组。按运行顺序记下终端打印的四个诊断目录名。

从 `code` 目录打开两个 PowerShell 窗口。第一个窗口手动启动测距，以下用安卓手机、WASAPI 9 + 8 和 15 轮串行 BeepBeep 作示例。

```powershell
python -m experiment anchor --target-device android --method BeepBeep --scheduling serial --input-device 9 --output-device 8 --chirp-timeout 0.8 --rounds 15 --record recordings/trial-01.jsonl
```

第二个窗口打开课堂展示。它读取记录文件，也可以在文件创建前开始等待。

```powershell
python -m ui --mode classroom --file recordings/trial-01.jsonl
```

手机随后连接锚点。终端打印距离时，课堂展示同步更新距离和有效刷新率。关闭展示窗口后，PowerShell 里的测距可以继续；可用手机的「停止测距」或在测距终端按 `Ctrl+C` 结束。

每轮新实验使用新的文件名，测距程序会保留同名的已有记录。

## 作业实测

锚节点运行 `python -m ui --mode experiment`。在「实验条件」选择 a 距离、b 设备朝向、c 信号参数与信噪比或 d 有效测距刷新率。填写场地、重复编号和对应条件。在「连接与设备」「测距参数」设置录放设备、自录距离、扫频频带、时长、振幅和轮间隔。a、b、c 使用完整测距，b 的距离固定为 3 m。d 可选择完整测距或相位追踪，并记录静止或移动条件。移动组用路线描述记录距离范围，逐条绝对误差留空。

点击「启动实验监听」，再让手机或另一台电脑连接。每个条件至少进行 3 次独立会话并填写不同的重复编号。d 默认在连接完成后计时 45 秒，填写定时时长时以时间为准，清空时长则使用读数上限。可随时点击「结束实验」并保存已测数据。定时结束会请求测距进程正常退出，摘要使用实际运行时长。

每次实验在 `code/recordings/experiments/<实验类型>/` 下建独立子目录。名称包含时间、主要条件、重复编号和唯一后缀。目录包含以下文件。

- `metadata.json` 保存实验条件、录放设备、请求参数、实际运行配置和结束状态。
- `events.jsonl` 保存原始读数、状态和相位诊断。
- `readings.csv` 保存逐读数时间、距离、绝对误差、有效标记、失败原因、A→B 和 B→A 的扫频 SNR，以及相位导频 SNR。
- `summary.csv` 和 `summary.json` 汇总有效率、全程有效刷新率、绝对误差均值和样本方差，以及双向扫频 SNR 均值和样本数。无可用数据时对应值留空。
- `refresh_rate.csv` 每秒记录一次近 5 秒有效刷新率，并记录最后的时点。

画 a、b、c 的误差分布时使用 `readings.csv`，按重复实验比较时使用各组的 `summary.csv`，画 d 的刷新率曲线时使用 `refresh_rate.csv`。

## 导频锁相测试

在 `code` 目录运行以下命令，将录放设备编号换成本机对应的设备。手机连接电脑的 IP 和 TCP 端口 8765，点击「开始测距」。每轮电脑发出扫频，手机在应答扫频后接上 3 kHz 和 5 kHz 导频。脚本直接发起导频轮，默认连测三轮。

```powershell
python -m experiment.probe_pilot --input-device 9 --output-device 8
```

终端输出正式追踪使用的首个窗口是否通过、两路导频的峰值振幅和信噪比，以及重新逐块扫描时首次连续三个音频块锁相的位置和最长连续锁相时长。时间以该轮 WAV 的开头为基准。每次运行在 `code/recordings/pilot-probe/` 下新建子目录，保存锚节点麦克风录音和逐块 JSON 报告。排查起锁时先保持手机静止，保持与课堂测试相同的音量和设备。

课堂相位模式会从原定位置向后搜索，连续 3 个 10 ms 块通过后显示「相位追踪中」。课堂模式默认将 5 kHz 导频幅度加倍。测试脚本默认两路幅度相同，可加 `--high-tone-gain 2` 对照。用 `--rounds 1` 可以比较每次重新连接的单轮结果，或加 `--round-gap 2` 测试同一次连接中每轮停播后的 2 秒等待。

课堂相位模式的 JSONL 会按导频尝试保存 `phase_diagnostic`，包含起锁和追踪各块的位置、两频点振幅、信噪比与拒绝原因。每次尝试结束后写入，便于将失败块和此前通过的块对照。

相位起锁使用 8 dB 信噪比门槛，锁定后使用 6 dB，两个频点均须通过。锁定后遇到单个弱导频块时暂停出数。下一块通过质量检查且双频跨块相位可以可靠解算时恢复。连续两个块偏弱或跨块相位不可靠时重新定位。JSONL 记录每块使用的门槛，并用 `hold_output`、`resume_output` 和 `reacquire` 标记对应动作。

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
- `code/metrics` 读取测距记录并计算刷新率与误差统计，`code/ui` 提供图形界面。

如需运行无需音频硬件的回归测试，在 `code` 目录执行 `python -m unittest discover -s tests`。
