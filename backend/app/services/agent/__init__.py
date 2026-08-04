"""Agent 编排服务包。

组件：
- llm_client:   LLM API 调用封装（OpenAI 兼容接口）
- tools:        Tool Registry + 标准化工具封装（将现有服务能力暴露为 LLM 可调用工具）
- orchestrator: ReAct 循环编排器（计划→执行→观察→调整）
"""
