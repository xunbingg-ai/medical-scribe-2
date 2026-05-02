# 病历转录助手 — 使用指南

## 前置准备（仅需一次）

### 1. 安装依赖

```powershell
pip install -r requirements.txt
```

### 2. 配置密钥

复制 `.env.example` 为 `.env`，填入以下真实密钥：

| 变量 | 说明 | 获取方式 |
|------|------|----------|
| `TENCENT_SECRET_ID` | 腾讯云子账号 SecretId | [CAM 用户管理](https://console.cloud.tencent.com/cam/user) |
| `TENCENT_SECRET_KEY` | 腾讯云子账号 SecretKey | 同上 |
| `DEEPSEEK_API_KEY` | DeepSeek API Key | [DeepSeek Platform](https://platform.deepseek.com) |
| `COS_BUCKET` | COS 存储桶名（可选） | [COS 控制台](https://console.cloud.tencent.com/cos5/bucket) |
| `ACCESS_PASSWORD` | 页面访问密码（可选） | 自己设置 |

### 3. 开通腾讯云语音识别服务

在 [语音识别控制台](https://console.cloud.tencent.com/asr) 点击「开通服务」→ 选择「录音文件识别」。

### 4. 安装 ngrok（远程访问时使用，可选）

1. 注册 [ngrok.com](https://ngrok.com)
2. 下载安装，按页面提示配置 authtoken
3. 仅需配置一次

### 5. 生成自签证书（本地 WiFi 访问时需要）

```powershell
openssl req -x509 -newkey rsa:2048 -keyout key.pem -out cert.pem -days 365 -nodes -subj "//CN=localhost"
```

---

## 启动服务器

### 方式 A：本地 WiFi（手机和电脑在同一网络）

```powershell
python -m uvicorn app:app --host 0.0.0.0 --port 8000 --ssl-keyfile key.pem --ssl-certfile cert.pem
```

1. 查看电脑 IP：另开 PowerShell 窗口，输入 `ipconfig`，找 IPv4 地址
2. 手机浏览器访问 `https://<你的IP>:8000`
3. 浏览器提示不安全 → 点「高级」→「继续前往」

### 方式 B：ngrok 远程访问（手机不管在哪都能用）

终端 1——启动服务器：
```powershell
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

终端 2——启动 ngrok 隧道：
```powershell
ngrok http 8000
```

ngrok 会显示一行 forwarding 地址，如：
```
Forwarding  https://xxxx.ngrok-free.dev -> http://localhost:8000
```

手机浏览器打开 `https://xxxx.ngrok-free.dev` 即可。

---

## 使用流程

1. 打开页面（如有密码先输入密码）
2. 点击「录制」按钮，允许麦克风权限
3. 开始问诊录音（计时器自动运行）
4. 点击「停止」结束录音
5. 等待「转录中...」→「整理病历中...」
6. 查看生成的 9 个模块病历
7. 点击「一键复制病历」粘贴到病房系统
8. 点击「重新录制」开始下一次

---

## 关闭服务

### 停止 uvicorn

在运行 uvicorn 的终端窗口按 `Ctrl+C`。

### 停止 ngrok

在运行 ngrok 的终端窗口按 `Ctrl+C`。

### 确认已关闭

两个终端窗口都按 `Ctrl+C` 后即完全停止，无后台残留进程。

---

## 常见问题

| 问题 | 解决方案 |
|------|----------|
| 录音提示"HTTP 协议无法使用" | 使用 HTTPS 或 ngrok（ngrok 自带 HTTPS） |
| 转录失败"User is unopened" | 在腾讯云控制台开通「录音文件识别」服务 |
| 手机访问不了本地地址 | 检查 Windows 防火墙是否允许 Python，或改用 ngrok |
| 病历整理失败 | 原始转录文本仍会显示，可手动整理 |
| 录音超过 10 分钟 | 需要配置 `COS_BUCKET`，音频会自动上传 COS 处理 |
