"""Cursor 风格的文档型技能：从 brain/skills/*/SKILL.md 加载。

========================================================================
给 Java 同学 —— 以 workplace-repair 为例的「加载 + 使用」全链路
========================================================================

【启动时装菜单】（本文件 + service.collect_tools / _build_react_graph）
  1. discover_md_skills() 扫描 brain/skills/*/SKILL.md
  2. frontmatter.name        → 工具名 workplace_repair（- 变 _）
     frontmatter.description → 工具短说明（模型选型用）
     Markdown 正文           → 先不塞进 system，只存在内存 MdSkill.body
  3. build_md_skill_tools()  为每个包注册「激活工具」：一点击才返回全文
  4. md_skill_catalog_for_prompt() 只把一行短目录追加进 SYSTEM_PROMPT
  5. 同时 collect_tools 还会挂上代码工具 workplaceRepair（见 workplace_skill.py）

  此时外层菜单里有两个相关名字（别混）：
    workplace_repair  = 加载手册（本模块）
    workplaceRepair   = 推进状态机 / 打 MCP（workplace_skill）

【对话里使用】（模型 + LangGraph 自动 invoke）
  用户说「显示器坏了」
    → 模型调 workplace_repair()     // 本模块 _activate：下发 SKILL.md + reference.md
    → 模型按手册调 workplaceRepair(action=start|confirm|…)
    → 编排内部 _call_limbs → limbs MCP tools/call（外层菜单看不到这些原子工具）
    → 需要选资产/工位时 emit_options → SSE 卡片
    → execute 时父子 agent 建单派工

渐进披露：system 里只有短 description；手册全文只在「加载」那一次进 ToolMessage。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

logger = logging.getLogger("brain.md_skills")

# ---------------------------------------------------------------------------
# 技能包落盘位置
# Path(__file__) = .../brain/app/agent/md_skills.py
# parents[0]=agent, [1]=app, [2]=brain  →  brain/skills/
# 与 Java 的 resources/skills 类似：改 md 即可，不必改本 Python（重启 Agent 生效）
# ---------------------------------------------------------------------------
_SKILLS_ROOT = Path(__file__).resolve().parents[2] / "skills"


@dataclass(frozen=True)
class MdSkill:
    """一份已解析的技能包（≈ 内存里的 DTO，还不是 LangChain Tool）。

    name        — frontmatter，如 workplace-repair
    description — 短文案，会进 function-calling 的 description（模型靠它决定要点谁）
    body        — SKILL.md 去掉 frontmatter 后的正文（激活前只躺在这里）
    dir_path    — 目录，用来再读同级的 reference.md
    """

    name: str
    description: str
    body: str
    dir_path: Path

    @property
    def tool_name(self) -> str:
        # OpenAI/DashScope 工具名通常用下划线；目录名习惯用连字符
        # workplace-repair → workplace_repair（激活工具）
        # 注意：真正办事的是另一工具 workplaceRepair（驼峰，在 workplace_skill）
        return self.name.replace("-", "_")


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    """把 SKILL.md 拆成 (meta, body)。

    文件长这样：
      ---
      name: workplace-repair
      description: >-
        第一行
        第二行
      ---
      # 正文从这里开始…

    不引入 PyYAML：只够解析 name / description（含 >- 折行），够 Cursor 常见写法。
    返回：
      meta — {"name": "...", "description": "..."}
      body — 第二个 --- 之后的 Markdown
    """
    # 去掉可能的 UTF-8 BOM，避免「看起来以 --- 开头其实不是」
    text = raw.lstrip("\ufeff")
    if not text.startswith("---"):
        # 没有 frontmatter：整份当正文；后面 discover 会因缺 description 跳过
        return {}, text

    # 找结束分隔符：第二个独立的 --- 行
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text

    fm_raw = text[3:end].strip()  # 两段 --- 之间的 YAML 文本
    body = text[end + 4 :].lstrip("\n")  # 跳过 \n---

    meta: dict[str, str] = {}
    key: str | None = None  # 当前正在读的字段名
    acc: list[str] = []  # 该字段已读到的行（description 可能多行）

    def _flush() -> None:
        """把 acc 收成 meta[key]，并处理 >- / 引号。"""
        nonlocal key, acc
        if key is None:
            return
        val = "\n".join(acc).strip()
        if val.startswith(">-"):
            # YAML 折行标量：去掉标记，把换行压成空格 → 一段 description
            val = re.sub(r"\s*\n\s*", " ", val[2:].strip())
        elif (val.startswith('"') and val.endswith('"')) or (
            val.startswith("'") and val.endswith("'")
        ):
            val = val[1:-1]
        meta[key] = val
        key, acc = None, []

    for line in fm_raw.splitlines():
        # description: >- 下一行起缩进续行
        if key and (line.startswith("  ") or line.startswith("\t")):
            acc.append(line.strip())
            continue
        # 遇到新 key: 或空行 → 先把上一字段落盘
        _flush()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if ":" in line:
            k, _, v = line.partition(":")
            key = k.strip()
            rest = v.strip()
            # description: >- 时 rest 可能是 ">-"，后续行再往 acc 里追加
            if rest:
                acc = [rest]
            else:
                acc = []
    _flush()
    return meta, body


def discover_md_skills(root: Path | None = None) -> list[MdSkill]:
    """启动扫描：每个子目录一份技能包。

    目录约定（Cursor 同款）：
      brain/skills/
        workplace-repair/
          SKILL.md       # 必填
          reference.md   # 可选，激活时附带

    这里不做「语义检索只加载相关 skill」——脚手架阶段全部注册进工具菜单，
    由大模型根据各工具的 description 自己选型。缺 description 的包无法发现，直接跳过。
    """
    base = root or _SKILLS_ROOT
    if not base.is_dir():
        logger.warning("md skills root missing: %s", base)
        return []

    found: list[MdSkill] = []
    # 只扫一级子目录；忽略普通文件
    for skill_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        try:
            raw = skill_md.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("read skill failed | %s | %s", skill_md, exc)
            continue

        # 拆 frontmatter / 正文
        meta, body = _parse_frontmatter(raw)
        # name 缺省用目录名，保证总有标识
        name = (meta.get("name") or skill_dir.name).strip()
        desc = (meta.get("description") or "").strip()
        if not desc:
            # 没有 description = 模型不知道何时该点 → 注册了也没用
            logger.warning("skip skill without description | %s", skill_dir.name)
            continue

        # 注意：body 此时只进内存，不会写进 SYSTEM_PROMPT
        found.append(
            MdSkill(name=name, description=desc, body=body.strip(), dir_path=skill_dir)
        )
    return found


def _load_reference(skill: MdSkill) -> str:
    """可选附录：与 SKILL.md 同目录的 reference.md（枚举、夹具说明等）。"""
    ref = skill.dir_path / "reference.md"
    if not ref.is_file():
        return ""
    try:
        return ref.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _activation_payload(skill: MdSkill) -> str:
    """组装「激活工具」的返回字符串（将变成 ToolMessage.content）。

    外层模型读到这段后应：
      - 按手册调 workplaceRepair，而不是把手册念给用户
      - 不再反复调 workplace_repair
    """
    parts = [
        f"【已加载文档型技能：{skill.name}】",
        "请严格按下列手册执行；手册不是对用户的回复。",
        "",
        skill.body,  # ← 渐进披露的「全文」在这里才首次进入对话
    ]
    ref = _load_reference(skill)
    if ref:
        # 附录一并塞进同一次 ToolMessage，少一轮往返
        parts.extend(["", "## 参考（reference.md）", ref])
    return "\n".join(parts)


def _make_activate_tool(skill: MdSkill) -> StructuredTool:
    """把一份 MdSkill 变成外层菜单上的 StructuredTool。

    例：
      磁盘: brain/skills/workplace-repair/SKILL.md
      工具名: workplace_repair
      description: frontmatter 里那段「工位设施报修助手…」
      调用效果: 返回手册全文（_activation_payload）

    这不是报修状态机；状态机在 workplaceRepair。
    """

    # 激活工具几乎无参；note 仅方便日志对齐用户原话
    class _Args(BaseModel):
        note: str = Field(
            default="",
            description="可选：用户原话摘要，便于日志；可留空",
        )

    # 闭包必须拷一份 skill：否则 for 循环里多个工具会串到最后一个 MdSkill
    skill_ref = skill

    def _activate(note: str = "") -> str:
        # LangGraph 见到模型 tool_calls=[{name: workplace_repair}] 时会调到这里
        # 同一会话加载一次即可；手册已在历史 ToolMessage 里
        if note:
            logger.info("md skill activate | name=%s | note=%s", skill_ref.name, note[:80])
        else:
            logger.info("md skill activate | name=%s", skill_ref.name)
        return _activation_payload(skill_ref)

    return StructuredTool.from_function(
        func=_activate,
        name=skill_ref.tool_name,
        # 只有这一小段进模型的 tools[] schema；body 故意不放这里（省 token / 渐进披露）
        description=skill_ref.description,
        args_schema=_Args,
    )


def md_skill_catalog_for_prompt(skills: list[MdSkill] | None = None) -> str:
    """拼进 SYSTEM_PROMPT 末尾的「短目录」。

    作用：提醒模型「有文档型技能，要先调激活工具再按手册走」。
    不含 SKILL.md 正文——正文要等激活工具返回。
    """
    items = skills if skills is not None else discover_md_skills()
    if not items:
        return ""
    lines = [
        "",
        "# 文档型技能（brain/skills/*/SKILL.md，Cursor 风格）",
        "匹配时先调用同名工具加载手册，再严格按返回的手册执行；不要未加载就编造流程。",
    ]
    for s in items:
        # 目录行只取 description 第一句，避免 system 过长
        # 例：- 工位设施报修助手（多步：…） → workplace_repair
        lines.append(f"- {s.description.split('。')[0]} → {s.tool_name}")
    return "\n".join(lines)


def build_md_skill_tools() -> list[BaseTool]:
    """collect_tools() 调用的入口：只产出「加载手册」类工具。

    返回列表会被 extend 进外层 create_agent 的 tools=。
    工位报修的 MCP / 状态机不在这里，在 workplace_skill.workplaceRepair。
    """
    # 每次建图重新扫盘：改完 SKILL.md 后需 rebuild_graph / 重启 brain 才能看见
    return [_make_activate_tool(s) for s in discover_md_skills()]


def list_md_skill_summaries() -> list[dict[str, Any]]:
    """调试 / 单测：列出已发现技能，不创建 Tool。"""
    return [
        {
            "name": s.name,
            "tool_name": s.tool_name,
            "description": s.description,
            "path": str(s.dir_path),
        }
        for s in discover_md_skills()
    ]
