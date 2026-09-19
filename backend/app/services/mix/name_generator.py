"""用 LLM 为混排项目自动起名。

新建项目（尤其随机混排）时用户往往不知道会命中哪些歌，手动起名困难。
这里按规则 dry-run 选片后把歌单喂给 LLM，生成一个简短、有亮点的项目名。
复用 agent/llm_client.py 的 LLMClient；LLM 不可用时给本地兜底名，流程不中断。

多样性三件套（避免连点几次都生成同款名字）：
1. 一次让 LLM 输出多个句式/角度互不相同的候选，本地随机挑一个；
2. 每次调用随机抽「创意方向」注入 prompt，让同一份歌单每次往不同方向起；
3. 进程内记住最近生成的名字，作为负面清单让 LLM 避开。
"""
from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.services.agent.llm_client import get_llm_client

logger = get_logger(__name__)

# 喂给 LLM 的歌曲数上限（项目名不需要完整歌单，采样足够）
MAX_SONGS_FOR_LLM = 40

# 一次让 LLM 输出的候选名个数
CANDIDATE_COUNT = 3

SYSTEM_PROMPT = f"""你是一位音乐混剪 playlist 策划，擅长给歌单起让人想点开的名字。

你会收到一份混剪歌单（歌名 / 歌手 / 风格）和 {CANDIDATE_COUNT} 个创意方向。请输出 {CANDIDATE_COUNT} 个候选项目名，每行一个，要求：

- 每个 10~20 个字，纯文本，不要序号、书名号、引号、emoji，不要任何解释。
- {CANDIDATE_COUNT} 个候选分别侧重指定的创意方向：切入角度、句式、节奏都要明显不同，禁止都套同一个句式。
- 点出歌单最大亮点：情绪 / 场景 / 语言 / 风格 / 歌手阵容 / 数量 任选其一二。
- 语气自然，像人起的名字，禁止「震惊体」和「XX合集」这类机械罗列。
  × 歌曲混剪合集、9首歌曲混剪、热门歌曲串烧
- 避开烂大街的网络热梗和套话（一秒入夏、开口跪、神仙嗓、上头、DNA、绝绝子、直接拉满等），化用也不行。
- 若歌单语言/风格鲜明（日语/欧美/国风等），至少一个候选体现。"""

# 创意方向池：每次调用随机抽几个注入 prompt，让同一份歌单每次往不同方向起名
_ANGLES = [
    "情绪氛围：抓住整份歌单最主导的一种情绪",
    "场景画面：想象一个最适合播放这份歌单的具体场景",
    "口语安利：像朋友当面安利时脱口而出的一句话",
    "悬念钩子：留一点让人想点开验证的好奇心",
    "反差混搭：放大歌单里有意思的对比、混搭或意外组合",
    "听众状态：从听的人的心情、处境或动作出发",
    "时间季节：结合时段、季节、天气的氛围",
    "具象比喻：用一个具体的画面、味道或触感形容这批歌",
    "阵容亮点：从歌手、语种或风格的构成出发",
    "数量梗：自然地把歌数揉进名字里，不显生硬",
]

# 进程内最近生成的名字：注入 prompt 作为负面清单，避免连续点击反复输出同款
_RECENT_NAMES: deque[str] = deque(maxlen=12)


@dataclass
class NameSuggestion:
    name: str = ""
    count: int = 0            # 参与起名的歌曲数
    error: Optional[str] = None  # 非 None 表示走了兜底，给出原因


async def generate_mix_name(songs: list[dict]) -> NameSuggestion:
    """根据歌单生成项目名。

    songs: [{"title", "artist", "style"}] 列表（dry-run 选片结果）。
    """
    count = len(songs)
    if count == 0:
        return NameSuggestion(name="", count=0, error="没有匹配的已就绪片段")

    if not settings.LLM_API_KEY and not getattr(settings, "AGENT_LLM_API_KEY", None):
        return _fallback(songs, "LLM API Key 未配置")

    client = get_llm_client()
    if not client.available:
        return _fallback(songs, "LLM 不可用")

    sample = songs[:MAX_SONGS_FOR_LLM]
    lines = [f"共 {count} 首歌" + ("（仅列出前 %d 首）" % len(sample) if len(sample) < count else "") + "：", ""]
    for i, s in enumerate(sample, 1):
        title = s.get("title") or "未知"
        artist = s.get("artist") or "未知"
        style = s.get("style") or ""
        line = f"{i}. 《{title}》 - {artist}"
        if style:
            line += f"（{style}）"
        lines.append(line)
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    if styles:
        lines.append("")
        lines.append(f"歌单风格汇总：{'、'.join(styles)}")

    # 随机创意方向：同样输入也往不同方向起，是名字多样性的主要来源
    angles = random.sample(_ANGLES, k=CANDIDATE_COUNT)
    lines.append("")
    lines.append(f"请分别按以下 {CANDIDATE_COUNT} 个创意方向各起一个名字：")
    lines.extend(f"{i}. {a}" for i, a in enumerate(angles, 1))
    if _RECENT_NAMES:
        lines.append("")
        lines.append("以下名字最近已经用过，不要输出意思或句式相近的名字：")
        lines.extend(f"- {n}" for n in _RECENT_NAMES)

    try:
        raw = await client.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "\n".join(lines)},
            ],
            temperature=0.95,
            max_tokens=256,
            timeout=25.0,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("生成项目名调用 LLM 失败: %s", e)
        return _fallback(songs, f"LLM 调用失败: {type(e).__name__}")

    candidates = _parse_candidates(raw.get("content") or "")
    if not candidates:
        return _fallback(songs, "LLM 输出为空")
    # 全部候选都进负面清单，下次连点也会避开这批方向
    _RECENT_NAMES.extend(candidates)
    return NameSuggestion(name=random.choice(candidates)[:60], count=count)


# 名字长度窗口：prompt 要求 10~20 字，容忍少量出入；
# 收紧上限同时能挡掉模型混进来的解释句（通常明显更长）
_NAME_LEN_MIN, _NAME_LEN_MAX = 6, 28

# 解释行常见开头，命中即丢弃（名字不会这样开头）
_META_PREFIXES = ("好的", "以下", "以上", "希望", "抱歉", "这是", "名字", "候选")


def _parse_candidates(text: str) -> list[str]:
    """解析多候选输出：去围栏后逐行清理，长度粗筛挡掉解释文字，去重保序。"""
    cleaned = text.strip()
    # 去 markdown 围栏（含 ```json 这类语言标记，避免标记被误当名字）
    cleaned = re.sub(r"^```[\w-]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    names: list[str] = []
    for line in cleaned.splitlines():
        name = _clean_line(line)
        if _NAME_LEN_MIN <= len(name) <= _NAME_LEN_MAX and not name.startswith(_META_PREFIXES):
            names.append(name)
    seen: set[str] = set()
    return [n for n in names if not (n in seen or seen.add(n))]


def _clean_line(line: str) -> str:
    """清理单行候选：去序号/项目符号前缀，去包裹的引号、书名号。"""
    name = line.strip()
    name = re.sub(r"^(?:\d+\s*[.、)．]|[-•*]\s+)+\s*", "", name)
    while name and name[0] in "\"'“”「『《<（(" and name[-1] in "\"'”」』》>）)":
        name = name[1:-1].strip()
    return name


# 兜底名素材：随机混排场景下每次点都换一批，兜底也带点变化
_OPENERS = [
    "随机混剪", "盲盒歌单", "随心连播", "不按套路出牌的歌单",
    "今天听点不一样的", "命运牌点唱机", "抽屉深处的旧歌",
]
_TAILS = [
    "越听越有味", "一口气听完", "循环到停不下来", "总有一首戳中你",
    "猜猜下一首是什么", "点开就是缘分",
]


def _fallback(songs: list[dict], reason: str) -> NameSuggestion:
    """LLM 不可用时的本地兜底名。"""
    n = len(songs)
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    rng = random.Random()
    if styles:
        style_word = "、".join(styles[:2])
        name = f"{rng.choice(_OPENERS)} · {n}首{style_word}"
    else:
        name = f"{rng.choice(_OPENERS)} · {n}首 · {rng.choice(_TAILS)}"
    return NameSuggestion(name=name[:60], count=n, error=reason)
