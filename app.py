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
import logging
import uuid

from tencentcloud.common import credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.asr.v20190614 import asr_client, models
from qcloud_cos import CosConfig, CosS3Client
from openai import OpenAI

load_dotenv()

SECRET_ID = os.getenv("TENCENT_SECRET_ID")
SECRET_KEY = os.getenv("TENCENT_SECRET_KEY")
COS_BUCKET = os.getenv("COS_BUCKET", "")
COS_REGION = os.getenv("COS_REGION", "ap-guangzhou")
COS_FOLDER = os.getenv("COS_FOLDER", "audio/")
DEEPSEEK_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
ACCESS_PASSWORD = os.getenv("ACCESS_PASSWORD", "")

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

    try:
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
    except TencentCloudSDKException as e:
        logger.error(f"COS upload failed: {e}")
        raise HTTPException(status_code=502, detail=f"音频上传到 COS 失败: {e.message}")

    # TODO: 配置 COS 存储桶生命周期策略，自动清理过期音频文件，防止存储成本持续增长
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

    try:
        resp = client.CreateRecTask(req)
    except TencentCloudSDKException as e:
        logger.error(f"Tencent ASR create task failed: {e}")
        raise HTTPException(status_code=502, detail=f"创建转录任务失败: {e.message}")
    return resp.Data.TaskId


def _poll_asr_result(client, task_id: str, timeout: int = 120) -> str:
    """轮询 ASR 任务结果，返回转录文本。"""
    max_retries = timeout // 2
    for i in range(max_retries):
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

        time.sleep(2)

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
    if len(transcription) > 15000:
        raise HTTPException(status_code=400, detail="转录文本过长，请缩短录音后重试")

    client = OpenAI(
        api_key=DEEPSEEK_KEY,
        base_url="https://api.deepseek.com/v1",
        timeout=30.0,
        max_retries=0,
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

    if not content or content.strip() == "":
        raise HTTPException(status_code=502, detail="病历整理结果为空白")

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


app = FastAPI(title="Medical Scribe")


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


@app.post("/api/process")
def process_audio(file: UploadFile = File(...)):
    """
    接收音频文件，执行转录 + 病历整理，返回结构化结果。
    DeepSeek 格式化失败时仍返回原始转录文本。
    NOTE: 使用 def 而非 async def，因为 transcribe_audio 包含 time.sleep，
    FastAPI 会在线程池中运行此端点以避免阻塞事件循环。
    """
    if not file.content_type or not file.content_type.startswith("audio/"):
        raise HTTPException(status_code=400, detail="请上传音频文件")

    if file.size and file.size > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="音频文件过大（限制50MB）")

    audio_data = file.file.read()

    if len(audio_data) < 1024:
        raise HTTPException(status_code=400, detail="音频文件过短，请重新录制")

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
    except HTTPException as e:
        if e.status_code == 502:
            return {
                "success": True,
                "transcription": transcription,
                "record": None,
                "format_error": "病历整理失败，以下为原始转录文本",
            }
        raise


# Static files served last so API routes take priority
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
