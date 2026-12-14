"""
外部集成包（百炼知识库 / 记忆库等）。

≈ Java package com.anima.brain.integrations

本目录下的模块都是「懒调用」：
  - import 时只加载函数定义，不发 HTTP
  - 真正请求发生在对话/运营接口触发时

子模块：
  bailian_kb.py      — 文档知识库 Retrieve
  bailian_memory.py  — 记忆库 search / add / delete
"""
