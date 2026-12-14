from policysim.persona import Persona


def make_persona(**overrides) -> Persona:
    fields = dict(id="p", name="測試角色", background="背景", interests="利益", values="價值觀",
                  red_lines="紅線", persuadability=3, knowledge="只看過新聞", speaking_style="直接")
    fields.update(overrides)
    return Persona(**fields)
