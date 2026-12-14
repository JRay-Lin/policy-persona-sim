"""測試用的假模型回應：依提示詞中的任務標籤回傳固定格式的內容。"""
import json
import re

from policysim import prompts


def persona_json(ids):
    return json.dumps([{"id": i, "name": f"角色{i}", "background": "b", "interests": "i", "values": "v",
                        "red_lines": "r", "persuadability": 3, "knowledge": "k", "speaking_style": "s",
                        "notes": ""} for i in ids], ensure_ascii=False)


def persona_id(messages):
    m = re.search(r"^id: (\S+)$", messages[0]["content"], re.M)
    return m.group(1) if m else None


def task(messages):
    text = messages[-1]["content"] if messages[-1]["role"] == "user" else ""
    # 重試時最後一則是重試訊息，往前找原始任務
    for m in reversed(messages):
        if m["role"] == "user" and "【任務：" in m["content"]:
            return m["content"]
    return text


def make_responder(ids=("a", "b", "c"), overrides=None):
    overrides = overrides or {}

    def responder(messages):
        t = task(messages)
        pid = persona_id(messages)
        for (tag, who), fn in overrides.items():
            if tag in t and (who is None or who == pid):
                return fn(messages)
        if prompts.TAG_PERSONAS in t:
            return persona_json(ids)
        if prompts.TAG_VOTE0 in t:
            return json.dumps({"score": 1 + sorted(ids).index(pid) % 5, "reason": f"VOTE0-REASON-{pid}"})
        if prompts.TAG_FINAL in t:
            return json.dumps({"score": 3, "reason": "final", "changed_because": None})
        if prompts.TAG_OPENING in t:
            return f"OPEN-{pid}"
        m = re.search(r"第 (\d+) 回合討論", t)
        if m:
            return f"R{m.group(1)}-{pid}"
        if prompts.TAG_SUMMARY in t:
            return "## 各方立場摘要\nx\n## 衝突點\nx\n## 被忽略或聲音最小的族群\nx\n## 修正方向\nx"
        raise AssertionError(f"unexpected prompt: {t[:80]}")

    return responder
