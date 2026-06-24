#!/usr/bin/env python3
"""
StepFun step-plan 订阅 各模型快速测试器。
依赖: 仅标准库 (urllib)。需环境变量 STEP_API_KEY / STEP_BASE_URL。
  export STEP_API_KEY=...
  export STEP_BASE_URL="https://api.stepfun.com/step_plan/v1"   # 注意是 /step_plan/v1 不是 /v1

用法:
  python3 test_models.py            # 跑全部
  python3 test_models.py chat tts   # 只跑指定项 (chat/tts/image/search/models)
输出音频/图片保存到 ./out/
"""
import os, sys, json, base64, urllib.request, urllib.error, pathlib

BASE = os.environ["STEP_BASE_URL"].rstrip("/")
KEY  = os.environ["STEP_API_KEY"]
OUT  = pathlib.Path(__file__).parent / "out"; OUT.mkdir(exist_ok=True)
HDR  = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}


def post(path, body, raw=False, timeout=120):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=HDR, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return data if raw else json.loads(data)


def get(path, timeout=30):
    req = urllib.request.Request(BASE + path, headers=HDR, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------- 各测试项 ----------
def t_models():
    ids = [m["id"] for m in get("/models")["data"]]
    print("可用模型:", ", ".join(ids))


def t_chat():
    """文本/推理: 同一道题对比 3.5 与 3.7"""
    q = "Alice有3个兄弟和2个姐妹。Alice的兄弟有几个姐妹？只给数字和一句理由。"
    for m in ("step-3.5-flash", "step-3.7-flash"):
        r = post("/chat/completions", {"model": m, "messages": [{"role": "user", "content": q}]})
        print(f"[{m}] {r['choices'][0]['message']['content'].strip()}")


def t_tts():
    """语音合成 stepaudio-2.5-tts → out/tts_sample.mp3"""
    audio = post("/audio/speech", {
        "model": "stepaudio-2.5-tts",
        "input": "智能阶跃，十倍每个人的可能。",
        "voice": "qingchunshaonv",          # 官方音色, /audio/system_voices 可查全部
        "instruction": "用温柔自然的语气",   # stepaudio-2.5-tts 专有: 自然语言控制情绪/风格
    }, raw=True)
    (OUT / "tts_sample.mp3").write_bytes(audio)
    print(f"TTS ok -> out/tts_sample.mp3 ({len(audio)} bytes)")


def t_image():
    """文生图 step-image-edit-2 → out/image_sample.png"""
    r = post("/images/generations", {
        "model": "step-image-edit-2",
        "prompt": "一只戴宇航头盔的柴犬，扁平矢量插画，简洁背景",
        "size": "1024x1024",                 # edit-2 尺寸格式是 height x width
        "response_format": "url",
    })
    url = r["data"][0]["url"]
    with urllib.request.urlopen(url, timeout=60) as resp:
        (OUT / "image_sample.png").write_bytes(resp.read())
    print(f"image ok -> out/image_sample.png  (url 30天有效)")


def t_search():
    """联网搜索 (信源质量优化, 适合 deep research)"""
    r = post("/search", {"query": "阶跃星辰 step-3 模型", "n": 2})
    for it in r["results"]:
        print(f"- {it['title']}  ({it.get('time','')})\n  {it['url']}")


def t_router():
    """智能路由 step-router-v1: 简单走 step-3.5-flash, 复杂走 deepseek-v4-pro"""
    for tag, q in (("简单", "1+1等于几"),
                   ("复杂", "设计一个支持滑动窗口+多机一致+热点key隔离的分布式限流器,给架构权衡与failure mode")):
        r = post("/chat/completions", {"model": "step-router-v1", "messages": [{"role": "user", "content": q}]})
        ct = r["usage"]["completion_tokens"]
        print(f"[{tag}] completion_tokens={ct}  (token量差异≈路由命中的引擎不同; model字段恒为 step-router-v1)")


def t_asr():
    """ASR 回环: TTS 合成 16k PCM -> /audio/asr/sse 流式转写回文本。"""
    text = "今天天气不错，我们一起去公园散步吧。"
    pcm = post("/audio/speech", {"model": "stepaudio-2.5-tts", "input": text,
                                 "voice": "qingchunshaonv", "response_format": "pcm", "sample_rate": 16000}, raw=True)
    b64 = base64.b64encode(pcm).decode()
    body = {"audio": {"data": b64, "input": {
        "transcription": {"model": "stepaudio-2.5-asr", "language": "zh", "enable_itn": True},
        "format": {"type": "pcm", "codec": "pcm_s16le", "rate": 16000, "bits": 16, "channel": 1}}}}
    req = urllib.request.Request(BASE + "/audio/asr/sse", data=json.dumps(body).encode(),
                                 headers={**HDR, "Accept": "text/event-stream"}, method="POST")
    final = ""
    with urllib.request.urlopen(req, timeout=90) as r:
        for line in r:
            line = line.decode().strip()
            if line.startswith("data:"):
                ev = json.loads(line[5:])
                if ev.get("type") == "transcript.text.done":
                    final = ev.get("text", "")
    print(f"原文: {text}\n转写: {final}\n{'✅ 一致' if final == text else '⚠️ 有差异'}")


TESTS = {"models": t_models, "chat": t_chat, "router": t_router,
         "tts": t_tts, "image": t_image, "search": t_search, "asr": t_asr}

if __name__ == "__main__":
    todo = sys.argv[1:] or list(TESTS)
    for name in todo:
        print(f"\n==== {name} ====")
        try:
            TESTS[name]()
        except urllib.error.HTTPError as e:
            print(f"  HTTP {e.code}: {e.read().decode()[:300]}")
        except Exception as e:
            print(f"  ERROR: {e}")
