"""角色人設（SOUL）：每個角色一個 Markdown 檔，開頭為 YAML frontmatter。"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

import yaml

REVIEW_CHECKLIST = """\
請在繼續之前檢查每一份 SOUL：
  1. 是否有刻板印象？（例如「長輩都不會用手機」「年輕人都愛飆車」）
  2. 資訊程度是否符合身分？（一般民眾不該講得像法律學者）
  3. 是否漏掉受影響的族群？（例如依處方服藥者、職業駕駛、偏鄉居民）
  4. 說服門檻（persuadability 1–5）是否合理？
  5. 紅線與核心利益是否具體、和這份法案有關？
可以直接修改、刪除或新增 souls/ 裡的 .md 檔（新增時 id 需為英文小寫與連字號）。
"""

_FRONT = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.S)


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    background: str
    interests: str
    values: str
    red_lines: str
    persuadability: int
    knowledge: str
    speaking_style: str
    notes: str = ""

    def to_markdown(self) -> str:
        data = {k: v for k, v in asdict(self).items() if k != "notes"}
        front = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        return f"---\n{front}---\n{self.notes}\n"

    @classmethod
    def from_markdown(cls, text: str) -> "Persona":
        m = _FRONT.match(text.replace("\r\n", "\n"))
        if not m:
            raise ValueError("SOUL 檔缺少 YAML frontmatter（--- 包起來的區塊）")
        data = yaml.safe_load(m.group(1)) or {}
        if not isinstance(data, dict):
            raise ValueError("SOUL frontmatter 必須是鍵值對")
        required = [f.name for f in fields(cls) if f.name != "notes"]
        missing = [name for name in required if name not in data]
        if missing:
            raise ValueError(f"SOUL 缺少欄位：{', '.join(missing)}")
        p = data["persuadability"]
        if isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= 5:
            raise ValueError(f"persuadability 必須是 1–5 的整數，收到 {p!r}")
        values = {name: data[name] if name == "persuadability" else str(data[name]) for name in required}
        return cls(**values, notes=m.group(2).strip())


def slugify_id(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", str(raw).lower())
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug or "persona"


def dedupe_ids(personas: list[Persona]) -> list[Persona]:
    used: set[str] = set()
    out = []
    for p in personas:
        new_id, n = p.id, 1
        while new_id in used:
            n += 1
            new_id = f"{p.id}-{n}"
        used.add(new_id)
        out.append(p if new_id == p.id else replace(p, id=new_id))
    return out


def write_souls(personas: list[Persona], dir: Path) -> None:
    dir = Path(dir)
    dir.mkdir(parents=True, exist_ok=True)
    for p in personas:
        (dir / f"{p.id}.md").write_text(p.to_markdown(), encoding="utf-8")


def load_souls(dir: Path) -> list[Persona]:
    files = sorted(Path(dir).glob("*.md"))
    if not files:
        raise ValueError(f"{dir} 裡沒有任何 SOUL（.md）檔")
    by_id: dict[str, Path] = {}
    personas = []
    for f in files:
        try:
            p = Persona.from_markdown(f.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"{f.name}：{e}") from e
        if p.id != slugify_id(p.id):
            raise ValueError(f"{f.name}：id「{p.id}」只能用英文小寫、數字與連字號")
        if p.id in by_id:
            raise ValueError(f"id「{p.id}」重複：{by_id[p.id].name} 與 {f.name}")
        by_id[p.id] = f
        personas.append(p)
    return sorted(personas, key=lambda p: p.id)


def souls_digest(dir: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(Path(dir).glob("*.md")):
        h.update(f.name.encode())
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    return h.hexdigest()
