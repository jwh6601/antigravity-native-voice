<div align="center">

# 🎙️ Antigravity Native Voice

**别再拿充满错字的语音转文字，去喂原生多模态大模型了。**  
按住 `F8` 直接把**原生 `.m4a` 真声**贴进 [Google Antigravity](https://antigravity.google) 输入框——当轮 **0 字幕干扰、100% 裸耳直听**你的每一声笑场、气声悄悄话、叹气与停顿；等你收到回复的瞬间，后台热预热的离线 `SenseVoiceSmall` + 官方 `PostInvocation` 钩子在 **<10ms** 内把**完整文字底片**静默写入折叠的 `systemMessage` 与回听索引，做到**正文 0 字复读、当轮零冲突、`/compact` 永不失忆**。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#环境要求)
[![ASR: Offline SenseVoice](https://img.shields.io/badge/ASR-本地离线%20SenseVoiceSmall-2EA44F.svg)](#实测性能)
[![Hook Latency](https://img.shields.io/badge/钩子缓存命中-~7ms-8A2BE2.svg)](#实测性能)

[English](README.md) · [简体中文](README_CN.md)

</div>

---

## 为什么做这个工具？

目前市面上给 AI IDE 用的语音工具，几乎全卡死在两个极端：
1. **传统 STT 听写派**（`Whisper -> 塞文字`）：彻底阉割了原生多模态模型听语气、重音、反讽和情绪的能力，还经常把专业名词听劈叉（比如反复把 *Codex* 识别成 *Claude*）。
2. **实时通话派**（Live / Realtime Voice Chat）：适合嘴炮闲聊，但不适合看代码 diff、没法发之前试听反悔、也没法自然融入长链路异步工程对话。

以 Gemini 为代表的原生音频多模态模型**本来就能直接听懂原声**，唯一真正的痛点是**长期记忆留档**：
- 一旦对话变长触发 `/compact`，旧音频附件会被系统裁成 `[Attachment omitted]`，纯发音频必然失忆；
- 如果让模型在每次回复顶部把你刚口喷的 1 分钟原话复述一遍，又会严重刷屏、污染干净的工程输出。

**Antigravity Native Voice 用「双轨原生架构」把这两个死结一刀全解了。**

| 核心体验 | 传统 STT 听写 | 实时语音通话 | **Antigravity Native Voice** |
| :--- | :---: | :---: | :---: |
| 大模型能否听见真实情绪、叹气、笑声与停顿 | ❌ 被转写抹平 | ✅ 支持 | ✅ **100% 原声直听** |
| 发送前可试听预览 / 随时取消 | ⚠️ 手改错别字 | ❌ 实时流 | ✅ **贴入草稿卡片，绝不自动按回车** |
| 触发 `/compact` 后能否保留完整原话与检索 | ✅ 文字留存 | ❌ 易丢失 | ✅ **折叠 `systemMessage` 永久底片** |
| 助手回复正文是否干净无复读 | ✅ 干净 | ✅ 干净 | ✅ **正文 0 字复读** |
| 契合深度写代码 / 看 diff / 长对话异步节奏 | ✅ 契合 | ❌ 割裂 | ✅ **无缝丝滑** |
| 额外云端转写 API 费用 | 经常需要 | 持续计费 | ✅ **¥0（纯本地 CPU 离线 ONNX）** |

---

## 双轨架构原理

```mermaid
flowchart LR
    U["按住 F8 说话"] --> R["AGYVoiceInput (原生 Win32 悬浮胶囊)"]
    R -- "松开 F8" --> E["ffmpeg 64kbps 单声道 .m4a<br/>永久落盘归档"]
    E --> C["轨道 A：Win32 CF_HDROP<br/>自动贴入 Ctrl+V（绝不按 Enter）"]
    C --> A["Antigravity 输入框<br/>可试听预览音频卡片"]
    A -- "确认后按 Enter 发送" --> M["原生多模态大模型<br/>100% 听真声与情绪"]

    E -. "后台守护线程<br/>(你瞄卡片的 1-2 秒内同步完成)" .-> S["轨道 B：热驻留 SenseVoiceSmall<br/>本地离线 ONNX (CPU 30x+ 实时率)"]
    S -. "按文件 SHA256 写缓存<br/>+ 同名 .txt 文本归档" .-> K[("SHA256 缓存")]
    M -- "PostInvocation 全局钩子<br/>(当轮 100% 裸耳听完后触发)" --> H["pre_invocation_hook.py<br/>~7ms 纯标准库秒中缓存"]
    K --> H
    H --> T["静默注入折叠 systemMessage<br/>+ voice_index.jsonl 扛 /compact"]
```

### 硬核工程细节
- **零字幕裸耳盲听（`PostInvocation` v1.2 突破）**：实测发现，若在模型听音频*之前*就把转写文字注入眼前，会触发「字幕分心效应」——多模态注意力容易偷懒扫文字，反而削弱对极轻气声、悄悄话和微妙停顿的敏锐度。升级为 **`PostInvocation`** 后，模型当轮 **0 字幕 100% 裸耳直听原声**（顺带从物理上彻底根除了“当轮 ASR 错字与原声冲突”的可能），回答完后的 7ms 内再由钩子静默将底片写入轨迹。
- **0 感知延迟预转写缓存**：Antigravity 接收粘贴的 `.m4a` 与本地归档文件字节 100% 一致（SHA256 完全相同）。松开 `F8` 贴入输入框的瞬间，常驻后台的热预热 `SenseVoiceSmall` 就已开始转写；触发 `PostInvocation` 钩子时仅用 Python 标准库秒读缓存（甚至不 `import` ONNX），全程仅 **~7ms**。
- **零情绪偏置 + 低信任安全信封**：绝不向大模型注入本地 ASR 猜测的情绪标签，把语气判断 100% 交还原生耳朵；归档底片采用 `<voice_archive_transcript trust="low" purpose="archival_search_only">` 包裹并明文声明冲突优先级。
- **跨会话持久化语音回听索引（`voice_index.jsonl`，v1.1）**：每条语音自动追加一条轻量索引记录（`conversation_id / step_index / sha256 / audio_path / text`）至归档目录，并在折叠底片附带原音频路径，即便 `/compact` 压缩后，Agent 依然可随时检索并重新“回听”历史原声。
- **长语音静音谷底切分（永不截断）**：超过 28 秒的长口喷自动在 `18s–28s` 区间搜寻最低 RMS 能量谷底自然切段，一口气说几分钟也能完整无缝拼接。
- **防误贴白名单保护**：仅当前台窗口为白名单进程（默认 `antigravity.exe`）时才模拟 `Ctrl+V`；在微信、钉钉、游戏里误按绝不会乱贴文件。
- **零 Tkinter 原生 Win32 毛玻璃 HUD**：纯 `UpdateLayeredWindow` + 2 倍超采样抗锯齿圆角悬浮胶囊，不抢输入框焦点、带 12 格实时电平条与低音量麦克风提醒。
- **免疫 Windows GBK 管道乱码**：钩子输出采用 `-X utf8` + 纯 7-bit ASCII JSON 转义（`ensure_ascii=True`），彻底规避 Windows CP936 管道导致 protojson 解析静默失效的暗坑。

---

## 实测性能

实测环境：**无独显轻薄本 CPU**（AMD Ryzen 7 7840HS，4 线程，`SenseVoiceSmall` int8 ONNX）：

| 语音时长 | 自动静音谷底切段数 | 本地离线预转耗时 | 实时加速倍率 | `PreInvocation` 钩子耗时（命中缓存） |
| :---: | :---: | :---: | :---: | :---: |
| **21.3 秒** | 1 段 | **~0.75 秒** | ~28x | **~7 ms** |
| **44.8 秒** | 2 段 | **1.56 秒** | ~29x | **7 ms** |
| **60.5 秒** | 3 段 | **1.85 秒** | **32.7x** | **~13 ms** |
| **77.4 秒** | 4 段 | **2.29 秒** | **33.8x** | **~10 ms** |

---

## 三步快速上手（Windows 10 / 11）

### 环境要求
- Windows 10 / 11（64 位）
- Python 3.10+（推荐 3.12）
- 系统 `PATH` 中包含 `ffmpeg`（未安装可执行 `winget install Gyan.FFmpeg`）

### 1. 克隆仓库并一键安装

```powershell
git clone https://github.com/jwh6601/antigravity-native-voice.git
cd antigravity-native-voice
python install.py --startup --launch
```

`install.py` 会自动完成：
1. 安装 Python 依赖（`sounddevice`、`pillow`、`pystray`、`sherpa-onnx`、`numpy`）；
2. 自动下载并解压官方 `SenseVoiceSmall` int8 ONNX 离线模型（压缩包 ~158 MB）；
3. 生成 `config.json` 并自动探测本机路径；
4. 安全无损合并写入 `~/.gemini/config/hooks.json`（保留你原有的其他钩子）；
5. 可选配置开机自启（`--startup`）并后台无黑框拉起托盘常驻程序（`--launch`）。

### 2. 可选：在 `~/.gemini/config/GEMINI.md` 中补一行防复读说明

```markdown
- **原生语音消息静默留档**：用户上传音频附件时，全局 `PreInvocation` 钩子会自动在后台把完整原话注入折叠的 `systemMessage` 做长期检索与 `/compact` 留档；因此回复正文禁止重复复述或转写用户原话，直接原声理解并自然回复即可。
```

### 3. 直接开聊！
1. 光标点进 Antigravity 输入框；
2. 两种录音方式随切随用（录音期间随时按 `ESC` 无痕取消）：
   - **按住对讲（`F8`）**：按住 `F8` 说话、松开贴入（适合快节奏聊天）；
   - **免提开关（`F9`）**：按一下 `F9` 开录，双手彻底解放去翻代码、滚文档，说完再按一下 `F9` 结束并贴入（适合项目审查和长需求口述）；
3. 音频卡片自动贴进输入框，想听可以点播预览，满意直接按 **Enter** 发送。

随时右键任务栏右下角蓝色麦克风托盘图标，即可打开语音归档目录、重新复制上一条语音、或开关开机自启。

---

## 已实测跨模型通用（不仅限于 Antigravity！）

本项目的录音层、离线 ASR 层与剪贴板原生粘贴层完全与具体 Agent 解耦，只有 `PreInvocation` 记忆钩子与 Antigravity 绑定。

**目前已实测原生直听打通：**
- **Google Antigravity（Gemini）**：完整双轨 PTT + 7ms `PreInvocation` 静默底片钩子
- **ChatGPT 桌面/网页端（如 GPT Astra 6.3）**：实测直接粘贴生成的 `.m4a` 文件即可原生直听完整语音
- **Gemini 网页版 / Google AI Studio**：支持直接粘贴 `.m4a` 音频附件

只需编辑 `config.json` 将对应进程名加入 `target_processes` 白名单即可一键跨平台复用：

```json
{
  "hotkey": "F8",
  "archive_dir": "D:\\VoiceArchive",
  "target_processes": [
    "antigravity.exe",
    "chrome.exe",
    "msedge.exe"
  ],
  "asr_enabled": true,
  "asr_threads": 4
}
```

支持自定义常用热键：`F1`–`F12`、`RALT`、`RCTRL`、`PAUSE`、`SCROLL`、`CAPS`、`INSERT`，或任意 Windows 十六进制虚拟键码（如 `"0x77"`）。

---

## 开源协议

[MIT License](LICENSE) © 2026 jwh6601
