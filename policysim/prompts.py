"""所有送給模型的提示詞（繁體中文）。"""
from __future__ import annotations


def retry_message(error: str) -> dict[str, str]:
    return {"role": "user", "content": f"你上一個回答不符合規定：{error}\n請修正後重新回答，只輸出符合規定的內容。"}


TAG_PERSONAS = "【任務：產生關係人】"
TAG_VOTE0 = "【任務：第 0 次投票】"
TAG_OPENING = "【任務：開場發言】"
TAG_ROUND = "【任務：第 {r} 回合討論】"
TAG_FINAL = "【任務：最終投票】"
TAG_SUMMARY = "【任務：彙整報告】"

LANG_RULE = "所有輸出一律使用繁體中文與台灣用語，不得出現簡體字。"

_SCALE = "1 = 強烈反對、2 = 反對、3 = 中立、4 = 支持、5 = 強烈支持（對整份法案）"


def _system(persona) -> dict[str, str]:
    return {"role": "system", "content": (
        "你正在參與一場政策影響模擬，扮演下面這位社會成員。請完全以他的身分、利益、價值觀、"
        "資訊程度與說話風格思考和發言；不要跳出角色，不要用超出他資訊程度的專業術語，"
        "也不要假裝自己是中立的專家。" + LANG_RULE + "以下是他的人設（SOUL），在整場模擬中固定不變：\n\n"
        + persona.to_markdown())}


def _bill_block(bill: str) -> str:
    return f"以下是要討論的法案全文：\n<<<法案\n{bill}\n法案>>>\n"


def persona_generation(bill: str, k: int) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "你是協助政策承辦人做利害關係人分析的研究助理。只輸出 JSON。" + LANG_RULE},
        {"role": "user", "content": (
            f"{TAG_PERSONAS}\n{_bill_block(bill)}\n"
            f"請找出這份法案會影響到的 {k} 種不同關係人，並為每一種寫一份角色人設。要求：\n"
            "- 涵蓋直接受影響的人、執行者、倡議團體，以及至少一個容易被忽略的族群。\n"
            "- 每個角色是一個具體的人，不是抽象團體；避免刻板印象。\n"
            "- 資訊程度要依身分不同而不同，多數一般人並不熟悉法條。\n"
            f"- 輸出一個剛好有 {k} 個元素的 JSON 陣列，每個元素都是物件，欄位如下（皆為字串，"
            "persuadability 為整數）：\n"
            '  id（英文小寫加連字號，例如 "taxi-driver"）、name（中文身分名稱）、background（年齡、職業、居住狀況）、'
            "interests（這項法案對他的生計、自由、安全的具體影響）、values（價值觀）、red_lines（絕不能接受的事）、"
            "persuadability（說服門檻 1–5，越大越固執）、knowledge（對這類法規懂多少）、speaking_style（說話風格）、"
            "notes（其他補充，可空字串）。\n"
            "只輸出 JSON 陣列，不要其他文字。")},
    ]


def vote(bill: str, persona, *, final: bool, history: str | None, own_vote0) -> list[dict[str, str]]:
    if not final:
        body = (f"{TAG_VOTE0}\n{_bill_block(bill)}\n"
                "還沒有任何討論。請以你的身分，獨立判斷你對這份法案的支持程度。\n"
                f"分數：{_SCALE}。\n"
                '只輸出 JSON：{"score": 整數1到5, "reason": "一句話理由"}')
    else:
        body = (f"{TAG_FINAL}\n{_bill_block(bill)}\n"
                f"你在討論前的投票是 {own_vote0.score} 分，理由：「{own_vote0.reason}」。\n" if own_vote0 else
                f"{TAG_FINAL}\n{_bill_block(bill)}\n你在討論前沒有有效投票。\n")
        body += (f"以下是完整的討論紀錄：\n{history}\n\n"
                 "討論結束了。請以你的身分重新投票；只有在真的被說服時才改變分數，不必附和別人。\n"
                 f"分數：{_SCALE}。\n"
                 '只輸出 JSON：{"score": 整數1到5, "reason": "一句話理由", '
                 '"changed_because": null 或 {"persuader_id": "說服你的那位角色的 id", "argument": "他的哪個論點"}}\n'
                 "如果分數和討論前不同，changed_because 必須寫出是哪一位（用他的 id，不能是你自己）的哪個論點；"
                 "分數沒變就填 null。")
    return [_system(persona), {"role": "user", "content": body}]


def _speech_rules() -> str:
    return ("規則：用你的口吻說話，500 字以內；不要說出你投了幾分；可以用 id 指名回應其他人。"
            "只輸出你要說的話。")


def opening(bill: str, persona, own_vote0) -> list[dict[str, str]]:
    stance = f"（你剛剛獨立投了 {own_vote0.score} 分，理由：「{own_vote0.reason}」）\n" if own_vote0 else ""
    return [_system(persona), {"role": "user", "content": (
        f"{TAG_OPENING}\n{_bill_block(bill)}\n{stance}"
        "現在是公開討論的開場，請說明你對這份法案的看法：它會怎麼影響你、你擔心或支持什麼。\n"
        + _speech_rules())}]


def discussion(bill: str, persona, own_vote0, history: str, round_no: int) -> list[dict[str, str]]:
    stance = f"（你討論前獨立投了 {own_vote0.score} 分，理由：「{own_vote0.reason}」）\n" if own_vote0 else ""
    return [_system(persona), {"role": "user", "content": (
        f"{TAG_ROUND.format(r=round_no)}\n{_bill_block(bill)}\n{stance}"
        f"以下是到目前為止的討論紀錄：\n{history}\n\n"
        f"現在是第 {round_no} 回合。請回應其他人的論點：你同意誰、反對誰、為什麼；也可以補充新的擔憂或提出修正建議。\n"
        + _speech_rules())}]


def summary(bill: str, personas, history: str, analysis_text: str) -> list[dict[str, str]]:
    roster = "\n".join(f"- {p.id}：{p.name}" for p in personas)
    return [
        {"role": "system", "content": "你是協助政策承辦人的分析師，請客觀整理模擬討論的結果，不要替任何一方背書。" + LANG_RULE},
        {"role": "user", "content": (
            f"{TAG_SUMMARY}\n{_bill_block(bill)}\n參與模擬的角色：\n{roster}\n\n"
            f"討論紀錄：\n{history}\n\nPython 計算的投票統計與警告：\n{analysis_text}\n\n"
            "請用繁體中文 Markdown 寫一份給承辦人的整理，必須剛好包含以下四個二級標題，順序相同：\n"
            "## 各方立場摘要\n## 衝突點\n## 被忽略或聲音最小的族群\n## 修正方向\n"
            "引用角色時請註明 id。「被忽略」也要考慮這次模擬中沒有被安排到的族群。"
            "「修正方向」請提出具體的條文或配套修改建議。不要加其他二級標題。")},
    ]
