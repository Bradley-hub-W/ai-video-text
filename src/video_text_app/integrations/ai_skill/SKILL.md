# AI Video Text Skill

该 Skill 是桌面软件的可选薄适配器，不替代软件本体。

## 使用方式

```python
from video_text_app.integrations.ai_skill.skill import ExtractionSkill

with ExtractionSkill() as skill:
    created = skill.create_extraction_task(
        video_urls=["https://example.com/video"],
        attachment_paths=["./brief.pdf"],
        task_instruction="只提取与登录、支付和退款有关的内容，并引用时间戳。",
    )
    task_id = created["task_id"]
    result = skill.get_extraction_result(task_id)
```

## 边界

- 只调用 `VideoTextClient` / 应用服务，不直接读写 SQLite 或任务文件夹。
- 长任务先返回 `task_id`，由 Agent 轮询状态与结果。
- 不监听公网端口；如需独立宿主，必须仅监听 loopback，并使用短期授权令牌。
- 必须遵守桌面端相同的用户授权、配额、保留期、删除与合规策略。
- 不提供绕过登录、验证码、DRM 或访问控制的能力。
