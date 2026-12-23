# mi-tv-mac

Mac 接小米或 Redmi 电视，遇到黑屏、找不到信号或输入源不对时，可以分别检查 Mac 显示输出、电视局域网遥控服务和 MiLink 端口。诊断命令只读取状态，不发按键。

[English](README.md) · [MIT 许可证](LICENSE)

## 先查显示输出

需要 macOS 和 Python 3.9 或更新版本，无需安装 Python 依赖。在 `mi_tv.py` 所在目录运行下面的命令。

```sh
python3 mi_tv.py diagnose
```

如果你知道电视的局域网 IPv4 地址或 Bonjour 主机名，把下面的 `tv.example` 换成实际地址，就能同时检查三项。只对自己有权管理的电视操作，并使用可信的局域网。

```sh
export MI_TV_HOST=tv.example
python3 mi_tv.py diagnose
```

Mac mini 连接 Redmi 电视的一次实测结果

```text
display   3840 x 2160, awake
remote    responding
milink    reachable
```

| 输出 | 含义与处理 |
| --- | --- |
| `display` 显示 `asleep` | Mac 显示输出在休眠。可运行 `caffeinate -d -u -t 30` 临时唤醒。 |
| `display` 显示 `not detected` | 检查 HDMI 连接和「系统信息」里的显示器名称。默认查找 `Mi TV`，可用 `--display-name` 指定完整名称。 |
| `remote` 显示 `responding` | 电视的 6095 端口响应了状态请求。电视待机时也可能响应。 |
| `milink` 显示 `reachable` | 6091 端口能连接。若线接在 HDMI 1，可尝试 `python3 mi_tv.py hdmi1`。 |
| 两项网络检查都失败 | 检查供电和网络地址。电视仍有供电时，可以再试 HDMI-CEC。 |

脚本调用可用 `python3 mi_tv.py diagnose --json`。每项结果含 `ok` 和 `detail` 两个字段。未设置电视地址时只检查显示输出。退出码 0 表示检查或请求成功，1 表示至少一项失败或输出休眠，2 表示用法有误。

## 遥控与开机

```sh
python3 mi_tv.py status --host tv.example
python3 mi_tv.py hdmi1 --host tv.example
python3 mi_tv.py volume-down --host tv.example
python3 mi_tv.py --help
```

`--host` 可覆盖环境变量。切换输入源和网络唤醒会分别检查按下与松开的回执。收到回执后仍需查看实际画面。电源键可能把正在显示的电视关掉，因此 `power-button` 需要额外加 `--confirm-toggle`，请勿反复尝试。

若要通过 HDMI 开机，需使用支持 CEC 的 Mac 和连接方式，在电视上开启 CEC 遥控和自动开机，并单独安装 [MacTV](https://github.com/pengchujin/MacTV)。本项目调用它的 [MacTVCEC 工具](https://github.com/pengchujin/MacTV/blob/b0d7db0b3b83454a1cf8e39d692a9a76f9024139/CLI/main.swift)，仓库内不含该二进制文件。

```sh
python3 mi_tv.py cec-wake
```

默认路径为 `/Applications/MacTV.app/Contents/MacOS/MacTVCEC`。也可以通过 `--cec-tool` 或 `MI_TV_CEC` 指向受信任的工具。此命令要求只有一条 CEC 连接，无需连接电视网络。它发送开机指令，等电视报告已开机后，临时唤醒 Mac 显示输出 30 秒并请求切回 Mac。若始终收不到开机状态，就停止操作。

## 验证范围

此工具源于一台 Mac mini 与一台 Redmi 电视的日常使用。2026 年 12 月整理首个公开版本时，实机验证了 4K 显示输出和两项网络检查。此前本地版本在开启 CEC 自动开机后成功唤醒过电视，同一台电视在待机时也出现过网络唤醒超时。不同型号和固件的表现可能不同。

离线测试不需要电视，也不会发送真实按键。

```sh
python3 -m unittest discover -s tests -v
```

欢迎[反馈其他机型的兼容性](https://github.com/BlackishGreenNight/I-love-u/issues/new)。请附上电视型号、macOS 版本、连接方式、所用命令、脱敏结果和实际画面。请隐去个人姓名、地址、设备序列号和网络标识。
