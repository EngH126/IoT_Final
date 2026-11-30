# 声波测距工作台

两台笔记本通过扬声器和麦克风测距，通过局域网 TCP 交换控制消息和测量数据。支持 BeepBeep、FAR，以及完整测距后用相位追踪更新距离。

## 安装与启动

需要Python 3.12环境。在项目根目录打开终端：

```powershell
python -m pip install -r requirments.txt
cd code
python -m ui
```

`tk` 提供图形界面所需的 Tkinter。启动后可选择「课堂展示」或「实验记录」。

## 双机使用

1. 两台笔记本接入同一局域网，并在界面中选择各自的麦克风和扬声器。
2. B 端选择「锚节点 B」，使用默认监听地址 `0.0.0.0` 和 TCP 端口 `8765`，点击「启动监听」。
3. A 端选择「目标设备 A」，填入 B 的局域网 IP 和相同端口，点击「开始测距」。

两端的测距方法、距离更新模式和信号参数应一致。课堂展示版显示距离和有效刷新率，实验记录版支持统计和 CSV 导出。

## 代码结构

- `code/audio` 负责录音、播放和信号生成。
- `code/ranging` 实现到达时间检测、距离计算和相位追踪。
- `code/session` 负责双端通信，`code/experiment` 编排测距流程。
- `code/metrics` 负责数据统计和 CSV 导出，`code/ui` 提供图形界面。

如需运行无需音频硬件的回归测试，在 `code` 目录执行 `python -m unittest discover -s tests`。
