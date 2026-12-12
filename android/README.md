# 安卓目标端

手机作为目标 A，电脑作为锚节点 B。手机负责检测电脑扫频、回发扫频或导频，并显示电脑计算后回传的距离。

## 构建与安装

用 Android Studio 打开 `android` 目录。Gradle JDK 选择 JDK 17，并通过 SDK Manager 安装 Android SDK Platform 35 和 Build Tools 34.0.0。首次同步需要下载构建依赖。

也可在 `android` 目录使用随项目提供的 Gradle Wrapper 构建调试 APK：

```powershell
.\gradlew.bat :app:assembleDebug
```

生成文件位于 `app/build/outputs/apk/debug/app-debug.apk`。可以通过 Android Studio 的 Run 按钮安装到已开启 USB 调试的手机，也可以把 APK 传到手机后安装。应用最低支持 Android 6.0。

## 启动测距

1. 手机和电脑接入同一局域网，或让电脑加入手机热点。在电脑运行 `ipconfig` 查看当前网络接口的 IPv4 地址。
2. 电脑在 `code` 目录运行 `python -m ui`，进入「课堂展示」或「实验记录」。选择锚节点 B、目标设备「安卓手机」，设置录放设备和测距参数，再启动监听。
3. 手机打开「手机测距」，填写电脑的 IPv4 地址和 TCP 端口（默认 8765），点击「开始测距」并允许录音。扫频、采样率与追踪模式由锚节点下发。
4. 使用相位追踪时，先保持手机静止，界面显示「相位追踪中」后再沿测距方向移动。「停止测距」会请求电脑结束本次会话。

首次运行可使用串行 BeepBeep，在安静处让两台设备相距约 0.5–1 m，使用内置扬声器和麦克风。连接超时时，核对电脑 IPv4、监听端口以及 Windows 对 Python 入站连接的防火墙设置。手机没有回发扫频时，检查麦克风权限、手机媒体音量及实际播放设备。

电脑端命令行和实验设置见[项目 README](../README.md)。
