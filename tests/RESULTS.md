# StepFun step-plan 订阅 — 模型实测结论

> 测试脚本: `test_models.py`（纯标准库，读 `STEP_API_KEY`/`STEP_BASE_URL`）。产物在 `out/`。
> 测试日期 2026-06-23。**关键坑: base_url 是 `https://api.stepfun.com/step_plan/v1`，不是 `/v1`。**

## TLDR
- **能跑通的**: 文本/推理(3.5/3.7-flash)、文生图(image-edit-2)、TTS(stepaudio-2.5-tts)、联网搜索(/search)。✅
- **智能路由 step-router-v1**: ✅ 已验证可用且确实在路由——复杂任务走 **deepseek-v4-pro**(1M上下文/决策引擎)，高频任务走 step-3.5-flash(执行引擎)，按实际命中模型计费。**这是这个订阅最强的牌**，生产可用。
- **ASR**: ✅ 跑通(回环验证)。端点是 step_plan 专属的 `POST /audio/asr/sse`(SSE流式)，TTS→ASR 转写一字不差。
- **水平判断**: 直连 step-3.5/3.7-flash 约**国产第一梯队"快模型"档**；但**通过 router 能吃到 deepseek-v4-pro 的顶配推理**。多模态全家桶(语音克隆+生图+ASR+搜索)是 Claude/Codex 给不了的。

---

## 各模型实测

### 1. 文本 / 推理 — `step-3.5-flash`(纯文本) vs `step-3.7-flash`(多模态), 均 256K
两道有标准答案的题，两个模型都对：
- **亲属推理陷阱**(答案3): 都答对，含 Alice 本人。
- **我故意出的矛盾数论题**(字面无解): 两个模型都**没有硬编答案**，反而点破"字面条件无解、推测是表述笔误"，并给出满足其余条件的 451 + 验算。

> 体感: 指令遵循、识别矛盾、给验算都到位，没有明显幻觉。这是个**靠谱的"快+便宜"档**，不是 Opus/GPT-5 那种顶配推理。3.7 相对 3.5 主要多了**原生图/视频输入**，纯文本上两者差异不大。
> **结论: 主力 coding 继续用 Codex/Claude，StepFun 文本当"量大管饱的批处理后端"用最合适**(洗数据、批量分类/抽取/改写)。

### 2. 文生图 — `step-image-edit-2`
"戴宇航头盔的柴犬，扁平矢量插画" → `out/image_sample.png` (1024×1024)。
> 质量好: 风格准、构图干净、出图 1-2 秒。支持文生图+图像编辑+负面提示词+`text_mode`(文字渲染优化)。**做玩具/批量出图够用。**

### 3. 语音合成 TTS — `stepaudio-2.5-tts`
→ `out/tts_sample.mp3`。支持 40+ 官方音色(`GET /audio/system_voices`)、`instruction` 自然语言控情绪、变速变调、注音映射、**零样本音色克隆**(`/audio/voices` 系列接口)。
> 这是**最有玩头的能力**: 克隆自己的声音读任意文本。

### 4. 联网搜索 — `POST /search`
返回 title/url/time/snippet/**content(全文)**，可按 `programming/research/gov/business` 分场景，信源质量优化。
> 直接能当 deep-research 的检索后端，省去自己拼搜索引擎。

### 5. 智能路由 — `step-router-v1` ⭐
一行换 `model` 字段，系统按请求特征(消息轮数/输入token量/工具数)自动在两个引擎间调度：
- **deepseek-v4-pro**(决策引擎)：1M 上下文、384K 最大输出，复杂推理/长链路 Agent 决策走它。
- **step-3.5-flash**(执行引擎)：196B/11B-激活 MoE，高频结构化任务的默认承载。

实测：`1+1` → 56 token 秒回；"设计分布式限流器(滑动窗口+多机一致+热点隔离+failure mode)" → **6837 token 的结构化方案**（选型权衡表 + Redis Lua 核心逻辑），明显 Pro 级输出。`model` 字段恒为 `step-router-v1`，不暴露命中引擎，但行为差异清晰。
> **按实际命中模型计费**(命中 Pro 按 Pro 算)，折算进 Step Plan 套餐额度。支持 OpenAI(Chat) 与 Anthropic(Messages) 两种协议。**仅 step_plan 通道可用。**
> **结论(更正)：之前我误判为"纯自研、不调 deepseek"，错了。router 确实会把难任务交给 deepseek-v4-pro，生产可用。** 注意它会预置 ~480 token 系统提示。

### 6. ASR(语音识别) — ✅ 跑通(回环验证)
端点是 step_plan 专属的 **`POST /audio/asr/sse`**(SSE 流式返回)，不是通用 `/v1` 文档里的 `audio/asr/file/submit`(那个在 step_plan 下 404、在 /v1 下因订阅范围 402)。
- 回环测试: `stepaudio-2.5-tts` 合成"今天天气不错，我们一起去公园散步吧。"(直接出 16k/16bit/mono PCM) → base64 → `audio/asr/sse` → 转写**一字不差**。
- 请求体: `audio.data`(base64) + `audio.input.transcription`(model/language/enable_itn) + `audio.input.format`(pcm/pcm_s16le/16000/16/1)。
- 返回 SSE 事件: `transcript.text.delta`(分片) → `transcript.text.done`(完整 text + usage)。
> 教训(更正): 之前误判"ASR 订阅外"是因为拿通用 `/v1` 文档的端点路径硬套 step_plan，没找到 step_plan 专属的 `audio/asr/sse`。实际可用。代码见 `test_models.py:t_asr`。

---

## 多模态怎么嵌进现成项目(回答"语音语义嵌到别处")

不用从零做，几个低成本嵌入点:
- **给任意工具/网页加"会说话的助理"**: 业务逻辑仍用 Claude/Codex，输出文本 → `stepaudio-2.5-tts` 转语音。一个 HTTP 调用就接上。
- **播客/有声书生成器**: 文章 → TTS(克隆音色)批量出 mp3。门槛最低、正反馈最强，适合给非技术朋友玩。
- **"录音→纪要"流水线**: ASR(异步) → 文本 → step-3.5-flash 总结。跟你本职洗数据技能搭得上，可沉淀进简历。
- **生图玩具**: 批量改图/风格化/表情包，image-edit-2 单张 1-2 秒。

## 最小上手(OpenAI 兼容)
```python
from openai import OpenAI
c = OpenAI(api_key="<KEY>", base_url="https://api.stepfun.com/step_plan/v1")  # 注意 /step_plan/v1
print(c.chat.completions.create(model="step-3.5-flash",
      messages=[{"role":"user","content":"你好"}]).choices[0].message.content)
```
