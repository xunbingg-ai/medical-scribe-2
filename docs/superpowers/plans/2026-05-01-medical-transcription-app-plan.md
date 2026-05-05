# 病历转录助手 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建一个手机端 Web 应用，录制病房问诊音频（7-10分钟），通过腾讯云 ASR 转录 + DeepSeek V4 Flash 整理为结构化病历，支持一键复制。

**Architecture:** 单文件 FastAPI 后端（app.py）+ 单文件前端（static/index.html）。后端接收音频 → 腾讯云 ASR 转录 → DeepSeek 格式化 → 返回 JSON。前端用 MediaRecorder API 录制，内联 CSS/JS，无构建步骤。

**Tech Stack:** Python 3.10+, FastAPI, tencentcloud-sdk-python, cos-python-sdk-v5, openai (DeepSeek 兼容), MediaRecorder API, 原生 JS

---

### Task 1: 项目骨架搭建

**Files:**
- Create: `D:\scribe\requirements.txt`
- Create: `D:\scribe\.env.example`
- Create: `D:\scribe\.gitignore`

- [ ] **Step 1: 创建 requirements.txt**

```txt
fastapi==0.115.6
uvicorn[standard]==0.34.0
python-multipart==0.0.19
tencentcloud-sdk-python==3.0.1293
cos-python-sdk-v5==1.9.38
openai==1.61.0
python-dotenv==1.0.1
```

- [ ] **Step 2: 创建 .env.example**

```
TENCENT_SECRET_ID=your_secret_id_here
TENCENT_SECRET_KEY=your_secret_key_here
COS_BUCKET=your-bucket-name-1234567890
COS_REGION=ap-guangzhou
COS_FOLDER=audio/
DEEPSEEK_API_KEY=sk-your_deepseek_key_here
DEEPSEEK_MODEL=deepseek-chat
ACCESS_PASSWORD=
```

- [ ] **Step 3: 创建 .gitignore**

```
.env
__pycache__/
*.pyc
.venv/
venv/
```

- [ ] **Step 4: 初始化 git 并提交**

```bash
git init
git add requirements.txt .env.example .gitignore
git commit -m "chore: project scaffold"
```

- [ ] **Step 5: 复制 .env 并填入真实密钥**

```bash
cp .env.example .env
# 在编辑器中打开 .env 填入真实密钥
```

---

### Task 2: FastAPI 应用骨架 + 配置加载

**Files:**
- Create: `D:\scribe\app.py`

- [ ] **Step 1: 编写 app.py 基础结构**

```python
import os
import base64
import tempfile
import time
import json
from pathlib import Path

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from dotenv import load_dotenv

load_dotenv()

SECRET_ID = os.getenv("TENCENT_SECRET_ID")
SECRET_KEY = os.getenv("TENCENT_SECRET_KEY")
COS_BUCKET = os.getenv("COS_BUCKET", "")
COS_REGION = os.getenv("COS_REGION", "ap-guangzhou")
COS_FOLDER = os.getenv("COS_FOLDER", "audio/")
DEEPSEEK_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
ACCESS_PASSWORD = os.getenv("ACCESS_PASSWORD", "")

app = FastAPI(title="Medical Scribe")


@app.get("/api/health")
async def health():
    return {"status": "ok"}


# Static files served last so API routes take priority
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
```

- [ ] **Step 2: 启动验证**

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Expected: 访问 `http://localhost:8000/api/health` 返回 `{"status":"ok"}`

- [ ] **Step 3: 提交**

```bash
git add app.py static
git commit -m "feat: fastapi skeleton with config loading"
```

---

### Task 3: 腾讯云 ASR 转录函数

**Files:**
- Modify: `D:\scribe\app.py` — 添加 ASR 相关函数

- [ ] **Step 1: 在 app.py 中 app 定义之后添加 ASR 函数（含 COS 降级）**

```python
import logging
import uuid

from tencentcloud.common import credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.asr.v20190614 import asr_client, models
from qcloud_cos import CosConfig, CosS3Client

logger = logging.getLogger(__name__)


def _upload_to_cos(audio_data: bytes) -> str:
    """
    上传音频到腾讯云 COS，返回预签名 URL（有效期 1 小时）。
    ASR API 通过 URL 拉取音频文件进行识别。
    """
    config = CosConfig(
        Region=COS_REGION,
        SecretId=SECRET_ID,
        SecretKey=SECRET_KEY,
    )
    client = CosS3Client(config)
    filename = f"{uuid.uuid4().hex}.webm"
    key = f"{COS_FOLDER}{filename}"

    client.put_object(
        Bucket=COS_BUCKET,
        Body=audio_data,
        Key=key,
    )

    url = client.get_presigned_url(
        Method="GET",
        Bucket=COS_BUCKET,
        Key=key,
        Expired=3600,
    )
    return url


def _create_asr_task(client, engine_model="16k_zh", channel_num=1,
                     source_type=1, data=None, url=None, data_len=0):
    """创建 ASR 录音文件识别任务，返回 task_id。"""
    req = models.CreateRecTaskRequest()
    req.EngineModelType = engine_model
    req.ChannelNum = channel_num
    req.ResTextFormat = 0
    req.SourceType = source_type
    if source_type == 1:
        req.Data = data
        req.DataLen = data_len
    else:
        req.Url = url

    resp = client.CreateRecTask(req)
    return resp.Data.TaskId


def _poll_asr_result(client, task_id: str, timeout: int = 120) -> str:
    """轮询 ASR 任务结果，返回转录文本。"""
    max_retries = timeout // 2
    for i in range(max_retries):
        time.sleep(2)

        status_req = models.DescribeTaskStatusRequest()
        status_req.TaskId = task_id

        try:
            status_resp = client.DescribeTaskStatus(status_req)
        except TencentCloudSDKException as e:
            logger.error(f"Tencent ASR poll failed: {e}")
            raise HTTPException(status_code=502, detail=f"转录结果查询失败: {e.message}")

        status = status_resp.Data.Status

        if status == 2:  # 成功
            result = status_resp.Data.Result
            if not result or result.strip() == "":
                raise HTTPException(status_code=422, detail="未识别到语音内容，请重新录制")
            return result
        elif status == 3:  # 失败
            err_msg = getattr(status_resp.Data, "ErrorMsg", "未知错误")
            logger.error(f"ASR task failed: {err_msg}")
            raise HTTPException(status_code=422, detail=f"语音识别失败: {err_msg}")

    raise HTTPException(status_code=504, detail="转录超时，请重试")


def transcribe_audio(audio_data: bytes) -> str:
    """
    将音频数据通过腾讯云 ASR 录音文件识别转为文字。
    优先使用 base64 直传（快速），音频过大时降级走 COS URL。
    """
    cred = credential.Credential(SECRET_ID, SECRET_KEY)
    client = asr_client.AsrClient(cred, "ap-guangzhou")

    audio_b64 = base64.b64encode(audio_data).decode("utf-8")

    if len(audio_b64) <= 5 * 1024 * 1024:
        # 快速路径：直接 base64 提交
        task_id = _create_asr_task(
            client, source_type=1, data=audio_b64, data_len=len(audio_data)
        )
    else:
        # 降级路径：上传 COS，用 URL 提交（支持更长录音）
        logger.info(f"Audio base64 size {len(audio_b64) / 1024 / 1024:.1f}MB exceeds 5MB, falling back to COS")
        if not COS_BUCKET:
            raise HTTPException(
                status_code=413,
                detail="音频文件过大，请将录音控制在10分钟以内，或配置 COS 存储桶以支持更长录音"
            )
        cos_url = _upload_to_cos(audio_data)
        task_id = _create_asr_task(client, source_type=0, url=cos_url)

    return _poll_asr_result(client, task_id)
```

- [ ] **Step 2: 验证 ASR 函数可导入**

```bash
python -c "from app import transcribe_audio; print('ASR function loaded')"
```

Expected: `ASR function loaded`

- [ ] **Step 3: 提交**

```bash
git add app.py
git commit -m "feat: tencent cloud ASR transcription function"
```

---

### Task 4: DeepSeek API 格式化函数

**Files:**
- Modify: `D:\scribe\app.py` — 添加 DeepSeek 调用函数

- [ ] **Step 1: 在 app.py 的 ASR 函数之后添加 DeepSeek 函数**

```python
from openai import OpenAI

SYSTEM_PROMPT = """你是一位专业的医疗文书助手。请根据以下问诊对话转录，整理成一份结构化的病历草案。

要求：
1. 严格按以下9个模块输出，缺失的模块标注"无"或"未提及"
2. 使用专业、简洁的医学术语
3. 不要编造或臆测任何信息，仅基于转录内容
4. 输出格式为 JSON，key 用中文

{
  "主诉": "患者主要不适及持续时间",
  "现病史": "按以下要素整理：部位、起病情况、症状特点、放射位置（疼痛时）、症状演变、伴随症状、加重缓解因素、严重程度、诊疗经过、大小便及一般情况",
  "既往史": "既往疾病史、慢性病史",
  "系统回顾": "各系统相关症状回顾",
  "个人史": "生活习惯、职业、烟酒史等",
  "家族史": "家族遗传病史、类似疾病",
  "药物及过敏史": "长期用药、过敏药物及表现",
  "手术史": "既往手术及时间",
  "月经及生育史": "女性患者月经婚育情况，男性患者标注不适用"
}"""


def format_medical_record(transcription: str) -> dict:
    """
    调用 DeepSeek V4 Flash 将转录文本整理为结构化病历。
    返回: 包含9个模块的字典
    """
    client = OpenAI(
        api_key=DEEPSEEK_KEY,
        base_url="https://api.deepseek.com/v1",
    )

    try:
        response = client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": transcription},
            ],
            response_format={"type": "json_object"},
            max_tokens=4096,
            temperature=0.3,
        )
    except Exception as e:
        logger.error(f"DeepSeek API call failed: {e}")
        raise HTTPException(status_code=502, detail="病历整理服务暂时不可用")

    content = response.choices[0].message.content

    try:
        record = json.loads(content)
    except json.JSONDecodeError:
        logger.error(f"DeepSeek returned invalid JSON: {content}")
        raise HTTPException(status_code=502, detail="病历整理结果格式异常")

    # Ensure all 9 fields exist
    fields = ["主诉", "现病史", "既往史", "系统回顾", "个人史", "家族史", "药物及过敏史", "手术史", "月经及生育史"]
    for f in fields:
        if f not in record:
            record[f] = "未提及"

    return record
```

- [ ] **Step 2: 验证函数可导入**

```bash
python -c "from app import format_medical_record; print('DeepSeek function loaded')"
```

Expected: `DeepSeek function loaded`

- [ ] **Step 3: 提交**

```bash
git add app.py
git commit -m "feat: deepseek medical record formatting function"
```

---

### Task 5: /api/process 端点 — 组合转录 + 格式化

**Files:**
- Modify: `D:\scribe\app.py` — 添加主端点

- [ ] **Step 1: 在 app.py 中 health 端点之后、static mount 之前添加 /api/process**

```python
@app.post("/api/process")
async def process_audio(file: UploadFile = File(...)):
    """
    接收音频文件，执行转录 + 病历整理，返回结构化结果。
    DeepSeek 格式化失败时仍返回原始转录文本。
    """
    if not file.content_type or not file.content_type.startswith("audio/"):
        raise HTTPException(status_code=400, detail="请上传音频文件")

    audio_data = await file.read()

    if len(audio_data) < 1024:
        raise HTTPException(status_code=400, detail="音频文件过短，请重新录制")

    if len(audio_data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="音频文件过大（限制50MB）")

    # Step 1: 转录
    transcription = transcribe_audio(audio_data)

    # Step 2: 格式化（失败时保留原始转录）
    try:
        record = format_medical_record(transcription)
        return {
            "success": True,
            "transcription": transcription,
            "record": record,
        }
    except HTTPException:
        # DeepSeek 失败，仍然返回转录文本
        return {
            "success": True,
            "transcription": transcription,
            "record": None,
            "format_error": "病历整理失败，以下为原始转录文本",
        }
```

- [ ] **Step 2: 验证端点注册成功**

```bash
uvicorn app:app --host 0.0.0.0 --port 8000 &
sleep 2
curl -X POST http://localhost:8000/api/process -F "file=@nonexistent.wav" 2>&1 | head -5
```

Expected: 400 错误 "请上传音频文件"（因为文件不存在）

- [ ] **Step 3: 提交**

```bash
git add app.py
git commit -m "feat: /api/process endpoint combining ASR and DeepSeek"
```

---

### Task 6: 前端 HTML 结构 + CSS 样式

**Files:**
- Create/Overwrite: `D:\scribe\static\index.html`

- [ ] **Step 1: 编写完整的 HTML + CSS**

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">
<title>病历转录助手</title>
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: #f5f5f5;
  color: #333;
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
}
.header {
  background: #fff;
  padding: 16px;
  text-align: center;
  border-bottom: 1px solid #e0e0e0;
  position: sticky;
  top: 0;
  z-index: 10;
}
.header h1 { font-size: 18px; font-weight: 600; }
.header .status { font-size: 13px; color: #999; margin-top: 4px; }
.header .status.recording { color: #e53935; animation: pulse 1.5s infinite; }
@keyframes pulse { 0%,100% { opacity:1; } 50% { opacity:0.5; } }

.main { flex: 1; padding: 24px 16px; display: flex; flex-direction: column; align-items: center; }

/* Recording button area */
.record-area { display: flex; flex-direction: column; align-items: center; gap: 12px; margin-bottom: 24px; }
.btn-record {
  width: 80px; height: 80px; border-radius: 50%; border: 4px solid #1976d2;
  background: #fff; cursor: pointer; display: flex; align-items: center; justify-content: center;
  font-size: 32px; color: #1976d2; transition: all 0.2s;
  -webkit-tap-highlight-color: transparent;
}
.btn-record:active { transform: scale(0.95); }
.btn-record.stop {
  border-radius: 16px; border-color: #e53935; background: #e53935; color: #fff;
}
.record-hint { font-size: 14px; color: #999; }
.timer { font-size: 28px; font-weight: 500; font-variant-numeric: tabular-nums; }
.timer.warning { color: #ef6c00; }
.timer.danger { color: #e53935; }

/* Loading */
.loading { display: none; text-align: center; padding: 32px 0; }
.loading.active { display: block; }
.spinner {
  width: 40px; height: 40px; border: 3px solid #e0e0e0;
  border-top-color: #1976d2; border-radius: 50%; animation: spin 0.8s linear infinite;
  margin: 0 auto 16px;
}
@keyframes spin { to { transform: rotate(360deg); } }
.loading-text { font-size: 14px; color: #666; }

/* Result */
.result { display: none; width: 100%; max-width: 500px; }
.result.active { display: block; }
.result-header { text-align: center; margin-bottom: 16px; font-size: 16px; font-weight: 600; color: #2e7d32; }

.section { margin-bottom: 12px; }
.section-label {
  font-size: 14px; font-weight: 600; color: #1976d2; margin-bottom: 4px;
}
.section-content {
  background: #fff; border-radius: 8px; padding: 12px; font-size: 15px;
  line-height: 1.6; white-space: pre-wrap; border: 1px solid #e0e0e0;
}

.actions { display: flex; gap: 12px; margin-top: 20px; }
.btn {
  flex: 1; padding: 12px; border: none; border-radius: 8px;
  font-size: 15px; font-weight: 500; cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}
.btn-primary { background: #1976d2; color: #fff; }
.btn-secondary { background: #e0e0e0; color: #333; }
.btn:active { opacity: 0.8; }

/* Transcription collapsible */
.transcription-toggle {
  margin-top: 24px; padding: 12px; text-align: center;
  background: #fff; border: 1px solid #e0e0e0; border-radius: 8px;
  font-size: 14px; color: #666; cursor: pointer;
}
.transcription-body {
  display: none; background: #fff; border: 1px solid #e0e0e0;
  border-top: none; border-radius: 0 0 8px 8px; padding: 12px;
  font-size: 14px; line-height: 1.6; white-space: pre-wrap;
  max-height: 200px; overflow-y: auto;
}
.transcription-body.open { display: block; }

/* Copy toast */
.toast {
  position: fixed; bottom: 32px; left: 50%; transform: translateX(-50%);
  background: #333; color: #fff; padding: 10px 24px; border-radius: 20px;
  font-size: 14px; opacity: 0; transition: opacity 0.3s;
}
.toast.show { opacity: 1; }

/* Password gate */
.pw-overlay {
  position: fixed; inset: 0; background: #fff; z-index: 100;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px;
}
.pw-overlay.hidden { display: none; }
.pw-input {
  padding: 12px 16px; font-size: 16px; border: 1px solid #ccc; border-radius: 8px;
  width: 240px; text-align: center;
}
.pw-hint { font-size: 13px; color: #e53935; display: none; }
</style>
</head>
<body>

<!-- Password gate -->
<div class="pw-overlay hidden" id="pwOverlay">
  <h2>病历转录助手</h2>
  <input type="password" class="pw-input" id="pwInput" placeholder="请输入访问密码" autocomplete="off">
  <p class="pw-hint" id="pwHint">密码错误</p>
  <button class="btn btn-primary" style="width:240px" onclick="checkPassword()">确认</button>
</div>

<!-- Header -->
<div class="header">
  <h1>病历转录助手</h1>
  <div class="status" id="statusText">准备就绪</div>
</div>

<!-- Main -->
<div class="main">
  <!-- Record area -->
  <div class="record-area" id="recordArea">
    <button class="btn-record" id="recordBtn" onclick="toggleRecording()">⏺</button>
    <p class="record-hint" id="recordHint">点击开始录制问诊对话</p>
    <div class="timer" id="timer" style="display:none">00:00</div>
  </div>

  <!-- Loading -->
  <div class="loading" id="loading">
    <div class="spinner"></div>
    <p class="loading-text" id="loadingText">转录中...</p>
  </div>

  <!-- Result -->
  <div class="result" id="result">
    <div class="result-header">病历已生成</div>
    <div id="sections"></div>
    <div class="actions">
      <button class="btn btn-primary" onclick="copyRecord()">📋 一键复制病历</button>
      <button class="btn btn-secondary" onclick="resetAll()">🔄 重新录制</button>
    </div>
    <div class="transcription-toggle" id="transToggle" onclick="toggleTranscription()">查看原始转录 ▾</div>
    <div class="transcription-body" id="transBody"></div>
  </div>
</div>

<!-- Toast -->
<div class="toast" id="toast"></div>

<script>
// Will be filled in Task 7 and Task 8
</script>

</body>
</html>
```

- [ ] **Step 2: 浏览器打开验证静态页面渲染**

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
# 浏览器访问 http://localhost:8000
```

Expected: 看到标题、录制按钮、提示文字，无 JavaScript 功能

- [ ] **Step 3: 提交**

```bash
git add static/index.html
git commit -m "feat: frontend HTML structure and CSS"
```

---

### Task 7: 前端 JavaScript — 录音逻辑

**Files:**
- Modify: `D:\scribe\static\index.html` — 替换 `<script>` 标签内容

- [ ] **Step 1: 添加录音相关 JavaScript（替换空 `<script>` 标签）**

```html
<script>
let mediaRecorder = null;
let audioChunks = [];
let recording = false;
let timerInterval = null;
let startTime = 0;

const recordBtn = document.getElementById('recordBtn');
const recordHint = document.getElementById('recordHint');
const timer = document.getElementById('timer');
const statusText = document.getElementById('statusText');
const loading = document.getElementById('loading');
const loadingText = document.getElementById('loadingText');
const resultDiv = document.getElementById('result');
const sectionsDiv = document.getElementById('sections');
const transBody = document.getElementById('transBody');
const transToggle = document.getElementById('transToggle');
const recordArea = document.getElementById('recordArea');
const pwOverlay = document.getElementById('pwOverlay');
const pwInput = document.getElementById('pwInput');
const pwHint = document.getElementById('pwHint');

// Password gate
fetch('/api/health')
  .then(r => r.json())
  .then(() => { /* no password required by default */ })
  .catch(() => {});

async function toggleRecording() {
  if (recording) {
    stopRecording();
  } else {
    await startRecording();
  }
}

async function startRecording() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioChunks = [];

    let mimeType = 'audio/webm;codecs=opus';
    if (!MediaRecorder.isTypeSupported(mimeType)) {
      mimeType = 'audio/webm';
    }
    if (!MediaRecorder.isTypeSupported(mimeType)) {
      mimeType = 'audio/mp4';
    }

    mediaRecorder = new MediaRecorder(stream, { mimeType });
    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) audioChunks.push(e.data);
    };
    mediaRecorder.onstop = () => {
      stream.getTracks().forEach(t => t.stop());
      processAudio();
    };

    mediaRecorder.start(1000); // 每秒收集一次数据
    recording = true;
    startTime = Date.now();

    recordBtn.textContent = '⏹';
    recordBtn.classList.add('stop');
    recordHint.textContent = '点击停止录制';
    statusText.textContent = '录制中...';
    statusText.classList.add('recording');
    timer.style.display = 'block';
    updateTimer();

    timerInterval = setInterval(updateTimer, 200);
  } catch (err) {
    if (err.name === 'NotAllowedError') {
      alert('请允许麦克风权限后重试。\n\n操作步骤：浏览器设置 → 网站设置 → 麦克风 → 允许');
    } else {
      alert('录音功能不可用，请使用 Chrome 或 Edge 浏览器打开');
    }
  }
}

function stopRecording() {
  if (!mediaRecorder || mediaRecorder.state === 'inactive') return;

  mediaRecorder.stop();
  recording = false;
  clearInterval(timerInterval);

  recordBtn.textContent = '⏺';
  recordBtn.classList.remove('stop');
  recordHint.textContent = '点击开始录制问诊对话';
  statusText.textContent = '处理中...';
  statusText.classList.remove('recording');
  timer.style.display = 'none';

  loading.classList.add('active');
  loadingText.textContent = '转录中...';
  recordArea.style.display = 'none';
}

function updateTimer() {
  const elapsed = Math.floor((Date.now() - startTime) / 1000);
  const mins = String(Math.floor(elapsed / 60)).padStart(2, '0');
  const secs = String(elapsed % 60).padStart(2, '0');
  timer.textContent = `${mins}:${secs}`;

  if (elapsed > 480) { // 8 minutes — yellow warning
    timer.classList.add('warning');
  }
  if (elapsed > 600) { // 10 minutes — red, approaching recommended limit
    timer.classList.add('danger');
  }
  // Note: no force stop; COS fallback handles large files on the backend
}
</script>
```

- [ ] **Step 2: 提交**

```bash
git add static/index.html
git commit -m "feat: recording logic with timer and 10min limit"
```

---

### Task 8: 前端 JavaScript — API 调用 + 结果展示 + 复制

**Files:**
- Modify: `D:\scribe\static\index.html` — 在 `</script>` 之前追加代码

- [ ] **Step 1: 在 `updateTimer` 函数之后、`</script>` 之前追加**

```javascript
async function processAudio() {
  const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType });
  const formData = new FormData();
  formData.append('file', blob, 'recording.webm');

  try {
    loadingText.textContent = '转录中...';
    const resp = await fetch('/api/process', { method: 'POST', body: formData });

    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.detail || '处理失败');
    }

    const data = await resp.json();
    loadingText.textContent = '整理病历中...';

    // Small delay so user sees the second loading state
    await new Promise(r => setTimeout(r, 300));

    showResult(data);
  } catch (err) {
    loading.classList.remove('active');
    recordArea.style.display = '';
    statusText.textContent = '准备就绪';
    alert('处理失败：' + err.message + '\n\n请重试');
  }
}

function showResult(data) {
  loading.classList.remove('active');
  resultDiv.classList.add('active');
  statusText.textContent = '就绪';

  sectionsDiv.innerHTML = '';

  if (data.record) {
    const order = ['主诉','现病史','既往史','系统回顾','个人史','家族史','药物及过敏史','手术史','月经及生育史'];
    for (const key of order) {
      const val = data.record[key] || '未提及';
      const section = document.createElement('div');
      section.className = 'section';
      section.innerHTML = `<div class="section-label">${key}</div><div class="section-content">${escapeHtml(val)}</div>`;
      sectionsDiv.appendChild(section);
    }
  }

  if (data.format_error) {
    const errDiv = document.createElement('div');
    errDiv.style.cssText = 'background:#fff3e0;padding:12px;border-radius:8px;margin-bottom:12px;font-size:14px;color:#e65100;';
    errDiv.textContent = data.format_error;
    sectionsDiv.insertBefore(errDiv, sectionsDiv.firstChild);
  }

  transBody.textContent = data.transcription;
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function copyRecord() {
  const labels = document.querySelectorAll('.section-label');
  const contents = document.querySelectorAll('.section-content');
  let text = '';
  for (let i = 0; i < labels.length; i++) {
    text += `【${labels[i].textContent}】\n${contents[i].textContent}\n\n`;
  }

  navigator.clipboard.writeText(text.trim()).then(() => {
    showToast('已复制到剪贴板');
  }).catch(() => {
    // Fallback for older browsers
    const ta = document.createElement('textarea');
    ta.value = text.trim();
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
    showToast('已复制到剪贴板');
  });
}

function toggleTranscription() {
  transBody.classList.toggle('open');
  transToggle.textContent = transBody.classList.contains('open')
    ? '隐藏原始转录 ▴'
    : '查看原始转录 ▾';
}

function resetAll() {
  resultDiv.classList.remove('active');
  recordArea.style.display = '';
  audioChunks = [];
  sectionsDiv.innerHTML = '';
  transBody.textContent = '';
  transBody.classList.remove('open');
  transToggle.textContent = '查看原始转录 ▾';
  statusText.textContent = '准备就绪';
  timer.textContent = '00:00';
  timer.classList.remove('warning', 'danger');
}

function showToast(msg) {
  const toast = document.getElementById('toast');
  toast.textContent = msg;
  toast.classList.add('show');
  setTimeout(() => toast.classList.remove('show'), 2000);
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}
```

- [ ] **Step 2: 提交**

```bash
git add static/index.html
git commit -m "feat: API integration, result display, copy functionality"
```

---

### Task 9: 可选密码保护

**Files:**
- Modify: `D:\scribe\static\index.html` — 激活密码门控

- [ ] **Step 1: 在 `<script>` 标签最开始（`let mediaRecorder` 之前）添加密码逻辑**

```javascript
// Check if password is required
const needsPassword = document.getElementById('pwOverlay').classList.contains('hidden') === false;

fetch('/api/health')
  .then(r => r.json())
  .then(data => {
    if (data.password_required) {
      document.getElementById('pwOverlay').classList.remove('hidden');
    }
  });

function checkPassword() {
  fetch('/api/verify-password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: pwInput.value }),
  })
    .then(r => r.json())
    .then(data => {
      if (data.valid) {
        pwOverlay.classList.add('hidden');
      } else {
        pwHint.style.display = 'block';
      }
    });
  }
```

- [ ] **Step 2: 在 app.py 的 health 端点后添加密码验证端点**

```python
@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "password_required": bool(ACCESS_PASSWORD),
    }


@app.post("/api/verify-password")
async def verify_password(data: dict):
    pwd = data.get("password", "")
    if ACCESS_PASSWORD and pwd == ACCESS_PASSWORD:
        return {"valid": True}
    return {"valid": False}
```

- [ ] **Step 3: 提交**

```bash
git add app.py static/index.html
git commit -m "feat: optional password protection"
```

---

### Task 10: 端到端验证

- [ ] **Step 1: 启动服务**

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

- [ ] **Step 2: 手机浏览器访问 `http://<电脑IP>:8000`**

验证清单：
- [ ] 点击录制按钮，麦克风权限弹窗出现，允许后开始录制
- [ ] 录制时计时器运行，8 分钟时变黄
- [ ] 点击停止后看到"转录中..."和"整理病历中..."
- [ ] 结果显示后，9 个模块卡片完整展示
- [ ] "一键复制病历"按钮点击后，粘贴验证格式正确
- [ ] "查看原始转录"折叠区域点击可展开/收起
- [ ] "重新录制"按钮重置所有状态
- [ ] 录制超过 10 分钟持续正常，计时器变红但不强制停止

- [ ] **Step 3: 如果有真实 API Key，测试完整转录流程**
  - 录 30 秒中文语音 → 确认腾讯云 ASR 返回正确文本
  - 确认 DeepSeek 返回的 JSON 包含 9 个模块
  - 确认一键复制内容格式正确

- [ ] **Step 4: 错误场景测试**
  - 不填 .env 密钥启动 → 确认 ASR 调用报错信息清晰
  - DeepSeek API Key 故意写错 → 确认转录文本仍展示
  - 飞行模式 → 确认网络错误提示

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "chore: end-to-end verification complete"
```
